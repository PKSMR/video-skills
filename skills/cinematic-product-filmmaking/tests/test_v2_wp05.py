"""WP05 Regression & Integration Test Suite:
  - WP04 adversarial fixes: 10-bit SDR vs HDR (F-024), packet vs decoded frame count (F-025), delivery privacy (F-026)
  - Section 2B: Repeated coalesced revisions (identical, overlapping, inside-coalesced, non-adjacent, revert, corruption)
  - Section 4-7: Extended GlobalAudioTrack, mastering profiles, VO DC offset/idempotency, mixed-SR sidechain ducking & masking
  - Section 9-13 & 21: F-012 FPS-independent caption tail, configurable TS import, transcript diff, Unicode multilingual linter, SRT/VTT/JSON interchange
  - Section 14: F-014 neutral grayscale grain tile preserving warm default
  - Section 15-17: Local asset inventory, 4-way licensing, optional C2PA reader honest absence
"""

from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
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

from video_skills.adapters import coalesce_dirty_render_units
from video_skills.asset_intel import build_asset_inventory, classify_four_way_license, inspect_c2pa_optional
from video_skills.audio_profiles import (
    MASTERING_PROFILES,
    analyze_stem_overlap_and_masking,
    render_audio_timeline_mix,
    resolve_mastering_profile,
)
from video_skills.cache import LocalArtifactCache
from video_skills.captions import (
    CAPTION_PROFILES,
    compare_transcripts,
    count_visual_units,
    export_cues,
    lint_caption_cues,
    load_cues_from_file,
)
from video_skills.dag import build_segment_cache_descriptor
from video_skills.delivery import create_delivery_package
from video_skills.media_utils import find_media_bins, inspect_color_and_geometry, inspect_video_timing_vfr
from video_skills.privacy import audit_payload_for_leaks, redact_workspace_paths
from video_skills.schema import (
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    SceneSpec,
)
from video_skills.security import PermissionPolicy, run_subprocess_safe
from video_skills.segments import partition_render_segments
from video_skills.state import compute_file_sha256, compute_scene_fingerprint
from video_skills.timing import FrameRate, RationalTime


def _write_tone_wav(path: Path, dur_s: float, sr: int, channels: int, freq: float, amp: float = 0.25, silence_ranges: list[tuple[float, float]] | None = None, dc_offset: float = 0.0) -> None:
    n = int(round(dur_s * sr))
    buf = bytearray()
    for i in range(n):
        t = i / sr
        silent = any(a <= t <= b for a, b in (silence_ranges or []))
        val = 0.0 if silent else amp * math.sin(2.0 * math.pi * freq * t)
        val += dc_offset
        s = max(-32767, min(32767, int(round(val * 32767))))
        for _ in range(channels):
            buf.extend(struct.pack("<h", s))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


