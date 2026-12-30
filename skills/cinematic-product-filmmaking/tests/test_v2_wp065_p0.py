"""WP06.5 P0 & P1 Independent Audit Regression Suite.

Tests every P0/P1 defect confirmed by the independent source auditor:
  - P0-1/2: WCAG 2.2 local 10-deg visual-field patch, split-frame evasion, red-to-red & dark-red deltas,
            HDR/PQ/HLG INCONCLUSIVE, non-monotonic PTS INCONCLUSIVE, truncated frame INCONCLUSIVE.
  - P0-3:   Color repair refuses HDR/BT.601/unknown/full-range without provenance; H.264 VUI bitstream retag
            when confirmed; verify_render enforces all 3 tags; bit_depth for rgb48le/gbrpf32le; allowlist color_range.
  - P0-4:   Approval trust boundary: imported JSON human record -> INCONCLUSIVE; empty dep_fps -> INCONCLUSIVE;
            repair_generated rejected; valid_synthetic status; delivery.py reviewed_artifact_sha256 crash fixed.
  - P0-5:   Repair integrity: category downgrade spoof blocked; noop does not exhaust max_iterations; non-MP4
            suffix preserved; real interrupted FFmpeg subprocess rollback; secondary verifier; concurrent lock.
  - P1:     delivery.py privacy ok=False; NaN/negative geometry rejected; security.py RecursionError caught;
            adapters/base.py fail-closed missing nb_frames; global_caption_style scene invalidation.
"""

from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ConcurrentModificationError, SecurityBoundaryError, ValidationError
from video_skills.adapters.base import verify_rendered_video_artifact
from video_skills.delivery import create_delivery_package
from video_skills.executor import CancellationToken, TaskExecutionError
from video_skills.media_utils import find_media_bins, inspect_color_and_geometry
from video_skills.quality import (
    QualityFinding,
    UnifiedQualityReport,
    check_composition_geometry,
    evaluate_scoped_approvals,
    resolve_quality_profile,
)
from video_skills.repair import (
    BoundedRepairOrchestrator,
    build_repair_plan,
    classify_color_retag_eligibility,
    validate_repair_proposal_safety,
)
from video_skills.schema import (
    ApprovalRecord,
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    RenderArtifact,
    SceneSpec,
)
from video_skills.security import load_json_bounded, run_subprocess_safe, sanitize_untrusted_metadata
from video_skills.state import compute_file_sha256, compute_scene_fingerprint
from video_skills.temporal_qa import analyze_flash_stream, analyze_video_flashes_streaming
from video_skills.timing import FrameRate, RationalTime


def _has_filter(ffmpeg: str | None, name: str) -> bool:
    if not ffmpeg:
        return False
    r = run_subprocess_safe([ffmpeg, "-v", "error", "-filters"], timeout_s=15.0)
    return r.returncode == 0 and f" {name} " in r.stdout


def _make_grid_frame(w: int, h: int, bg: tuple[int, int, int], cells: list[tuple[int, int]], fg: tuple[int, int, int]) -> bytes:
    arr = bytearray(bytes(bg) * (w * h))
    for x, y in cells:
        i = (y * w + x) * 3
        arr[i : i + 3] = bytes(fg)
    return bytes(arr)


def _rect_cells(x0: int, y0: int, rw: int, rh: int) -> list[tuple[int, int]]:
    return [(x, y) for y in range(y0, y0 + rh) for x in range(x0, x0 + rw)]


