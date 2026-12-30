"""Regression tests for Video Skills 2.0 Audio Creative Intelligence Upgrade (rc.2).

Covers:
  - Root-cause loudness bug fix in verify_render.py (actual input_i vs simulated output_i, quiet-file warning)
  - Provider-independent audio selection (no narration, narration essential, user music, missing model,
    VibeVoice commercial guard, unsupported emotion controls)
  - Post-encode warning & re-measured WAV verification in mix_audio_timeline()
  - Audio-only -c:v copy revision preserving compressed video stream bit-exact
  - Progressive disclosure & required sections in references/audio-creative-direction.md
"""

from __future__ import annotations

import hashlib
import json
import math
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

from video_skills.audio_profiles import (
    AUDIO_PROVIDERS,
    evaluate_dialogue_foreground_balance,
    render_audio_timeline_mix,
    resolve_mastering_profile,
    select_audio_provider,
)
from video_skills.schema import (
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
)
from video_skills.timing import FrameRate

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
VERIFY_SCRIPT = SKILL_ROOT / "scripts" / "verify_render.py"


def _solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    row = b"\x00" + (bytes(rgb) * width)
    raw = row * height

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _make_wav(path: Path, dur_s: float = 2.0, amp: float = 0.015, freq: float = 440.0, sr: int = 48000) -> None:
    n = int(round(dur_s * sr))
    frames = bytearray()
    for i in range(n):
        v = int(max(-32767, min(32767, round(math.sin(2.0 * math.pi * freq * i / sr) * amp * 32767))))
        frames.extend(struct.pack("<hh", v, v))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def _make_mp4(mp4_path: Path, wav_path: Path, dur_s: float = 2.0) -> None:
    # Compatible with both full FFmpeg and stripped Remotion FFmpeg (image2pipe PNG + WAV -> H.264 BT.709 + AAC)
    w, h, fps = 320, 180, 30
    n_frames = int(round(dur_s * fps))
    frame_png = _solid_png(w, h, (40, 80, 120))
    pipe_stream = frame_png * n_frames
    cmd = [
        FFMPEG, "-y", "-hide_banner", "-v", "error",
        "-f", "image2pipe", "-c:v", "png", "-framerate", str(fps), "-i", "pipe:0",
        "-i", str(wav_path),
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
        "-t", f"{dur_s:.3f}", "-movflags", "+faststart", str(mp4_path),
    ]
    proc = subprocess.run(cmd, input=pipe_stream, capture_output=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"Synthetic MP4 build failed: {proc.stderr.decode('utf-8', errors='replace')}")


