"""WP06 Regression & Adversarial Test Suite: Quality Intelligence & Bounded Targeted Repair.

Covers:
  - F-027: normalize_vo.py --skip-if-normalized respects DC offset, --max-internal-pause, and --tempo
  - WP05 Gap 2B: Post-ducking DMR measurement (music recovery in dialogue-absent region, silence preserved, 0 clips)
  - WP05 Gap 2C: Burned-in SRT caption selective revision (only affected scene invalidated)
  - WP05 Gap 2E: Portable delivery package moved to another directory resolves relative refs cleanly
  - Unified 8-Layer Quality Report: artifact/dep binding, staleness, missing tools -> NOT_EXECUTED, forged approvals blocked
  - F-019: Bounded sliding 1s WCAG-inspired general & saturated-red flash pre-screen (TP/FP/FN/TN, cross-1s, VFR, dark ceiling)
  - Loop-seam detector (seamless PASS, abrupt WARNING vs abrupt_ok PASS, audio jump)
  - Layer 3 composition geometry + intentional_overlap clean negative control
  - Layer 6 claim-evidence registry (forbidden, pending, missing ref, valid, none)
  - Repair authority Categories A-D, shell injection block, stale SHA reject, rollback byte-exact, oscillation, max_iterations=2
  - Privacy-audited portable quality evidence package + CLI qa/repair integration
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

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills.audio_profiles import analyze_stem_overlap_and_masking, render_audio_timeline_mix, resolve_mastering_profile
from video_skills.delivery import create_delivery_package
from video_skills.media_utils import find_media_bins
from video_skills.quality import (
    QUALITY_PROFILES,
    QualityFinding,
    UnifiedQualityReport,
    check_composition_geometry,
    evaluate_claim_evidence_layer,
    evaluate_scoped_approvals,
    resolve_quality_profile,
    select_review_frames,
)
from video_skills.repair import (
    BoundedRepairOrchestrator,
    build_repair_plan,
    create_quality_evidence_package,
    validate_repair_proposal_safety,
)
from video_skills.schema import (
    ApprovalRecord,
    AssetProvenance,
    AssetRecord,
    ClaimRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    SceneSpec,
)
from video_skills.security import PermissionPolicy, run_subprocess_safe
from video_skills.state import compute_file_sha256, compute_scene_fingerprint
from video_skills.temporal_qa import analyze_flash_and_red_sequence, analyze_loop_seam
from video_skills.timing import FrameRate, RationalTime


def _has_filter(ffmpeg: str | None, name: str) -> bool:
    if not ffmpeg:
        return False
    r = run_subprocess_safe([ffmpeg, "-v", "error", "-filters"], timeout_s=15.0)
    return r.returncode == 0 and f" {name} " in r.stdout


def _write_pcm_wav(
    path: Path,
    dur_s: float,
    sr: int = 48000,
    channels: int = 1,
    freq: float = 440.0,
    amp: float = 0.25,
    silence_ranges: list[tuple[float, float]] | None = None,
    dc_offset: float = 0.0,
) -> None:
    n = int(round(dur_s * sr))
    buf = bytearray()
    for i in range(n):
        t = i / sr
        silent = any(a <= t <= b for a, b in (silence_ranges or []))
        val = (0.0 if silent else amp * math.sin(2.0 * math.pi * freq * t)) + dc_offset
        s = max(-32767, min(32767, int(round(val * 32767))))
        for _ in range(channels):
            buf.extend(struct.pack("<h", s))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def _solid_frame(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    return bytes(rgb) * (w * h)


def _split_frame(w: int, h: int, left_ratio: float, active_rgb: tuple[int, int, int], bg_rgb: tuple[int, int, int]) -> bytes:
    total = w * h
    n_act = int(round(total * left_ratio))
    return bytes(active_rgb) * n_act + bytes(bg_rgb) * (total - n_act)


def _rt(seconds: int | float | Fraction) -> RationalTime:
    return RationalTime(Fraction(seconds).limit_denominator(100000))


def _make_minimal_project(
    ws: Path,
    *,
    scenes: list[SceneSpec] | None = None,
    claims: list[ClaimRecord] | None = None,
    approvals: list[ApprovalRecord] | None = None,
) -> FilmProject:
    a_file = ws / "assets" / "clip.mp4"
    a_file.parent.mkdir(parents=True, exist_ok=True)
    if not a_file.exists():
        a_file.write_bytes(b"placeholder-media-bytes")
    sha = compute_file_sha256(a_file)
    asset = AssetRecord(
        asset_id="a_clip",
        path="assets/clip.mp4",
        sha256=sha,
        kind="video",
        trust_level="user_local",
        provenance=AssetProvenance(source_kind="original", asset_license="CC0-1.0"),
    )
    if scenes is None:
        scenes = [
            SceneSpec(scene_id="s1", title="Intro", duration=_rt(3), asset_ids=("a_clip",)),
            SceneSpec(scene_id="s2", title="Detail", duration=_rt(3), asset_ids=("a_clip",)),
        ]
    return FilmProject(
        project_id="wp06_test_proj",
        title="WP06 Test",
        brief={"goal": "Test unified QA"},
        delivery=DeliverySpec(width=1280, height=720, fps=FrameRate(30, 1)),
        assets=[asset],
        scenes=list(scenes),
        claims=list(claims or []),
        approvals=list(approvals or []),
    )


class TestF027NormalizeVoIdempotency(unittest.TestCase):
    def setUp(self) -> None:
        self.ffmpeg, self.ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not self.ffmpeg or not self.ffprobe:
            self.skipTest("FFmpeg/FFprobe unavailable")
        self.script = SKILL_ROOT / "scripts" / "normalize_vo.py"

    def _run_norm(self, in_dir: Path, out_dir: Path, extra: list[str]) -> dict:
        cmd = [sys.executable, str(self.script), str(in_dir), str(out_dir), "--overwrite"]
        ff_dir = os.environ.get("FFMPEG_DIR")
        if ff_dir:
            cmd += ["--ffmpeg-dir", ff_dir]
        cmd += extra
        r = run_subprocess_safe(cmd, timeout_s=60.0)
        self.assertEqual(r.returncode, 0, msg=f"stderr={r.stderr}\nstdout={r.stdout}")
        return json.loads(r.stdout)

    def test_skip_if_normalized_does_not_bypass_dc_offset_or_pause_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            in_dc = root / "in_dc"
            out_dc = root / "out_dc"
            in_dc.mkdir()
            # First create a clip already near -16 LUFS with significant DC offset (+0.08)
            _write_pcm_wav(in_dc / "dc.wav", dur_s=2.0, sr=48000, freq=220.0, amp=0.22, dc_offset=0.08)
            res = self._run_norm(in_dc, out_dc, ["--target-lufs", "-16", "--lufs-tolerance", "3.0", "--skip-if-normalized"])
            item = res["processed"][0]
            self.assertTrue(item["dc_offset"]["dc_warning"])
            # When FFmpeg provides `highpass`, --skip-if-normalized MUST NOT bypass DC correction.
            # On stripped FFmpeg lacking `highpass`, avoid compounding re-encode and report honestly.
            if _has_filter(self.ffmpeg, "highpass"):
                self.assertEqual(item["status"], "normalized", msg="DC offset clip must NOT be silently skipped when highpass is available")
                self.assertEqual(item["dc_offset"].get("dc_correction"), "highpass_20hz_1pole")
                with wave.open(str(out_dc / "dc.wav"), "rb") as wf:
                    raw = wf.readframes(wf.getnframes())
                vals = struct.unpack(f"<{len(raw)//2}h", raw)
                out_mean = abs(sum(vals) / len(vals)) / 32768.0
                self.assertLess(out_mean, 0.02, msg=f"Expected DC offset reduced below 0.02, got {out_mean}")
            else:
                self.assertEqual(item["dc_offset"].get("dc_correction"), "unavailable_missing_highpass_filter")

            # Now test --max-internal-pause is NOT bypassed on an already-normalized clip
            in_p = root / "in_p"
            out_p1 = root / "out_p1"
            out_p2 = root / "out_p2"
            in_p.mkdir()
            _write_pcm_wav(in_p / "pause.wav", dur_s=3.2, sr=48000, freq=220.0, amp=0.22, silence_ranges=[(1.0, 2.2)])
            self._run_norm(in_p, out_p1, ["--target-lufs", "-16", "--lufs-tolerance", "1.5"])
            res_p = self._run_norm(out_p1, out_p2, ["--target-lufs", "-16", "--lufs-tolerance", "1.5", "--max-internal-pause", "0.35", "--skip-if-normalized"])
            item_p = res_p["processed"][0]
            self.assertEqual(item_p["status"], "normalized", msg="Requested --max-internal-pause must NOT be skipped")
            self.assertGreater(item_p["pause_capping"]["pauses_capped"], 0)

    def test_skip_if_normalized_does_not_bypass_tempo_when_rubberband_present(self) -> None:
        if not _has_filter(self.ffmpeg, "rubberband"):
            self.skipTest("FFmpeg lacks rubberband filter")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            in_t = root / "in_t"
            out_t1 = root / "out_t1"
            out_t2 = root / "out_t2"
            in_t.mkdir()
            _write_pcm_wav(in_t / "vo.wav", dur_s=2.0, sr=48000, freq=240.0, amp=0.22)
            self._run_norm(in_t, out_t1, ["--target-lufs", "-16", "--lufs-tolerance", "1.5"])
            res_t = self._run_norm(out_t1, out_t2, ["--target-lufs", "-16", "--lufs-tolerance", "1.5", "--tempo", "1.10", "--skip-if-normalized"])
            self.assertEqual(res_t["processed"][0]["status"], "normalized")
            self.assertLess(res_t["processed"][0]["duration_s"], 1.92)


class TestWP05AdversarialGaps(unittest.TestCase):
    def setUp(self) -> None:
        self.ffmpeg, self.ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())

    def test_gap_2b_post_ducking_dmr_recovery_and_silence(self) -> None:
        if not self.ffmpeg or not self.ffprobe or not _has_filter(self.ffmpeg, "sidechaincompress"):
            self.skipTest("FFmpeg with sidechaincompress required")
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "assets").mkdir()
            # Dialogue: silent 0..1.5s, active 1.5..4.0s, silent 4.0..6.0s
            dial = ws / "assets" / "dial.wav"
            mus = ws / "assets" / "mus.wav"
            _write_pcm_wav(dial, 6.0, 48000, 1, 300.0, amp=0.35, silence_ranges=[(0.0, 1.5), (4.0, 6.0)])
            # Music: steady 0..5.2s, intentional silence tail 5.2..6.0s
            _write_pcm_wav(mus, 6.0, 48000, 2, 180.0, amp=0.22, silence_ranges=[(5.2, 6.0)])

            before = analyze_stem_overlap_and_masking(dial, mus, ffmpeg=self.ffmpeg, activity_thresh_db=-35.0)
            self.assertGreater(before["overlap_s"], 2.0)

            a_d = AssetRecord("a_d", "assets/dial.wav", compute_file_sha256(dial), "audio", "user_local", AssetProvenance("original", "CC0-1.0"))
            a_m = AssetRecord("a_m", "assets/mus.wav", compute_file_sha256(mus), "audio", "user_local", AssetProvenance("original", "CC0-1.0"))
            t_d = GlobalAudioTrack("t_d", "continuous_narration", "a_d", sample_rate=48000, start_time=_rt(0), duration=_rt(6), bus="dialogue")
            t_m = GlobalAudioTrack("t_m", "global_music", "a_m", sample_rate=48000, start_time=_rt(0), duration=_rt(6), bus="music", ducking_profile="dialogue_duck", ducking_config={"sidechain_track_id": "t_d", "threshold": 0.02, "ratio": 6.0, "attack_ms": 20, "release_ms": 250})
            proj = FilmProject(
                project_id="duck_test", title="Duck", brief={"goal": "Test"}, delivery=DeliverySpec(1280, 720, FrameRate(30, 1)),
                assets=[a_d, a_m],
                scenes=[SceneSpec("s1", "S1", _rt(6), asset_ids=())],
                global_audio_tracks=[t_d, t_m],
            )
            out_mix = ws / "mix.wav"
            rep = render_audio_timeline_mix(
                proj, ws, out_mix,
                ffmpeg=self.ffmpeg, total_dur_s=6.0,
                profile=resolve_mastering_profile("dialogue_explainer"),
                apply_mastering=False,
            )
            self.assertTrue(out_mix.is_file())
            self.assertTrue(rep.get("ok", True))

            # Decode mix to PCM and measure 3 regions: active dialogue (2.0..3.5s), music recovery (4.3..4.9s), intentional silence (5.4..5.9s)
            raw = subprocess.run([self.ffmpeg, "-v", "error", "-i", str(out_mix), "-ar", "48000", "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
            samples = struct.unpack(f"<{len(raw)//2}h", raw)

            def _rms_db(t0: float, t1: float) -> float:
                seg = samples[int(t0 * 48000) : int(t1 * 48000)]
                r = math.sqrt(sum(x * x for x in seg) / max(1, len(seg))) / 32768.0
                return 20.0 * math.log10(max(r, 1e-6))

            peak = max(abs(x) for x in samples) / 32768.0
            self.assertLessEqual(peak, 0.99, msg="Mixed ducked output must not clip")
            self.assertLess(_rms_db(5.4, 5.9), -45.0, msg="Intentional silence tail must stay silent")
            self.assertGreater(_rms_db(4.3, 4.9), -26.0, msg="Music must recover after dialogue ends")

    def test_gap_2c_burned_in_srt_selective_scene_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            (ws / "assets").mkdir()
            (ws / "captions").mkdir()
            clip = ws / "assets" / "clip.mp4"
            clip.write_bytes(b"mock-clip-bytes")
            srt1 = ws / "captions" / "s1.srt"
            srt2 = ws / "captions" / "s2.srt"
            srt1.write_text("1\n00:00:00,000 --> 00:00:02,000\nScene One Title\n", encoding="utf-8")
            srt2.write_text("1\n00:00:00,000 --> 00:00:02,000\nScene Two Title\n", encoding="utf-8")

            def _make_p() -> FilmProject:
                ac = AssetRecord("ac", "assets/clip.mp4", compute_file_sha256(clip), "video", "user_local", AssetProvenance("original", "CC0-1.0"))
                as1 = AssetRecord("as1", "captions/s1.srt", compute_file_sha256(srt1), "caption", "user_local", AssetProvenance("original", "CC0-1.0"))
                as2 = AssetRecord("as2", "captions/s2.srt", compute_file_sha256(srt2), "caption", "user_local", AssetProvenance("original", "CC0-1.0"))
                return FilmProject(
                    project_id="cap_sel", title="CapSel", brief={"goal": "Test"}, delivery=DeliverySpec(1280, 720, FrameRate(30, 1)),
                    assets=[ac, as1, as2],
                    scenes=[
                        SceneSpec("s1", "S1", _rt(3), asset_ids=("ac",), caption_asset_ids=("as1",)),
                        SceneSpec("s2", "S2", _rt(3), asset_ids=("ac",), caption_asset_ids=("as2",)),
                    ],
                )

            tools = {"ffmpeg": "9.1"}
            p0 = _make_p()
            fp1_before, _ = compute_scene_fingerprint(p0, "s1", ws, tools)
            fp2_before, _ = compute_scene_fingerprint(p0, "s2", ws, tools)

            # Mutate ONLY s2's burned-in SRT caption cue!
            srt2.write_text("1\n00:00:00,000 --> 00:00:02,000\nScene Two Revised\n", encoding="utf-8")
            p1 = _make_p()
            fp1_after, _ = compute_scene_fingerprint(p1, "s1", ws, tools)
            fp2_after, _ = compute_scene_fingerprint(p1, "s2", ws, tools)

            self.assertEqual(fp1_before, fp1_after, msg="Unaffected scene s1 must remain cache-valid when s2 burned-in SRT changes")
            self.assertNotEqual(fp2_before, fp2_after, msg="Scene s2 must invalidate when its burned-in SRT cue changes")

    def test_gap_2e_portable_delivery_package_relocated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ws = root / "orig_ws"
            moved = root / "moved_pkg"
            ws.mkdir()
            (ws / "assets").mkdir()
            master = ws / "master.mp4"
            master.write_bytes(b"fake-mp4-container")
            clip = ws / "assets" / "clip.mp4"
            clip.write_bytes(b"source-clip")
            proj = FilmProject(
                project_id="port_test", title="Portable", brief={"goal": "Test"}, delivery=DeliverySpec(1280, 720, FrameRate(30, 1)),
                assets=[AssetRecord("ac", "assets/clip.mp4", compute_file_sha256(clip), "video", "user_local", AssetProvenance("original", "CC0-1.0"))],
                scenes=[SceneSpec("s1", "S1", _rt(2), asset_ids=("ac",))],
            )
            pkg_dir = ws / "delivery"
            res = create_delivery_package(proj, ws, master, pkg_dir, overwrite=True)
            self.assertTrue(res["ok"])
            self.assertTrue(res["manifest"]["privacy_audit"]["clean"])

            # Move entire delivery package to a completely unrelated directory & verify relative refs!
            shutil.copytree(pkg_dir, moved)
            manifest = json.loads((moved / "delivery_manifest.json").read_text(encoding="utf-8"))
            for rel_name, meta in manifest["files"].items():
                target = moved / rel_name
                self.assertTrue(target.is_file(), msg=f"Missing relocated package file: {rel_name}")
                self.assertEqual(compute_file_sha256(target), meta["sha256"])


class TestWP06UnifiedQualityReport(unittest.TestCase):
    def test_binding_staleness_and_no_universal_score(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            proj = _make_minimal_project(ws)
            prof = resolve_quality_profile("standard_review")
            rep = UnifiedQualityReport(
                artifact_path=str(ws / "master.mp4"),
                artifact_sha256="a" * 64,
                project_id=proj.project_id,
                project_revision=proj.revision,
                dependency_fingerprints={"s1": "fp1", "s2": "fp2"},
                qa_profile=prof,
                layers={
                    "layer_1_media_integrity": "PASS",
                    "layer_2_temporal": "NOT_EXECUTED",
                    "layer_3_visual_composition": "NOT_EXECUTED",
                    "layer_4_audio_quality": "NOT_EXECUTED",
                    "layer_5_caption_intelligence": "NOT_EXECUTED",
                    "layer_6_semantic_factual": "NOT_APPLICABLE",
                    "layer_7_creative_quality": "NOT_EXECUTED",
                    "layer_8_human_approval": "PENDING_USER_REVIEW",
                },
                findings=[],
            )
            d = rep.to_dict()
            self.assertNotIn("overall_score", d)
            self.assertNotIn("universal_score", d)
            self.assertIn("no_universal_score_note", d)
            self.assertEqual(rep.is_current("a" * 64, {"s1": "fp1", "s2": "fp2"}), (True, "current"))
            self.assertEqual(rep.is_current("b" * 64, {"s1": "fp1", "s2": "fp2"})[0], False)
            self.assertEqual(rep.is_current("a" * 64, {"s1": "fp1", "s2": "CHANGED"})[0], False)

    def test_forged_approval_cannot_pass_layer8(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # Schema rejects non-human/agent reviewer_kind directly; synthetic test fixtures STILL cannot pass Layer 8 human gate!
            with self.assertRaises(Exception):
                ApprovalRecord(
                    approval_id="ap_fake", target_id="master", reviewed_artifact_id="art1",
                    reviewed_artifact_sha256="a" * 64, dependency_fingerprint="b" * 64,
                    reviewer_kind="agent", reviewer_id="auto_bot", approved_at_utc="2026-12-29T00:00:00Z",
                )
            synth = ApprovalRecord(
                approval_id="ap_syn", target_id="master", reviewed_artifact_id="art1",
                reviewed_artifact_sha256="a" * 64, dependency_fingerprint="b" * 64,
                reviewer_kind="test_fixture_synthetic", reviewer_id="ci_harness", approved_at_utc="2026-12-29T00:00:00Z",
            )
            proj = _make_minimal_project(ws, approvals=[synth])
            status, scopes = evaluate_scoped_approvals(proj, "a" * 64, {"master": "b" * 64})
            self.assertEqual(status, "PENDING_USER_REVIEW")
            self.assertEqual(scopes["master"]["status"], "PENDING_USER_REVIEW")

            # Real human approval whose artifact SHA later drifts becomes INCONCLUSIVE
            human_stale = ApprovalRecord(
                approval_id="ap_h1", target_id="master", reviewed_artifact_id="art1",
                reviewed_artifact_sha256="c" * 64, dependency_fingerprint="b" * 64,
                reviewer_kind="human", reviewer_id="pankaj", approved_at_utc="2026-12-29T00:00:00Z",
            )
            proj2 = _make_minimal_project(ws, approvals=[human_stale])
            status2, scopes2 = evaluate_scoped_approvals(proj2, "d" * 64, {"master": "b" * 64})
            self.assertEqual(status2, "PENDING_USER_REVIEW")
            self.assertEqual(scopes2["master"]["status"], "INCONCLUSIVE")

    def test_claim_evidence_layer6_states(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            # No claims -> NOT_APPLICABLE
            st0, _ = evaluate_claim_evidence_layer(_make_minimal_project(ws))
            self.assertEqual(st0, "NOT_APPLICABLE")

            # Forbidden claim referenced -> FAIL
            c_forb = ClaimRecord("c1", "10x faster", "forbidden", ("bench_missing",))
            s1 = SceneSpec("s1", "S1", _rt(2), asset_ids=("a_clip",), claim_ids=("c1",))
            st1, f1 = evaluate_claim_evidence_layer(_make_minimal_project(ws, scenes=[s1], claims=[c_forb]))
            self.assertEqual(st1, "FAIL")
            self.assertEqual(f1[0].finding_code, "CLAIM_FORBIDDEN_USED")

            # Pending claim -> PENDING_USER_REVIEW
            c_pend = ClaimRecord("c2", "Verified locally", "pending", ("docs/note.md",))
            st2, _ = evaluate_claim_evidence_layer(_make_minimal_project(ws, claims=[c_pend]))
            self.assertEqual(st2, "PENDING_USER_REVIEW")

            # Schema itself blocks approved claim without evidence_refs
            with self.assertRaises(Exception):
                ClaimRecord("c3", "Runs offline", "approved", ())

            # Approved with evidence ref -> PASS
            c_ok = ClaimRecord("c4", "Uses rational timing", "approved", ("video_skills/timing.py",))
            st4, _ = evaluate_claim_evidence_layer(_make_minimal_project(ws, claims=[c_ok]))
            self.assertEqual(st4, "PASS")

    def test_composition_geometry_and_intentional_overlap_control(self) -> None:
        st_oob, f_oob = check_composition_geometry(1920, 1080, [{"id": "title", "x": 1800, "y": 100, "w": 300, "h": 80}])
        self.assertEqual(st_oob, "FAIL")
        self.assertTrue(any(f.finding_code == "LAYOUT_OUT_OF_BOUNDS_CLIP" for f in f_oob))

        st_cap, f_cap = check_composition_geometry(
            1920, 1080,
            [
                {"id": "cap", "role": "caption", "x": 200, "y": 800, "w": 600, "h": 100},
                {"id": "btn", "role": "critical_ui", "x": 500, "y": 820, "w": 200, "h": 60},
            ],
        )
        self.assertEqual(st_cap, "FAIL")
        self.assertTrue(any(f.finding_code == "LAYOUT_CAPTION_OBSTRUCTS_UI" for f in f_cap))

        # Clean negative control: deliberate intentional_overlap=True produces PASS!
        st_ok, _ = check_composition_geometry(
            1920, 1080,
            [
                {"id": "card", "x": 200, "y": 200, "w": 600, "h": 400, "intentional_overlap": True},
                {"id": "badge", "x": 220, "y": 220, "w": 120, "h": 40, "font_px": 20, "intentional_overlap": True},
            ],
        )
        self.assertEqual(st_ok, "PASS")

    def test_review_frames_deterministic_and_bounded(self) -> None:
        frames = select_review_frames(
            900, 30.0,
            scene_ranges=[("s1", 0, 300), ("s2", 300, 600), ("s3", 600, 900)],
            transition_windows=[(290, 310), (590, 610)],
            anomaly_frames=[455],
            max_frames=6,
        )
        self.assertEqual(len(frames), 6)
        self.assertIn(455, [f["frame_index"] for f in frames])
        self.assertEqual([f["frame_index"] for f in frames], sorted(f["frame_index"] for f in frames))


class TestF019TemporalFlashAndLoopQA(unittest.TestCase):
    def test_sliding_1s_flash_and_red_matrix_tp_fp_fn(self) -> None:
        w, h = 10, 10
        black = _solid_frame(w, h, (0, 0, 0))
        white = _solid_frame(w, h, (255, 255, 255))
        bright1 = _solid_frame(w, h, (240, 240, 240))  # luma ~0.87 >= 0.80
        red = _solid_frame(w, h, (255, 0, 0))

        # 1. Steady imagery (TN)
        r_steady = analyze_flash_and_red_sequence([(i * 0.1, black) for i in range(15)], width=w, height=h)
        self.assertEqual(r_steady["status"], "PASS")
        self.assertIn("does not certify", r_steady["disclaimer"].lower())

        # 2. Slow fade over 2 seconds (TN)
        r_fade = analyze_flash_and_red_sequence(
            [(i * 0.1, _solid_frame(w, h, (min(255, i * 12), min(255, i * 12), min(255, i * 12)))) for i in range(22)],
            width=w, height=h,
        )
        self.assertEqual(r_fade["status"], "PASS")

        # 3. Single isolated flash (TN)
        r_iso = analyze_flash_and_red_sequence([(0.0, black), (0.1, white), (0.2, black), (0.5, black)], width=w, height=h)
        self.assertEqual(r_iso["status"], "PASS")

        # 4. Exact 3.0 Hz (3 full flashes = 6 transitions in 1.0 s -> TN / PASS under WCAG >3!)
        seq_3hz = [(i * 0.16, white if i % 2 == 1 else black) for i in range(7)]  # 0.00..0.96s, 6 transitions
        r_3hz = analyze_flash_and_red_sequence(seq_3hz, width=w, height=h)
        self.assertEqual(r_3hz["status"], "PASS", msg=f"3 flashes should PASS: {r_3hz}")

        # 5. Repeated 4.0 Hz full-frame flash (8 transitions in 0.96s -> TP / FAIL!)
        seq_4hz = [(i * 0.11, white if i % 2 == 1 else black) for i in range(9)]
        r_4hz = analyze_flash_and_red_sequence(seq_4hz, width=w, height=h)
        self.assertEqual(r_4hz["status"], "FAIL", msg="4 Hz full-frame flash MUST FAIL")

        # 6. Flash crossing 1-second boundary [0.60 .. 1.50 s] (TP / FAIL!)
        seq_cross = [(0.0, black), (0.3, black)] + [(0.60 + i * 0.11, white if i % 2 == 1 else black) for i in range(9)]
        r_cross = analyze_flash_and_red_sequence(seq_cross, width=w, height=h)
        self.assertEqual(r_cross["status"], "FAIL", msg="Cross-second boundary flash MUST FAIL")

        # 7. Localized area inside 10-deg reference patch (WP06.5 WCAG 2.2 alignment:
        #    10x10 grid -> patch is 3x3 = 9 cells; 2 cells (22.2%) PASS, 3 cells (33.3%) FAIL!)
        loc_small = [(i * 0.11, _split_frame(w, h, 0.02, (255, 255, 255), (0, 0, 0)) if i % 2 == 1 else black) for i in range(9)]
        loc_patch = [(i * 0.11, _split_frame(w, h, 0.05, (255, 255, 255), (0, 0, 0)) if i % 2 == 1 else black) for i in range(9)]
        self.assertEqual(analyze_flash_and_red_sequence(loc_small, width=w, height=h)["status"], "PASS")
        self.assertEqual(analyze_flash_and_red_sequence(loc_patch, width=w, height=h)["status"], "FAIL")

        # 8. Bright-to-bright oscillation (> 0.80 dark ceiling -> TN / PASS!)
        b2b = [(i * 0.11, white if i % 2 == 1 else bright1) for i in range(9)]
        self.assertEqual(analyze_flash_and_red_sequence(b2b, width=w, height=h)["status"], "PASS")

        # 9. Saturated red 4 Hz opposing transition (TP / FAIL!)
        rseq = [(i * 0.11, red if i % 2 == 1 else black) for i in range(9)]
        r_red = analyze_flash_and_red_sequence(rseq, width=w, height=h)
        self.assertEqual(r_red["status"], "FAIL")
        self.assertTrue(any(f["finding_code"] == "TEMPORAL_POTENTIAL_RED_FLASH_HAZARD" for f in r_red["findings"]))

        # 10. VFR PTS sequence: 9 flashes spread over 3.0 s (PASS) vs bunched into 0.8 s (FAIL)
        vfr_slow = [(i * 0.35, white if i % 2 == 1 else black) for i in range(9)]  # 2.8s span (~1.4 Hz)
        vfr_fast = [(0.0, black), (0.05, white), (0.10, black), (0.15, white), (0.20, black), (0.25, white), (0.30, black), (0.35, white), (0.40, black), (2.5, black)]
        self.assertEqual(analyze_flash_and_red_sequence(vfr_slow, width=w, height=h)["status"], "PASS")
        self.assertEqual(analyze_flash_and_red_sequence(vfr_fast, width=w, height=h)["status"], "FAIL")

    def test_loop_seam_detection(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe or not _has_filter(ffmpeg, "color"):
            self.skipTest("FFmpeg with lavfi color source required")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            seamless = root / "seamless.mp4"
            abrupt = root / "abrupt.mp4"
            subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=160x90:r=10:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(seamless)], check=True)
            subprocess.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=black:s=160x90:r=10:d=0.5",
                "-f", "lavfi", "-i", "color=c=white:s=160x90:r=10:d=0.5",
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(abrupt),
            ], check=True)
            self.assertEqual(analyze_loop_seam(seamless, ffmpeg=ffmpeg, ffprobe=ffprobe, loop_intent="seamless")["status"], "PASS")
            self.assertEqual(analyze_loop_seam(abrupt, ffmpeg=ffmpeg, ffprobe=ffprobe, loop_intent="seamless")["status"], "WARNING")
            self.assertEqual(analyze_loop_seam(abrupt, ffmpeg=ffmpeg, ffprobe=ffprobe, loop_intent="abrupt_ok")["status"], "PASS")


class TestWP06RepairAuthorityAndExecution(unittest.TestCase):
    def _sample_report(self, sha: str, code: str = "AUDIO_PROFILE_LOUDNESS_DEVIATION") -> UnifiedQualityReport:
        f = QualityFinding(
            finding_code=code, layer="layer_4_audio_quality", severity="warning",
            evidence_tier="instrumented_quantitative", status="WARNING", affected_artifact="m.mp4",
            target={"kind": "audio_master"}, measurement_method="loudnorm", observed_value=-21.0,
            threshold_or_profile={"target_lufs": -16.0}, evidence_refs=(), confidence_limitations="Test.",
            suggested_action="Normalize.", repair_eligibility="category_b", required_authorization="allow_category_b",
        )
        return UnifiedQualityReport("m.mp4", sha, "p", 1, {}, resolve_quality_profile("standard_review"), {"layer_4_audio_quality": "WARNING"}, [f])

    def test_safety_blocks_shell_category_d_and_unknown_ops(self) -> None:
        with self.assertRaises(Exception):
            validate_repair_proposal_safety({"category": "category_b", "operation_id": "retag_bt709_container", "shell_command": "rm -rf /"})
        with self.assertRaises(Exception):
            validate_repair_proposal_safety({"category": "category_d", "operation_id": "noop_human_review_required"})
        with self.assertRaises(Exception):
            validate_repair_proposal_safety({"category": "category_b", "operation_id": "arbitrary_unlisted_op"})

    def test_stale_plan_and_unauthorized_category_b(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            art = ws / "m.mp4"
            art.write_bytes(b"original-video-v1")
            sha1 = compute_file_sha256(art)
            plan = build_repair_plan(self._sample_report(sha1))
            orch_noauth = BoundedRepairOrchestrator(allow_category_b=False)
            res = orch_noauth.execute_repair(plan, art, ws, expected_artifact_sha256=sha1, handlers={}, verifier=lambda _p: (1, ["loud"]))
            self.assertEqual(res["stop_reason"], "insufficient_authorization_category_b")
            self.assertEqual(art.read_bytes(), b"original-video-v1")

            # Mutate artifact -> stale plan MUST be rejected!
            art.write_bytes(b"original-video-v2-changed")
            with self.assertRaises(Exception):
                BoundedRepairOrchestrator(allow_category_b=True).execute_repair(plan, art, ws, expected_artifact_sha256=sha1, handlers={}, verifier=lambda _p: (1, ["loud"]))

    def test_success_regression_rollback_oscillation_and_max_iterations(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            art = ws / "m.mp4"
            orig = b"valid-prior-master-bytes"
            art.write_bytes(orig)
            sha = compute_file_sha256(art)
            plan = build_repair_plan(self._sample_report(sha))

            # A. Success (defects 1 -> 0)
            orch = BoundedRepairOrchestrator(max_iterations=2, allow_category_b=True)
            res_ok = orch.execute_repair(
                plan, art, ws, expected_artifact_sha256=sha,
                handlers={"renormalize_audio_master": lambda _s, dst, _p: dst.write_bytes(b"repaired-bytes")},
                verifier=lambda p: (0, []) if p.read_bytes() == b"repaired-bytes" else (1, ["loud"]),
            )
            self.assertTrue(res_ok["ok"])
            self.assertEqual(res_ok["stop_reason"], "all_targeted_defects_resolved")
            self.assertEqual(art.read_bytes(), b"repaired-bytes")

            # B. Regression rollback preserves prior valid bytes BIT-FOR-BIT!
            art.write_bytes(orig)
            sha_b = compute_file_sha256(art)
            plan_b = build_repair_plan(self._sample_report(sha_b))
            res_rb = orch.execute_repair(
                plan_b, art, ws, expected_artifact_sha256=sha_b,
                handlers={"renormalize_audio_master": lambda _s, dst, _p: dst.write_bytes(b"bad-regression")},
                verifier=lambda p: (3, ["loud", "clip", "sync"]) if p.read_bytes() == b"bad-regression" else (1, ["loud"]),
            )
            self.assertFalse(res_rb["ok"])
            self.assertTrue(res_rb["rolled_back_to_prior_valid"])
            self.assertEqual(res_rb["stop_reason"], "regression_detected_rolled_back")
            self.assertEqual(art.read_bytes(), orig)

            # C. Oscillation (repeated fingerprint) & max_iterations=2 cap
            art.write_bytes(orig)
            sha_b = compute_file_sha256(art)
            dup_plan = {
                "schema_version": "1.0.0",
                "artifact_sha256": sha_b,
                "proposals": [
                    {**plan_b["proposals"][0], "proposal_id": "r1"},
                    {**plan_b["proposals"][0], "proposal_id": "r2"},
                    {**plan_b["proposals"][0], "proposal_id": "r3"},
                ],
            }
            res_osc = BoundedRepairOrchestrator(max_iterations=3, allow_category_b=True).execute_repair(
                dup_plan, art, ws, expected_artifact_sha256=sha_b,
                handlers={"renormalize_audio_master": lambda _s, dst, _p: dst.write_bytes(b"try1")},
                verifier=lambda p: (1, ["other"]) if p.read_bytes() == b"try1" else (2, ["loud", "x"]),
            )
            self.assertEqual(res_osc["stop_reason"], "oscillation_repeated_repair_fingerprint")

            # Enforce max_iterations=2 (reset artifact to orig first since osc test didn't mutate it, then bind sha_c)
            art.write_bytes(orig)
            sha_c = compute_file_sha256(art)
            cap_plan = {
                "schema_version": "1.0.0",
                "artifact_sha256": sha_c,
                "proposals": [
                    {**plan_b["proposals"][0], "proposal_id": "r1", "fingerprint": "fp1"},
                    {**plan_b["proposals"][0], "proposal_id": "r2", "fingerprint": "fp2"},
                    {**plan_b["proposals"][0], "proposal_id": "r3", "fingerprint": "fp3"},
                ],
            }
            step = {"n": 0}

            def _ver_step(p: Path) -> tuple[int, list[str]]:
                step["n"] += 1
                # initial=4, after r1=3, after r2=2
                if p.read_bytes() == orig:
                    return 4, ["a", "b", "c", "d"]
                return (3, ["b", "c", "d"]) if b"1" in p.read_bytes() else (2, ["c", "d"])

            def _h_step(_s: Path, dst: Path, prop: dict) -> None:
                dst.write_bytes(b"cand_" + prop["proposal_id"].encode("ascii"))

            res_cap = BoundedRepairOrchestrator(max_iterations=2, allow_category_b=True).execute_repair(
                cap_plan, art, ws, expected_artifact_sha256=sha_c,
                handlers={"renormalize_audio_master": _h_step}, verifier=_ver_step,
            )
            self.assertEqual(res_cap["stop_reason"], "max_iterations_reached")
            self.assertEqual(len(res_cap["iterations"]), 2)

    def test_evidence_package_privacy_redacted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            still = ws / "frame_001.png"
            still.write_bytes(b"\x89PNG\r\n\x1a\n")
            rep = self._sample_report("c" * 64)
            rep.artifact_path = str(ws / "master.mp4")
            pkg = create_quality_evidence_package(rep, ws / "ev_pkg", ws, repair_plan=build_repair_plan(rep), still_paths=[still], overwrite=True)
            self.assertTrue(pkg["ok"])
            self.assertTrue(pkg["manifest"]["privacy_audit"]["clean"])
            raw_json = (ws / "ev_pkg" / "unified_qa_report.json").read_text(encoding="utf-8")
            self.assertNotIn(str(ws), raw_json)

    def test_cli_qa_and_authorized_bt709_repair(self) -> None:
        ffmpeg, ffprobe = find_media_bins(os.environ.get("FFMPEG_DIR"), Path.cwd())
        if not ffmpeg or not ffprobe or not _has_filter(ffmpeg, "color"):
            self.skipTest("FFmpeg with lavfi color source required")
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            vid = ws / "untagged.mp4"
            subprocess.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=slategray:s=320x180:r=30:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(vid),
            ], check=True)
            env = {**os.environ, "PYTHONPATH": str(SKILL_ROOT)}
            ff_args = ["--ffmpeg-dir", os.environ["FFMPEG_DIR"]] if os.environ.get("FFMPEG_DIR") else []
            # Run QA with --check-color-space (fails on untagged color metadata!) + WP06 unified report
            r_qa = subprocess.run(
                [sys.executable, "-m", "video_skills", "qa", str(vid), "--expected-color-space", "bt709", "--qa-profile", "standard_review", "--check-red-flashes", "--json", *ff_args],
                cwd=str(ws), env=env, capture_output=True, text=True, timeout=60,
            )
            self.assertTrue(r_qa.stdout.strip(), msg=f"CLI qa produced empty stdout! rc={r_qa.returncode} stderr={r_qa.stderr}")
            qa_json = json.loads(r_qa.stdout)
            self.assertIn("unified_quality_report", qa_json)
            self.assertIn("red_flash_prescreen", qa_json)
            self.assertIn("verify_render", qa_json)  # legacy key preserved
            qa_file = ws / "qa_report.json"
            qa_file.write_text(json.dumps(qa_json), encoding="utf-8")

            # Default repair is plan_only
            r_plan = subprocess.run(
                [sys.executable, "-m", "video_skills", "repair", "--qa-report", str(qa_file), "--json"],
                cwd=str(ws), env=env, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(r_plan.returncode, 0)
            p_json = json.loads(r_plan.stdout)
            self.assertEqual(p_json["mode"], "plan_only")

            # Execute authorized Category B BT.709 retag repair if color failure triggered
            if any("color" in str(f).lower() for f in qa_json["verify_render"].get("failures", [])):
                r_exec = subprocess.run(
                    [sys.executable, "-m", "video_skills", "repair", "--qa-report", str(qa_file), "--target-artifact", str(vid), "--workspace", str(ws), "--execute-authorized", "--allow-category-b", "--json", *ff_args],
                    cwd=str(ws), env=env, capture_output=True, text=True, timeout=60,
                )
                ex_json = json.loads(r_exec.stdout)
                self.assertEqual(ex_json["mode"], "executed_bounded_authorized")
                self.assertTrue(ex_json["ok"], msg=str(ex_json))


if __name__ == "__main__":
    unittest.main()