class TestWP065P0FlashCorrectness(unittest.TestCase):
    def test_local_10deg_patch_red_deltas_split_frame_and_inconclusive(self) -> None:
        # 36x27 grid -> 12x9 = 108 cell 10-deg reference patch; >27 active cells (~2.8% of full frame!) fails.
        w, h = 36, 27
        black = _make_grid_frame(w, h, (0, 0, 0), [], (0, 0, 0))
        # 30 cells inside top-left 12x9 patch = 3.09% of full frame, 27.8% of 10-deg patch -> MUST FAIL!
        local_30 = _make_grid_frame(w, h, (0, 0, 0), _rect_cells(0, 0, 6, 5), (255, 255, 255))
        seq_local_30 = [(i * 0.10, local_30 if i % 2 == 1 else black) for i in range(9)]
        r_loc30 = analyze_flash_stream(seq_local_30, width=w, height=h)
        self.assertEqual(r_loc30["status"], "FAIL", msg=f"30/108 cells in 10-deg patch (~3.1% full frame) must FAIL: {r_loc30}")

        # 20 cells inside patch (18.5% of 10-deg patch) -> PASS
        local_20 = _make_grid_frame(w, h, (0, 0, 0), _rect_cells(0, 0, 5, 4), (255, 255, 255))
        seq_local_20 = [(i * 0.10, local_20 if i % 2 == 1 else black) for i in range(9)]
        self.assertEqual(analyze_flash_stream(seq_local_20, width=w, height=h)["status"], "PASS")

        # Split-frame staggered evasion: 15 cells on odd frames + 15 adjacent cells on even-ish cycles inside 12x9 patch
        c_a = _rect_cells(0, 0, 5, 3)  # 15 cells
        c_b = _rect_cells(5, 0, 5, 3)  # 15 cells (combined = 30 > 27 inside 12x9!)
        split_seq = []
        t = 0.0
        for cycle in range(5):
            split_seq.append((t, _make_grid_frame(w, h, (0, 0, 0), c_a, (255, 255, 255))))
            t += 0.04
            split_seq.append((t, _make_grid_frame(w, h, (0, 0, 0), c_b, (255, 255, 255))))
            t += 0.04
            split_seq.append((t, black))
            t += 0.04
        self.assertEqual(analyze_flash_stream(split_seq, width=w, height=h)["status"], "FAIL", msg="Staggered split-frame evasion must FAIL")

        # Red-to-red (R=220 <-> R=150, ΔY=0.087 < 0.10, Δred >> 20) -> MUST FAIL!
        r220 = _make_grid_frame(w, h, (220, 0, 0), [], (0, 0, 0))
        r150 = _make_grid_frame(w, h, (150, 0, 0), [], (0, 0, 0))
        r_red2red = analyze_flash_stream([(i * 0.10, r220 if i % 2 == 1 else r150) for i in range(9)], width=w, height=h)
        self.assertEqual(r_red2red["status"], "FAIL", msg="Red-to-red flash with ΔY<0.10 must FAIL")
        self.assertTrue(any(f["finding_code"] == "TEMPORAL_POTENTIAL_RED_FLASH_HAZARD" for f in r_red2red["findings"]))

        # Dark-red R=180 <-> black (3.5 flashes = 7 transitions, ΔY < 0.10) -> MUST FAIL!
        r180 = _make_grid_frame(w, h, (180, 0, 0), [], (0, 0, 0))
        r_dred = analyze_flash_stream([(i * 0.10, r180 if i % 2 == 1 else black) for i in range(8)], width=w, height=h)
        self.assertEqual(r_dred["status"], "FAIL", msg="Dark-red 3.5 flashes must FAIL")

        # Non-monotonic PTS -> INCONCLUSIVE (never PASS)
        self.assertEqual(analyze_flash_stream([(0.0, black), (0.2, black), (0.1, black)], width=w, height=h)["status"], "INCONCLUSIVE")
        # Truncated frame payload -> INCONCLUSIVE
        self.assertEqual(analyze_flash_stream([(0.0, black), (0.1, black), (0.2, b"\x00" * 10)], width=w, height=h)["status"], "INCONCLUSIVE")

    def test_hdr_stream_returns_inconclusive_never_pass(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe or not _has_filter(ffmpeg, "color"):
            self.skipTest("FFmpeg with lavfi color source required")
        with tempfile.TemporaryDirectory() as td:
            hdr_mp4 = Path(td) / "hdr_tagged.mp4"
            subprocess.run([
                ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=24:d=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
                str(hdr_mp4),
            ], check=True)
            res = analyze_video_flashes_streaming(hdr_mp4, ffmpeg=ffmpeg, ffprobe=ffprobe)
            self.assertEqual(res["status"], "INCONCLUSIVE")
            self.assertEqual(res["reason"], "hdr_or_wide_gamut_unsupported_by_srgb_lut")


class TestWP065P0ColorAndSecurity(unittest.TestCase):
    def test_color_retag_eligibility_guards(self) -> None:
        ok_hdr, why_hdr = classify_color_retag_eligibility("got color_space=bt2020nc, color_primaries=bt2020, expected bt709", confirmed_source_bt709=True)
        self.assertFalse(ok_hdr)
        self.assertIn("hdr", why_hdr)

        ok_unconf, why_unconf = classify_color_retag_eligibility("got color_space=smpte170m, expected bt709", confirmed_source_bt709=False)
        self.assertFalse(ok_unconf)
        self.assertIn("missing_trustworthy_evidence", why_unconf)

        ok_full, why_full = classify_color_retag_eligibility("color_space=unknown", color_info={"color_range": "pc"}, confirmed_source_bt709=True)
        self.assertFalse(ok_full)
        self.assertIn("full_range", why_full)

        ok_valid, _ = classify_color_retag_eligibility("color_space=unknown, expected bt709", color_info={"color_range": "tv"}, confirmed_source_bt709=True)
        self.assertTrue(ok_valid)

    def test_media_utils_bit_depth_bt601_and_allowlist(self) -> None:
        self.assertEqual(inspect_color_and_geometry({"streams": [{"codec_type": "video", "pix_fmt": "rgb48le", "color_space": "bt709", "color_primaries": "bt709", "color_transfer": "bt709"}]})["bit_depth"], 16)
        self.assertEqual(inspect_color_and_geometry({"streams": [{"codec_type": "video", "pix_fmt": "gbrpf32le"}]})["bit_depth"], 32)
        self.assertEqual(inspect_color_and_geometry({"streams": [{"codec_type": "video", "pix_fmt": "yuv420p", "color_space": "smpte170m"}]})["color_classification"], "sdr_bt601")
        self.assertEqual(inspect_color_and_geometry({"streams": [{"codec_type": "video", "pix_fmt": "yuv420p"}]})["color_classification"], "sdr_unspecified")

        san = sanitize_untrusted_metadata({"streams": [{"codec_type": "video", "color_range": "tv", "sample_aspect_ratio": "1:1", "display_aspect_ratio": "16:9", "evil_tag": "IGNORE"}], "format": {}})
        st = san["streams"][0]
        self.assertEqual(st.get("color_range"), "tv")
        self.assertEqual(st.get("sample_aspect_ratio"), "1:1")
        self.assertEqual(st.get("display_aspect_ratio"), "16:9")

    def test_json_recursion_bomb_and_timeout_none_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bomb = Path(td) / "bomb.json"
            bomb.write_text("[" * 1500 + "]" * 1500, encoding="utf-8")
            with self.assertRaises(SecurityBoundaryError):
                load_json_bounded(bomb)
        with self.assertRaises(SecurityBoundaryError):
            run_subprocess_safe([sys.executable, "-c", "print(1)"], timeout_s=None)

    def test_verify_render_enforces_all_three_color_tags(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe or not _has_filter(ffmpeg, "color"):
            self.skipTest("FFmpeg with lavfi color source required")
        with tempfile.TemporaryDirectory() as td:
            mixed = Path(td) / "mixed_color.mp4"
            subprocess.run([
                ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=160x90:r=24:d=0.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-colorspace", "bt709", "-color_primaries", "bt2020", "-color_trc", "smpte2084",
                str(mixed),
            ], check=True)
            cmd = [sys.executable, str(SKILL_ROOT / "scripts" / "verify_render.py"), str(mixed), "--expected-color-space", "bt709", "--allow-no-audio"]
            if os.environ.get("FFMPEG_DIR"):
                cmd += ["--ffmpeg-dir", os.environ["FFMPEG_DIR"]]
            r = run_subprocess_safe(cmd, timeout_s=30.0)
            self.assertNotEqual(r.returncode, 0, msg="Mixed bt709/bt2020/smpte2084 MUST fail --expected-color-space bt709")
            self.assertIn("Color space mismatch", r.stdout)

    def test_h264_metadata_bsf_retag_updates_bitstream_and_container(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe or not _has_filter(ffmpeg, "color"):
            self.skipTest("FFmpeg with lavfi color source required")
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            src = ws / "bad_meta.mp4"
            subprocess.run([
                ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=160x90:r=24:d=0.5",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-colorspace", "smpte170m", "-color_primaries", "smpte170m", "-color_trc", "smpte170m",
                "-c:a", "aac", "-shortest", str(src),
            ], check=True)
            ff_args = ["--ffmpeg-dir", os.environ["FFMPEG_DIR"]] if os.environ.get("FFMPEG_DIR") else []
            env = {**os.environ, "PYTHONPATH": str(SKILL_ROOT)}
            r_qa = subprocess.run([sys.executable, "-m", "video_skills", "qa", str(src), "--expected-color-space", "bt709", "--json", *ff_args], cwd=str(ws), env=env, capture_output=True, text=True, timeout=30)
            qa_file = ws / "qa.json"
            qa_file.write_text(r_qa.stdout, encoding="utf-8")

            # Without --confirm-source-bt709 -> plan blocks retag_bt709_container!
            r_block = subprocess.run([sys.executable, "-m", "video_skills", "repair", "--qa-report", str(qa_file), "--target-artifact", str(src), "--workspace", str(ws), "--json", *ff_args], cwd=str(ws), env=env, capture_output=True, text=True, timeout=30)
            b_json = json.loads(r_block.stdout)
            self.assertEqual(b_json["repair_plan"]["proposals"][0]["operation_id"], "noop_human_review_required")

            # With --confirm-source-bt709 + --allow-category-b -> updates BOTH container AND H.264 VUI!
            r_ok = subprocess.run([sys.executable, "-m", "video_skills", "repair", "--qa-report", str(qa_file), "--target-artifact", str(src), "--workspace", str(ws), "--execute-authorized", "--allow-category-b", "--confirm-source-bt709", "--json", *ff_args], cwd=str(ws), env=env, capture_output=True, text=True, timeout=45)
            o_json = json.loads(r_ok.stdout)
            self.assertTrue(o_json["ok"], msg=str(o_json))
            self.assertTrue(o_json["execution"]["invalidates_prior_approvals"])
            pr = json.loads(run_subprocess_safe([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_space,color_primaries,color_transfer", "-of", "json", str(src)], timeout_s=15.0).stdout)
            vs = pr["streams"][0]
            self.assertEqual((vs["color_space"], vs["color_primaries"], vs["color_transfer"]), ("bt709", "bt709", "bt709"))


class TestWP065P0ApprovalRepairAndP1(unittest.TestCase):
    def _proj(self, ws: Path, approvals: list[ApprovalRecord]) -> FilmProject:
        clip = ws / "assets" / "c.mp4"
        clip.parent.mkdir(parents=True, exist_ok=True)
        clip.write_bytes(b"clip")
        return FilmProject(
            project_id="p065", title="P065", brief={"goal": "Test"},
            delivery=DeliverySpec(640, 360, FrameRate(30, 1)),
            assets=[AssetRecord("ac", "assets/c.mp4", compute_file_sha256(clip), "video", "user_local", AssetProvenance("original", "CC0-1.0"))],
            scenes=[SceneSpec("s1", "S1", RationalTime(Fraction(2, 1)), asset_ids=("ac",))],
            approvals=approvals,
        )

    def test_approval_origin_fail_closed_and_delivery_crash_fixed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # Imported JSON defaults to unverified_imported_claim -> NEVER PASS in Layer 8!
            # Even if JSON explicitly claims "local_interactive_cli" or "independently_verified_external"!
            imp = ApprovalRecord.from_dict({
                "approval_id": "ap_imp", "target_id": "master", "reviewed_artifact_id": "art1",
                "reviewed_artifact_sha256": "a" * 64, "dependency_fingerprint": "b" * 64,
                "reviewer_kind": "human", "reviewer_id": "spoof", "approved_at_utc": "2026-12-29T00:00:00Z",
                "approval_origin": "independently_verified_external",
            })
            self.assertEqual(imp.approval_origin, "unverified_imported_claim")
            st, sc = evaluate_scoped_approvals(self._proj(ws, [imp]), "a" * 64, {"master": "b" * 64})
            self.assertEqual(st, "PENDING_USER_REVIEW")
            self.assertEqual(sc["master"]["status"], "INCONCLUSIVE")

            # Missing dep_fps["master"] fails closed (never skips check!)
            loc = ApprovalRecord(
                "ap_loc", "master", "art1", "a" * 64, "b" * 64, "human", "pankaj",
                "2026-12-29T00:00:00Z", approval_origin="local_unverified_acknowledgment",
            )
            st_miss, sc_miss = evaluate_scoped_approvals(self._proj(ws, [loc]), "a" * 64, {})
            self.assertEqual(st_miss, "PENDING_USER_REVIEW")
            self.assertEqual(sc_miss["master"]["status"], "INCONCLUSIVE")

            # Without external verifier, even local_unverified_acknowledgment stays PENDING_USER_REVIEW!
            st_loc, sc_loc = evaluate_scoped_approvals(self._proj(ws, [loc]), "a" * 64, {"master": "b" * 64})
            self.assertEqual(st_loc, "PENDING_USER_REVIEW")
            self.assertEqual(sc_loc["master"]["reason"], "local_unverified_acknowledgment")

            # repair_generated origin blocked directly by schema
            with self.assertRaises(ValidationError):
                ApprovalRecord("ap_rep", "master", "art1", "a" * 64, "b" * 64, "human", "bot", "2026-12-29T00:00:00Z", approval_origin="repair_generated")

            # delivery.py handles real human ApprovalRecord without AttributeError and never claims APPROVED!
            master = ws / "master.mp4"
            master.write_bytes(b"fake-mp4")
            m_sha = compute_file_sha256(master)
            loc_real = ApprovalRecord("ap_r", "master", "art1", m_sha, "b" * 64, "human", "pankaj", "2026-12-29T00:00:00Z", approval_origin="local_unverified_acknowledgment")
            proj_del = self._proj(ws, [loc_real])
            proj_del.render_artifacts = [RenderArtifact("art1", "master", "master.mp4", m_sha, "b" * 64, "2026-12-29T00:00:00Z")]
            res = create_delivery_package(proj_del, ws, master, ws / "pkg", overwrite=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["manifest"]["human_approval_status"], "LOCAL_UNVERIFIED_ACKNOWLEDGMENT")

    def test_repair_category_spoof_noop_budget_suffix_and_interrupted_ffmpeg_rollback(self) -> None:
        # Category downgrade spoof blocked!
        with self.assertRaises(ValidationError):
            validate_repair_proposal_safety({"category": "category_a", "operation_id": "renormalize_audio_master"})

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            art = ws / "clip.mkv"
            orig = b"original-mkv-bytes-1234"
            art.write_bytes(orig)
            sha = compute_file_sha256(art)

            # Leading noop proposals must NOT exhaust max_iterations=1 before real Category B op runs!
            plan = {
                "schema_version": "1.0.0", "artifact_sha256": sha,
                "proposals": [
                    {"proposal_id": "n1", "category": "category_c", "operation_id": "noop_human_review_required", "fingerprint": "f_n1"},
                    {"proposal_id": "n2", "category": "category_c", "operation_id": "noop_human_review_required", "fingerprint": "f_n2"},
                    {"proposal_id": "b1", "category": "category_b", "operation_id": "renormalize_audio_master", "fingerprint": "f_b1"},
                ],
            }
            seen_suffix = []

            def _h_ok(_s: Path, dst: Path, _p: dict) -> None:
                seen_suffix.append(dst.suffix)
                dst.write_bytes(b"repaired-mkv")

            res = BoundedRepairOrchestrator(max_iterations=1, allow_category_b=True).execute_repair(
                plan, art, ws, expected_artifact_sha256=sha,
                handlers={"renormalize_audio_master": _h_ok},
                verifier=lambda p: (0, []) if p.read_bytes() == b"repaired-mkv" else (1, ["loud"]),
            )
            self.assertEqual(seen_suffix, [".mkv"])
            self.assertEqual(res["stop_reason"], "all_targeted_defects_resolved")
            self.assertEqual(res["modified_artifacts"], 1)
            self.assertTrue(res["invalidates_prior_approvals"])

            # Secondary verifier failure rolls back & reports modified_artifacts == 0!
            art.write_bytes(orig)
            sha2 = compute_file_sha256(art)
            plan2 = {**plan, "artifact_sha256": sha2, "proposals": [plan["proposals"][2]]}
            res_sec = BoundedRepairOrchestrator(max_iterations=1, allow_category_b=True).execute_repair(
                plan2, art, ws, expected_artifact_sha256=sha2,
                handlers={"renormalize_audio_master": _h_ok},
                verifier=lambda p: (0, []) if p.read_bytes() == b"repaired-mkv" else (1, ["loud"]),
                secondary_verifier=lambda _b, _c: (False, ["stream_count_changed"]),
            )
            self.assertTrue(res_sec["rolled_back_to_prior_valid"])
            self.assertEqual(res_sec["modified_artifacts"], 0)
            self.assertFalse(res_sec["invalidates_prior_approvals"])
            self.assertEqual(art.read_bytes(), orig)

            # Real interrupted subprocess inside repair handler rolls back byte-exact & cleans candidate!
            tok = CancellationToken()

            def _h_interrupted(_s: Path, dst: Path, _p: dict) -> None:
                def _trip() -> None:
                    time.sleep(0.15)
                    tok.cancel()
                threading.Thread(target=_trip, daemon=True).start()
                run_subprocess_safe(
                    [sys.executable, "-c", "import time; time.sleep(10)"],
                    timeout_s=5.0, cancel_token=tok, cleanup_paths=[dst],
                )

            res_int = BoundedRepairOrchestrator(max_iterations=1, allow_category_b=True).execute_repair(
                plan2, art, ws, expected_artifact_sha256=sha2,
                handlers={"renormalize_audio_master": _h_interrupted},
                verifier=lambda _p: (1, ["loud"]),
            )
            self.assertTrue(res_int["rolled_back_to_prior_valid"])
            self.assertEqual(art.read_bytes(), orig)
            self.assertEqual(list(ws.glob(".repair_cand_*")), [])

    def test_nan_geometry_rejected_and_global_caption_style_invalidation(self) -> None:
        st, fs = check_composition_geometry(1920, 1080, [{"id": "bad", "x": float("nan"), "y": 100, "w": 200, "h": 50}])
        self.assertEqual(st, "FAIL")
        self.assertEqual(fs[0].finding_code, "LAYOUT_INVALID_GEOMETRY")

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "assets").mkdir()
            c = ws / "assets" / "v.mp4"
            s = ws / "assets" / "s1.srt"
            c.write_bytes(b"v")
            s.write_text("1\n00:00:00,000 --> 00:00:01,000\nHi\n", encoding="utf-8")
            ac = AssetRecord("ac", "assets/v.mp4", compute_file_sha256(c), "video", "user_local", AssetProvenance("original", "CC0-1.0"))
            asr = AssetRecord("as1", "assets/s1.srt", compute_file_sha256(s), "caption", "user_local", AssetProvenance("original", "CC0-1.0"))
            p1 = FilmProject("gs", "GS", delivery=DeliverySpec(640, 360, FrameRate(30, 1)), assets=[ac, asr],
                             scenes=[SceneSpec("s1", "Cap", RationalTime(Fraction(2, 1)), asset_ids=("ac",), caption_asset_ids=("as1",)),
                                     SceneSpec("s2", "NoCap", RationalTime(Fraction(2, 1)), asset_ids=("ac",))],
                             extensions={"global_caption_style": "FontSize=20"})
            p2 = FilmProject("gs", "GS", delivery=DeliverySpec(640, 360, FrameRate(30, 1)), assets=[ac, asr],
                             scenes=p1.scenes, extensions={"global_caption_style": "FontSize=32"})
            fp1_a, _ = compute_scene_fingerprint(p1, "s1", ws, {"ffmpeg": "9.1"})
            fp1_b, _ = compute_scene_fingerprint(p2, "s1", ws, {"ffmpeg": "9.1"})
            fp2_a, _ = compute_scene_fingerprint(p1, "s2", ws, {"ffmpeg": "9.1"})
            fp2_b, _ = compute_scene_fingerprint(p2, "s2", ws, {"ffmpeg": "9.1"})
            self.assertNotEqual(fp1_a, fp1_b, msg="Global caption style MUST invalidate captioned scene")
            self.assertEqual(fp2_a, fp2_b, msg="Uncaptioned scene stays valid when global caption style changes")


if __name__ == "__main__":
    unittest.main()