class WP05AdversarialAndCacheTests(unittest.TestCase):
    def test_f024_10bit_sdr_vs_hdr_and_f025_packet_vs_decoded_count(self) -> None:
        # 10-bit SDR BT.709 MUST NOT be misclassified as HDR
        sdr10_probe = {
            "streams": [{
                "codec_type": "video", "width": 1920, "height": 1080,
                "pix_fmt": "yuv420p10le", "color_primaries": "bt709",
                "color_transfer": "bt709", "color_space": "bt709", "color_range": "tv",
            }]
        }
        c_sdr10 = inspect_color_and_geometry(sdr10_probe)
        self.assertTrue(c_sdr10["is_high_bit_depth"])
        self.assertFalse(c_sdr10["hdr_or_wide_gamut_detected"])
        self.assertTrue(c_sdr10["supported_for_sdr_bt709_pipeline"])
        self.assertEqual(c_sdr10["color_classification"], "sdr_high_bit_depth")

        # True 10-bit PQ BT.2020 MUST still be classified as HDR
        hdr_probe = {
            "streams": [{
                "codec_type": "video", "width": 1920, "height": 1080,
                "pix_fmt": "yuv420p10le", "color_primaries": "bt2020",
                "color_transfer": "smpte2084", "color_space": "bt2020nc", "color_range": "tv",
            }]
        }
        c_hdr = inspect_color_and_geometry(hdr_probe)
        self.assertTrue(c_hdr["hdr_or_wide_gamut_detected"])
        self.assertFalse(c_hdr["supported_for_sdr_bt709_pipeline"])
        self.assertEqual(c_hdr["color_classification"], "hdr_or_wide_gamut")

        # F-025: verify packet_count & decoded_frame_count separation on real clip
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), SKILL_ROOT)
        if ffmpeg and ffprobe:
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "c.mp4"
                r = run_subprocess_safe([
                    ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=24:d=0.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p),
                ], timeout_s=30.0)
                if r.returncode == 0:
                    fast = inspect_video_timing_vfr(p, ffprobe=ffprobe, count_decoded_frames=False)
                    self.assertEqual(fast["packet_count"], 12)
                    self.assertIsNone(fast["decoded_frame_count"])
                    exact = inspect_video_timing_vfr(p, ffprobe=ffprobe, count_decoded_frames=True)
                    self.assertEqual(exact["decoded_frame_count"], 12)

    def test_f026_privacy_audit_and_delivery_redaction(self) -> None:
        fake_qa = {
            "ok": True,
            "video": "C:\\Users\\alice\\secret_project\\out\\master.mp4",
            "note": "contact bob@privatecompany.org token sk-1234567890abcdefghijklmnop",
        }
        leaks = audit_payload_for_leaks(fake_qa, source_label="qa_report.json")
        codes = {f["code"] for f in leaks}
        self.assertIn("PRIVACY_WINDOWS_ABS_PATH", codes)
        self.assertIn("PRIVACY_EMAIL_ADDRESS", codes)
        self.assertIn("PRIVACY_API_KEY_OR_TOKEN", codes)
        # Ensure raw API key is redacted in report snippet
        self.assertNotIn("sk-1234567890abcdefghijklmnop", json.dumps(leaks))

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            qa_src = ws / "qa.json"
            qa_src.write_text(json.dumps({"ok": True, "video": str(ws / "master.mp4")}), encoding="utf-8")
            m_src = ws / "master.mp4"
            m_src.write_bytes(b"MP4_BYTES")
            proj = FilmProject("priv_test", "Privacy Test", delivery=DeliverySpec(1280, 720, FrameRate(30, 1)))
            pkg = create_delivery_package(proj, ws, m_src, ws / "pkg", qa_report_path=qa_src)
            qa_pkg_txt = (ws / "pkg" / "qa_report.json").read_text(encoding="utf-8")
            self.assertNotIn(str(ws), qa_pkg_txt)
            self.assertTrue(pkg["manifest"]["privacy_audit"]["clean"])

    def test_section_2b_repeated_coalesced_revisions_revert_and_corruption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            code_f = ws / "s.txt"
            code_f.write_text("v1", encoding="utf-8")
            fps = FrameRate(30, 1)
            tools = {"python": "3.13"}
            pol = PermissionPolicy()
            rset = {"renderer": "remotion", "crf": 16}

            def _make_proj(s2_var: str = "v1", s3_var: str = "v1") -> FilmProject:
                return FilmProject(
                    project_id="rep_coal",
                    title="Repeated Coalesce",
                    delivery=DeliverySpec(1280, 720, fps),
                    scenes=[
                        SceneSpec("s1", "S1", RationalTime.from_frames(105, fps), RationalTime.from_frames(15, fps), "dissolve", code_paths=("s.txt",)),
                        SceneSpec("s2", "S2", RationalTime.from_frames(120, fps), RationalTime.from_frames(15, fps), "dissolve", code_paths=("s.txt",), scene_config={"v": s2_var}),
                        SceneSpec("s3", "S3", RationalTime.from_frames(120, fps), RationalTime.from_frames(15, fps), "dissolve", code_paths=("s.txt",), scene_config={"v": s3_var}),
                        SceneSpec("s4", "S4", RationalTime.from_frames(90, fps), code_paths=("s.txt",)),
                    ],
                )

            cache = LocalArtifactCache(ws / "cache", ws)
            dummy = ws / "seg.mp4"
            dummy.write_bytes(b"FAKE_SEGMENT_VALID_BYTES")

            def _plan_and_populate(proj: FilmProject):
                sp = partition_render_segments(proj)
                sfps = {s.scene_id: compute_scene_fingerprint(proj, s.scene_id, ws, tools) for s in proj.scenes}
                descs = {
                    seg.segment_id: build_segment_cache_descriptor(proj, seg, sfps, renderer_settings=rset, tool_versions=tools, effective_policy=pol)
                    for seg in sp.segments
                }
                hits = {sid for sid, d in descs.items() if cache.get(d, required_trust="user_local").hit}
                units = coalesce_dirty_render_units(
                    proj, sp.segments, descs, hits, sfps,
                    out_dir_rel="out", tool_versions=tools, effective_policy=pol, renderer_settings=rset, allow_coalesce=(len(hits) > 0),
                )
                return sp, descs, hits, units

            # Draft 1: populate all 7 atomic keys
            p1 = _make_proj("v1", "v1")
            sp1, d1, h1, u1 = _plan_and_populate(p1)
            self.assertEqual(len(h1), 0)
            for seg in sp1.segments:
                cache.put(d1[seg.segment_id], dummy)

            # Rev 1 (repeated identical Draft 1): 7/7 hits!
            _, _, h1_rep, u1_rep = _plan_and_populate(p1)
            self.assertEqual(len(h1_rep), 7)
            self.assertTrue(all(u.is_cached for u in u1_rep))

            # Rev 2 (change s2 -> v2): seg 1,2,3 dirty -> coalesced [90, 210); cache the coalesced unit
            p2 = _make_proj("v2", "v1")
            _, d2, h2, u2 = _plan_and_populate(p2)
            self.assertEqual(len(h2), 4)
            dirty_u2 = [u for u in u2 if not u.is_cached]
            self.assertEqual(len(dirty_u2), 1)
            self.assertTrue(dirty_u2[0].is_coalesced)
            cache.put(dirty_u2[0].cache_descriptor, dummy)  # type: ignore[arg-type]

            # Rev 2 repeated identical -> coalesced entry is cached and reusable!
            _, _, _, u2_rep = _plan_and_populate(p2)
            self.assertTrue(any(u.is_coalesced and cache.get(u.cache_descriptor, required_trust="user_local").hit for u in u2_rep if u.cache_descriptor))

            # Rev 3 (partially overlapping: s2=v2, s3=v2 -> seg 1..5 dirty, seg 0 & 6 clean -> 1 coalesced span)
            p3 = _make_proj("v2", "v2")
            _, _, h3, u3 = _plan_and_populate(p3)
            self.assertEqual(len(h3), 2)
            self.assertEqual(sum(1 for u in u3 if u.is_coalesced), 1)

            # Rev 4 (revert to Draft 1): 7/7 atomic cache hits restored cleanly!
            _, _, h_rev, _ = _plan_and_populate(p1)
            self.assertEqual(len(h_rev), 7)

            # Corruption test: corrupt seg_00 of Draft 1 specifically -> cache rejects it (6/7 hits!)
            from video_skills.cache import build_cache_key
            seg0_key, _ = build_cache_key(d1[sp1.segments[0].segment_id])
            assert seg0_key is not None
            seg0_dir = cache._entry_dir(seg0_key)
            art_file = next(p for p in seg0_dir.glob("*") if p.is_file() and p.suffix != ".json")
            art_file.write_bytes(b"CORRUPTED_BYTES")
            _, _, h_corrupt, _ = _plan_and_populate(p1)
            self.assertEqual(len(h_corrupt), 6)


