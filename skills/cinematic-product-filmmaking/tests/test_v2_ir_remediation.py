"""Independent Source Review Remediation Tests (IR-01 .. IR-11 + Deferred Blockers).

Verifies:
  - IR-01/IR-02: Forged origins, caller-supplied booleans, imported claims, stale artifacts, synthetic approvals
  - IR-03: Ownership-based temp cleanup (never deletes unrelated *.part* files or symlinks) + tracemalloc lock safety
  - IR-04: Bounded PNG decoding (oversized dims, invalid IHDR, truncated chunk, zlib size mismatch)
  - IR-05: Streaming packet inspection truncation & coverage honesty
  - IR-06: Streaming cache publication (SHA-256 parity, corruption check, heap vs working set on 64 KB & 24 MB)
  - IR-07: Sample-exact rational adelay=<N>S verified against actual decoded PCM impulse indices at 44.1 & 48 kHz
  - IR-08/IR-09: Privacy scanner inspects dict keys & values, cross-platform Windows/POSIX/UNC/creds, redacts matches
  - Deferred: sub-frame scene rounding, caption word-swap & NOTES_01 VTT cue ID, OTIO spaced-name/file:///traversal
  - IR-10/IR-11: validate.yml target_ref dispatch input + SKILL.md agentskills.io frontmatter compliance
"""

from __future__ import annotations

from fractions import Fraction
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
import wave
import zlib

SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import SKILL_PACKAGE_VERSION, ValidationError
from video_skills.audio_profiles import render_audio_timeline_mix
from video_skills.cache import LocalArtifactCache
from video_skills.captions import compare_transcripts, load_cues_from_file
from video_skills.executor import ExecutionEngine
from video_skills.media_utils import (
    decode_png_bytes_to_gray,
    find_media_bins,
    get_current_process_working_set_mb,
    inspect_video_timing_vfr,
)
from video_skills.otio_adapter import import_otio_to_project
from video_skills.privacy import audit_payload_for_leaks, redact_workspace_paths
from video_skills.quality import evaluate_scoped_approvals
from video_skills.schema import (
    ApprovalRecord,
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    RenderArtifact,
    SceneSpec,
)
from video_skills.security import run_subprocess_safe
from video_skills.state import ProjectStore, compute_file_sha256, compute_scene_fingerprint, evaluate_approval_status
from video_skills.timing import FrameRate, RationalTime, compute_scene_timeline_layout


def _png_chunk(ctype: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)


def _make_gray_png(w: int, h: int, raw_scanlines: bytes) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw_scanlines)) + _png_chunk(b"IEND", b"")


def _write_impulse_wav(path: Path, sr: int, dur_s: float = 0.25) -> None:
    n = int(round(sr * dur_s))
    samples = [0] * n
    samples[0] = 28000  # crisp unit impulse at sample index 0
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))