class TestAudioProviderSelectionAndContracts(unittest.TestCase):
    def test_no_narration_film_does_not_force_voiceover(self) -> None:
        sel = select_audio_provider("voice", require_narration=False, available_local_providers={"kokoro_onnx"})
        self.assertEqual(sel["selected_provider"], "none_by_creative_direction")

    def test_narration_essential_selects_kokoro_and_flags_unsupported_emotion_tags(self) -> None:
        sel = select_audio_provider(
            "voice",
            require_narration=True,
            available_local_providers={"kokoro_onnx"},
            requested_controls=["voice_casting", "explicit_emotion_tags"],
        )
        self.assertEqual(sel["selected_provider"], "kokoro_onnx")
        self.assertIn("explicit_emotion_tags", sel["unsupported_requested_controls"])
        self.assertIsNotNone(sel.get("control_guidance"))

    def test_user_provided_music_takes_first_class_priority(self) -> None:
        sel = select_audio_provider(
            "music",
            user_provided_path="tracks/user_theme.wav",
            available_local_providers={"ace_step_1_5", "fluidsynth_soundfont"},
            has_gpu=True,
            vram_gb=12.0,
        )
        self.assertEqual(sel["selected_provider"], "user_provided_audio")

    def test_missing_local_models_and_vibevoice_commercial_guard(self) -> None:
        # Commercial use MUST NOT auto-select research-only VibeVoice even with GPU
        sel_comm = select_audio_provider(
            "voice",
            require_narration=True,
            available_local_providers={"vibevoice"},
            has_gpu=True,
            vram_gb=16.0,
            commercial_use=True,
        )
        self.assertEqual(sel_comm["selected_provider"], "scratch_or_human_required")
        self.assertEqual(sel_comm["fallback_label"], "scratch_narration_only")

        # CPU-only laptop MUST NOT select GPU-gated ACE-Step 1.5; falls back cleanly to SoundFont or procedural
        sel_cpu_sf = select_audio_provider(
            "music",
            available_local_providers={"ace_step_1_5", "fluidsynth_soundfont"},
            has_gpu=False,
            vram_gb=0.0,
        )
        self.assertEqual(sel_cpu_sf["selected_provider"], "fluidsynth_soundfont")

        sel_none = select_audio_provider("music", available_local_providers=())
        self.assertEqual(sel_none["selected_provider"], "procedural_synth")
        self.assertEqual(sel_none["fallback_label"], "procedural_music_only")

    def test_audio_creative_reference_sections_and_loudness_vs_quality_distinction(self) -> None:
        ref = (SKILL_ROOT / "references" / "audio-creative-direction.md").read_text(encoding="utf-8")
        for sec in (
            "## Purpose",
            "## Activation Conditions",
            "## Required Inputs",
            "## Decision Framework",
            "## Concrete Techniques",
            "## Counterexamples",
            "## Failure Modes",
            "## Verification Approach",
            "## Relevant Examples",
            "## Source References",
        ):
            self.assertIn(sec, ref)
        self.assertIn("LISTENING_NOT_EXECUTED", ref)
        self.assertIn("VibeVoice", ref)
        self.assertIn("Kokoro-82M", ref)
        self.assertIn("Rule of Two-and-a-Half", ref)
        self.assertIn("loudnorm_simulated_preview", (SKILL_ROOT / "scripts" / "verify_render.py").read_text(encoding="utf-8"))
        self.assertIn("DIALOGUE FOREGROUND LAW", ref)

    def test_dialogue_foreground_law_buried_pass_and_music_led_exemption(self) -> None:
        # 1. Buried narration (-4.6 dB DMR) MUST fail even if overall mix is -16 LUFS
        buried = evaluate_dialogue_foreground_balance(
            is_narrated=True, voice_active_dbfs=-16.8, bgm_active_dbfs=-12.2, bgm_speech_free_dbfs=-12.0
        )
        self.assertEqual(buried["status"], "fail_buried_dialogue")
        self.assertLess(buried["active_dmr_db"], 0.0)

        # 2. Voice-first mix (+10.2 dB DMR) with +8.0 dB music recovery in speech-free breaks passes cleanly
        good = evaluate_dialogue_foreground_balance(
            is_narrated=True, voice_active_dbfs=-16.5, bgm_active_dbfs=-26.7, bgm_speech_free_dbfs=-18.7
        )
        self.assertEqual(good["status"], "pass_dialogue_foreground")
        self.assertAlmostEqual(good["active_dmr_db"], 10.2, places=1)
        self.assertTrue(good["music_recovers_in_gaps"])

        # 3. Non-narrated music-led film MUST NOT be forced into dialogue-first ducking
        music_led = evaluate_dialogue_foreground_balance(is_narrated=False)
        self.assertFalse(music_led["applicable"])
        self.assertEqual(music_led["status"], "not_applicable_music_led")