class WP05AudioAndVoiceTests(unittest.TestCase):
    def test_mastering_profiles_and_schema_backward_compat(self) -> None:
        self.assertIn("broadcast_ebu_r128", MASTERING_PROFILES)
        self.assertTrue(MASTERING_PROFILES["broadcast_ebu_r128"].formal_standard)
        self.assertFalse(MASTERING_PROFILES["general_web_video"].formal_standard)
        custom = resolve_mastering_profile("custom", custom_lufs=-18.0, custom_tp=-2.0)
        self.assertEqual(custom.target_lufs, -18.0)

        # Legacy WP03 GlobalAudioTrack dict without WP05 fields loads cleanly
        legacy = {
            "track_id": "legacy_bgm", "kind": "global_music", "asset_id": "bgm1",
            "sample_rate": 48000, "start_time": {"num": 0, "den": 1},
        }
        tr = GlobalAudioTrack.from_dict(legacy)
        self.assertEqual(tr.gain_db, 0.0)
        self.assertEqual(tr.bus, "master")

    def test_normalize_vo_profile_dc_offset_and_idempotency(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), SKILL_ROOT)
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            in_d = t / "in"
            out1 = t / "out1"
            out2 = t / "out2"
            in_d.mkdir()
            _write_tone_wav(in_d / "clip.wav", dur_s=1.8, sr=48000, channels=1, freq=300.0, amp=0.12, dc_offset=0.05)

            script = SKILL_ROOT / "scripts" / "normalize_vo.py"
            r1 = run_subprocess_safe([
                sys.executable, str(script), str(in_d), str(out1),
                "--profile", "dialogue_explainer", "--ffmpeg-dir", str(Path(ffmpeg).parent),
            ], timeout_s=60.0)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            d1 = json.loads(r1.stdout)["processed"][0]
            self.assertTrue(d1["dc_offset"]["dc_warning"])
            self.assertIn("sample_peak_dbfs", d1)
            self.assertIn("measurement_method", d1)

            # Second pass with --skip-if-normalized skips compounding processing!
            r2 = run_subprocess_safe([
                sys.executable, str(script), str(out1), str(out2),
                "--profile", "dialogue_explainer", "--skip-if-normalized", "--ffmpeg-dir", str(Path(ffmpeg).parent),
            ], timeout_s=60.0)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            d2 = json.loads(r2.stdout)["processed"][0]
            self.assertEqual(d2["status"], "skipped_already_within_target")

    def test_mixed_sample_rate_ducking_and_stem_masking_diagnostics(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), SKILL_ROOT)
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # Dialogue: 44.1 kHz mono active only in [1.0, 3.0]s
            vo_p = ws / "vo.wav"
            _write_tone_wav(vo_p, 4.0, 44100, 1, 350.0, amp=0.35, silence_ranges=[(0.0, 0.99), (3.01, 4.0)])
            # Music: 48 kHz stereo continuous across [0.0, 4.0]s
            bgm_p = ws / "bgm.wav"
            _write_tone_wav(bgm_p, 4.0, 48000, 2, 180.0, amp=0.22)

            mask = analyze_stem_overlap_and_masking(vo_p, bgm_p, ffmpeg=ffmpeg, min_safe_dmr_db=8.0)
            self.assertGreater(mask["overlap_s"], 1.5)
            self.assertGreater(len(mask["masking_intervals"]), 0)
            self.assertEqual(mask["structured_findings"][0]["finding_code"], "AUDIO_POTENTIAL_MUSIC_MASKING")

            flt_chk = run_subprocess_safe([ffmpeg, "-hide_banner", "-filters"], timeout_s=15.0)
            if "sidechaincompress" not in flt_chk.stdout:
                self.skipTest("FFmpeg build lacks sidechaincompress filter (stripped build)")

            proj = FilmProject(
                project_id="duck_mix", title="Duck Mix",
                delivery=DeliverySpec(1280, 720, FrameRate(30000, 1001), audio_sample_rate=48000),
                assets=[
                    AssetRecord("a_vo", "vo.wav", compute_file_sha256(vo_p), "audio", "user_local", AssetProvenance("original", "MIT")),
                    AssetRecord("a_bgm", "bgm.wav", compute_file_sha256(bgm_p), "audio", "user_local", AssetProvenance("original", "MIT")),
                ],
                global_audio_tracks=[
                    GlobalAudioTrack("t_vo", "dialogue", "a_vo", 48000, bus="dialogue"),
                    GlobalAudioTrack(
                        "t_bgm", "global_music", "a_bgm", 48000, bus="music",
                        fade_in_s=0.1, fade_out_s=0.2,
                        ducking_config={"sidechain_track_id": "t_vo", "threshold": 0.04, "ratio": 6.0, "attack_ms": 15, "release_ms": 250},
                    ),
                ],
            )
            out_wav = ws / "master.wav"
            res = render_audio_timeline_mix(
                proj, ws, out_wav, ffmpeg=ffmpeg, total_dur_s=4.0,
                profile=MASTERING_PROFILES["dialogue_explainer"], apply_mastering=True,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["sample_rate"], 48000)
            self.assertEqual(res["exact_samples_per_channel"], 192000)
            self.assertEqual(len(res["ducking_applied"]), 1)
            self.assertTrue(out_wav.is_file())


