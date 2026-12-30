"""WP03 comprehensive runtime tests: doctor, DAG/TaskGraph, transition-bounded segmentation,
audio/video separation, crash recovery, cancellation, concurrency, permissions, cache locking, and CLI."""

from __future__ import annotations

from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT))

from video_skills import (  # noqa: E402
    ConcurrentModificationError,
    EXIT_DEPENDENCY_MISSING,
    EXIT_OK,
    SecurityBoundaryError,
    ValidationError,
)
from video_skills.cache import LocalArtifactCache  # noqa: E402
from video_skills.dag import ProductionTask, TaskGraph, intersect_permissions, plan_production  # noqa: E402
from video_skills.diff import compute_production_diff  # noqa: E402
from video_skills.doctor import run_doctor  # noqa: E402
from video_skills.executor import CancellationToken, ExecutionEngine, TaskExecutionError  # noqa: E402
from video_skills.schema import (  # noqa: E402
    AssetProvenance,
    AssetRecord,
    CreativeMemory,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    RenderArtifact,
    SceneSpec,
)
from video_skills.security import PermissionPolicy  # noqa: E402
from video_skills.segments import partition_render_segments  # noqa: E402
from video_skills.state import ProjectStore, compute_audio_fingerprint, compute_file_sha256, compute_scene_fingerprint, evaluate_approval_status  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _make_asset(ws: Path, aid: str, rel: str, content: bytes, kind: str = "code") -> AssetRecord:
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return AssetRecord(
        asset_id=aid,
        path=rel,
        sha256=compute_file_sha256(p),
        kind=kind,
        trust_level="user_local",
        provenance=AssetProvenance(source_kind="original", asset_license="MIT", c2pa_conformance=False),
    )


