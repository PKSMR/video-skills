"""Behavioral regression tests for external RC5 review corrections (v2.0.0-rc.6).

Covers:
  1. Complete audio stem coverage & alignment (shorter music, shorter narration, empty stem,
     minor rounding tolerance, intentional silence padding, expected-duration mismatch).
  2. Strict separation of narration intent ('narrated' | 'music_led' | 'unknown') from detected
     speech activity, including CLI integration with FilmProject creative_brief.driver.
  3. Adjacent audio correctness: invalid/non-finite parameter guards, stereo phase-inversion
     immunity & detection, short masking interval visibility, SFX/ambience & mix-correspondence
     disclosures, inconclusive QA non-pass propagation, and bounded zero-disk streaming decode.
"""

from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ValidationError
from video_skills.audio_profiles import (
    analyze_stem_overlap_and_masking,
    evaluate_dialogue_foreground_balance,
)
from video_skills.schema import DeliverySpec, FilmProject, SceneSpec
from video_skills.timing import FrameRate, RationalTime

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _write_wav(
    path: Path,
    dur_s: float,
    *,
    sr: int = 48000,
    segments: list[tuple[float, float, float, float]] | None = None,
    invert_right: bool = False,
) -> None:
    """Write deterministic 16-bit stereo WAV. segments: (start_s, end_s, amp, freq_hz)."""
    n = int(round(dur_s * sr))
    segs = segments if segments is not None else [(0.0, dur_s, 0.2, 440.0)]
    buf = bytearray()
    for i in range(n):
        t = i / sr
        sl = 0.0
        sr_v = 0.0
        for s0, s1, amp, freq in segs:
            if s0 <= t < s1:
                w = math.sin(2.0 * math.pi * freq * t) * amp
                sl += w
                sr_v += (-w if invert_right else w)
        il = int(max(-32767, min(32767, round(sl * 32767))))
        ir = int(max(-32767, min(32767, round(sr_v * 32767))))
        buf.extend(struct.pack("<hh", il, ir))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    row = b"\x00" + (bytes(rgb) * width)
    raw = row * height

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _make_mp4(mp4_path: Path, wav_path: Path, dur_s: float = 2.0) -> None:
    fps = 30
    pipe_stream = _solid_png(320, 180, (32, 64, 96)) * int(round(dur_s * fps))
    proc = subprocess.run(
        [
            FFMPEG, "-y", "-hide_banner", "-v", "error",
            "-f", "image2pipe", "-c:v", "png", "-framerate", str(fps), "-i", "pipe:0",
            "-i", str(wav_path),
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
            "-t", f"{dur_s:.3f}", "-movflags", "+faststart", str(mp4_path),
        ],
        input=pipe_stream,
        capture_output=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", errors="replace"))


class TestRC6AudioCorrections(unittest.TestCase):
    def test_stem_coverage_mismatches_empty_rounding_and_intentional_padding(self) -> None:
        if not FFMPEG:
            self.skipTest("FFmpeg unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            v3 = td / "v3.wav"
            m1 = td / "m1.wav"
            v1 = td / "v1.wav"
            m3 = td / "m3.wav"
            v_empty = td / "v_empty.wav"
            v200 = td / "v200.wav"
            m204 = td / "m204.wav"

            _write_wav(v3, 3.0, segments=[(0.2, 0.8, 0.30, 350.0), (1.8, 2.8, 0.30, 350.0)])
            _write_wav(m1, 1.0, segments=[(0.0, 1.0, 0.05, 220.0)])
            _write_wav(v1, 1.0, segments=[(0.2, 0.8, 0.30, 350.0)])
            _write_wav(m3, 3.0, segments=[(0.0, 3.0, 0.05, 220.0)])
            _write_wav(v_empty, 0.0, segments=[])
            _write_wav(v200, 2.00, segments=[(0.2, 1.6, 0.30, 350.0)])
            _write_wav(m204, 2.04, segments=[(0.0, 2.04, 0.06, 220.0)])

            # 1. Shorter music vs longer narration -> MUST NOT silently truncate to 1.0s & pass!
            r_sm = analyze_stem_overlap_and_masking(v3, m1, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertEqual(r_sm["stem_coverage"]["alignment_status"], "duration_mismatch")
            self.assertEqual(r_sm["dialogue_foreground_evaluation"]["status"], "inconclusive_stem_duration_mismatch")
            self.assertAlmostEqual(r_sm["stem_coverage"]["duration_diff_s"], 2.0, delta=0.05)
            self.assertTrue(any(f["finding_code"] == "AUDIO_STEM_DURATION_MISMATCH" for f in r_sm["structured_findings"]))

            # 2. Shorter narration vs longer music -> MUST NOT silently truncate!
            r_sn = analyze_stem_overlap_and_masking(v1, m3, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertEqual(r_sn["stem_coverage"]["alignment_status"], "duration_mismatch")
            self.assertEqual(r_sn["dialogue_foreground_evaluation"]["status"], "inconclusive_stem_duration_mismatch")

            # 3. Empty (0-frame) stem -> MUST return inconclusive_empty_stem even if allow_silence_padding=True
            r_emp = analyze_stem_overlap_and_masking(v_empty, m3, ffmpeg=FFMPEG, allow_silence_padding=True, narration_intent="narrated")
            self.assertEqual(r_emp["stem_coverage"]["alignment_status"], "empty_stem")
            self.assertEqual(r_emp["dialogue_foreground_evaluation"]["status"], "inconclusive_empty_stem")
            self.assertTrue(any(f["finding_code"] == "AUDIO_STEM_EMPTY_OR_UNDECODABLE" for f in r_emp["structured_findings"]))

            # 4. Minor rounding difference (40 ms <= default 150 ms tolerance) -> aligned cleanly!
            r_rnd = analyze_stem_overlap_and_masking(v200, m204, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertEqual(r_rnd["stem_coverage"]["alignment_status"], "aligned")
            self.assertEqual(r_rnd["dialogue_foreground_evaluation"]["status"], "pass_dialogue_foreground")
            self.assertGreaterEqual(r_rnd["stem_coverage"]["analyzed_duration_s"], 2.0)

            # 5. Intentionally padded shorter narration stem (t=0 aligned) -> succeeds with explicit padding record
            r_pad = analyze_stem_overlap_and_masking(
                v1, m3, ffmpeg=FFMPEG,
                expected_duration_s=3.0,
                allow_silence_padding=True,
                narration_intent="narrated",
            )
            self.assertEqual(r_pad["stem_coverage"]["alignment_status"], "aligned_with_intentional_padding")
            self.assertEqual(r_pad["stem_coverage"]["silence_padding_applied"], "dialogue_tail")
            self.assertEqual(r_pad["dialogue_foreground_evaluation"]["status"], "pass_dialogue_foreground")
            self.assertGreaterEqual(r_pad["stem_coverage"]["analyzed_duration_s"], 2.95)

            # 6. Overlong stem vs expected_duration_s -> expected_duration_mismatch even with allow_silence_padding=True
            r_over = analyze_stem_overlap_and_masking(
                v3, m3, ffmpeg=FFMPEG,
                expected_duration_s=2.0,
                allow_silence_padding=True,
                narration_intent="narrated",
            )
            self.assertEqual(r_over["stem_coverage"]["alignment_status"], "expected_duration_mismatch")
            self.assertEqual(r_over["dialogue_foreground_evaluation"]["status"], "inconclusive_stem_duration_mismatch")

    def test_narration_intent_vs_detected_activity_and_cli_project_propagation(self) -> None:
        # Backward compatibility for existing callers
        self.assertEqual(evaluate_dialogue_foreground_balance(is_narrated=False)["status"], "not_applicable_music_led")
        self.assertEqual(
            evaluate_dialogue_foreground_balance(narration_intent="narrated", speech_activity_detected=False)["status"],
            "fail_no_detected_narration",
        )
        self.assertEqual(
            evaluate_dialogue_foreground_balance(narration_intent="unknown", speech_activity_detected=False)["status"],
            "inconclusive_no_detected_speech_unknown_intent",
        )
        self.assertEqual(
            evaluate_dialogue_foreground_balance(narration_intent="music_led", speech_activity_detected=False)["status"],
            "not_applicable_music_led",
        )

        if not (FFMPEG and FFPROBE):
            self.skipTest("FFmpeg/FFprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            v_quiet = ws / "v_quiet.wav"
            m_norm = ws / "m_norm.wav"
            m_short = ws / "m_short.wav"
            mp4 = ws / "film.mp4"

            # Near-silent narration (-60 dBFS) vs active music (-17 dBFS)
            _write_wav(v_quiet, 2.0, segments=[(0.2, 1.6, 0.001, 350.0)])
            _write_wav(m_norm, 2.0, segments=[(0.0, 2.0, 0.20, 220.0)])
            _write_wav(m_short, 0.8, segments=[(0.0, 0.8, 0.20, 220.0)])
            _make_mp4(mp4, m_norm, dur_s=2.0)

            # Direct API: narrated + silent -> fail_no_detected_narration (NEVER music-led exemption!)
            a_nar = analyze_stem_overlap_and_masking(v_quiet, m_norm, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertEqual(a_nar["dialogue_foreground_evaluation"]["status"], "fail_no_detected_narration")
            self.assertFalse(a_nar["speech_activity_detected"])
            self.assertTrue(any(f["finding_code"] == "AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT" for f in a_nar["structured_findings"]))

            # Direct API: unknown + silent -> inconclusive (NEVER music-led exemption!)
            a_unk = analyze_stem_overlap_and_masking(v_quiet, m_norm, ffmpeg=FFMPEG, narration_intent="unknown")
            self.assertEqual(a_unk["dialogue_foreground_evaluation"]["status"], "inconclusive_no_detected_speech_unknown_intent")

            # Direct API: explicit music_led + silent -> not_applicable_music_led (does not force narration)
            a_mus = analyze_stem_overlap_and_masking(v_quiet, m_norm, ffmpeg=FFMPEG, narration_intent="music_led")
            self.assertEqual(a_mus["dialogue_foreground_evaluation"]["status"], "not_applicable_music_led")

            # CLI integration with FilmProject creative_brief.driver (narration_led vs music_led)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(SKILL_ROOT)
            for drv, expect_rc_zero, expect_status, expect_l4 in (
                ("narration_led", False, "fail_no_detected_narration", "FAIL"),
                ("music_led", True, "not_applicable_music_led", "PASS"),
            ):
                p_path = ws / f"proj_{drv}.json"
                proj = FilmProject(
                    project_id=f"p_{drv}",
                    title=f"Project {drv}",
                    brief={"driver": drv},
                    delivery=DeliverySpec(width=320, height=180, fps=FrameRate(30, 1), audio_sample_rate=48000),
                    scenes=[SceneSpec("s1", "Main", RationalTime(Fraction(2, 1)))],
                )
                p_path.write_text(json.dumps(proj.to_dict(), indent=2), encoding="utf-8")
                res = subprocess.run(
                    [
                        sys.executable, "-m", "video_skills", "qa", str(mp4),
                        "--project", str(p_path), "--workspace", str(ws),
                        "--voice-stem", str(v_quiet), "--music-stem", str(m_norm),
                        "--qa-profile", "standard_review",
                    ],
                    capture_output=True, text=True, timeout=60, env=env,
                )
                if expect_rc_zero:
                    self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                else:
                    self.assertNotEqual(res.returncode, 0)
                jd = json.loads(res.stdout)
                self.assertEqual(jd["dialogue_foreground_check"]["dialogue_foreground_evaluation"]["status"], expect_status)
                self.assertEqual(jd["unified_quality_report"]["layers"]["layer_4_audio_quality"], expect_l4)
                self.assertEqual(jd["ok"], expect_rc_zero)

            # CLI inconclusive stem duration mismatch MUST NOT pass QA (ok=False, Layer 4 INCONCLUSIVE, rc != 0)
            res_inc = subprocess.run(
                [
                    sys.executable, "-m", "video_skills", "qa", str(mp4),
                    "--workspace", str(ws),
                    "--voice-stem", str(v_quiet), "--music-stem", str(m_short),
                    "--qa-profile", "dialogue_explainer",
                ],
                capture_output=True, text=True, timeout=60, env=env,
            )
            self.assertNotEqual(res_inc.returncode, 0)
            j_inc = json.loads(res_inc.stdout)
            self.assertFalse(j_inc["ok"])
            self.assertEqual(j_inc["unified_quality_report"]["layers"]["layer_4_audio_quality"], "INCONCLUSIVE")
            self.assertFalse(j_inc["unified_quality_report"]["ok"])
            self.assertTrue(j_inc["unified_quality_report"]["has_inconclusive_layers"])

    def test_adjacent_audio_params_stereo_cancellation_short_masking_and_bounds(self) -> None:
        if not FFMPEG:
            self.skipTest("FFmpeg unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            v2 = td / "v2.wav"
            m_inv = td / "m_inv.wav"
            m_burst = td / "m_burst.wav"
            _write_wav(v2, 2.0, segments=[(0.2, 1.8, 0.20, 350.0)])
            # Louder phase-inverted stereo music (0.35 amp) -> actually buries 0.20 voice by ~ -4.9 dB!
            _write_wav(m_inv, 2.0, segments=[(0.0, 2.0, 0.35, 220.0)], invert_right=True)
            # Short 0.15s loud burst inside otherwise clean ducked bed (below default 0.25s masking interval)
            _write_wav(m_burst, 2.0, segments=[(0.0, 0.8, 0.04, 220.0), (0.8, 0.95, 0.30, 220.0), (0.95, 2.0, 0.04, 220.0)])

            # 1. Invalid parameters rejected with ValidationError
            for bad_kwargs in (
                {"hop_s": 0.0},
                {"hop_s": -0.05},
                {"hop_s": float("nan")},
                {"hop_s": True},
                {"activity_thresh_db": 5.0},
                {"activity_thresh_db": float("inf")},
                {"expected_duration_s": -1.0},
                {"duration_tolerance_s": -0.1},
                {"narration_intent": "bogus_mode"},
            ):
                with self.assertRaises(ValidationError, msg=f"Expected ValidationError for {bad_kwargs}"):
                    analyze_stem_overlap_and_masking(v2, m_burst, ffmpeg=FFMPEG, **bad_kwargs)

            # 2. Stereo phase-inverted music MUST NOT cancel to -180 dBFS fake pass!
            r_inv = analyze_stem_overlap_and_masking(v2, m_inv, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertEqual(r_inv["dialogue_foreground_evaluation"]["status"], "fail_buried_dialogue")
            self.assertLess(r_inv["dialogue_to_music_ratio_mean_db"], 0.0)
            self.assertTrue(r_inv["stereo_diagnostics"]["stereo_cancellation_detected"])
            self.assertTrue(any(f["finding_code"] == "AUDIO_STEM_STEREO_PHASE_CANCELLATION" for f in r_inv["structured_findings"]))

            # 3. Short masking burst (< 0.25s) must be transparently reported, not silently invisible
            r_sh = analyze_stem_overlap_and_masking(v2, m_burst, ffmpeg=FFMPEG, narration_intent="narrated")
            self.assertGreater(r_sh["short_masking_windows_count"], 0)
            self.assertGreater(r_sh["short_masking_total_s"], 0.0)
            # Explicit SFX/ambience, delivered-mix correspondence, and non-certification notes present
            self.assertFalse(r_sh["stem_coverage"]["additional_beds_evaluated"])
            self.assertEqual(r_sh["stem_coverage"]["correspondence_to_delivered_mix"], "unverified_isolated_stems_only")
            self.assertIn("NOT certified speech intelligibility", r_sh["perceptual_note"])
            self.assertIn("NOT certify speech intelligibility", r_sh["dialogue_foreground_evaluation"]["measurement_limitation"])

            # 4. Bounded streaming decode rejects oversized PCM beyond max_decoded_bytes
            with self.assertRaises(RuntimeError):
                analyze_stem_overlap_and_masking(v2, m_burst, ffmpeg=FFMPEG, max_decoded_bytes=16384)

    def test_windows_8_3_short_path_containment_and_traversal_block(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows 8.3 short-path alias test applies only on Windows")
        import ctypes
        from video_skills import SecurityBoundaryError
        from video_skills.security import ensure_within_root

        with tempfile.TemporaryDirectory(prefix="runneradmin_long_name_") as td:
            buf = ctypes.create_unicode_buffer(1024)
            n = ctypes.windll.kernel32.GetShortPathNameW(td, buf, 1024)
            short_td = buf.value if n > 0 else td
            resolved = ensure_within_root(Path(short_td), Path(short_td) / "film.project.json")
            self.assertEqual(resolved.name, "film.project.json")
            self.assertEqual(resolved.parent.resolve(), Path(td).resolve())
            with self.assertRaises(SecurityBoundaryError):
                ensure_within_root(Path(short_td), Path(short_td) / ".." / "escape.json")

    def test_cli_unicode_json_emission_under_cp1252_locale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "work space テスト"
            ws.mkdir(parents=True)
            proj = ws / "film.project.json"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SKILL_ROOT)
            env["PYTHONIOENCODING"] = "cp1252"
            env.pop("PYTHONUTF8", None)
            r = subprocess.run(
                [
                    sys.executable, "-m", "video_skills", "init",
                    "--project", str(proj), "--workspace", str(ws),
                    "--project-id", "cp1252_test", "--title", "テスト Film",
                ],
                capture_output=True, text=True, timeout=30, env=env,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            parsed = json.loads(r.stdout)
            self.assertTrue(parsed["ok"])
            self.assertIn("テスト", parsed["project_path"])

    def test_symlinked_parent_root_alias_preserves_internal_symlink_and_traversal_guards(self) -> None:
        from unittest import mock
        from video_skills import SecurityBoundaryError
        from video_skills.security import ensure_within_root

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            real_parent = base / "private_var"
            ws = real_parent / "ws"
            ws.mkdir(parents=True)
            outside = base / "outside.txt"
            outside.write_text("secret", encoding="utf-8")

            # On POSIX (Linux/macOS), verify real OS symlinked parent directory (macOS /var -> /private/var class)
            if os.name != "nt":
                alias_parent = base / "var_alias"
                os.symlink(real_parent, alias_parent)
                alias_ws = alias_parent / "ws"
                ws_resolved = ws.resolve()

                # 1. Legitimate file accessed through symlinked parent alias succeeds
                ok_path = ensure_within_root(ws_resolved, alias_ws / "film.project.json")
                self.assertEqual(ok_path, ws_resolved / "film.project.json")

                # 2. Traversal through symlinked parent alias is still blocked
                with self.assertRaises(SecurityBoundaryError):
                    ensure_within_root(ws_resolved, alias_ws / ".." / "escape.json")

                # 3. Internal symlink escaping root is still blocked even via parent alias
                evil_link = ws / "evil_link"
                os.symlink(outside, evil_link)
                with self.assertRaises(SecurityBoundaryError) as ctx_evil:
                    ensure_within_root(ws_resolved, alias_ws / "evil_link")
                self.assertIn(ctx_evil.exception.code, {"SYMLINK_OR_JUNCTION_BLOCKED", "SYMLINK_ESCAPE"})

                # 4. Internal symlink looping back to workspace root is NOT skipped by top-down alias walk
                loop_link = ws / "loop_link"
                os.symlink(ws_resolved, loop_link)
                with self.assertRaises(SecurityBoundaryError) as ctx_loop:
                    ensure_within_root(ws_resolved, alias_ws / "loop_link" / "film.project.json")
                self.assertEqual(ctx_loop.exception.code, "SYMLINK_OR_JUNCTION_BLOCKED")

                # 5. Direct external symlink pointing straight to workspace root is rejected
                direct_alias = base / "direct_ws_link"
                os.symlink(ws_resolved, direct_alias)
                with self.assertRaises(SecurityBoundaryError):
                    ensure_within_root(ws_resolved, direct_alias / "film.project.json")
            else:
                # On Windows without symlink privilege, verify alias-prefix mapping logic deterministically
                ws_real = ws.resolve()
                real_parent_str = str(real_parent.resolve())
                fake_alias_parent = base.resolve() / "var_alias"
                fake_alias_parent_str = str(fake_alias_parent)
                fake_alias_ws = fake_alias_parent / "ws"
                orig_realpath = os.path.realpath

                def _fake_realpath(p: str, *, strict: bool = False) -> str:
                    ps = str(p)
                    if os.path.normcase(ps).startswith(os.path.normcase(fake_alias_parent_str)):
                        rel = ps[len(fake_alias_parent_str) :]
                        return real_parent_str + rel
                    return orig_realpath(p, strict=strict)

                with mock.patch("os.path.realpath", side_effect=_fake_realpath):
                    ok_path = ensure_within_root(ws_real, fake_alias_ws / "film.project.json")
                    self.assertEqual(ok_path, ws_real / "film.project.json")
                    with self.assertRaises(SecurityBoundaryError):
                        ensure_within_root(ws_real, fake_alias_ws / ".." / "escape.json")


if __name__ == "__main__":
    unittest.main()
