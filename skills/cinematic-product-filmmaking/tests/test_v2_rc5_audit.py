"""Regression tests for Video Skills 2.0 Final System Audit & Remediation (v2.0.0-rc.5).

Independently verifies every confirmed P0/P1/P2 finding remediated in rc.5:
  - F-AUD-01: Bounded streaming subprocesses in media_utils & temporal_qa (zero raw subprocess.run)
  - F-AUD-02: Read-only doctor discovery for local audio providers, ebur128/equalizer, and GPU VRAM
  - F-AUD-03: Pure-FFmpeg phrase-aware vocal-pocket ducking & dialogue_explainer -1.7 dBTP / LRA 14
  - F-AUD-04: Honest Kokoro transitive GPL-3.0 runtime vs Apache-2.0 output & Remotion dual-license disclosures
  - F-AUD-05: Energy-domain per-phrase DMR, CLI qa --voice-stem/--music-stem wiring, and --check-stereo
  - F-AUD-06: Immutable 40-char SHA pinning in .github/workflows/validate.yml + bare-Python CI step
  - F-AUD-07: Strict NaN/Inf/bool/bounds guards on SceneSpec.beats and GlobalAudioTrack
  - F-AUD-08..11: Portable Audiovisual Beat Sheet template, 48 kHz procedural SFX default, animationPrimitives,
                  SKILL.md progressive disclosure split, and version/eval consistency
"""

from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zlib

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ValidationError
from video_skills.audio_profiles import (
    AUDIO_PROVIDERS,
    analyze_stem_overlap_and_masking,
    evaluate_dialogue_foreground_balance,
    render_audio_timeline_mix,
    resolve_mastering_profile,
)
from video_skills.doctor import run_doctor
from video_skills.media_utils import compare_audio_pcm_equivalence
from video_skills.schema import (
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    SceneSpec,
)
from video_skills.temporal_qa import analyze_loop_seam
from video_skills.timing import FrameRate, RationalTime

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
VERIFY_SCRIPT = SKILL_ROOT / "scripts" / "verify_render.py"


def _write_stereo_wav(
    path: Path,
    dur_s: float,
    *,
    sr: int = 48000,
    segments: list[tuple[float, float, float, float, float]] | None = None,
    invert_right: bool = False,
) -> None:
    """Write deterministic 16-bit stereo WAV.

    segments: list of (start_s, end_s, amp_l, freq_hz, amp_r)
    """
    n = int(round(dur_s * sr))
    segs = segments or [(0.0, dur_s, 0.2, 440.0, 0.2)]
    buf = bytearray()
    for i in range(n):
        t = i / sr
        sl = 0.0
        sr_v = 0.0
        for s0, s1, al, freq, ar in segs:
            if s0 <= t < s1:
                w = math.sin(2.0 * math.pi * freq * t)
                sl += al * w
                sr_v += (-ar if invert_right else ar) * w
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


def _make_mp4_from_wav(mp4_path: Path, wav_path: Path, dur_s: float = 2.0) -> None:
    fps = 30
    frame_png = _solid_png(320, 180, (48, 72, 96))
    pipe_stream = frame_png * int(round(dur_s * fps))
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