@unittest.skipUnless(FFMPEG is not None, "ffmpeg required")
class TestVerifyRenderLoudnessAndAudioOnlyCopy(unittest.TestCase):
    def test_verify_render_separates_actual_input_lufs_from_simulated_output_and_warns_quiet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            quiet_wav = td / "quiet.wav"
            quiet_mp4 = td / "quiet.mp4"
            _make_wav(quiet_wav, dur_s=3.0, amp=0.012, freq=440.0)  # ~ -38 LUFS
            _make_mp4(quiet_mp4, quiet_wav, dur_s=3.0)

            r = subprocess.run(
                [sys.executable, "-B", str(VERIFY_SCRIPT), str(quiet_mp4), "--measure-loudness"],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            data = json.loads(r.stdout)
            ln = data["loudness"]
            # Must NOT expose ambiguous top-level output_i (simulated target!)
            self.assertNotIn("output_i", ln)
            self.assertIn("loudnorm_simulated_preview", ln)
            self.assertIsNotNone(ln["measured_integrated_lufs"])
            self.assertLess(ln["measured_integrated_lufs"], -30.0)
            self.assertTrue(any("very quiet" in w.lower() for w in data["warnings"]), data["warnings"])

            # Explicit loudness floor MUST fail on quiet delivered MP4
            r_fail = subprocess.run(
                [sys.executable, "-B", str(VERIFY_SCRIPT), str(quiet_mp4), "--measure-loudness", "--lufs-min", "-18.0", "--lufs-max", "-13.5"],
                capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(r_fail.returncode, 1)
            fail_data = json.loads(r_fail.stdout)
            self.assertFalse(fail_data["ok"])
            self.assertTrue(any("below minimum" in f.lower() for f in fail_data["failures"]))

    def test_audio_only_copy_revision_preserves_video_stream_bit_exact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            w1, w2 = td / "a1.wav", td / "a2.wav"
            m1, m2 = td / "v1.mp4", td / "v2.mp4"
            _make_wav(w1, dur_s=2.0, amp=0.15, freq=330.0)
            _make_wav(w2, dur_s=2.0, amp=0.15, freq=523.25)
            _make_mp4(m1, w1, dur_s=2.0)

            subprocess.run(
                [
                    FFMPEG, "-y", "-hide_banner", "-v", "error",
                    "-i", str(m1), "-i", str(w2),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "48000",
                    "-t", "2.000", "-movflags", "+faststart", str(m2),
                ],
                check=True, timeout=60,
            )

            def _stream_packets_sha256(p: Path, sel: str) -> str:
                # Works identically on both full FFmpeg and stripped Remotion FFmpeg (uses ffprobe packet hashes)
                out = subprocess.check_output(
                    [
                        FFPROBE or "ffprobe", "-v", "error",
                        "-select_streams", sel,
                        "-show_entries", "packet=data_hash",
                        "-show_data_hash", "sha256",
                        "-of", "default=noprint_wrappers=1:nokey=1",
                        str(p),
                    ],
                    text=True, timeout=30,
                ).strip()
                self.assertTrue(len(out) > 32, f"Expected packet hashes for {sel}")
                return hashlib.sha256(out.encode("utf-8")).hexdigest()

            self.assertEqual(_stream_packets_sha256(m1, "v:0"), _stream_packets_sha256(m2, "v:0"))
            self.assertNotEqual(_stream_packets_sha256(m1, "a:0"), _stream_packets_sha256(m2, "a:0"))

    def test_render_audio_timeline_mix_remeasures_actual_wav_and_warns_post_encode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            src = td / "vo.wav"
            out = td / "mix.wav"
            _make_wav(src, dur_s=2.5, amp=0.18, freq=340.0)
            proj = FilmProject(
                project_id="audio_intel_test",
                title="Audio Intelligence Mix Test",
                delivery=DeliverySpec(320, 180, FrameRate(30, 1), audio_sample_rate=48000),
                assets=[
                    AssetRecord(
                        "a_vo",
                        "vo.wav",
                        hashlib.sha256(src.read_bytes()).hexdigest(),
                        "audio",
                        "user_local",
                        AssetProvenance("original", "MIT"),
                    )
                ],
                global_audio_tracks=[
                    GlobalAudioTrack("vo_main", "dialogue", "a_vo", 48000, bus="dialogue"),
                ],
            )
            profile = resolve_mastering_profile("dialogue_explainer")
            res = render_audio_timeline_mix(
                proj,
                td,
                out,
                ffmpeg=FFMPEG,
                total_dur_s=2.5,
                profile=profile,
                apply_mastering=True,
            )
            self.assertTrue(out.exists())
            mastering = res["mastering"]
            self.assertIsNotNone(mastering)
            self.assertIn("post_encode_warning", mastering)
            self.assertIn("AAC", mastering["post_encode_warning"])
            self.assertIn("verified_wav_input_i", mastering)
            self.assertIsNotNone(mastering["verified_wav_input_i"])
            self.assertLess(abs(float(mastering["verified_wav_input_i"]) - (-16.0)), 2.5)


if __name__ == "__main__":
    unittest.main()