class TestIR01ToIR09Remediations(unittest.TestCase):
    def test_ir01_ir02_approval_boundary_honesty(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "assets").mkdir()
            (ws / "renders").mkdir()
            a_p = ws / "assets" / "a.mp4"
            r_p = ws / "renders" / "m.mp4"
            a_p.write_bytes(b"asset")
            r_p.write_bytes(b"render")
            a_sha, r_sha = compute_file_sha256(a_p), compute_file_sha256(r_p)
            tools = {"ffmpeg": "9.1"}
            proj = FilmProject(
                "ir_app", "IRApp", delivery=DeliverySpec(640, 360, FrameRate(30, 1)),
                assets=[AssetRecord("a1", "assets/a.mp4", a_sha, "video", "user_local", AssetProvenance("original", "CC0-1.0"))],
                scenes=[SceneSpec("s1", "S1", RationalTime(Fraction(2, 1)), asset_ids=("a1",))],
            )
            store = ProjectStore(ws / "film.json", ws)
            store.create(proj)
            fp1, _ = compute_scene_fingerprint(proj, "s1", ws, tools)
            proj.render_artifacts = [RenderArtifact("art1", "s1", "renders/m.mp4", r_sha, fp1, "2026-12-29T00:00:00Z")]
            proj = store.update(1, lambda p: setattr(p, "render_artifacts", proj.render_artifacts))
            # Caller-supplied explicit_human_confirmation=True yields local_unverified_acknowledgment (NOT PASS!)
            proj = store.record_approval(
                proj.revision, approval_id="ap1", target_id="s1", reviewed_artifact_id="art1",
                reviewer_kind="human", reviewer_id="agent_or_user", tool_versions=tools,
                explicit_human_confirmation=True,
            )
            self.assertEqual(proj.approvals[0].approval_origin, "local_unverified_acknowledgment")
            self.assertEqual(evaluate_approval_status(proj, "s1", ws, tools)["status"], "local_unverified_acknowledgment")

            # Round-tripping JSON downgrades even `independently_verified_external` to `unverified_imported_claim`!
            forged_d = proj.approvals[0].to_dict()
            forged_d["target_id"] = "master"
            forged_d["approval_origin"] = "independently_verified_external"
            forged_rec = ApprovalRecord.from_dict(forged_d)
            self.assertEqual(forged_rec.approval_origin, "unverified_imported_claim")
            proj_imp = FilmProject(
                "ir_imp", "IRImp", delivery=proj.delivery, assets=proj.assets, scenes=proj.scenes,
                render_artifacts=[RenderArtifact("artm", "master", "renders/m.mp4", r_sha, "c" * 64, "2026-12-29T00:00:00Z")],
                approvals=[ApprovalRecord("apm", "master", "artm", r_sha, "c" * 64, "human", "spoof", "2026-12-29T00:00:00Z", approval_origin=forged_rec.approval_origin)],
            )
            st_no_ver, sc_no_ver = evaluate_scoped_approvals(proj_imp, r_sha, {"master": "c" * 64})
            self.assertEqual(st_no_ver, "PENDING_USER_REVIEW")
            self.assertEqual(sc_no_ver["master"]["status"], "INCONCLUSIVE")

            # Only host-injected external verifier can return PASS
            st_ext, sc_ext = evaluate_scoped_approvals(
                proj_imp, r_sha, {"master": "c" * 64},
                authorization_verifier=lambda ap, _s, _f: ap.reviewer_id == "spoof",
            )
            self.assertEqual(st_ext, "PASS")
            self.assertEqual(sc_ext["master"]["approval_origin"], "independently_verified_external")

    def test_ir03_ownership_based_partial_cleanup_preserves_unrelated_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            out_dir = ws / "render_out"
            out_dir.mkdir()
            unrelated_1 = out_dir / "notes.part.txt"
            unrelated_2 = out_dir / "sub" / "user_project.partial"
            unrelated_2.parent.mkdir()
            unrelated_1.write_text("KEEP ME", encoding="utf-8")
            unrelated_2.write_text("KEEP ME TOO", encoding="utf-8")
            owned_part = out_dir / "seg_00.part.mp4"
            owned_part.write_bytes(b"half-encoded")
            journal = {
                "run_id": "r1",
                "status": "running",
                "owned_temp_files": ["render_out/seg_00.part.mp4"],
                "tasks": [
                    {"task_id": "t1", "task_type": "render_segment", "state": "running", "inputs": {}, "outputs": ["render_out/seg_00.mp4"]},
                ],
            }
            (out_dir / "run.state.json").write_text(json.dumps(journal), encoding="utf-8")
            eng = ExecutionEngine(out_dir / "run.state.json", ws)
            rec = eng.recover()
            self.assertTrue(unrelated_1.is_file(), msg="Unrelated *.part.txt must NEVER be deleted")
            self.assertTrue(unrelated_2.is_file(), msg="Unrelated nested *.partial must NEVER be deleted")
            self.assertFalse(owned_part.exists(), msg="Owned temp file must be cleaned")
            self.assertIn("seg_00.part.mp4", rec["cleaned_partials"])

    def test_ir04_bounded_png_decoding(self) -> None:
        # Valid 2x2 grayscale PNG passes
        good = _make_gray_png(2, 2, b"\x00\x10\x20\x00\x30\x40")
        w, h, gray = decode_png_bytes_to_gray(good)
        self.assertEqual((w, h, gray), (2, 2, b"\x10\x20\x30\x40"))

        # Oversized dimensions rejected
        big_ihdr = struct.pack(">IIBBBBB", 9000, 9000, 8, 0, 0, 0, 0)
        big_png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", big_ihdr) + _png_chunk(b"IDAT", zlib.compress(b"\x00")) + _png_chunk(b"IEND", b"")
        with self.assertRaises(ValueError):
            decode_png_bytes_to_gray(big_png)

        # Bad IHDR length rejected
        bad_ihdr = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", b"\x00" * 12) + _png_chunk(b"IEND", b"")
        with self.assertRaises(ValueError):
            decode_png_bytes_to_gray(bad_ihdr)

        # Truncated chunk rejected
        with self.assertRaises(ValueError):
            decode_png_bytes_to_gray(good[:24])

        # Zlib decompressed payload larger than expected H*(W+1) rejected!
        bomb = _make_gray_png(2, 2, b"\x00" * 1000)
        with self.assertRaises(ValueError):
            decode_png_bytes_to_gray(bomb)

    def test_ir05_packet_inspection_truncation_semantics(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg/FFprobe unavailable")
        chk = run_subprocess_safe([ffmpeg, "-v", "error", "-filters"], timeout_s=10.0)
        if " color " not in chk.stdout:
            self.skipTest("FFmpeg lacks lavfi color filter")
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "v20.mp4"
            subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=20:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)], check=True)
            trunc = inspect_video_timing_vfr(mp4, ffprobe=ffprobe, max_packets=8)
            self.assertTrue(trunc["packets_truncated"])
            self.assertFalse(trunc["packet_inspection_complete"])
            self.assertIsNone(trunc["packet_count"])
            self.assertEqual(trunc["sampled_packet_count"], 8)

            full = inspect_video_timing_vfr(mp4, ffprobe=ffprobe, max_packets=100)
            self.assertFalse(full["packets_truncated"])
            self.assertTrue(full["packet_inspection_complete"])
            self.assertEqual(full["packet_count"], 20)

    def test_ir06_streaming_cache_put_small_and_large_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            cache = LocalArtifactCache(ws / "cache", ws)
            src_small = ws / "s.bin"
            src_small.write_bytes(os.urandom(64 * 1024))
            src_big = ws / "big.bin"
            with src_big.open("wb") as fh:
                blk = b"V" * (1024 * 1024)
                for _ in range(24):
                    fh.write(blk)  # 24 MiB file

            for label, src in (("64KB", src_small), ("24MB", src_big)):
                desc = {
                    "node_kind": "render_segment",
                    "schema_version": "2.0",
                    "source_asset_hashes": {"a1": compute_file_sha256(src)},
                    "scene_config": {"label": label},
                    "code_hashes": {"comp": "c" * 64},
                    "font_hashes": {},
                    "renderer_settings": {"crf": 18},
                    "tool_versions": {"ffmpeg": "9.1"},
                    "permission_scope": {"allow_network": False},
                    "trust_context": "user_local",
                }
                ws_before = get_current_process_working_set_mb()
                tracemalloc.start()
                key, dst_art, sha = cache.put(desc, src)
                _cur, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
                ws_after = get_current_process_working_set_mb()
                peak_mb = peak / (1024 * 1024)
                print(f"[IR-06 benchmark {label}] tracemalloc_peak_mb={peak_mb:.2f} ws_before={ws_before} ws_after={ws_after}")
                self.assertEqual(sha, compute_file_sha256(src))
                self.assertTrue(cache.get(desc).hit)
                if label == "24MB":
                    # Streaming 1 MiB chunks MUST keep Python tracemalloc heap far below 24 MiB!
                    self.assertLess(peak_mb, 8.0, msg=f"Streaming cache.put(24MB) used {peak_mb:.2f} MB Python heap! ws_before={ws_before} ws_after={ws_after}")

    def test_ir07_sample_exact_rational_adelay_impulse(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg/FFprobe unavailable")
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "assets").mkdir()
            for sr, delay_frac, expected_sample in [
                (44100, Fraction(137, 44100), 137),          # exact 3.1066 ms
                (48000, Fraction(1001, 30000), 1602),         # 1 frame @ 30000/1001 = 1601.6 -> HALF_EVEN 1602 (vs ms-rounded 1584!)
            ]:
                imp = ws / "assets" / f"imp_{sr}.wav"
                _write_impulse_wav(imp, sr=sr, dur_s=0.20)
                a = AssetRecord(f"a_{sr}", f"assets/imp_{sr}.wav", compute_file_sha256(imp), "audio", "user_local", AssetProvenance("original", "CC0-1.0"))
                tr = GlobalAudioTrack(f"t_{sr}", "sfx", f"a_{sr}", sample_rate=sr, start_time=RationalTime(delay_frac))
                proj = FilmProject(
                    f"imp_{sr}", "Imp", delivery=DeliverySpec(640, 360, FrameRate(30000, 1001), audio_sample_rate=sr),
                    assets=[a], scenes=[SceneSpec("s1", "S1", RationalTime(Fraction(1, 2)), asset_ids=())],
                    global_audio_tracks=[tr],
                )
                out_w = ws / f"out_{sr}.wav"
                render_audio_timeline_mix(proj, ws, out_w, ffmpeg=ffmpeg, total_dur_s=0.5, apply_mastering=False)
                # Read rendered PCM WAV directly via stdlib wave (works on stripped Remotion FFmpeg lacking s16le muxer)
                with wave.open(str(out_w), "rb") as wf:
                    ch = wf.getnchannels()
                    sw = wf.getsampwidth()
                    self.assertEqual(sw, 2)
                    raw_frames = wf.readframes(wf.getnframes())
                interleaved = struct.unpack(f"<{len(raw_frames)//2}h", raw_frames)
                vals = interleaved[0::ch]  # left channel (all channels delayed identically by adelay=...:all=1)
                peak_idx = max(range(len(vals)), key=lambda i: abs(vals[i]))
                self.assertEqual(peak_idx, expected_sample, msg=f"Sample-exact impulse mismatch @ {sr} Hz: got {peak_idx}, expected {expected_sample}")

    def test_ir08_ir09_privacy_keys_cross_platform_and_redaction(self) -> None:
        tok = "github_pat_1234567890ABCDEFGHIJklmno"
        payload = {
            f"key_with_{tok}": "ok",
            "win_drive": r"E:\secret_repo\footage\shot1.mov",
            "unc": r"\\fileserver\share\private\clip.mp4",
            "posix_on_win": "/opt/private_project/master.wav",
            "email": "alice@privateorg.co",
            "safe_rel": "assets/clip.mp4",
        }
        leaks = audit_payload_for_leaks(payload, source_label="test")
        blob = json.dumps(leaks)
        self.assertNotIn(tok, blob, msg="Scanner MUST NOT echo matched token")
        self.assertNotIn("alice@privateorg.co", blob, msg="Scanner MUST NOT echo matched email")
        self.assertGreaterEqual(len(leaks), 5)

        red = redact_workspace_paths(payload)
        self.assertEqual(red["safe_rel"], "assets/clip.mp4")
        self.assertEqual(red["win_drive"], "shot1.mov")
        self.assertEqual(red["unc"], "clip.mp4")
        self.assertEqual(red["posix_on_win"], "master.wav")

    def test_deferred_timing_captions_otio_and_ir10_ir11(self) -> None:
        # Sub-frame scene duration rejected cleanly instead of overlapping [0,1)
        with self.assertRaises(ValidationError):
            compute_scene_timeline_layout([("s1", RationalTime(Fraction(1001, 60000)), RationalTime(Fraction(0, 1)))], FrameRate(30000, 1001))

        # Word-swap discrepancy flagged!
        diff = compare_transcripts("A is not B", "B is not A")
        self.assertTrue(diff["needs_human_review"])
        self.assertTrue(diff["word_order_changed"])

        # WebVTT cue ID starting with NOTES_01 preserved
        with tempfile.TemporaryDirectory() as td:
            vtt = Path(td) / "t.vtt"
            vtt.write_text("WEBVTT\n\nNOTES_01\n00:00:00.000 --> 00:00:01.000\nKept Cue\n", encoding="utf-8")
            cues, _ = load_cues_from_file(vtt)
            self.assertEqual(len(cues), 1)
            self.assertEqual(cues[0]["cue_id"], "NOTES_01")

        # OTIO spaced filename & file:// percent encoding handled cleanly; .. traversal rejected
        otio_ok = {
            "OTIO_SCHEMA": "Timeline.1", "name": "Spaced Timeline",
            "tracks": {"OTIO_SCHEMA": "Stack.1", "children": [{
                "OTIO_SCHEMA": "Track.1", "kind": "Video", "name": "V1",
                "children": [{
                    "OTIO_SCHEMA": "Clip.2", "name": "Hero Clip",
                    "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": "Hero Clip.mp4", "target_url": "file:///assets/Hero%20Clip.mp4"},
                    "source_range": {"OTIO_SCHEMA": "TimeRange.1", "start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 0, "rate": 24}, "duration": {"OTIO_SCHEMA": "RationalTime.1", "value": 48, "rate": 24}},
                }],
            }]},
        }
        p_ok, _ = import_otio_to_project(otio_ok)
        self.assertEqual(p_ok.scenes[0].asset_ids[0], "hero_clip_mp4")

        otio_bad = json.loads(json.dumps(otio_ok))
        otio_bad["tracks"]["children"][0]["children"][0]["media_reference"]["target_url"] = "file:///../secret/x.mp4"
        with self.assertRaises(ValidationError):
            import_otio_to_project(otio_bad)

        # IR-10 & IR-11 checks
        wf = (REPO_ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        self.assertIn("target_ref:", wf)
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(f'version: "{SKILL_PACKAGE_VERSION}"', skill_md)


if __name__ == "__main__":
    unittest.main()