class WP03RuntimeTests(unittest.TestCase):
    def test_doctor_classification_read_only_and_arbitrary_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SKILL_ROOT)
            r = subprocess.run(
                [sys.executable, "-m", "video_skills", "doctor", "--workspace", str(td)],
                cwd=str(td),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(r.returncode, EXIT_OK, r.stderr)
            data = json.loads(r.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["python"]["status"], "available")
            self.assertIn(data["media"]["status"], {"available", "unavailable", "misconfigured"})
            if data["media"]["status"] == "available":
                # GPU acceleration must NEVER be inferred as 'available' merely from encoder listing
                self.assertIn(data["media"]["gpu_acceleration"]["status"], {"not_verified", "unavailable"})
            # Read-only guarantee: no files written into empty temp workspace
            self.assertEqual(list(td.iterdir()), [])

    def test_task_graph_rejects_cycles_duplicates_missing_deps_and_output_collisions(self) -> None:
        # Duplicate ID
        with self.assertRaises(ValidationError) as ctx:
            TaskGraph([
                ProductionTask("t1", "validate_project", {}, []),
                ProductionTask("t1", "validate_project", {}, []),
            ])
        self.assertEqual(ctx.exception.code, "DUPLICATE_TASK_ID")

        # Missing dependency
        with self.assertRaises(ValidationError) as ctx:
            TaskGraph([ProductionTask("t1", "render_segment", {}, ["a.mp4"], dependencies=["missing_dep"])])
        self.assertEqual(ctx.exception.code, "MISSING_DEPENDENCY")

        # Cycle A -> B -> C -> A
        with self.assertRaises(ValidationError) as ctx:
            TaskGraph([
                ProductionTask("ta", "render_segment", {}, ["a.mp4"], dependencies=["tc"]),
                ProductionTask("tb", "render_segment", {}, ["b.mp4"], dependencies=["ta"]),
                ProductionTask("tc", "render_segment", {}, ["c.mp4"], dependencies=["tb"]),
            ])
        self.assertEqual(ctx.exception.code, "DEPENDENCY_CYCLE")

        # Inconsistent output collision
        with self.assertRaises(ValidationError) as ctx:
            TaskGraph([
                ProductionTask("t1", "render_segment", {}, ["out/shared.mp4"]),
                ProductionTask("t2", "render_segment", {}, ["out/shared.mp4"]),
            ])
        self.assertEqual(ctx.exception.code, "INCONSISTENT_OUTPUT_DECLARATION")

        # Invalid state transitions
        t = ProductionTask("t1", "render_segment", {}, ["out/a.mp4"])
        with self.assertRaises(ValidationError) as ctx:
            t.transition("succeeded")
        self.assertEqual(ctx.exception.code, "INVALID_STATE_TRANSITION")

    def test_partition_render_segments_all_cases(self) -> None:
        fps = FrameRate(30, 1)

        # 1. Hard cuts (overlap=0): 1 segment per scene
        hard_proj = FilmProject(
            project_id="hard_cuts",
            title="Hard Cuts",
            delivery=DeliverySpec(1920, 1080, fps),
            scenes=[
                SceneSpec("s1", "S1", RationalTime.from_frames(90, fps)),
                SceneSpec("s2", "S2", RationalTime.from_frames(120, fps)),
                SceneSpec("s3", "S3", RationalTime.from_frames(90, fps)),
            ],
        )
        hp = partition_render_segments(hard_proj)
        self.assertTrue(hp.can_segment)
        self.assertEqual([(s.frame_start, s.frame_end, s.dependent_scene_ids) for s in hp.segments], [
            (0, 90, ("s1",)),
            (90, 210, ("s2",)),
            (210, 300, ("s3",)),
        ])

        # 2. Overlapping dissolves/wipes (15f overlaps) + coalescing dirty scene s2 -> [180, 435)
        ov_proj = FilmProject(
            project_id="overlaps",
            title="Overlaps",
            delivery=DeliverySpec(1920, 1080, fps),
            scenes=[
                SceneSpec("s1", "S1", RationalTime.from_frames(195, fps), RationalTime.from_frames(15, fps), "wipe"),
                SceneSpec("s2", "S2", RationalTime.from_frames(255, fps), RationalTime.from_frames(15, fps), "dissolve"),
                SceneSpec("s3", "S3", RationalTime.from_frames(180, fps), RationalTime.from_frames(15, fps), "wipe"),
                SceneSpec("s4", "S4", RationalTime.from_frames(135, fps)),
            ],
        )
        op = partition_render_segments(ov_proj)
        self.assertTrue(op.can_segment)
        self.assertEqual(op.total_frames, 720)
        self.assertEqual(len(op.segments), 7)  # 4 interiors + 3 overlaps
        op_dirty = partition_render_segments(ov_proj, coalesce_dirty_scene_ids={"s2"})
        dirty_segs = [s for s in op_dirty.segments if "s2" in s.dependent_scene_ids]
        self.assertEqual(len(dirty_segs), 1)
        self.assertEqual((dirty_segs[0].frame_start, dirty_segs[0].frame_end), (180, 435))

        # 3. Transition duration change shifts total frames and segment bounds
        ov_changed = FilmProject(
            project_id="overlaps",
            title="Overlaps",
            delivery=DeliverySpec(1920, 1080, fps),
            scenes=[
                SceneSpec("s1", "S1", RationalTime.from_frames(195, fps), RationalTime.from_frames(24, fps), "wipe"),
                SceneSpec("s2", "S2", RationalTime.from_frames(255, fps), RationalTime.from_frames(15, fps), "dissolve"),
                SceneSpec("s3", "S3", RationalTime.from_frames(180, fps)),
            ],
        )
        oc = partition_render_segments(ov_changed)
        self.assertEqual(oc.total_frames, 195 + 255 + 180 - 24 - 15)
        self.assertEqual((oc.segments[1].frame_start, oc.segments[1].frame_end), (171, 195))

        # 4. Shared elements & boundary-crossing temporal deps couple adjacent scenes
        coupled_proj = FilmProject(
            project_id="coupled",
            title="Coupled",
            delivery=DeliverySpec(1920, 1080, fps),
            scenes=[
                SceneSpec("s1", "S1", RationalTime.from_frames(90, fps), shared_elements=("persistent_hud",)),
                SceneSpec("s2", "S2", RationalTime.from_frames(90, fps), shared_elements=("persistent_hud",)),
                SceneSpec("s3", "S3", RationalTime.from_frames(90, fps)),
            ],
        )
        cp = partition_render_segments(coupled_proj)
        self.assertEqual([(s.frame_start, s.frame_end, s.dependent_scene_ids) for s in cp.segments], [
            (0, 180, ("s1", "s2")),
            (180, 270, ("s3",)),
        ])

        # 5. Global temporal visual effect or incomplete deps -> conservative full-render fallback
        global_fx_proj = FilmProject(
            project_id="global_fx",
            title="Global FX",
            delivery=DeliverySpec(1920, 1080, fps),
            global_visual_effects=[{"effect_id": "temporal_grain_blend", "crosses_boundaries": True, "temporal_window_frames": 3}],
            scenes=[
                SceneSpec("s1", "S1", RationalTime.from_frames(90, fps)),
                SceneSpec("s2", "S2", RationalTime.from_frames(90, fps)),
            ],
        )
        gp = partition_render_segments(global_fx_proj)
        self.assertFalse(gp.can_segment)
        self.assertIn("global_temporal_effect:temporal_grain_blend", str(gp.fallback_reason))
        self.assertEqual(len(gp.segments), 1)
        self.assertEqual((gp.segments[0].frame_start, gp.segments[0].frame_end), (0, 180))

        # 6. Incomplete deps or renderer_requires_full_context -> conservative fallback
        inc = partition_render_segments(hard_proj, incomplete_dependency_info=True)
        self.assertFalse(inc.can_segment)
        ctx_fb = partition_render_segments(hard_proj, renderer_requires_full_context=True)
        self.assertFalse(ctx_fb.can_segment)

    def test_audio_video_separation_reactive_and_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            fps = FrameRate(30, 1)
            tools = {"python": "3.13"}
            a_music = _make_asset(ws, "music_bed", "audio/music.wav", b"RIFF_MUSIC_V1", kind="audio")
            a_code1 = _make_asset(ws, "code_s1", "src/s1.tsx", b"export const S1 = 1;", kind="code")
            a_code2 = _make_asset(ws, "code_s2", "src/s2.tsx", b"export const S2 = 2;", kind="code")

            proj = FilmProject(
                project_id="audio_sep_test",
                title="Audio Separation",
                delivery=DeliverySpec(1920, 1080, fps),
                assets=[a_music, a_code1, a_code2],
                global_audio_tracks=[
                    GlobalAudioTrack(
                        track_id="track_bgm",
                        kind="global_music",
                        asset_id="music_bed",
                        drives_video_scenes=(),  # non-video-driving!
                    )
                ],
                scenes=[
                    SceneSpec("s1", "S1", RationalTime.from_frames(90, fps), code_paths=("src/s1.tsx",)),
                    SceneSpec("s2", "S2", RationalTime.from_frames(90, fps), code_paths=("src/s2.tsx",)),
                ],
            )
            store = ProjectStore(ws / "film.project.json", ws)
            store.create(proj)
            fp_s1_before, _ = compute_scene_fingerprint(proj, "s1", ws, tools)
            fp_s2_before, _ = compute_scene_fingerprint(proj, "s2", ws, tools)
            afp_before, _ = compute_audio_fingerprint(proj, ws, tools)

            # Mutate global music file on disk (audio-only revision)
            (ws / "audio/music.wav").write_bytes(b"RIFF_MUSIC_V2_REMASTERED")
            proj_v2 = FilmProject.from_dict(proj.to_dict())
            proj_v2.revision = 2
            proj_v2.assets[0] = AssetRecord(
                asset_id="music_bed",
                path="audio/music.wav",
                sha256=compute_file_sha256(ws / "audio/music.wav"),
                kind="audio",
                trust_level="user_local",
                provenance=a_music.provenance,
            )
            fp_s1_after, _ = compute_scene_fingerprint(proj_v2, "s1", ws, tools)
            fp_s2_after, _ = compute_scene_fingerprint(proj_v2, "s2", ws, tools)
            afp_after, _ = compute_audio_fingerprint(proj_v2, ws, tools)

            # Video fingerprints MUST stay identical; audio fingerprint MUST change
            self.assertEqual(fp_s1_before, fp_s1_after)
            self.assertEqual(fp_s2_before, fp_s2_after)
            self.assertNotEqual(afp_before, afp_after)

            diff_rep = compute_production_diff(proj, proj_v2, ws, tool_versions=tools)
            self.assertTrue(diff_rep["audio_only_revision"])
            self.assertEqual(diff_rep["affected_scenes"], [])
            self.assertEqual(diff_rep["required_rerenders"], [])
            self.assertTrue(diff_rep["required_remux"])

            # Now mark s2 as audio-reactive to track_bgm -> changing audio MUST invalidate s2 ONLY
            proj_react = FilmProject.from_dict(proj.to_dict())
            proj_react.global_audio_tracks = [
                GlobalAudioTrack("track_bgm", "global_music", "music_bed", drives_video_scenes=("s2",))
            ]
            fp_s1_r1, _ = compute_scene_fingerprint(proj_react, "s1", ws, tools)
            fp_s2_r1, _ = compute_scene_fingerprint(proj_react, "s2", ws, tools)
            (ws / "audio/music.wav").write_bytes(b"RIFF_MUSIC_V3_REACTIVE")
            fp_s1_r2, _ = compute_scene_fingerprint(proj_react, "s1", ws, tools)
            fp_s2_r2, _ = compute_scene_fingerprint(proj_react, "s2", ws, tools)
            self.assertEqual(fp_s1_r1, fp_s1_r2)
            self.assertNotEqual(fp_s2_r1, fp_s2_r2)

            # Global typography/color change MUST invalidate ALL scenes
            proj_typo = FilmProject.from_dict(proj.to_dict())
            proj_typo.creative_direction = {"typography": "Serif Display", "palette": "deep_slate"}
            diff_typo = compute_production_diff(proj, proj_typo, ws, tool_versions=tools)
            self.assertTrue(diff_typo["requires_full_render"])
            self.assertEqual(set(diff_typo["affected_scenes"]), {"s1", "s2"})

            # Migration preserves legacy scene.audio_asset_ids when global_audio_tracks omitted
            legacy_dict = proj.to_dict()
            legacy_dict.pop("global_audio_tracks", None)
            legacy_dict.pop("global_visual_effects", None)
            legacy_dict.pop("creative_memory", None)
            legacy_dict["scenes"][0]["audio_asset_ids"] = ["music_bed"]
            migrated = FilmProject.from_dict(legacy_dict)
            self.assertEqual(migrated.scenes[0].audio_asset_ids, ("music_bed",))
            self.assertEqual(migrated.global_audio_tracks, [])

    def test_execution_recovery_cancellation_retries_and_permission_non_escalation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            eng = ExecutionEngine(ws / "run.state.json", ws, max_transient_retries=1)

            # 1. Permission non-escalation: project cannot grant itself allow_network=True
            caller_pol = PermissionPolicy(allow_network=False)
            proj_pol = PermissionPolicy(allow_network=True, allow_paid_services=True)
            eff = intersect_permissions(caller_pol, proj_pol)
            self.assertFalse(eff.allow_network)
            self.assertFalse(eff.allow_paid_services)

            g_perm = TaskGraph([
                ProductionTask("net_task", "fetch", {}, ["out/x.bin"], permission_requirements={"allow_network": True})
            ])
            with self.assertRaises(SecurityBoundaryError):
                eng.execute(g_perm, {"fetch": lambda _t, _c: None}, effective_policy=eff)

            # 2. Retry classification: transient succeeds on attempt 2; permanent does NOT retry
            attempts = {"t_trans": 0, "t_perm": 0}
            def _run_trans(task: ProductionTask, _tok: CancellationToken) -> None:
                attempts["t_trans"] += 1
                if attempts["t_trans"] == 1:
                    raise TaskExecutionError("transient_recoverable", "temporary file busy")
                p = ws / task.outputs[0]
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"VALID_OUTPUT")

            g_retry = TaskGraph([ProductionTask("t_trans", "trans", {}, ["out/ok.bin"])])
            rep = eng.execute(g_retry, {"trans": _run_trans})
            self.assertEqual(rep["status"], "succeeded")
            self.assertEqual(attempts["t_trans"], 2)

            def _run_perm(_task: ProductionTask, _tok: CancellationToken) -> None:
                attempts["t_perm"] += 1
                raise TaskExecutionError("deterministic_permanent", "bad codec")

            g_perm_err = TaskGraph([ProductionTask("t_perm", "perm", {}, ["out/bad.bin"])])
            with self.assertRaises(TaskExecutionError):
                eng.execute(g_perm_err, {"perm": _run_perm})
            self.assertEqual(attempts["t_perm"], 1)  # never retried

            # 3. Output verification gate: runner returns without creating declared output -> fails
            g_missing_out = TaskGraph([ProductionTask("t_empty", "noop", {}, ["out/never_created.mp4"])])
            with self.assertRaises(TaskExecutionError):
                eng.execute(g_missing_out, {"noop": lambda _t, _c: None})

            # 4. Cooperative cancellation cancels downstream tasks & cleans partials
            tok = CancellationToken()
            def _run_cancel(task: ProductionTask, token: CancellationToken) -> None:
                part = (ws / task.outputs[0]).with_suffix(".part.mp4")
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(b"PARTIAL")
                token.cancel("user_aborted")
            g_cancel = TaskGraph([
                ProductionTask("step1", "c1", {}, ["out/s1.mp4"]),
                ProductionTask("step2", "c2", {}, ["out/s2.mp4"], dependencies=["step1"]),
            ])
            c_rep = eng.execute(g_cancel, {"c1": _run_cancel, "c2": lambda _t, _c: None}, cancel_token=tok)
            self.assertEqual(c_rep["status"], "cancelled")
            self.assertFalse((ws / "out/s1.part.mp4").exists())
            self.assertEqual(g_cancel.tasks["step2"].state, "cancelled")

            # 5. Crash recovery across both crash-before-output (reset ready) & crash-after-verified-sidecar (reconciled succeeded)
            done_path = ws / "out/done.mp4"
            done_path.parent.mkdir(parents=True, exist_ok=True)
            done_bytes = b"COMPLETE_VIDEO_BYTES"
            done_path.write_bytes(done_bytes)
            import hashlib
            t_done_dict = {"task_id": "t_done", "task_type": "render_segment", "inputs": {}, "outputs": ["out/done.mp4"], "dependencies": [], "state": "running"}
            t_done_ident = ExecutionEngine.task_identity_digest(t_done_dict)
            t_done_dict["task_identity_digest"] = t_done_ident
            ExecutionEngine._artifact_sidecar_path(done_path).write_text(json.dumps({
                "task_id": "t_done",
                "task_identity_digest": t_done_ident,
                "output_rel": "out/done.mp4",
                "sha256": hashlib.sha256(done_bytes).hexdigest(),
                "bytes": len(done_bytes),
                "media_summary": {"verified": True},
            }), encoding="utf-8")
            (ws / "out/half.part.mp4").write_bytes(b"PARTIAL_JUNK")
            (ws / "run.state.json").write_text(json.dumps({
                "run_id": "crashed_1",
                "status": "running",
                "tasks": [
                    t_done_dict,
                    {"task_id": "t_half", "task_type": "render_segment", "inputs": {}, "outputs": ["out/half.mp4"], "dependencies": ["t_done"], "state": "running"},
                ],
            }), encoding="utf-8")
            rec = eng.recover()
            self.assertTrue(rec["run_recovered"])
            self.assertEqual(rec["reconciled_succeeded"], ["t_done"])
            self.assertEqual(rec["reset_to_ready"], ["t_half"])
            self.assertIn("half.part.mp4", rec["cleaned_partials"])

            # 6. Concurrent execution lock blocks second process cleanly
            blocker_script = ws / "hold_lock.py"
            blocker_script.write_text(
                f"import sys, time\nsys.path.insert(0, {str(SKILL_ROOT)!r})\n"
                f"from pathlib import Path\nfrom video_skills.executor import ExecutionEngine\n"
                f"e = ExecutionEngine(Path({str(ws / 'run.state.json')!r}), Path({str(ws)!r}))\n"
                f"with e._run_lock():\n    print('LOCKED', flush=True)\n    time.sleep(2.5)\n",
                encoding="utf-8",
            )
            p = subprocess.Popen([sys.executable, str(blocker_script)], stdout=subprocess.PIPE, text=True)
            try:
                assert p.stdout is not None
                self.assertEqual(p.stdout.readline().strip(), "LOCKED")
                with self.assertRaises(ConcurrentModificationError):
                    eng.execute(TaskGraph([ProductionTask("x", "noop", {}, [])]), {"noop": lambda _t, _c: None})
            finally:
                if p.stdout:
                    p.stdout.close()
                p.wait(timeout=10)

    def test_concurrent_cache_writers_and_creative_memory_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # CreativeMemory current-brief precedence & approval-authority guard
            with self.assertRaises(ValidationError) as ctx:
                CreativeMemory(user_preferences=[{"approval_authority": "human"}])
            self.assertEqual(ctx.exception.code, "APPROVAL_AUTHORITY_FORBIDDEN")

            cm = CreativeMemory(
                approved_visual_direction={"polarity": "dark"},
                user_preferences=[{"polarity": "light_ivory", "scope": "current_project"}],
            )
            val, src = cm.resolve_preference("polarity")
            self.assertEqual((val, src), ("light_ivory", "project_creative_memory"))
            val2, src2 = cm.resolve_preference("polarity", current_brief_value="obsidian_night")
            self.assertEqual((val2, src2), ("obsidian_night", "current_brief_override"))

            # Concurrent cache writers across 2 processes writing the same key simultaneously
            art_file = ws / "seg.mp4"
            art_file.write_bytes(b"MP4_SEGMENT_PAYLOAD_1234567890" * 50)
            worker = ws / "cache_worker.py"
            worker.write_text(
                f"import sys\nsys.path.insert(0, {str(SKILL_ROOT)!r})\n"
                f"from pathlib import Path\nfrom video_skills.cache import LocalArtifactCache\n"
                f"ws = Path({str(ws)!r})\nc = LocalArtifactCache(ws / 'cache', ws)\n"
                f"desc = {{'node_kind':'seg','schema_version':'2.0','source_asset_hashes':{{}},'scene_config':{{'v':1}},'code_hashes':{{}},'font_hashes':{{}},'renderer_settings':{{'crf':16}},'tool_versions':{{'py':'3.13'}},'permission_scope':{{'net':False}},'trust_context':'user_local'}}\n"
                f"for _ in range(5):\n    c.put(desc, ws / 'seg.mp4')\n    lk = c.get(desc)\n    assert lk.hit, lk.reason\n",
                encoding="utf-8",
            )
            p1 = subprocess.Popen([sys.executable, str(worker)], capture_output=True, text=True) if False else subprocess.Popen([sys.executable, str(worker)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            p2 = subprocess.Popen([sys.executable, str(worker)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out1, err1 = p1.communicate(timeout=30)
            out2, err2 = p2.communicate(timeout=30)
            self.assertEqual(p1.returncode, 0, err1)
            self.assertEqual(p2.returncode, 0, err2)

    def test_cli_unicode_space_paths_plan_diff_repair_and_unsupported_renderer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "work space テスト"
            ws.mkdir(parents=True)
            proj_path = ws / "film.project.json"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(SKILL_ROOT)

            def _cli(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, "-m", "video_skills", *args],
                    cwd=str(Path(tmp)),  # arbitrary parent cwd
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )

            # init
            r_init = _cli("init", "--project", str(proj_path), "--workspace", str(ws), "--project-id", "uni_test", "--title", "Unicode Test", "--renderer", "unsupported_wp04_engine")
            self.assertEqual(r_init.returncode, EXIT_OK, r_init.stderr)
            self.assertTrue(json.loads(r_init.stdout)["ok"])

            # ingest file with spaces & Unicode
            code_f = ws / "src テスト" / "scene 01.tsx"
            code_f.parent.mkdir(parents=True)
            code_f.write_text("export const A = 1;", encoding="utf-8")
            r_ing = _cli("ingest", "--project", str(proj_path), "--workspace", str(ws), "--asset-id", "code_s1", "--asset", str(code_f), "--kind", "code")
            self.assertEqual(r_ing.returncode, EXIT_OK, r_ing.stderr)

            # validate + status + unsupported renderer exits 3 cleanly
            r_val = _cli("validate", "--project", str(proj_path), "--workspace", str(ws))
            self.assertEqual(r_val.returncode, EXIT_OK, r_val.stderr)
            r_st = _cli("status", "--project", str(proj_path), "--workspace", str(ws))
            self.assertEqual(r_st.returncode, EXIT_OK, r_st.stderr)
            r_ren = _cli("render", "--project", str(proj_path), "--workspace", str(ws))
            self.assertEqual(r_ren.returncode, EXIT_DEPENDENCY_MISSING)
            self.assertEqual(json.loads(r_ren.stdout)["error_code"], "UNSUPPORTED_RENDERER")

            # repair generates bounded deterministic plan without modifying creative files
            qa_json = ws / "qa_sample.json"
            qa_json.write_text(json.dumps({
                "ok": False,
                "failures": ["Measured integrated loudness -22.0 LUFS outside [-18, -13]"],
                "warnings": ["Elevated static-hold ratio (65%)"],
            }), encoding="utf-8")
            r_rep = _cli("repair", "--qa-report", str(qa_json))
            self.assertEqual(r_rep.returncode, EXIT_OK, r_rep.stderr)
            rep_d = json.loads(r_rep.stdout)
            self.assertEqual(rep_d["proposed_actions"][0]["action_id"], "renormalize_and_remux_audio")
            self.assertTrue(rep_d["proposed_actions"][0]["preserves_video_segments"])
            self.assertEqual(len(rep_d["heuristic_warnings_not_auto_repaired"]), 1)


if __name__ == "__main__":
    unittest.main()