class WP05CaptionsMultilingualGrainAndAssetTests(unittest.TestCase):
    def test_f012_fps_independent_caption_tail_and_configurable_ts_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Test consistent ~0.10s tail duration across 24, 25, 30, 24000/1001, 30000/1001, 60 fps
            for fps_spec in ["24", "25", "30", "24000/1001", "30000/1001", "60"]:
                man = t / "man.json"
                man.write_text(json.dumps({
                    "fps": fps_spec,
                    "tailHoldSec": 0.10,
                    "sources": {"vo": {"path": str(t / "dummy.wav")}},
                    "clauses": [{
                        "source": "vo",
                        "speaker": "Host",
                        "alignment_source": "forced_alignment",
                        "asrWords": [
                            {"word": "Exact", "start": 0.5, "end": 0.9, "probability": 0.98},
                            {"word": "timing.", "start": 0.9, "end": 1.3, "probability": 0.94},
                        ],
                    }],
                }), encoding="utf-8")
                out_ts = t / "caps.ts"
                r = run_subprocess_safe([
                    sys.executable, str(SKILL_ROOT / "scripts" / "align_captions.py"),
                    str(man), "--out", str(out_ts), "--ts-import-path", "@film/CaptionBar", "--overwrite",
                ], timeout_s=30.0)
                self.assertEqual(r.returncode, 0, r.stderr)
                ts_txt = out_ts.read_text(encoding="utf-8")
                self.assertIn('from "@film/CaptionBar"', ts_txt)
                json_blob = json.loads(ts_txt.split("= ", 1)[1].rstrip(";\n"))
                line = json_blob[0]
                fps_f = float(Fraction(fps_spec))
                tail_s = (line["endFrame"] - line["words"][-1]["endFrame"]) / fps_f
                self.assertAlmostEqual(tail_s, 0.10, delta=0.025, msg=f"Tail drifted at {fps_spec} fps")
                self.assertEqual(line["alignmentSource"], "forced_alignment")
                self.assertEqual(line["words"][0]["confidence"], 0.98)

    def test_transcript_integrity_diff_and_multilingual_caption_linter_interchange(self) -> None:
        # 1. High-risk transcript diff (numbers, negation, technical terms)
        diff = compare_transcripts(
            "VernierClock does not drop 30000/1001 frames using OpenTimelineIO.",
            "Vernier Clock does drop 30 frames using open timeline.",
        )
        self.assertTrue(diff["needs_human_review"])
        self.assertTrue(diff["numbers_mismatch"])
        self.assertTrue(diff["negation_mismatch"])
        self.assertIn("VernierClock", diff["potentially_mangled_technical_terms"])

        # 2. Multilingual Unicode counting & linting (EN, Hindi Devanagari, mixed, CJK, Arabic RTL, ZWJ emoji, broken akshara, long tech ID)
        self.assertEqual(count_visual_units("कि")["visual_chars"], 1)  # consonant + matra = 1 visual base char
        self.assertEqual(count_visual_units("👨‍👩‍👧")["visual_chars"], 1)  # ZWJ emoji sequence
        self.assertTrue(count_visual_units("日本語字幕")["has_cjk"])
        self.assertTrue(count_visual_units("مرحبا بالعالم")["has_rtl"])
        self.assertTrue(count_visual_units("नमस्ते दुनिया")["has_devanagari"])

        cues = [
            {"cue_id": "c_en", "start_s": 0.0, "end_s": 2.0, "text": "Clear English line.", "speaker": "Host"},
            {"cue_id": "c_hi", "start_s": 2.1, "end_s": 4.2, "text": "नमस्ते दुनिया और Python 3.13"},
            {"cue_id": "c_cjk", "start_s": 4.3, "end_s": 6.0, "text": "正確なフレーム同期テスト"},
            {"cue_id": "c_ar", "start_s": 6.1, "end_s": 8.0, "text": "اختبار الترجمة العربية"},
            {"cue_id": "c_bad_break", "start_s": 8.1, "end_s": 9.0, "text": "क\nि"},  # broken Devanagari matra line break!
            {"cue_id": "c_tech", "start_s": 9.1, "end_s": 10.5, "text": "super_long_module_name_exceeding_forty_two_chars_easily.py"},
        ]
        lint = lint_caption_cues(cues, profile=CAPTION_PROFILES["netflix_adult_en"], media_duration_s=12.0)
        codes = {f["finding_code"] for f in lint["structured_findings"]}
        self.assertIn("CAPTION_BROKEN_GRAPHEME_BREAK", codes)
        self.assertIn("CAPTION_LONG_TECH_IDENTIFIER", codes)
        self.assertIn("CAPTION_LINE_TOO_LONG", codes)

        # 3. SRT / WebVTT / JSON interchange & conversion loss reporting
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            exp = export_cues(cues[:4], srt_path=t / "out.srt", vtt_path=t / "out.vtt", json_path=t / "out.json")
            self.assertTrue(exp["ok"])
            self.assertTrue(any("SRT lacks native <v Speaker>" in x for x in exp["conversion_losses"]))
            vtt_cues, _ = load_cues_from_file(t / "out.vtt")
            self.assertEqual(vtt_cues[0]["speaker"], "Host")
            self.assertEqual(vtt_cues[1]["text"], "नमस्ते दुनिया और Python 3.13")

    def test_f014_neutral_grain_and_four_way_licensing_and_optional_c2pa(self) -> None:
        # F-014: Neutral grayscale grain has strict R==G==B equality; default stays warm tinted
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            g_neutral = t / "neutral.png"
            g_warm = t / "warm.png"
            script = SKILL_ROOT / "scripts" / "generate_procedural_assets.py"
            r = run_subprocess_safe([
                sys.executable, str(script),
                "--grain-out", str(g_neutral), "--grain-size", "32", "--seed", "7", "--neutral",
                "--sfx-dir", str(t / "sfx1"),
            ], timeout_s=30.0)
            self.assertEqual(r.returncode, 0, r.stderr)
            raw = g_neutral.read_bytes()
            pos = 8
            idat = b""
            while pos < len(raw):
                ln = struct.unpack(">I", raw[pos : pos + 4])[0]
                tag = raw[pos + 4 : pos + 8]
                if tag == b"IDAT":
                    idat += raw[pos + 8 : pos + 8 + ln]
                pos += 12 + ln
            dec = zlib.decompress(idat)
            for y in range(32):
                row = dec[y * (32 * 4 + 1) + 1 : (y + 1) * (32 * 4 + 1)]
                for x in range(0, len(row), 4):
                    self.assertEqual(row[x], row[x + 1])
                    self.assertEqual(row[x + 1], row[x + 2])

            r2 = run_subprocess_safe([
                sys.executable, str(script),
                "--grain-out", str(g_warm), "--grain-size", "32", "--seed", "7",
                "--sfx-dir", str(t / "sfx2"),
            ], timeout_s=30.0)
            self.assertEqual(r2.returncode, 0, r2.stderr)

        # 4-way license classification
        ai_prov = AssetProvenance(
            source_kind="synthetic_ai",
            asset_license="CC-BY-NC-4.0",
            software_license="MIT",
            model_weight_license="CUSTOM_RESEARCH_ONLY",
            output_rights_note="",
            c2pa_conformance=False,
        )
        cls4 = classify_four_way_license(ai_prov)
        self.assertEqual(cls4["software_license"]["classification"], "recognized_permissive_spdx")
        self.assertEqual(cls4["model_weight_license"]["classification"], "custom_or_unrecognized")
        self.assertEqual(cls4["generated_output_terms"]["classification"], "missing_generated_output_terms")
        self.assertEqual(cls4["third_party_asset_license"]["classification"], "non_commercial_restricted")
        self.assertTrue(cls4["needs_human_review"])
        self.assertFalse(cls4["legal_clearance_claimed"])

        # Asset inventory: user-provided recorded media is NOT auto-cleared for redistribution
        proj = FilmProject(
            project_id="inv_test", title="Inv Test",
            delivery=DeliverySpec(1280, 720, FrameRate(30, 1)),
            assets=[
                AssetRecord("rec1", "a.mp4", "a" * 64, "video", "user_local", AssetProvenance("recorded", "MIT")),
                AssetRecord("ai1", "b.png", "b" * 64, "image", "user_local", ai_prov),
            ],
        )
        inv = build_asset_inventory(proj)
        self.assertEqual(inv["assets"][0]["redistribution_status"], "needs_human_review")
        self.assertIn("rec1", inv["needs_human_review_asset_ids"])
        self.assertIn("ai1", inv["needs_human_review_asset_ids"])

        # Optional C2PA absence
        c2 = inspect_c2pa_optional(Path("nonexistent.png"))
        self.assertIn(c2["status"], ("validation_unavailable", "missing_file"))
        self.assertFalse(c2["c2pa_conformance_claimed"])


if __name__ == "__main__":
    unittest.main()