class TestRC5AuditRemediations(unittest.TestCase):
    def test_f_aud_01_no_raw_subprocess_run_and_streaming_pcm_and_loop_seam(self) -> None:
        for mod_name in ("media_utils.py", "temporal_qa.py"):
            src = (SKILL_ROOT / "video_skills" / mod_name).read_text(encoding="utf-8")
            self.assertNotIn("subprocess.run(", src, f"Raw subprocess.run must not exist in {mod_name}")

        if not (FFMPEG and FFPROBE):
            self.skipTest("FFmpeg/FFprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            w1 = td / "a.wav"
            w2 = td / "b.wav"
            w3 = td / "c.wav"
            _write_stereo_wav(w1, 1.0, segments=[(0.0, 1.0, 0.2, 440.0, 0.2)])
            _write_stereo_wav(w2, 1.0, segments=[(0.0, 1.0, 0.2, 440.0, 0.2)])
            _write_stereo_wav(w3, 1.0, segments=[(0.0, 1.0, 0.2, 880.0, 0.2)])
            eq = compare_audio_pcm_equivalence(w1, w2, ffmpeg=FFMPEG)
            self.assertTrue(eq["exact_pcm_match"])
            self.assertEqual(eq["samples_per_channel_a"], 48000)
            neq = compare_audio_pcm_equivalence(w1, w3, ffmpeg=FFMPEG)
            self.assertFalse(neq["exact_pcm_match"])
            # Missing/corrupt input must raise RuntimeError (never AttributeError on StreamingSubprocessResult)
            with self.assertRaises(RuntimeError):
                compare_audio_pcm_equivalence(w1, td / "missing.wav", ffmpeg=FFMPEG)

            mp4 = td / "loop.mp4"
            _make_mp4_from_wav(mp4, w1, dur_s=1.0)
            seam = analyze_loop_seam(mp4, ffmpeg=FFMPEG, ffprobe=FFPROBE, loop_intent="seamless")
            # Stripped Remotion FFmpeg lacks -f rawvideo muxer -> analyze_loop_seam must fail closed as INCONCLUSIVE
            fmt_probe = subprocess.run([FFMPEG, "-hide_banner", "-muxers"], capture_output=True, text=True, timeout=15)
            has_rawvideo = bool(re.search(r"\brawvideo\b", fmt_probe.stdout or ""))
            if has_rawvideo:
                self.assertEqual(seam["status"], "PASS")
                self.assertIsNotNone(seam["audio_head_tail_jump_db"])
            else:
                self.assertEqual(seam["status"], "INCONCLUSIVE")

    def test_f_aud_02_doctor_local_audio_providers_ebur128_and_gpu_vram(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # Place a dummy .sf2 without FluidSynth binary -> must classify fluidsynth_soundfont as misconfigured
            (ws / "soundfonts").mkdir()
            (ws / "soundfonts" / "dummy.sf2").write_bytes(b"RIFF0000sfbk")
            env_backup = {k: os.environ.pop(k, None) for k in ("FLUIDSYNTH_BIN", "SOUNDFONT_PATH", "KOKORO_ONNX_PATH", "KOKORO_VOICES_PATH")}
            try:
                doc = run_doctor(ws)
            finally:
                for k, v in env_backup.items():
                    if v is not None:
                        os.environ[k] = v
            self.assertIn("local_audio_providers", doc)
            self.assertIn("kokoro_onnx", doc["local_audio_providers"])
            self.assertIn("fluidsynth_soundfont", doc["local_audio_providers"])
            self.assertIn(doc["local_audio_providers"]["fluidsynth_soundfont"]["status"], ("available", "misconfigured"))
            self.assertIn("gpu_vram", doc["resources"])
            self.assertIn(doc["resources"]["gpu_vram"]["status"], ("available", "unavailable", "not_verified"))
            self.assertNotEqual(doc["media"].get("gpu_acceleration", {}).get("status"), "available")
            if doc["media"]["status"] == "available":
                self.assertIn("ebur128", doc["media"]["filters"])
                self.assertIn("equalizer", doc["media"]["filters"])
            for k in ("kokoro_onnx", "mido", "soundfile", "scipy"):
                self.assertIn(k, doc["optional_python_libraries"])

    def test_f_aud_03_phrase_vocal_pocket_ducking_and_dialogue_profile_headroom(self) -> None:
        prof = resolve_mastering_profile("dialogue_explainer")
        self.assertLessEqual(prof.target_tp_dbtp, -1.6)
        self.assertGreaterEqual(prof.target_lra, 14.0)

        if not FFMPEG:
            self.skipTest("FFmpeg unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            voice_p = ws / "voice.wav"
            music_p = ws / "music.wav"
            # Two spoken phrases [0.5, 1.5) and [2.6, 3.6) with a 1.1 s speech-free gap in between
            _write_stereo_wav(
                voice_p,
                4.0,
                segments=[
                    (0.5, 1.5, 0.25, 320.0, 0.25),
                    (2.6, 3.6, 0.25, 340.0, 0.25),
                ],
            )
            # Continuous steady music bed across all 4.0 s (mix of 220 Hz body + 2200 Hz vocal-pocket energy)
            _write_stereo_wav(
                music_p,
                4.0,
                segments=[
                    (0.0, 4.0, 0.14, 220.0, 0.14),
                    (0.0, 4.0, 0.14, 2200.0, 0.14),
                ],
            )
            proj = FilmProject(
                project_id="rc5_phrase_duck",
                title="Phrase Duck Test",
                delivery=DeliverySpec(width=1280, height=720, fps=FrameRate(30, 1), audio_sample_rate=48000),
                assets=(
                    AssetRecord("v1", "voice.wav", "a" * 64, "audio", "user_local", provenance=AssetProvenance("original", "MIT")),
                    AssetRecord("m1", "music.wav", "b" * 64, "audio", "user_local", provenance=AssetProvenance("original", "MIT")),
                ),
                scenes=(SceneSpec("s1", "Main", RationalTime(Fraction(4, 1))),),
                global_audio_tracks=(
                    GlobalAudioTrack(track_id="vo", kind="dialogue", asset_id="v1", sample_rate=48000),
                    GlobalAudioTrack(
                        track_id="bgm",
                        kind="global_music",
                        asset_id="m1",
                        sample_rate=48000,
                        ducking_profile="phrase_vocal_pocket",
                        ducking_config={
                            "sidechain_track_id": "vo",
                            "duck_db": -9.0,
                            "pre_ramp_s": 0.12,
                            "recover_s": 0.45,
                            "pocket_carve_db": -3.4,
                        },
                    ),
                ),
            )
            # Render ducked BGM alone (setting voice gain to -96 dB) to measure pure BGM attenuation vs recovery!
            bgm_only_proj = FilmProject(
                project_id=proj.project_id,
                title=proj.title,
                delivery=proj.delivery,
                assets=proj.assets,
                scenes=proj.scenes,
                global_audio_tracks=(
                    GlobalAudioTrack(track_id="vo", kind="dialogue", asset_id="v1", sample_rate=48000, gain_db=-96.0),
                    proj.global_audio_tracks[1],
                ),
            )
            out_ducked = ws / "ducked_bgm.wav"
            res = render_audio_timeline_mix(bgm_only_proj, ws, out_ducked, ffmpeg=FFMPEG, total_dur_s=4.0)
            self.assertTrue(res["ok"])
            self.assertEqual(res["exact_samples_per_channel"], 4 * 48000)
            self.assertEqual(res["ducking_applied"][0]["mode"], "phrase_vocal_pocket")
            self.assertEqual(res["ducking_applied"][0]["phrase_count"], 2)

            # Verify speech window [0.7, 1.3) is substantially quieter than speech-free window [2.0, 2.35)
            ana = analyze_stem_overlap_and_masking(voice_p, out_ducked, ffmpeg=FFMPEG)
            self.assertIsNotNone(ana["music_only_mean_rms_dbfs"])
            self.assertIsNotNone(ana["music_overlap_mean_rms_dbfs"])
            self.assertGreater(
                ana["music_only_mean_rms_dbfs"] - ana["music_overlap_mean_rms_dbfs"],
                5.0,
                f"Expected >=5 dB phrase-aware ducking separation, got {ana}",
            )

            # Verify balanced O(log N) expression tree handles 120 explicit phrases without FFmpeg av_expr_parse overflow
            many_spans = [[round(i * 0.03, 4), round(i * 0.03 + 0.015, 4)] for i in range(120)]
            many_proj = FilmProject(
                project_id=proj.project_id,
                title=proj.title,
                delivery=proj.delivery,
                assets=proj.assets,
                scenes=proj.scenes,
                global_audio_tracks=(
                    GlobalAudioTrack(
                        track_id="bgm_many",
                        kind="global_music",
                        asset_id="m1",
                        sample_rate=48000,
                        ducking_profile="phrase_vocal_pocket",
                        ducking_config={
                            "phrase_spans": many_spans,
                            "duck_db": -8.0,
                            "pre_ramp_s": 0.005,
                            "recover_s": 0.005,
                            "pocket_carve_db": -3.0,
                        },
                    ),
                ),
            )
            out_many = ws / "ducked_120.wav"
            res_many = render_audio_timeline_mix(many_proj, ws, out_many, ffmpeg=FFMPEG, total_dur_s=4.0)
            self.assertTrue(res_many["ok"])
            self.assertEqual(res_many["ducking_applied"][0]["phrase_count"], 120)

    def test_f_aud_04_licensing_disclosures(self) -> None:
        k = AUDIO_PROVIDERS["kokoro_onnx"]
        self.assertIn("GPL-3.0", k.license_code)
        self.assertIn("Apache-2.0", k.license_weights_or_assets)
        self.assertNotEqual(k.commercial_status, "cleared_permissive")
        pv = (SKILL_ROOT / "references" / "product-verification.md").read_text(encoding="utf-8")
        self.assertIn("<= 3", pv)
        self.assertIn("GPL-3.0-or-later", pv)
        self.assertIn("LGPL-2.1+", pv)

    def test_f_aud_05_per_phrase_dmr_nan_guards_cli_qa_and_stereo_check(self) -> None:
        # NaN / Inf / bool must raise ValidationError
        for bad in (float("nan"), float("inf"), True):
            with self.assertRaises(ValidationError):
                evaluate_dialogue_foreground_balance(is_narrated=True, voice_active_dbfs=bad, bgm_active_dbfs=-25.0)
        # Worst-phrase DMR must catch a single buried phrase even if overall mean is +10 dB
        ev_wp = evaluate_dialogue_foreground_balance(
            is_narrated=True,
            voice_active_dbfs=-16.0,
            bgm_active_dbfs=-26.0,
            worst_phrase_dmr_db=1.5,
        )
        self.assertEqual(ev_wp["status"], "fail_buried_dialogue")

        if not (FFMPEG and FFPROBE):
            self.skipTest("FFmpeg/FFprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            voice_p = td / "vo.wav"
            bgm_buried = td / "bgm_buried.wav"
            bgm_clean = td / "bgm_clean.wav"
            # Phrase 1 [0.2, 0.8): voice loud; Phrase 2 [1.2, 1.8): voice loud (2.0s total matches mp4_ok)
            _write_stereo_wav(
                voice_p,
                2.0,
                segments=[(0.2, 0.8, 0.30, 350.0, 0.30), (1.2, 1.8, 0.30, 350.0, 0.30)],
            )
            # Buried on Phrase 2 only (music = 0.04 during Phrase 1, music = 0.32 during Phrase 2 -> buried!)
            _write_stereo_wav(
                bgm_buried,
                2.0,
                segments=[(0.0, 1.0, 0.04, 220.0, 0.04), (1.0, 2.0, 0.32, 220.0, 0.32)],
            )
            # Clean voice-first separation (+14 dB during speech, recovers in gap)
            _write_stereo_wav(
                bgm_clean,
                2.0,
                segments=[(0.0, 0.8, 0.06, 220.0, 0.06), (0.8, 1.2, 0.22, 220.0, 0.22), (1.2, 2.0, 0.06, 220.0, 0.06)],
            )
            ana_b = analyze_stem_overlap_and_masking(voice_p, bgm_buried, ffmpeg=FFMPEG, phrase_merge_gap_s=0.25)
            self.assertEqual(len(ana_b["per_phrase_dmr"]), 2)
            self.assertLess(ana_b["worst_phrase_dmr_db"], 3.0)
            self.assertEqual(ana_b["dialogue_foreground_evaluation"]["status"], "fail_buried_dialogue")

            # End-to-end CLI qa with --voice-stem, --music-stem, and --check-stereo (matching 2.0s duration)
            mp4_ok = td / "ok.mp4"
            _make_mp4_from_wav(mp4_ok, voice_p, dur_s=2.0)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(SKILL_ROOT)
            r_fail = subprocess.run(
                [
                    sys.executable, "-m", "video_skills", "qa", str(mp4_ok),
                    "--voice-stem", str(voice_p), "--music-stem", str(bgm_buried),
                    "--check-stereo", "--qa-profile", "dialogue_explainer",
                ],
                capture_output=True, text=True, timeout=90, env=env,
            )
            self.assertNotEqual(r_fail.returncode, 0)
            j_fail = json.loads(r_fail.stdout)
            self.assertEqual(j_fail["dialogue_foreground_check"]["dialogue_foreground_evaluation"]["status"], "fail_buried_dialogue")
            self.assertEqual(j_fail["unified_quality_report"]["layers"]["layer_4_audio_quality"], "FAIL")
            self.assertGreater(j_fail["verify_render"]["stereo_audit"]["stereo_correlation"], 0.9)

            r_pass = subprocess.run(
                [
                    sys.executable, "-m", "video_skills", "qa", str(mp4_ok),
                    "--voice-stem", str(voice_p), "--music-stem", str(bgm_clean),
                    "--check-stereo", "--qa-profile", "dialogue_explainer",
                ],
                capture_output=True, text=True, timeout=90, env=env,
            )
            self.assertEqual(r_pass.returncode, 0, r_pass.stdout + r_pass.stderr)
            j_pass = json.loads(r_pass.stdout)
            self.assertEqual(j_pass["dialogue_foreground_check"]["dialogue_foreground_evaluation"]["status"], "pass_dialogue_foreground")

            # Phase-inverted stereo must trigger negative correlation warning in verify_render.py --check-stereo
            inv_wav = td / "inv.wav"
            inv_mp4 = td / "inv.mp4"
            _write_stereo_wav(inv_wav, 1.5, segments=[(0.0, 1.5, 0.25, 440.0, 0.25)], invert_right=True)
            _make_mp4_from_wav(inv_mp4, inv_wav, dur_s=1.5)
            vr_inv = subprocess.run(
                [sys.executable, str(VERIFY_SCRIPT), str(inv_mp4), "--check-stereo"],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(vr_inv.returncode, 0)
            j_inv = json.loads(vr_inv.stdout)
            self.assertLess(j_inv["stereo_audit"]["stereo_correlation"], -0.9)
            self.assertTrue(any("Negative stereo phase correlation" in w for w in j_inv["warnings"]))

            # Mono stream must report status=mono_source rather than fake stereo_correlation=1.0
            mono_mp4 = td / "mono.mp4"
            subprocess.run(
                [FFMPEG, "-y", "-hide_banner", "-v", "error", "-i", str(mp4_ok), "-c:v", "copy", "-c:a", "aac", "-ac", "1", str(mono_mp4)],
                check=True, capture_output=True, timeout=60,
            )
            vr_mono = subprocess.run(
                [sys.executable, str(VERIFY_SCRIPT), str(mono_mp4), "--check-stereo"],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(vr_mono.returncode, 0)
            j_mono = json.loads(vr_mono.stdout)
            self.assertEqual(j_mono["stereo_audit"]["status"], "mono_source")
            self.assertEqual(j_mono["stereo_audit"]["source_channels"], 1)
            self.assertIsNone(j_mono["stereo_audit"]["stereo_correlation"])

            # Passing --voice-stem without --music-stem must fail explicitly with INCOMPLETE_STEM_PAIR
            r_half = subprocess.run(
                [sys.executable, "-m", "video_skills", "qa", str(mp4_ok), "--voice-stem", str(voice_p)],
                capture_output=True, text=True, timeout=60, env=env,
            )
            self.assertNotEqual(r_half.returncode, 0)
            self.assertIn("INCOMPLETE_STEM_PAIR", r_half.stdout + r_half.stderr)

    def test_f_aud_06_ci_actions_sha_pinned_and_bare_python_step(self) -> None:
        wf_path = REPO_ROOT / ".github" / "workflows" / "validate.yml"
        if not wf_path.is_file():
            self.skipTest("Running outside outer repo root (standalone skill extract)")
        txt = wf_path.read_text(encoding="utf-8")
        uses_lines = re.findall(r"uses:\s*(\S+)", txt)
        self.assertGreaterEqual(len(uses_lines), 3)
        for u in uses_lines:
            self.assertRegex(u, r"^[^@]+@[0-9a-f]{40}$", f"Action not pinned to 40-char SHA: {u}")
        bare_idx = txt.find("bare zero-dependency Python")
        pil_idx = txt.find("pip install --no-cache-dir pillow")
        self.assertGreater(bare_idx, 0)
        self.assertGreater(pil_idx, bare_idx, "Bare zero-dependency Python suite must run BEFORE installing Pillow")

    def test_f_aud_07_schema_beats_and_global_audio_reject_invalid_values(self) -> None:
        dur = RationalTime(Fraction(4, 1))
        # Valid beat within [0, 4)
        sc_ok = SceneSpec("s1", "Valid", dur, beats=({"beat_id": "b1", "start_s": 0.0, "end_s": 4.0},))
        self.assertEqual(len(sc_ok.beats), 1)
        # Reject NaN, Inf, bool, partial timing, overrun > duration
        bad_beats = [
            ({"beat_id": "b1", "start_s": float("nan"), "end_s": 1.0},),
            ({"beat_id": "b1", "start_s": 0.0, "end_s": float("inf")},),
            ({"beat_id": "b1", "start_s": False, "end_s": True},),
            ({"beat_id": "b1", "start_s": 0.5},),
            ({"beat_id": "b1", "start_s": 1.0, "end_s": 4.5},),
        ]
        for bb in bad_beats:
            with self.assertRaises(ValidationError, msg=f"Expected ValidationError for {bb}"):
                SceneSpec("s1", "Bad", dur, beats=bb)
        for bad_gain in (float("nan"), float("inf"), True):
            with self.assertRaises(ValidationError):
                GlobalAudioTrack("t1", "global_music", "a1", gain_db=bad_gain)  # type: ignore[arg-type]

    def test_f_aud_08_09_10_11_templates_primitives_48khz_and_skill_structure(self) -> None:
        beat_tpl = SKILL_ROOT / "assets" / "templates" / "audiovisual-beat-sheet-template.md"
        self.assertTrue(beat_tpl.is_file())
        self.assertIn("SceneSpec.beats", beat_tpl.read_text(encoding="utf-8"))

        anim_ts = (SKILL_ROOT / "assets" / "remotion-primitives" / "animationPrimitives.ts").read_text(encoding="utf-8")
        for fn in ("export function whipEase", "export function anticipationSnap", "export function beatPulse"):
            self.assertIn(fn, anim_ts)

        gen_py = (SKILL_ROOT / "scripts" / "generate_procedural_assets.py").read_text(encoding="utf-8")
        self.assertIn("default=48000", gen_py)

        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(skill_md.splitlines()), 75)
        self.assertLessEqual(len(skill_md.encode("utf-8")), 7500)
        # Ensure technical refs are split across separate rows (progressive disclosure)
        for ref_name in ("references/motion-techniques.md", "references/annotation-tracking.md", "references/cpu-windows-optimization.md"):
            lines = [ln for ln in skill_md.splitlines() if ref_name in ln]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0].count("references/"), 2)  # [references/x](references/x) only


if __name__ == "__main__":
    unittest.main()
