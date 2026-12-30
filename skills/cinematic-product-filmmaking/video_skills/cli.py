"""Unified production runtime CLI (`python -m video_skills`).

Commands:
  doctor | init | ingest | inspect | validate | plan | status | diff | render | resume | qa | repair | export

Output discipline:
  - In --json mode (or default structured output), stdout contains ONLY valid JSON; diagnostics go to stderr.
  - Stable exit codes:
      0 = OK
      2 = Validation / CLI usage error
      3 = Capability unavailable or unsupported (e.g. WP04/WP06 backend not yet implemented)
      4 = Technical QA gate failure
      5 = Concurrency lock / revision conflict / recovery failure
      6 = Security / permission boundary violation
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
from typing import Any

from . import (
    ConcurrentModificationError,
    EXIT_CONFLICT,
    EXIT_DEPENDENCY_MISSING,
    EXIT_OK,
    EXIT_QA_FAILED,
    EXIT_SECURITY_ERROR,
    EXIT_VALIDATION_ERROR,
    RecoveryError,
    SecurityBoundaryError,
    ValidationError,
    VideoSkillsError,
    __version__,
)
from .adapters import (
    FFmpegAssemblyAdapter,
    RemotionAdapter,
    RenderUnit,
    coalesce_dirty_render_units,
    verify_rendered_video_artifact,
)
from .asset_intel import build_asset_inventory, inspect_c2pa_optional
from .audio_profiles import (
    analyze_stem_overlap_and_masking,
    render_audio_timeline_mix,
    resolve_mastering_profile,
)
from .cache import LocalArtifactCache
from .captions import export_cues, lint_caption_cues, load_cues_from_file, resolve_caption_profile
from .dag import ProductionTask, TaskGraph, build_segment_cache_descriptor, intersect_permissions, plan_production
from .delivery import create_delivery_package
from .diff import compute_production_diff
from .doctor import run_doctor
from .executor import CancellationToken, ExecutionEngine, TaskExecutionError, recommend_local_concurrency
from .media_utils import find_media_bins, probe_media_allowlisted
from .otio_adapter import export_project_to_otio
from .privacy import audit_payload_for_leaks
from .quality import (
    QualityFinding,
    UnifiedQualityReport,
    check_composition_geometry,
    evaluate_claim_evidence_layer,
    evaluate_scoped_approvals,
    resolve_quality_profile,
    select_review_frames,
)
from .repair import BoundedRepairOrchestrator, build_repair_plan, create_quality_evidence_package
from .temporal_qa import analyze_loop_seam, analyze_video_flashes_streaming
from .schema import (
    AssetProvenance,
    AssetRecord,
    CoordinateSpace,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    RenderArtifact,
    SceneSpec,
)
from .security import PermissionPolicy, atomic_write_bytes, ensure_within_root, load_json_bounded, run_subprocess_safe
from .state import ProjectStore, compute_audio_fingerprint, compute_file_sha256, compute_scene_fingerprint, evaluate_approval_status
from .timing import FrameRate, RationalTime

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"


def _emit(payload: dict[str, Any], *, as_json: bool = True, human_summary: str | None = None) -> None:
    enc = (getattr(sys.stdout, "encoding", None) or "utf-8").lower()
    use_ascii = "utf" not in enc
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=use_ascii) + "\n")
    else:
        text = (human_summary.rstrip() if human_summary else json.dumps(payload, indent=2, ensure_ascii=use_ascii)) + "\n"
        try:
            sys.stdout.write(text)
        except UnicodeEncodeError:
            sys.stdout.write(text.encode(enc or "ascii", errors="replace").decode(enc or "ascii", errors="replace"))


def _log(msg: str) -> None:
    line = f"[video_skills] {msg}\n"
    try:
        sys.stderr.write(line)
    except UnicodeEncodeError:
        enc = getattr(sys.stderr, "encoding", None) or "ascii"
        sys.stderr.write(line.encode(enc, errors="replace").decode(enc, errors="replace"))


def _tool_versions(ffmpeg: str | None, ffprobe: str | None, remotion_nm: Path | None) -> dict[str, str]:
    tv: dict[str, str] = {"python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"}
    if ffmpeg:
        r = run_subprocess_safe([ffmpeg, "-version"], timeout_s=10)
        tv["ffmpeg"] = r.stdout.splitlines()[0].strip() if r.returncode == 0 and r.stdout else "unknown"
    if ffprobe:
        tv["ffprobe"] = Path(ffprobe).name
    if remotion_nm and (remotion_nm / "remotion" / "package.json").is_file():
        tv["remotion"] = str(json.loads((remotion_nm / "remotion" / "package.json").read_text(encoding="utf-8")).get("version", "unknown"))
    return tv


def _compute_dir_sha256(directory: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(directory).as_posix().encode("utf-8"))
            h.update(b"\x00")
            h.update(compute_file_sha256(p).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


def _caller_policy_from_args(args: argparse.Namespace) -> PermissionPolicy:
    return PermissionPolicy(
        allow_network=bool(getattr(args, "allow_network", False)),
        allow_paid_services=bool(getattr(args, "allow_paid_services", False)),
        allow_model_downloads=bool(getattr(args, "allow_model_downloads", False)),
        allow_no_timeout=bool(getattr(args, "allow_no_timeout", False)),
    )


def _resolve_workspace_and_project(args: argparse.Namespace) -> tuple[Path, Path]:
    proj_path = Path(args.project).resolve()
    ws = Path(args.workspace).resolve() if getattr(args, "workspace", None) else proj_path.parent
    return ws, proj_path


def _cmd_doctor(args: argparse.Namespace) -> int:
    ws = Path(args.workspace).resolve() if args.workspace else Path.cwd().resolve()
    rep = run_doctor(ws, ffmpeg_dir=args.ffmpeg_dir, remotion_node_modules=args.remotion_node_modules)
    _emit(rep, as_json=args.json, human_summary=f"doctor ok={rep['ok']} python={rep['python']['version']} ffmpeg={rep['media']['status']} remotion={rep['javascript']['remotion']['status']}")
    return EXIT_OK if rep["ok"] else EXIT_DEPENDENCY_MISSING


def _cmd_init(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    fps_parts = str(args.fps).split("/")
    fps = FrameRate(int(fps_parts[0]), int(fps_parts[1]) if len(fps_parts) == 2 else 1)
    proj = FilmProject(
        project_id=args.project_id,
        title=args.title,
        delivery=DeliverySpec(width=args.width, height=args.height, fps=fps, audio_sample_rate=args.sample_rate),
        brief={"genre": args.genre, "workflow_driver": args.driver},
        extensions={"renderer": args.renderer},
    )
    store = ProjectStore(proj_path, ws)
    store.create(proj, overwrite=args.overwrite)
    payload = {
        "ok": True,
        "command": "init",
        "project_path": str(proj_path),
        "project_id": proj.project_id,
        "revision": proj.revision,
        "side_effects": [f"Created {proj_path}", f"Created backup {store.backup_path}"],
    }
    _emit(payload, as_json=args.json, human_summary=f"Initialized FilmProject '{proj.project_id}' at {proj_path} (rev {proj.revision})")
    return EXIT_OK


def _cmd_ingest(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    store = ProjectStore(proj_path, ws)
    proj = store.load()
    asset_abs = ensure_within_root(ws, Path(args.asset))
    if not asset_abs.exists() or not asset_abs.is_file():
        raise ValidationError("MISSING_ASSET_FILE", f"Asset not found: {args.asset}")

    rel_path = asset_abs.resolve().relative_to(Path(os.path.realpath(str(ws)))).as_posix()
    sha = compute_file_sha256(asset_abs)
    meta: dict[str, Any] = {}
    src_coords: CoordinateSpace | None = None
    timing_mode = "not_applicable"
    if args.kind in ("video", "audio"):
        timing_mode = "cfr"
        _, ffprobe = find_media_bins(args.ffmpeg_dir, ws)
        if ffprobe:
            meta = probe_media_allowlisted(asset_abs, ffprobe=ffprobe, timeout_s=args.timeout, policy=_caller_policy_from_args(args))
            for st in meta.get("streams", []):
                if st.get("codec_type") == "video" and st.get("width") and st.get("height"):
                    src_coords = CoordinateSpace(int(st["width"]), int(st["height"]))
                    if st.get("r_frame_rate") and st.get("avg_frame_rate") and st["r_frame_rate"] != st["avg_frame_rate"]:
                        timing_mode = "vfr"
                    break

    inv_meta: dict[str, Any] = {}
    if getattr(args, "source_url", None):
        inv_meta["source_url"] = args.source_url
    if getattr(args, "creator", None):
        inv_meta["creator"] = args.creator
    if getattr(args, "acquisition_date", None):
        inv_meta["acquisition_date"] = args.acquisition_date
    if getattr(args, "redistribution_status", None):
        inv_meta["redistribution_status"] = args.redistribution_status
    if getattr(args, "inspect_c2pa", False):
        inv_meta["c2pa_status"] = inspect_c2pa_optional(asset_abs)
    if inv_meta:
        meta["inventory_meta"] = inv_meta

    rec = AssetRecord(
        asset_id=args.asset_id,
        path=rel_path,
        sha256=sha,
        kind=args.kind,
        trust_level=args.trust_level,
        timing_mode=timing_mode,
        source_coordinates=src_coords,
        provenance=AssetProvenance(
            source_kind=args.source_kind,
            asset_license=args.license,
            data_status=args.data_status,
            attribution_required=bool(args.attribution),
            attribution_text=args.attribution or "",
            software_license=getattr(args, "software_license", "") or "",
            model_weight_license=getattr(args, "model_weight_license", "") or "",
            output_rights_note=getattr(args, "output_rights_note", "") or "",
            c2pa_conformance=False,
        ),
        untrusted_metadata=meta,
    )

    def _add(p: FilmProject) -> None:
        if args.replace:
            p.assets = [a for a in p.assets if a.asset_id != rec.asset_id]
        p.assets.append(rec)

    updated = store.update(proj.revision, _add, summary=f"Ingested asset '{rec.asset_id}' ({rec.kind})")
    payload = {
        "ok": True,
        "command": "ingest",
        "revision": updated.revision,
        "asset": rec.to_dict(),
        "side_effects": [f"Updated {proj_path} to revision {updated.revision}"],
    }
    _emit(payload, as_json=args.json, human_summary=f"Ingested '{rec.asset_id}' ({sha[:12]}) -> rev {updated.revision}")
    return EXIT_OK


def _cmd_inspect(args: argparse.Namespace) -> int:
    media = Path(args.media).resolve()
    if not media.exists():
        raise ValidationError("FILE_NOT_FOUND", f"Media file not found: {media}")
    cmd = [sys.executable, str(SCRIPTS_DIR / "inspect_media.py"), str(media), "--timeout", str(args.timeout)]
    if args.ffmpeg_dir:
        cmd.extend(["--ffmpeg-dir", str(args.ffmpeg_dir)])
    if args.scan_motion:
        cmd.append("--scan-motion")
    if args.silences:
        cmd.append("--silences")
    res = run_subprocess_safe(cmd, timeout_s=max(30.0, args.timeout + 15.0), policy=_caller_policy_from_args(args))
    if res.returncode != 0:
        raise ValidationError("INSPECT_FAILED", res.stderr.strip() or f"inspect_media.py exited {res.returncode}")
    data = json.loads(res.stdout)
    _emit(data, as_json=args.json)
    return EXIT_OK


def _cmd_validate(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    store = ProjectStore(proj_path, ws)
    proj = store.load()
    summary = proj.validate()
    missing: list[dict[str, str]] = []
    for a in proj.assets:
        rp = ensure_within_root(ws, a.path)
        if not rp.exists():
            missing.append({"kind": "asset", "id": a.asset_id, "path": a.path})
    for s in proj.scenes:
        for cp in s.code_paths:
            rp = ensure_within_root(ws, cp)
            if not rp.exists():
                missing.append({"kind": "code", "id": s.scene_id, "path": cp})
    eff_pol = intersect_permissions(_caller_policy_from_args(args), proj.permissions)
    ok = len(missing) == 0
    payload = {
        "ok": ok,
        "command": "validate",
        "project_id": proj.project_id,
        "revision": proj.revision,
        "total_frames": summary["total_frames"],
        "total_duration_s": float(summary["total_duration"].seconds) if summary["total_duration"] else 0.0,
        "scene_count": len(proj.scenes),
        "asset_count": len(proj.assets),
        "global_audio_tracks": len(proj.global_audio_tracks),
        "missing_files": missing,
        "effective_permissions": eff_pol.to_dict(),
    }
    _emit(payload, as_json=args.json, human_summary=f"validate ok={ok} rev={proj.revision} frames={payload['total_frames']} missing={len(missing)}")
    return EXIT_OK if ok else EXIT_VALIDATION_ERROR


def _build_renderer_settings(
    proj: FilmProject,
    *,
    renderer: str | None = None,
    crf: int = 16,
    concurrency: int | None = None,
) -> dict[str, Any]:
    eff_renderer = str(renderer or proj.extensions.get("renderer", "remotion"))
    eff_conc = recommend_local_concurrency(concurrency, max_limit=proj.limits.max_concurrency)
    return {
        "renderer": eff_renderer,
        "codec": "h264",
        "crf": int(crf),
        "pixel_format": "yuv420p",
        "color_space": proj.delivery.color_space,
        "concurrency": eff_conc,
        "width": proj.delivery.width,
        "height": proj.delivery.height,
        "fps": f"{proj.delivery.fps.num}/{proj.delivery.fps.den}",
    }


def _cmd_plan(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    store = ProjectStore(proj_path, ws)
    proj = store.load()
    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, ws)
    tools = _tool_versions(ffmpeg, ffprobe, args.remotion_node_modules)
    cache_dir = Path(args.cache_dir) if args.cache_dir else (proj_path.parent / "cache")
    cache = LocalArtifactCache(cache_dir, ws) if cache_dir.exists() else None
    r_settings = _build_renderer_settings(proj, crf=args.crf, concurrency=args.concurrency)
    plan = plan_production(
        proj,
        ws,
        cache=cache,
        tool_versions=tools,
        caller_policy=_caller_policy_from_args(args),
        renderer_settings=r_settings,
        out_dir_rel=args.out_dir_rel,
        dry_run=True,
    )
    plan.pop("_graph", None)
    plan["ok"] = True
    plan["command"] = "plan"
    _emit(plan, as_json=args.json, human_summary=f"plan hash={plan['plan_hash'][:12]} segments={plan['segment_plan']['segment_count']} cached={len(plan['cached_segments'])} rerender={len(plan['rerender_segments'])}")
    return EXIT_OK


def _cmd_status(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    store = ProjectStore(proj_path, ws)
    proj = store.load()
    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, ws)
    tools = _tool_versions(ffmpeg, ffprobe, args.remotion_node_modules)
    approvals = {}
    for s in proj.scenes:
        try:
            approvals[s.scene_id] = evaluate_approval_status(proj, s.scene_id, ws, tools)
        except Exception as exc:
            approvals[s.scene_id] = {"status": "unavailable", "error": str(exc)}
    try:
        approvals["master"] = evaluate_approval_status(proj, "master", ws, tools)
    except Exception as exc:
        approvals["master"] = {"status": "unavailable", "error": str(exc)}

    run_journal_path = proj_path.parent / "run.state.json"
    run_state = load_json_bounded(run_journal_path) if run_journal_path.exists() else None
    payload = {
        "ok": True,
        "command": "status",
        "project_id": proj.project_id,
        "revision": proj.revision,
        "human_approval_status": "APPROVED" if approvals.get("master", {}).get("reviewer_kind") == "human" and approvals.get("master", {}).get("status") == "valid" else "PENDING_USER_REVIEW",
        "approvals": approvals,
        "run_journal_status": run_state.get("status") if isinstance(run_state, dict) else "none",
        "revision_history_count": len(proj.revision_history),
    }
    _emit(payload, as_json=args.json, human_summary=f"status project={proj.project_id} rev={proj.revision} run={payload['run_journal_status']}")
    return EXIT_OK


def _cmd_diff(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    proposed = ProjectStore(proj_path, ws).load()
    against_path = Path(args.against).resolve() if args.against else proj_path.with_suffix(proj_path.suffix + ".bak")
    if not against_path.exists():
        raise ValidationError("MISSING_BASELINE_PROJECT", f"Comparison baseline project not found: {against_path}")
    baseline = FilmProject.from_dict(load_json_bounded(against_path))
    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, ws)
    tools = _tool_versions(ffmpeg, ffprobe, args.remotion_node_modules)
    cache_dir = Path(args.cache_dir) if args.cache_dir else (proj_path.parent / "cache")
    cache = LocalArtifactCache(cache_dir, ws) if cache_dir.exists() else None
    r_settings = _build_renderer_settings(proposed, crf=args.crf, concurrency=args.concurrency)
    extra_code: dict[str, str] = {}
    if getattr(args, "bundle_dir", None):
        bd = ensure_within_root(ws, Path(args.bundle_dir))
        if (bd / "index.html").is_file():
            extra_code["__remotion_bundle__"] = _compute_dir_sha256(bd)
    rep = compute_production_diff(
        baseline,
        proposed,
        ws,
        cache=cache,
        tool_versions=tools,
        caller_policy=_caller_policy_from_args(args),
        renderer_settings=r_settings,
        extra_code_hashes=extra_code or None,
    )
    rep["ok"] = True
    rep["command"] = "diff"
    _emit(rep, as_json=args.json, human_summary=f"diff rev {baseline.revision}->{proposed.revision}: affected_scenes={rep['affected_scenes']} audio_only={rep['audio_only_revision']} rerender={rep['required_rerenders']}")
    return EXIT_OK


def _execute_render_pipeline(
    args: argparse.Namespace,
    *,
    is_resume: bool = False,
) -> tuple[int, dict[str, Any]]:
    ws, proj_path = _resolve_workspace_and_project(args)
    store = ProjectStore(proj_path, ws)
    out_dir = ensure_within_root(ws, Path(args.out_dir) if args.out_dir else (proj_path.parent / "render_out"))
    out_dir.mkdir(parents=True, exist_ok=True)
    run_journal = out_dir / "run.state.json"
    engine = ExecutionEngine(run_journal, ws)

    recovery_info = None
    if is_resume:
        recovery_info = engine.recover(store)

    proj = store.load()
    renderer = str(args.renderer or proj.extensions.get("renderer", "remotion"))
    if renderer not in ("remotion", "ffmpeg_assembly"):
        payload = {
            "ok": False,
            "command": "resume" if is_resume else "render",
            "error_code": "UNSUPPORTED_RENDERER",
            "message": f"Renderer '{renderer}' is not implemented (supported: 'remotion', 'ffmpeg_assembly').",
            "recovery_guidance": "Set extensions.renderer to 'remotion' or 'ffmpeg_assembly'.",
        }
        return EXIT_DEPENDENCY_MISSING, payload

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, ws)
    if not ffmpeg or not ffprobe:
        return EXIT_DEPENDENCY_MISSING, {
            "ok": False,
            "error_code": "FFMPEG_UNAVAILABLE",
            "message": "FFmpeg/FFprobe required for render & assembly.",
            "recovery_guidance": "Install FFmpeg or pass --ffmpeg-dir <path>.",
        }

    remotion_nm = args.remotion_node_modules
    if remotion_nm is None and os.environ.get("REMOTION_EXTERNAL_NODE_MODULES"):
        remotion_nm = Path(os.environ["REMOTION_EXTERNAL_NODE_MODULES"])
    tools = _tool_versions(ffmpeg, ffprobe, remotion_nm)
    eff_policy = intersect_permissions(_caller_policy_from_args(args), proj.permissions)
    concurrency = recommend_local_concurrency(args.concurrency, max_limit=proj.limits.max_concurrency)

    extra_code_hashes: dict[str, str] = {}
    bundle_wall_s = 0.0
    adapter: RemotionAdapter | FFmpegAssemblyAdapter

    if renderer == "remotion":
        nm = (remotion_nm or (ws / "node_modules")).resolve()
        adapter = RemotionAdapter(
            remotion_node_modules=nm,
            ffprobe=ffprobe,
            ffmpeg_dir=args.ffmpeg_dir,
        )
        if not adapter.discover_capabilities()["available"]:
            return EXIT_DEPENDENCY_MISSING, {
                "ok": False,
                "error_code": "REMOTION_UNAVAILABLE",
                "message": f"Remotion CLI not found at {adapter.cli_js}.",
                "recovery_guidance": "Run 'npm install' or pass --remotion-node-modules <path>.",
            }
        bundle_dir = ensure_within_root(ws, Path(args.bundle_dir) if args.bundle_dir else (out_dir / "bundle"))
        _, b_hash, bundle_wall_s = adapter.ensure_bundle(
            proj, ws, bundle_dir, policy=eff_policy, rebuild=bool(args.rebuild_bundle),
        )
        extra_code_hashes["__remotion_bundle__"] = b_hash
    else:
        adapter = FFmpegAssemblyAdapter(ffmpeg=ffmpeg, ffprobe=ffprobe)
        adapter.validate_inputs(proj, ws)
        extra_code_hashes.update(adapter.fingerprint_dependencies(proj, ws))

    r_settings = _build_renderer_settings(proj, renderer=renderer, crf=args.crf, concurrency=concurrency)

    cache_dir = ensure_within_root(ws, Path(args.cache_dir) if args.cache_dir else (out_dir / "cache"))
    cache = LocalArtifactCache(cache_dir, ws)
    out_dir_rel = out_dir.resolve().relative_to(Path(os.path.realpath(str(ws)))).as_posix()
    plan = plan_production(
        proj,
        ws,
        cache=cache,
        tool_versions=tools,
        caller_policy=_caller_policy_from_args(args),
        renderer_settings=r_settings,
        out_dir_rel=out_dir_rel,
        extra_code_hashes=extra_code_hashes,
        renderer_requires_full_context=bool(args.full_render),
        dry_run=False,
    )
    if plan["missing_prerequisites"]:
        return EXIT_VALIDATION_ERROR, {"ok": False, "error_code": "MISSING_PREREQUISITES", "missing": plan["missing_prerequisites"]}

    orig_graph = plan.pop("_graph")
    scene_by_id = {s.scene_id: s for s in proj.scenes}
    asset_by_id = {a.asset_id: a for a in proj.assets}
    total_dur_s = float(proj.validate()["total_duration"].seconds)

    # Reconstruct atomic RenderSegments and apply F-023 contiguous dirty-span coalescing when beneficial
    from .segments import RenderSegment
    atomic_segments = tuple(
        RenderSegment(
            segment_id=s["segment_id"],
            frame_start=int(s["frame_start"]),
            frame_end=int(s["frame_end"]),
            dependent_scene_ids=tuple(s["dependent_scene_ids"]),
            kind=str(s["kind"]),
            transition_kinds=tuple(s.get("transition_kinds") or ()),
            coupling_reasons=tuple(s.get("coupling_reasons") or ()),
        )
        for s in plan["segment_plan"]["segments"]
    )
    atomic_descriptors: dict[str, dict[str, Any]] = {}
    cached_seg_ids: set[str] = set()
    for seg in atomic_segments:
        tid = f"render_{seg.segment_id}"
        t_orig = orig_graph.tasks[tid]
        if t_orig.cache_descriptor is not None:
            atomic_descriptors[seg.segment_id] = t_orig.cache_descriptor
        if t_orig.state == "skipped":
            cached_seg_ids.add(seg.segment_id)

    # Only coalesce contiguous dirty spans for Remotion when at least 1 atomic segment is cached
    # (cold first renders keep atomic segments so all clean keys populate the cache for later revisions).
    allow_coalesce = (
        renderer == "remotion"
        and not bool(getattr(args, "no_coalesce", False))
        and not bool(args.full_render)
        and len(cached_seg_ids) > 0
    )
    scene_fps = {s.scene_id: compute_scene_fingerprint(proj, s.scene_id, ws, tools) for s in proj.scenes}
    render_units = coalesce_dirty_render_units(
        proj,
        atomic_segments,
        atomic_descriptors,
        cached_seg_ids,
        scene_fps,
        out_dir_rel=out_dir_rel,
        tool_versions=tools,
        effective_policy=eff_policy,
        renderer_settings=r_settings,
        extra_code_hashes=extra_code_hashes,
        allow_coalesce=allow_coalesce,
    )

    # Build final TaskGraph over RenderUnits (preserving non-render tasks from plan_production)
    base_tasks: list[ProductionTask] = [
        t for t in orig_graph.tasks.values()
        if t.task_type not in ("render_segment", "render_full", "assemble_mux", "qa_verify")
    ]
    inspect_ids = [t.task_id for t in base_tasks if t.task_type == "inspect_asset"]
    audio_task_id = next((t.task_id for t in base_tasks if t.task_type == "mix_audio"), None)

    unit_by_id: dict[str, RenderUnit] = {}
    unit_task_ids: list[str] = []
    segment_outputs: list[Path] = []
    cache_hits = 0
    cache_misses = 0
    coalesced_units_count = 0

    for unit in render_units:
        unit_by_id[unit.unit_id] = unit
        tid = f"render_{unit.unit_id}"
        unit_task_ids.append(tid)
        out_p = ensure_within_root(ws, unit.output_rel)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        segment_outputs.append(out_p)
        if unit.is_coalesced:
            coalesced_units_count += 1

        hit_verified = False
        hit_sha: str | None = None
        if unit.cache_descriptor is not None:
            lk = cache.get(unit.cache_descriptor, required_trust="user_local")
            if lk.hit and lk.artifact_path is not None:
                shutil.copy2(lk.artifact_path, out_p)
                hit_verified = True
                hit_sha = str(lk.artifact_sha256)

        if hit_verified:
            cache_hits += len(unit.atomic_segment_ids)
        else:
            cache_misses += 1

        utask = ProductionTask(
            task_id=tid,
            task_type="render_segment" if len(render_units) > 1 else "render_full",
            inputs={
                "unit_id": unit.unit_id,
                "frame_range": [unit.frame_start, unit.frame_end],
                "atomic_segments": list(unit.atomic_segment_ids),
                "dependent_scenes": list(unit.dependent_scene_ids),
                "is_coalesced": unit.is_coalesced,
            },
            outputs=[unit.output_rel],
            dependencies=["validate_project", *inspect_ids],
            resource_requirements={"concurrency": proj.limits.max_concurrency, "timeout_s": proj.limits.render_timeout_s},
            permission_requirements={"allow_network": False, "allow_paid_services": False},
            state="skipped" if hit_verified else "pending",
            cache_descriptor=unit.cache_descriptor,
            cache_status="hit_verified" if hit_verified else "miss",
        )
        if hit_verified and hit_sha is not None:
            utask.artifact_fingerprints[unit.output_rel] = hit_sha
        base_tasks.append(utask)

    master_out_rel = f"{out_dir_rel}/master.mp4"
    base_tasks.append(
        ProductionTask(
            task_id="assemble_master",
            task_type="assemble_mux",
            inputs={"units": [u.unit_id for u in render_units], "audio_fingerprint": plan["audio_fingerprint"]},
            outputs=[master_out_rel],
            dependencies=[*unit_task_ids, *([audio_task_id] if audio_task_id else [])],
            resource_requirements={"timeout_s": proj.limits.default_timeout_s},
            state="pending",
        )
    )
    base_tasks.append(
        ProductionTask(
            task_id="qa_verify_master",
            task_type="qa_verify",
            inputs={"target": master_out_rel},
            outputs=[f"{out_dir_rel}/qa_report.json"],
            dependencies=["assemble_master"],
            resource_requirements={"timeout_s": proj.limits.default_timeout_s},
            state="pending",
        )
    )
    graph = TaskGraph(base_tasks)
    renderer_invocations = 0
    render_telemetry: list[dict[str, Any]] = []

    def _run_validate(_task, _tok) -> None:
        proj.validate()

    def _run_inspect(task, _tok) -> None:
        aid = task.inputs["asset_id"]
        ap = ensure_within_root(ws, asset_by_id[aid].path)
        probe_media_allowlisted(ap, ffprobe=ffprobe, timeout_s=30.0, policy=eff_policy)

    def _run_render_segment(task, tok) -> None:
        nonlocal renderer_invocations
        uid = task.inputs["unit_id"]
        unit = unit_by_id[uid]
        out_p = ensure_within_root(ws, task.outputs[0])
        renderer_invocations += 1
        diag = adapter.render_frame_range(
            proj,
            unit,
            out_p,
            workspace_root=ws,
            policy=eff_policy,
            cancel_token=tok,
            crf=args.crf,
            concurrency=concurrency,
        )
        render_telemetry.append(diag)
        if task.cache_descriptor is not None:
            cache.put(task.cache_descriptor, out_p)

    audio_mix_telemetry: dict[str, Any] = {}

    def _run_mix_audio(task, _tok) -> None:
        out_wav = ensure_within_root(ws, task.outputs[0])
        prof_id = getattr(args, "audio_profile", None) or proj.extensions.get("audio_profile")
        prof = resolve_mastering_profile(prof_id) if prof_id else None
        mix_info = render_audio_timeline_mix(
            proj,
            ws,
            out_wav,
            ffmpeg=ffmpeg,
            total_dur_s=total_dur_s,
            profile=prof,
            apply_mastering=bool(prof is not None),
            policy=eff_policy,
            timeout_s=proj.limits.default_timeout_s,
        )
        audio_mix_telemetry.update(mix_info)

    def _run_assemble(task, _tok) -> None:
        out_mp4 = ensure_within_root(ws, task.outputs[0])
        part_mp4 = out_mp4.with_suffix(".part.mp4")
        concat_txt = out_mp4.with_suffix(".concat.txt")
        lines = [f"file '{sp.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for sp in segment_outputs]
        atomic_write_bytes(concat_txt, ("\n".join(lines) + "\n").encode("utf-8"))

        has_audio_cfg = bool(proj.global_audio_tracks or any(s.audio_asset_ids for s in proj.scenes))
        audio_out = out_dir / "audio_master.wav"
        cmd = [ffmpeg, "-y", "-hide_banner", "-f", "concat", "-safe", "0", "-i", str(concat_txt)]
        if has_audio_cfg and audio_out.is_file():
            cmd.extend([
                "-i", str(audio_out), "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "320k",
                "-ar", str(proj.delivery.audio_sample_rate), "-ac", "2",
                "-t", f"{total_dur_s:.6f}", "-shortest", "-movflags", "+faststart",
                str(part_mp4),
            ])
        else:
            cmd.extend(["-map", "0:v:0", "-c:v", "copy", "-t", f"{total_dur_s:.6f}", "-movflags", "+faststart", str(part_mp4)])
        r = run_subprocess_safe(cmd, timeout_s=proj.limits.default_timeout_s, policy=eff_policy, cleanup_paths=[part_mp4])
        if r.returncode != 0:
            raise TaskExecutionError("deterministic_permanent", f"Assembly failed: {r.stderr.strip()[-300:]}")
        os.replace(part_mp4, out_mp4)

    def _run_qa(task, _tok) -> None:
        master_p = ensure_within_root(ws, task.inputs["target"])
        qa_out = ensure_within_root(ws, task.outputs[0])
        q_cmd = [
            sys.executable, str(SCRIPTS_DIR / "verify_render.py"), str(master_p),
            "--expected-width", str(proj.delivery.width),
            "--expected-height", str(proj.delivery.height),
            "--expected-fps", str(proj.delivery.fps.num / proj.delivery.fps.den),
            "--expected-frames", str(plan["segment_plan"]["total_frames"]),
            "--expected-duration", f"{total_dur_s:.6f}",
            "--expected-color-space", proj.delivery.color_space,
        ]
        if args.ffmpeg_dir:
            q_cmd.extend(["--ffmpeg-dir", str(args.ffmpeg_dir)])
        if bool(proj.global_audio_tracks or any(s.audio_asset_ids for s in proj.scenes)) and (out_dir / "audio_master.wav").is_file():
            q_cmd.extend(["--measure-loudness", "--no-clipping"])
        else:
            q_cmd.append("--allow-no-audio")
        r = run_subprocess_safe(q_cmd, timeout_s=proj.limits.default_timeout_s, policy=eff_policy)
        atomic_write_bytes(qa_out, (r.stdout or json.dumps({"ok": False, "stderr": r.stderr})).encode("utf-8"))
        if r.returncode != 0:
            raise TaskExecutionError("deterministic_permanent", f"verify_render.py failed (exit {r.returncode})")

    runners = {
        "validate_project": _run_validate,
        "inspect_asset": _run_inspect,
        "render_segment": _run_render_segment,
        "render_full": _run_render_segment,
        "mix_audio": _run_mix_audio,
        "assemble_mux": _run_assemble,
        "qa_verify": _run_qa,
    }
    def _verify_task_output(task: ProductionTask, path: Path) -> dict[str, Any]:
        if task.task_type in ("render_segment", "render_full"):
            u = unit_by_id[task.inputs["unit_id"]]
            return verify_rendered_video_artifact(
                path,
                ffprobe=ffprobe,
                expected_frames=u.frame_count,
                expected_width=proj.delivery.width,
                expected_height=proj.delivery.height,
            )
        if task.task_type == "assemble_mux":
            return verify_rendered_video_artifact(
                path,
                ffprobe=ffprobe,
                expected_frames=int(plan["segment_plan"]["total_frames"]),
                expected_width=proj.delivery.width,
                expected_height=proj.delivery.height,
                expected_duration_s=total_dur_s,
            )
        return {"verified": True}

    exec_report = engine.execute(graph, runners, effective_policy=eff_policy, output_verifier=_verify_task_output)
    master_p = out_dir / "master.mp4"
    master_sha = compute_file_sha256(master_p) if master_p.is_file() else None
    peak_tree_vals = [
        float(d["telemetry"]["peak_process_tree_mb"])
        for d in render_telemetry
        if isinstance(d.get("telemetry"), dict) and d["telemetry"].get("peak_process_tree_mb") is not None
    ]

    result = {
        "ok": exec_report["status"] == "succeeded",
        "command": "resume" if is_resume else "render",
        "renderer": renderer,
        "bundle_wall_s": round(bundle_wall_s, 3),
        "cache_hits": cache_hits,
        "cache_misses": cache_misses,
        "coalesced_units": coalesced_units_count,
        "renderer_invocations": renderer_invocations,
        "render_units": [u.to_dict() for u in render_units],
        "peak_process_tree_mb": round(max(peak_tree_vals), 2) if peak_tree_vals else None,
        "audio_mix": audio_mix_telemetry or None,
        "render_telemetry": render_telemetry,
        "recovery": recovery_info,
        "master_mp4": str(master_p),
        "master_sha256": master_sha,
        "execution": exec_report,
    }
    return (EXIT_OK if result["ok"] else EXIT_QA_FAILED), result


def _cmd_render(args: argparse.Namespace) -> int:
    rc, payload = _execute_render_pipeline(args, is_resume=False)
    _emit(payload, as_json=args.json, human_summary=f"render ok={payload.get('ok')} hits={payload.get('cache_hits')} misses={payload.get('cache_misses')} master={payload.get('master_mp4')}")
    return rc


def _cmd_resume(args: argparse.Namespace) -> int:
    if args.recover_only:
        ws, proj_path = _resolve_workspace_and_project(args)
        store = ProjectStore(proj_path, ws)
        out_dir = ensure_within_root(ws, Path(args.out_dir) if args.out_dir else (proj_path.parent / "render_out"))
        engine = ExecutionEngine(out_dir / "run.state.json", ws)
        rec = engine.recover(store)
        payload = {"ok": True, "command": "resume", "mode": "recover_only", "recovery": rec}
        _emit(payload, as_json=args.json, human_summary=f"resume recover_only status={rec['status']}")
        return EXIT_OK
    rc, payload = _execute_render_pipeline(args, is_resume=True)
    _emit(payload, as_json=args.json, human_summary=f"resume ok={payload.get('ok')} hits={payload.get('cache_hits')} misses={payload.get('cache_misses')}")
    return rc


def _cmd_qa(args: argparse.Namespace) -> int:
    video = Path(args.video).resolve()
    if not video.exists():
        raise ValidationError("FILE_NOT_FOUND", f"Video not found: {video}")
    cmd = [sys.executable, str(SCRIPTS_DIR / "verify_render.py"), str(video), "--timeout", str(args.timeout)]
    if args.ffmpeg_dir:
        cmd.extend(["--ffmpeg-dir", str(args.ffmpeg_dir)])
    if args.expected_width:
        cmd.extend(["--expected-width", str(args.expected_width)])
    if args.expected_height:
        cmd.extend(["--expected-height", str(args.expected_height)])
    if args.expected_fps:
        cmd.extend(["--expected-fps", str(args.expected_fps)])
    if args.expected_frames:
        cmd.extend(["--expected-frames", str(args.expected_frames)])
    if args.expected_duration:
        cmd.extend(["--expected-duration", str(args.expected_duration)])
    if args.expected_color_space:
        cmd.extend(["--expected-color-space", str(args.expected_color_space)])
    if args.measure_loudness or getattr(args, "audio_profile", None):
        cmd.append("--measure-loudness")
    if args.no_clipping:
        cmd.append("--no-clipping")
    if args.check_flashes:
        cmd.append("--check-flashes")
    if args.check_pacing:
        cmd.append("--check-pacing")
    if args.allow_no_audio:
        cmd.append("--allow-no-audio")
    if getattr(args, "check_stereo", False):
        cmd.append("--check-stereo")

    r = run_subprocess_safe(cmd, timeout_s=max(60.0, args.timeout + 15.0), policy=_caller_policy_from_args(args))
    raw = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"ok": False, "raw_stderr": r.stderr}
    structured_findings: list[dict[str, Any]] = []
    for fail_msg in raw.get("failures") or []:
        structured_findings.append({
            "finding_code": "MEDIA_TECHNICAL_FAILURE",
            "severity": "error",
            "target": {"kind": "video_file", "name": video.name},
            "evidence": {"message": str(fail_msg)},
            "measurement_method": "verify_render_deterministic_probe",
            "profile_threshold": {},
            "confidence_limitations": "Deterministic technical check only; does not evaluate creative quality.",
            "suggested_correction": "Inspect failure details and rerun targeted render/audio fix.",
            "requires_human_approval": False,
        })

    caption_qa: dict[str, Any] | None = None
    if getattr(args, "captions", None):
        cap_path = Path(args.captions).resolve()
        cues, cap_losses = load_cues_from_file(cap_path)
        c_prof = resolve_caption_profile(getattr(args, "caption_profile", None))
        caption_qa = lint_caption_cues(cues, profile=c_prof, media_duration_s=raw.get("video_duration_s"))
        caption_qa["import_losses"] = cap_losses
        structured_findings.extend(caption_qa["structured_findings"])

    audio_profile_check: dict[str, Any] | None = None
    if getattr(args, "audio_profile", None):
        a_prof = resolve_mastering_profile(args.audio_profile)
        ln = raw.get("loudness") or {}
        audio_profile_check = {"profile": a_prof.to_dict(), "measured": ln}
        if "input_i" in ln and "input_tp" in ln:
            try:
                in_i, in_tp = float(ln["input_i"]), float(ln["input_tp"])
                if abs(in_i - a_prof.target_lufs) > a_prof.tolerance_lu:
                    structured_findings.append({
                        "finding_code": "AUDIO_PROFILE_LOUDNESS_DEVIATION",
                        "severity": "warning",
                        "target": {"kind": "audio_master", "name": video.name},
                        "evidence": {"measured_lufs": in_i, "target_lufs": a_prof.target_lufs},
                        "measurement_method": "ffmpeg_loudnorm_itu_r_bs1770",
                        "profile_threshold": {"target_lufs": a_prof.target_lufs, "tolerance_lu": a_prof.tolerance_lu},
                        "confidence_limitations": a_prof.compliance_note,
                        "suggested_correction": f"Re-master audio bus using profile '{a_prof.profile_id}'.",
                        "requires_human_approval": False,
                    })
                if in_tp > a_prof.target_tp_dbtp + 0.1:
                    structured_findings.append({
                        "finding_code": "AUDIO_PROFILE_TRUE_PEAK_EXCEEDED",
                        "severity": "error",
                        "target": {"kind": "audio_master", "name": video.name},
                        "evidence": {"measured_tp_dbtp": in_tp, "ceiling_dbtp": a_prof.target_tp_dbtp},
                        "measurement_method": "ffmpeg_loudnorm_true_peak",
                        "profile_threshold": {"target_tp_dbtp": a_prof.target_tp_dbtp},
                        "confidence_limitations": a_prof.compliance_note,
                        "suggested_correction": "Lower true-peak limiter ceiling and remux audio (-c:v copy).",
                        "requires_human_approval": False,
                    })
            except (ValueError, TypeError):
                pass

    # Load optional project up front so creative_brief.driver & timeline duration inform audio stem QA
    proj_obj_pre: FilmProject | None = None
    proj_ws_pre: Path | None = None
    proj_expected_dur_s: float | None = None
    if getattr(args, "project", None):
        proj_ws_pre, pp_pre = _resolve_workspace_and_project(args)
        proj_obj_pre = ProjectStore(pp_pre, proj_ws_pre).load()
        try:
            proj_expected_dur_s = float(proj_obj_pre.validate()["total_duration"].seconds)
        except Exception:
            proj_expected_dur_s = None

    def _resolve_qa_narration_intent() -> str:
        explicit = str(getattr(args, "narration_intent", "auto") or "auto")
        if explicit in ("narrated", "music_led", "unknown"):
            return explicit
        if proj_obj_pre is not None:
            brief_d = proj_obj_pre.brief if isinstance(proj_obj_pre.brief, dict) else {}
            cd_d = proj_obj_pre.creative_direction if isinstance(proj_obj_pre.creative_direction, dict) else {}
            b_intent = str(brief_d.get("narration_intent") or "").lower()
            if b_intent in ("narrated", "music_led", "unknown"):
                return b_intent
            drv = str(brief_d.get("driver") or brief_d.get("primary_driver") or cd_d.get("driver") or "").lower()
            if drv in ("music_led", "muted_first", "visual_led"):
                return "music_led"
            if drv in ("narration_led", "live_demo_led", "documentary_ambient"):
                return "narrated"
            if any(t.kind in ("dialogue", "continuous_narration") for t in proj_obj_pre.global_audio_tracks):
                return "narrated"
        q_p = str(getattr(args, "qa_profile", "") or "").lower()
        a_p = str(getattr(args, "audio_profile", "") or "").lower()
        if q_p == "music_led" or a_p == "music_led":
            return "music_led"
        if q_p == "dialogue_explainer" or a_p == "dialogue_explainer":
            return "narrated"
        return "unknown"

    dialogue_foreground_check: dict[str, Any] | None = None
    has_vs = bool(getattr(args, "voice_stem", None))
    has_ms = bool(getattr(args, "music_stem", None))
    if has_vs != has_ms:
        raise ValidationError("INCOMPLETE_STEM_PAIR", "Provide both --voice-stem and --music-stem together for isolated-stem Dialogue Foreground Law evaluation.")
    if has_vs and has_ms:
        ws_df = Path(args.workspace).resolve() if getattr(args, "workspace", None) else proj_ws_pre
        ffmpeg_df, _ = find_media_bins(args.ffmpeg_dir, ws_df or Path.cwd())
        if not ffmpeg_df:
            raise ValidationError("MISSING_FFMPEG", "FFmpeg is required for isolated-stem dialogue foreground analysis.")
        v_p = ensure_within_root(ws_df, Path(args.voice_stem)) if ws_df else Path(args.voice_stem).resolve()
        m_p = ensure_within_root(ws_df, Path(args.music_stem)) if ws_df else Path(args.music_stem).resolve()
        exp_dur = proj_expected_dur_s
        if exp_dur is None:
            raw_dur = raw.get("audio_duration_s") or raw.get("video_duration_s")
            if raw_dur is not None and float(raw_dur) > 0:
                exp_dur = float(raw_dur)
        dialogue_foreground_check = analyze_stem_overlap_and_masking(
            v_p,
            m_p,
            ffmpeg=ffmpeg_df,
            expected_duration_s=exp_dur,
            duration_tolerance_s=float(getattr(args, "duration_tolerance", 0.15)),
            allow_silence_padding=bool(getattr(args, "allow_silence_padding", False)),
            narration_intent=_resolve_qa_narration_intent(),
            brief_allows_music_dominant=bool(getattr(args, "brief_allows_music_dominant", False)),
            timeout_s=min(180.0, args.timeout),
        )
        df_ev = dialogue_foreground_check.get("dialogue_foreground_evaluation") or {}
        df_st = str(df_ev.get("status") or "")
        if df_st == "fail_buried_dialogue":
            structured_findings.append({
                "finding_code": "AUDIO_BURIED_DIALOGUE",
                "severity": "error",
                "target": {"kind": "isolated_stems", "voice": v_p.name, "music": m_p.name},
                "evidence": {
                    "active_dmr_db": df_ev.get("active_dmr_db"),
                    "worst_phrase_dmr_db": df_ev.get("worst_phrase_dmr_db"),
                    "speech_free_music_recovery_db": df_ev.get("speech_free_music_recovery_db"),
                },
                "measurement_method": "isolated_stem_stereo_energy_rms_dmr",
                "profile_threshold": {"min_target_dmr_db": 8.0, "fail_below_db": 3.0},
                "confidence_limitations": "Isolated-stem broadband RMS telemetry; NOT certified speech intelligibility—verify by listening.",
                "suggested_correction": df_ev.get("guidance") or "Apply phrase-aware vocal-pocket ducking.",
                "requires_human_approval": False,
            })
        elif df_st == "fail_no_detected_narration":
            structured_findings.append({
                "finding_code": "AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT",
                "severity": "error",
                "target": {"kind": "dialogue_stem", "voice": v_p.name},
                "evidence": {
                    "narration_intent": df_ev.get("narration_intent"),
                    "speech_activity_detected": False,
                    "dialogue_overall_rms_dbfs": dialogue_foreground_check.get("dialogue_overall_rms_dbfs"),
                },
                "measurement_method": "isolated_stem_speech_activity_check",
                "profile_threshold": {"activity_thresh_db": dialogue_foreground_check.get("activity_thresh_db")},
                "confidence_limitations": "Signal activity threshold only; check narration export gain or intent.",
                "suggested_correction": df_ev.get("guidance") or "Check narration stem gain or set --narration-intent music_led if instrumental.",
                "requires_human_approval": False,
            })
        elif df_st.startswith("inconclusive_"):
            structured_findings.append({
                "finding_code": "AUDIO_DIALOGUE_CHECK_INCONCLUSIVE",
                "severity": "error",
                "target": {"kind": "isolated_stems", "voice": v_p.name, "music": m_p.name},
                "evidence": {
                    "status": df_st,
                    "stem_coverage": dialogue_foreground_check.get("stem_coverage"),
                    "narration_intent": df_ev.get("narration_intent"),
                },
                "measurement_method": "isolated_stem_alignment_and_intent_gate",
                "profile_threshold": {"duration_tolerance_s": float(getattr(args, "duration_tolerance", 0.15))},
                "confidence_limitations": "Inconclusive stem evidence cannot establish dialogue-to-music balance and never passes QA.",
                "suggested_correction": df_ev.get("guidance") or "Supply full-timeline aligned stems and explicit narration intent.",
                "requires_human_approval": False,
            })
        elif df_st == "warning_weak_dialogue_separation":
            structured_findings.append({
                "finding_code": "AUDIO_WEAK_DIALOGUE_SEPARATION",
                "severity": "warning",
                "target": {"kind": "isolated_stems", "voice": v_p.name, "music": m_p.name},
                "evidence": {
                    "active_dmr_db": df_ev.get("active_dmr_db"),
                    "worst_phrase_dmr_db": df_ev.get("worst_phrase_dmr_db"),
                },
                "measurement_method": "isolated_stem_stereo_energy_rms_dmr",
                "profile_threshold": {"min_target_dmr_db": 8.0},
                "confidence_limitations": "Isolated-stem broadband RMS telemetry; NOT certified speech intelligibility—verify by listening.",
                "suggested_correction": df_ev.get("guidance") or "Increase phrase-aware BGM attenuation or vocal-pocket carve.",
                "requires_human_approval": False,
            })

    tp_violation = any(f.get("finding_code") == "AUDIO_PROFILE_TRUE_PEAK_EXCEEDED" for f in structured_findings)
    dialogue_blocking_violation = any(
        f.get("finding_code") in ("AUDIO_BURIED_DIALOGUE", "AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT", "AUDIO_DIALOGUE_CHECK_INCONCLUSIVE")
        for f in structured_findings
    )
    clip_violation = bool((raw.get("clipped_samples") or 0) > 0) and bool(args.no_clipping)
    all_ok = (r.returncode == 0) and (caption_qa is None or caption_qa["ok"]) and (not tp_violation) and (not clip_violation) and (not dialogue_blocking_violation)
    # WP06/WP06.5: Build artifact-bound UnifiedQualityReport when unified flags are supplied
    unified_dict: dict[str, Any] | None = None
    red_flash_report: dict[str, Any] | None = None
    loop_report: dict[str, Any] | None = None
    want_unified = any(getattr(args, k, None) for k in ("qa_profile", "check_red_flashes", "loop_intent", "evidence_dir", "project"))
    if want_unified:
        q_prof = resolve_quality_profile(getattr(args, "qa_profile", None))
        ws_qa_bins = Path(args.workspace).resolve() if getattr(args, "workspace", None) else Path.cwd()
        ffmpeg_b, ffprobe_b = find_media_bins(args.ffmpeg_dir, ws_qa_bins)
        art_sha = raw.get("sha256") or compute_file_sha256(video)
        proj_obj: FilmProject | None = None
        dep_fps: dict[str, str] = {}
        fp_incomplete = False
        if getattr(args, "project", None):
            ws_p, pp = _resolve_workspace_and_project(args)
            proj_obj = ProjectStore(pp, ws_p).load()
            tools = _tool_versions(ffmpeg_b, ffprobe_b, args.remotion_node_modules)
            scene_fp_map: dict[str, str] = {}
            for s in proj_obj.scenes:
                try:
                    sfp = compute_scene_fingerprint(proj_obj, s.scene_id, ws_p, tools)[0]
                    dep_fps[s.scene_id] = sfp
                    scene_fp_map[s.scene_id] = sfp
                except Exception:
                    fp_incomplete = True
            try:
                afp, _ = compute_audio_fingerprint(proj_obj, ws_p, tools)
                dep_fps["audio"] = afp
                if not fp_incomplete:
                    master_raw = json.dumps(
                        {"delivery": proj_obj.delivery.to_dict(), "scenes": scene_fp_map, "audio": afp},
                        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                    ).encode("utf-8")
                    dep_fps["master"] = hashlib.sha256(master_raw).hexdigest()
            except Exception:
                fp_incomplete = True

        q_findings: list[QualityFinding] = []
        # Layer 1: Media integrity
        for fm in raw.get("failures") or []:
            q_findings.append(QualityFinding(
                finding_code="MEDIA_TECHNICAL_FAILURE", layer="layer_1_media_integrity", severity="error",
                evidence_tier="deterministic_structural", status="FAIL", affected_artifact=video.name,
                target={"kind": "video_file", "name": video.name}, measurement_method="verify_render_deterministic_probe",
                observed_value=str(fm), threshold_or_profile={}, evidence_refs=(),
                confidence_limitations="Deterministic technical probe only.",
                suggested_action="Inspect failure and run targeted repair or re-render.",
                repair_eligibility="category_b" if any(k in str(fm).lower() for k in ("lufs", "true peak", "clipp")) else "category_c",
                required_authorization="allow_category_b" if any(k in str(fm).lower() for k in ("lufs", "true peak", "clipp")) else "explicit_human_approval",
            ))
        l1_status = "FAIL" if any(f.layer == "layer_1_media_integrity" and f.status == "FAIL" for f in q_findings) else "PASS"

        # Layer 2: Temporal (streaming per-cell 10-deg-patch flash & saturated-red pre-screen + loop seam)
        l2_status = "NOT_EXECUTED"
        if (getattr(args, "check_red_flashes", False) or q_prof.check_temporal_flashes) and ffmpeg_b and ffprobe_b:
            red_flash_report = analyze_video_flashes_streaming(
                video, ffmpeg=ffmpeg_b, ffprobe=ffprobe_b, timeout_s=min(180.0, args.timeout)
            )
            for fd in red_flash_report["findings"]:
                q_findings.append(QualityFinding(**{**fd, "evidence_refs": tuple(fd["evidence_refs"])}))
            l2_status = red_flash_report["status"]
        l_intent = getattr(args, "loop_intent", None) or ("seamless" if q_prof.check_loop_seam else "not_loop")
        if l_intent != "not_loop" and ffmpeg_b and ffprobe_b:
            loop_report = analyze_loop_seam(video, ffmpeg=ffmpeg_b, ffprobe=ffprobe_b, loop_intent=l_intent)
            for fd in loop_report["findings"]:
                q_findings.append(QualityFinding(**{**fd, "evidence_refs": tuple(fd["evidence_refs"])}))
            if loop_report["status"] == "WARNING" and l2_status == "PASS":
                l2_status = "WARNING"

        # Layer 3: Visual composition geometry (when provided on project extensions)
        geom_elems = list((proj_obj.extensions.get("layout_elements") or [])) if proj_obj else []
        l3_status, l3_findings = check_composition_geometry(
            proj_obj.delivery.width if proj_obj else int((raw.get("video_stream") or {}).get("width") or 1920),
            proj_obj.delivery.height if proj_obj else int((raw.get("video_stream") or {}).get("height") or 1080),
            geom_elems, artifact_label=video.name,
        )
        q_findings.extend(l3_findings)

        # Layer 4: Audio quality (includes LUFS, true-peak violations, clipping, and isolated-stem Dialogue Foreground Law!)
        l4_status = "NOT_EXECUTED"
        if raw.get("loudness") is not None or raw.get("clipped_samples") is not None or dialogue_foreground_check is not None:
            l4_status = "PASS"
            if dialogue_foreground_check is not None:
                df_ev = dialogue_foreground_check.get("dialogue_foreground_evaluation") or {}
                df_st = str(df_ev.get("status") or "")
                if df_st == "fail_buried_dialogue":
                    l4_status = "FAIL"
                    q_findings.append(QualityFinding(
                        finding_code="AUDIO_BURIED_DIALOGUE", layer="layer_4_audio_quality",
                        severity="error", evidence_tier="instrumented_quantitative", status="FAIL",
                        affected_artifact=video.name, target={"kind": "isolated_stems"},
                        measurement_method="isolated_stem_stereo_energy_rms_dmr",
                        observed_value={"active_dmr_db": df_ev.get("active_dmr_db"), "worst_phrase_dmr_db": df_ev.get("worst_phrase_dmr_db")},
                        threshold_or_profile={"min_target_dmr_db": 8.0, "fail_below_db": 3.0},
                        evidence_refs=(), confidence_limitations="Broadband stereo-power RMS ratio on isolated stems; NOT certified speech intelligibility—confirm by listening.",
                        suggested_action=str(df_ev.get("guidance") or "Apply phrase-aware vocal-pocket ducking."),
                        repair_eligibility="category_c", required_authorization="explicit_human_approval",
                    ))
                elif df_st == "fail_no_detected_narration":
                    l4_status = "FAIL"
                    q_findings.append(QualityFinding(
                        finding_code="AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT", layer="layer_4_audio_quality",
                        severity="error", evidence_tier="instrumented_quantitative", status="FAIL",
                        affected_artifact=video.name, target={"kind": "dialogue_stem"},
                        measurement_method="isolated_stem_speech_activity_check",
                        observed_value={"dialogue_overall_rms_dbfs": dialogue_foreground_check.get("dialogue_overall_rms_dbfs"), "narration_intent": df_ev.get("narration_intent")},
                        threshold_or_profile={"activity_thresh_db": dialogue_foreground_check.get("activity_thresh_db")},
                        evidence_refs=(), confidence_limitations="Signal activity check on supplied voice stem only.",
                        suggested_action=str(df_ev.get("guidance") or "Verify narration stem routing/gain or set --narration-intent music_led."),
                        repair_eligibility="category_c", required_authorization="explicit_human_approval",
                    ))
                elif df_st.startswith("inconclusive_"):
                    if l4_status != "FAIL":
                        l4_status = "INCONCLUSIVE"
                    q_findings.append(QualityFinding(
                        finding_code="AUDIO_DIALOGUE_CHECK_INCONCLUSIVE", layer="layer_4_audio_quality",
                        severity="error", evidence_tier="instrumented_quantitative", status="INCONCLUSIVE",
                        affected_artifact=video.name, target={"kind": "isolated_stems"},
                        measurement_method="isolated_stem_alignment_and_intent_gate",
                        observed_value={"status": df_st, "stem_coverage": dialogue_foreground_check.get("stem_coverage")},
                        threshold_or_profile={"duration_tolerance_s": float(getattr(args, "duration_tolerance", 0.15))},
                        evidence_refs=(), confidence_limitations="Inconclusive isolated-stem check cannot verify dialogue balance and never passes QA.",
                        suggested_action=str(df_ev.get("guidance") or "Supply timeline-aligned stems and explicit narration intent."),
                        repair_eligibility="category_c", required_authorization="explicit_human_approval",
                    ))
                elif df_st == "warning_weak_dialogue_separation":
                    if l4_status == "PASS":
                        l4_status = "WARNING"
                    q_findings.append(QualityFinding(
                        finding_code="AUDIO_WEAK_DIALOGUE_SEPARATION", layer="layer_4_audio_quality",
                        severity="warning", evidence_tier="instrumented_quantitative", status="WARNING",
                        affected_artifact=video.name, target={"kind": "isolated_stems"},
                        measurement_method="isolated_stem_stereo_energy_rms_dmr",
                        observed_value={"active_dmr_db": df_ev.get("active_dmr_db"), "worst_phrase_dmr_db": df_ev.get("worst_phrase_dmr_db")},
                        threshold_or_profile={"min_target_dmr_db": 8.0},
                        evidence_refs=(), confidence_limitations="Broadband stereo-power RMS ratio on isolated stems; NOT certified speech intelligibility—confirm by listening.",
                        suggested_action=str(df_ev.get("guidance") or "Increase phrase-aware BGM attenuation."),
                        repair_eligibility="category_c", required_authorization="explicit_human_approval",
                    ))
            if (raw.get("clipped_samples") or 0) > 0:
                l4_status = "FAIL"
                q_findings.append(QualityFinding(
                    finding_code="AUDIO_CLIPPED_SAMPLES", layer="layer_4_audio_quality",
                    severity="error", evidence_tier="deterministic_structural", status="FAIL",
                    affected_artifact=video.name, target={"kind": "audio_master"},
                    measurement_method="verify_render_riff_pcm_clip_scan",
                    observed_value=int(raw["clipped_samples"]), threshold_or_profile={"max_clipped_samples": 0},
                    evidence_refs=(), confidence_limitations="Full-scale sample clipping check only.",
                    suggested_action="Reduce gain / apply true-peak ceiling and remaster audio (-c:v copy).",
                    repair_eligibility="category_b", required_authorization="allow_category_b",
                ))
            if audio_profile_check:
                ln = raw.get("loudness") or {}
                ap = resolve_mastering_profile(args.audio_profile)
                if "input_i" in ln:
                    try:
                        in_i = float(ln["input_i"])
                        if abs(in_i - ap.target_lufs) > ap.tolerance_lu:
                            if l4_status == "PASS":
                                l4_status = "WARNING"
                            q_findings.append(QualityFinding(
                                finding_code="AUDIO_PROFILE_LOUDNESS_DEVIATION", layer="layer_4_audio_quality",
                                severity="warning", evidence_tier="instrumented_quantitative", status="WARNING",
                                affected_artifact=video.name, target={"kind": "audio_master"},
                                measurement_method="ffmpeg_loudnorm_itu_r_bs1770",
                                observed_value=in_i, threshold_or_profile={"target_lufs": ap.target_lufs, "tolerance_lu": ap.tolerance_lu, "target_tp_dbtp": ap.target_tp_dbtp, "target_lra": ap.target_lra},
                                evidence_refs=(), confidence_limitations=ap.compliance_note,
                                suggested_action=f"Re-master audio bus to profile '{ap.profile_id}'.",
                                repair_eligibility="category_b", required_authorization="allow_category_b",
                            ))
                    except (ValueError, TypeError):
                        pass
                if "input_tp" in ln:
                    try:
                        in_tp = float(ln["input_tp"])
                        if in_tp > ap.target_tp_dbtp + 0.1:
                            l4_status = "FAIL"
                            q_findings.append(QualityFinding(
                                finding_code="AUDIO_PROFILE_TRUE_PEAK_EXCEEDED", layer="layer_4_audio_quality",
                                severity="error", evidence_tier="instrumented_quantitative", status="FAIL",
                                affected_artifact=video.name, target={"kind": "audio_master"},
                                measurement_method="ffmpeg_loudnorm_true_peak",
                                observed_value=in_tp, threshold_or_profile={"target_lufs": ap.target_lufs, "tolerance_lu": ap.tolerance_lu, "target_tp_dbtp": ap.target_tp_dbtp, "target_lra": ap.target_lra},
                                evidence_refs=(), confidence_limitations=ap.compliance_note,
                                suggested_action="Lower true-peak limiter ceiling and remux audio (-c:v copy).",
                                repair_eligibility="category_b", required_authorization="allow_category_b",
                            ))
                    except (ValueError, TypeError):
                        pass

        # Layer 5: Captions
        l5_status = "NOT_EXECUTED" if caption_qa is None else ("PASS" if caption_qa["ok"] and caption_qa["warning_count"] == 0 else ("FAIL" if not caption_qa["ok"] else "WARNING"))
        if caption_qa is not None:
            for cf in caption_qa["structured_findings"]:
                q_findings.append(QualityFinding(
                    finding_code=cf["finding_code"], layer="layer_5_caption_intelligence", severity=cf["severity"],
                    evidence_tier="context_heuristic" if cf["severity"] != "error" else "deterministic_structural",
                    status="FAIL" if cf["severity"] == "error" else "WARNING",
                    affected_artifact=Path(args.captions).name, target=cf["target"],
                    measurement_method=cf["measurement_method"], observed_value=cf["evidence"],
                    threshold_or_profile=cf["profile_threshold"], evidence_refs=(),
                    confidence_limitations=cf["confidence_limitations"], suggested_action=cf["suggested_correction"],
                    repair_eligibility="category_c", required_authorization="explicit_human_approval",
                ))

        # Layer 6: Claims
        l6_status, l6_findings = evaluate_claim_evidence_layer(proj_obj, artifact_label=video.name) if proj_obj else ("NOT_EXECUTED", [])
        q_findings.extend(l6_findings)

        # Layer 7: Creative review (never fabricated by CLI!)
        l7_status = "NOT_EXECUTED"
        # Layer 8: Scoped human approvals
        l8_status, scope_map = evaluate_scoped_approvals(proj_obj, art_sha, dep_fps) if proj_obj else ("PENDING_USER_REVIEW", {"master": {"status": "PENDING_USER_REVIEW"}})

        nb_raw = (raw.get("video_stream") or {}).get("nb_frames")
        tot_f = int(nb_raw) if (nb_raw is not None and str(nb_raw).isdigit()) else 0
        fps_v = float(args.expected_fps or 30.0)
        r_frames = select_review_frames(tot_f, fps_v, max_frames=q_prof.max_batch_stills) if tot_f > 0 else []

        uq = UnifiedQualityReport(
            artifact_path=str(video), artifact_sha256=art_sha,
            project_id=proj_obj.project_id if proj_obj else None,
            project_revision=proj_obj.revision if proj_obj else None,
            dependency_fingerprints=dep_fps, qa_profile=q_prof,
            layers={
                "layer_1_media_integrity": l1_status,
                "layer_2_temporal": l2_status,
                "layer_3_visual_composition": l3_status,
                "layer_4_audio_quality": l4_status,
                "layer_5_caption_intelligence": l5_status,
                "layer_6_semantic_factual": l6_status,
                "layer_7_creative_quality": l7_status,
                "layer_8_human_approval": l8_status,
            },
            findings=q_findings, approval_scopes=scope_map,
            legacy_verify_render=raw, review_frames=r_frames,
        )
        all_ok = all_ok and uq.overall_ok()
        unified_dict = uq.to_dict()
        if getattr(args, "evidence_dir", None):
            ev_ws = Path(args.workspace).resolve() if getattr(args, "workspace", None) else Path.cwd().resolve()
            ev_plan = build_repair_plan(uq)
            ev_pkg = create_quality_evidence_package(uq, Path(args.evidence_dir), ev_ws, repair_plan=ev_plan, overwrite=bool(getattr(args, "overwrite", False)))
            unified_dict["evidence_package"] = ev_pkg["manifest"]

    payload = {
        "ok": all_ok,
        "command": "qa",
        "epistemic_tiers": {
            "deterministic_technical": {"status": "passed" if all_ok else "failed", "failures": raw.get("failures", [])},
            "heuristic_diagnostic": {"warnings": raw.get("warnings", []), "flash_audit": raw.get("flash_audit"), "pacing_audit": raw.get("pacing_audit"), "note": "Diagnostic heuristics only; warnings are NOT automatically defects."},
            "multimodal_observed": {"status": "NOT_PERFORMED_BY_CLI", "note": "CLI does not watch video or listen to audio; inspect stills/playback separately."},
            "subjective_preference": {"status": "NOT_EVALUATED_BY_CLI"},
            "human_approval": {"status": "PENDING_USER_REVIEW"},
        },
        "caption_qa": caption_qa,
        "audio_profile_check": audio_profile_check,
        "dialogue_foreground_check": dialogue_foreground_check,
        "red_flash_prescreen": red_flash_report,
        "loop_seam_check": loop_report,
        "unified_quality_report": unified_dict,
        "structured_findings": structured_findings,
        "verify_render": raw,
    }
    _emit(payload, as_json=args.json, human_summary=f"qa ok={payload['ok']} failures={len(raw.get('failures', []))} warnings={len(raw.get('warnings', []))} findings={len(structured_findings)}")
    return EXIT_OK if all_ok else EXIT_QA_FAILED


def _cmd_repair(args: argparse.Namespace) -> int:
    qa_path = Path(args.qa_report).resolve()
    qa_data = load_json_bounded(qa_path)
    vr = qa_data.get("verify_render", qa_data)
    failures = list(vr.get("failures") or [])
    warnings = list(vr.get("warnings") or [])

    actions: list[dict[str, Any]] = []
    for f in failures:
        fl = str(f).lower()
        if "loudness" in fl or "lufs" in fl or "clipp" in fl or "true peak" in fl:
            actions.append({
                "action_id": "renormalize_and_remux_audio",
                "target": "audio_master",
                "preserves_video_segments": True,
                "safe_deterministic": True,
                "reason": str(f),
                "proposed_step": "Re-normalize audio via scripts/normalize_vo.py and remux (-c:v copy) without re-rendering unaffected video segments.",
            })
        elif "color_space" in fl or "bt709" in fl:
            actions.append({
                "action_id": "retag_bt709_container",
                "target": "master_container",
                "preserves_video_segments": True,
                "safe_deterministic": True,
                "reason": str(f),
                "proposed_step": "Re-mux with explicit -colorspace bt709 -color_primaries bt709 -color_trc bt709 metadata.",
            })
        else:
            actions.append({
                "action_id": "manual_targeted_scene_revision_required",
                "target": "requires_human_or_agent_review",
                "preserves_video_segments": False,
                "safe_deterministic": False,
                "reason": str(f),
                "proposed_step": "Inspect affected frames and apply a targeted revision (automated broad creative rewrites are intentionally disallowed).",
            })

    # Prefer structured WP06 UnifiedQualityReport proposals when present.
    confirm_bt709 = bool(getattr(args, "confirm_source_bt709", False))
    src_color_info: dict[str, Any] | None = None
    if getattr(args, "target_artifact", None):
        ws_chk = Path(args.workspace).resolve() if getattr(args, "workspace", None) else Path.cwd().resolve()
        tgt_chk = ensure_within_root(ws_chk, Path(args.target_artifact))
        _ffb, _fpb = find_media_bins(args.ffmpeg_dir, ws_chk)
        if tgt_chk.is_file() and _fpb:
            from .media_utils import inspect_color_and_geometry
            _pr = run_subprocess_safe([_fpb, "-v", "error", "-print_format", "json", "-show_streams", str(tgt_chk)], timeout_s=30.0)
            if _pr.returncode == 0:
                try:
                    src_color_info = inspect_color_and_geometry(json.loads(_pr.stdout))
                except Exception:
                    src_color_info = None

    uqr = qa_data.get("unified_quality_report")
    if isinstance(uqr, dict) and uqr.get("findings") is not None:
        prof = resolve_quality_profile((uqr.get("qa_profile") or {}).get("profile_id"))
        binding = uqr.get("artifact_binding") or {}
        findings_objs = [
            QualityFinding(**{**fd, "evidence_refs": tuple(fd.get("evidence_refs") or ())})
            for fd in (uqr.get("findings") or [])
        ]
        uq_obj = UnifiedQualityReport(
            artifact_path=str(binding.get("artifact_name") or ""),
            artifact_sha256=str(binding.get("artifact_sha256") or ""),
            project_id=binding.get("project_id"),
            project_revision=binding.get("project_revision"),
            dependency_fingerprints=dict(binding.get("dependency_fingerprints") or {}),
            qa_profile=prof,
            layers=dict(uqr.get("layers") or {}),
            findings=findings_objs,
        )
        wp06_plan = build_repair_plan(uq_obj, confirmed_source_bt709=confirm_bt709, color_info=src_color_info)
    else:
        synth_findings: list[QualityFinding] = []
        for f in failures:
            fl = str(f).lower()
            is_b = any(k in fl for k in ("lufs", "loudness", "true peak", "clipp", "color_space", "color space", "bt709"))
            synth_findings.append(QualityFinding(
                finding_code="MEDIA_TECHNICAL_FAILURE", layer="layer_1_media_integrity", severity="error",
                evidence_tier="deterministic_structural", status="FAIL", affected_artifact=str(args.target_artifact or "video"),
                target={"kind": "video_file"}, measurement_method="legacy_qa_report",
                observed_value=str(f), threshold_or_profile={}, evidence_refs=(),
                confidence_limitations="Synthesized from legacy verify_render failures.",
                suggested_action="Apply targeted repair or inspect manually.",
                repair_eligibility="category_b" if is_b else "category_c",
                required_authorization="allow_category_b" if is_b else "explicit_human_approval",
            ))
        wp06_plan = build_repair_plan(UnifiedQualityReport(
            artifact_path=str(args.target_artifact or ""),
            artifact_sha256=str(vr.get("sha256") or ""),
            project_id=None, project_revision=None, dependency_fingerprints={},
            qa_profile=resolve_quality_profile("standard_review"),
            layers={"layer_1_media_integrity": "FAIL" if failures else "PASS"},
            findings=synth_findings,
        ), confirmed_source_bt709=confirm_bt709, color_info=src_color_info)

    execution_result: dict[str, Any] | None = None
    if getattr(args, "execute_authorized", False):
        if not args.target_artifact:
            raise ValidationError("MISSING_TARGET_ARTIFACT", "--target-artifact is required with --execute-authorized.")
        ws = Path(args.workspace).resolve() if getattr(args, "workspace", None) else Path.cwd().resolve()
        target = ensure_within_root(ws, Path(args.target_artifact))
        ffmpeg_b, ffprobe_b = find_media_bins(args.ffmpeg_dir, ws)
        if not ffmpeg_b or not ffprobe_b:
            raise ValidationError("MISSING_FFMPEG", "FFmpeg/FFprobe required to execute authorized repairs.")
        expected_sha = str(wp06_plan.get("artifact_sha256") or "")
        if not expected_sha:
            raise ValidationError("MISSING_PLAN_SHA", "QA report lacks artifact SHA-256 binding; refusing automated repair on unbound report.")

        def _probe_streams(p: Path) -> dict[str, Any]:
            pr = run_subprocess_safe([ffprobe_b, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)], timeout_s=30.0)
            if pr.returncode != 0:
                raise RuntimeError(f"ffprobe failed on {p}: {pr.stderr[:200]}")
            return json.loads(pr.stdout)

        orig_meta = _probe_streams(target)
        orig_v = next((s for s in (orig_meta.get("streams") or []) if s.get("codec_type") == "video"), {})
        orig_a = next((s for s in (orig_meta.get("streams") or []) if s.get("codec_type") == "audio"), {})
        orig_stream_count = len(orig_meta.get("streams") or [])
        orig_vcodec = str(orig_v.get("codec_name") or "")

        def _retag_bt709(src: Path, dst: Path, _prop: dict[str, Any]) -> None:
            if not confirm_bt709:
                raise ValidationError("UNCONFIRMED_SOURCE_COLOR", "Refusing BT.709 retag without --confirm-source-bt709 provenance.")
            cmd_retag = [ffmpeg_b, "-y", "-v", "error", "-i", str(src), "-map", "0", "-c", "copy"]
            if orig_vcodec == "h264":
                cmd_retag += ["-bsf:v", "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"]
            elif orig_vcodec in ("hevc", "h265"):
                cmd_retag += ["-bsf:v", "hevc_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"]
            cmd_retag += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(dst)]
            r = run_subprocess_safe(cmd_retag, timeout_s=min(120.0, args.timeout), cleanup_paths=[dst])
            if r.returncode != 0:
                raise RuntimeError(f"BT.709 retag failed: {r.stderr[:240]}")

        def _renorm_audio(src: Path, dst: Path, prop: dict[str, Any]) -> None:
            import math as _math
            import re as _re
            thr = ((prop.get("evidence") or {}).get("threshold")) or {}
            tgt_lufs = float(thr.get("target_lufs", -16.0))
            tgt_tp = float(thr.get("target_tp_dbtp", -1.5))
            tgt_lra = float(thr.get("target_lra", 11.0))
            orig_sr = int(orig_a.get("sample_rate") or 48000)
            orig_ch = int(orig_a.get("channels") or 2)
            r1 = run_subprocess_safe(
                [ffmpeg_b, "-v", "info", "-i", str(src), "-map", "0:a:0",
                 "-af", f"loudnorm=I={tgt_lufs}:TP={tgt_tp}:LRA={tgt_lra}:print_format=json", "-f", "null", "-"],
                timeout_s=min(180.0, args.timeout),
            )
            if r1.returncode != 0:
                raise RuntimeError(f"Pass-1 loudnorm failed ({r1.returncode}): {r1.stderr[:200]}")
            m = _re.search(r"\{\s*\"input_i\"[\s\S]*?\}", r1.stderr)
            if not m:
                raise RuntimeError("Could not parse pass-1 loudnorm JSON from FFmpeg.")
            stats = json.loads(m.group(0))
            for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
                val = float(stats[k])
                if not _math.isfinite(val):
                    raise RuntimeError(f"Non-finite pass-1 loudnorm metric {k}={stats[k]} (silent/unmeasurable audio).")
            af = (
                f"loudnorm=I={tgt_lufs}:TP={tgt_tp}:LRA={tgt_lra}:linear=true:"
                f"measured_I={stats['input_i']}:measured_TP={stats['input_tp']}:"
                f"measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}:"
                f"offset={stats['target_offset']}"
            )
            br_raw = str(orig_a.get("bit_rate") or "")
            br_val = int(br_raw) if br_raw.isdigit() and int(br_raw) > 0 else 192000
            r2 = run_subprocess_safe(
                [ffmpeg_b, "-y", "-v", "error", "-i", str(src), "-map", "0", "-c", "copy",
                 "-c:a:0", "aac", "-ar:a:0", str(orig_sr), "-ac:a:0", str(orig_ch),
                 "-b:a:0", str(br_val),
                 "-af:a:0", af, "-movflags", "+faststart", str(dst)],
                timeout_s=min(180.0, args.timeout),
                cleanup_paths=[dst],
            )
            if r2.returncode != 0:
                raise RuntimeError(f"Audio remaster failed: {r2.stderr[:240]}")

        def _verify_cand(cand: Path) -> tuple[int, list[str]]:
            script = Path(__file__).resolve().parent.parent / "scripts" / "verify_render.py"
            cmd = [sys.executable, str(script), str(cand), "--expected-color-space", "bt709", "--measure-loudness", "--no-clipping"]
            if orig_v.get("width") and orig_v.get("height"):
                cmd += ["--expected-width", str(orig_v["width"]), "--expected-height", str(orig_v["height"])]
            if orig_v.get("nb_frames") and str(orig_v["nb_frames"]).isdigit():
                cmd += ["--expected-frames", str(orig_v["nb_frames"])]
            if args.ffmpeg_dir:
                cmd += ["--ffmpeg-dir", str(args.ffmpeg_dir)]
            rr = run_subprocess_safe(cmd, timeout_s=min(120.0, args.timeout))
            try:
                jd = json.loads(rr.stdout)
            except json.JSONDecodeError:
                return 1, ["VERIFY_PARSE_ERROR"]
            flist = list(jd.get("failures") or [])
            return len(flist), [str(x)[:80] for x in flist]

        def _verify_secondary(_bkp: Path, cand: Path) -> tuple[bool, list[str]]:
            cm = _probe_streams(cand)
            errs: list[str] = []
            if len(cm.get("streams") or []) != orig_stream_count:
                errs.append(f"stream_count_changed:{orig_stream_count}->{len(cm.get('streams') or [])}")
            d0 = float((orig_meta.get("format") or {}).get("duration") or 0.0)
            d1 = float((cm.get("format") or {}).get("duration") or 0.0)
            if d0 > 0 and abs(d1 - d0) > 0.06:
                errs.append(f"duration_drift:{d0:.3f}->{d1:.3f}")
            cv = next((s for s in (cm.get("streams") or []) if s.get("codec_type") == "video"), {})
            if cv.get("codec_name") != orig_v.get("codec_name"):
                errs.append("video_codec_changed")
            return len(errs) == 0, errs

        orch = BoundedRepairOrchestrator(
            max_iterations=int(args.max_iterations),
            allow_category_b=bool(args.allow_category_b),
            allow_category_c=False,
        )
        execution_result = orch.execute_repair(
            wp06_plan, target, ws, expected_artifact_sha256=expected_sha,
            handlers={"retag_bt709_container": _retag_bt709, "renormalize_audio_master": _renorm_audio},
            verifier=_verify_cand,
            secondary_verifier=_verify_secondary,
        )

    payload = {
        "ok": True if execution_result is None else bool(execution_result["ok"]),
        "command": "repair",
        "mode": "executed_bounded_authorized" if execution_result is not None else "plan_only",
        "deterministic_failures_count": len(failures),
        "heuristic_warnings_not_auto_repaired": warnings,
        "proposed_actions": actions,
        "repair_plan": wp06_plan,
        "execution": execution_result,
    }
    _emit(payload, as_json=args.json, human_summary=f"repair ({payload['mode']}): {len(wp06_plan['proposals'])} proposals ({len(warnings)} heuristic warnings left untouched)")
    return EXIT_OK if payload["ok"] else EXIT_QA_FAILED


def _cmd_export(args: argparse.Namespace) -> int:
    ws, proj_path = _resolve_workspace_and_project(args)
    proj = ProjectStore(proj_path, ws).load()

    # WP05 Section 13: Caption interchange export operates independently of video rendering!
    caption_export_info: dict[str, Any] | None = None
    if getattr(args, "captions_in", None):
        cap_in = ensure_within_root(ws, Path(args.captions_in))
        cues, imp_losses = load_cues_from_file(cap_in)
        srt_o = ensure_within_root(ws, Path(args.export_srt)) if getattr(args, "export_srt", None) else None
        vtt_o = ensure_within_root(ws, Path(args.export_vtt)) if getattr(args, "export_vtt", None) else None
        json_o = ensure_within_root(ws, Path(args.export_captions_json)) if getattr(args, "export_captions_json", None) else None
        caption_export_info = export_cues(cues, srt_path=srt_o, vtt_path=vtt_o, json_path=json_o, overwrite=bool(args.overwrite))
        caption_export_info["import_losses"] = imp_losses
        if not args.input_video and not args.output_video:
            payload = {"ok": True, "command": "export", "mode": "captions_only", "captions": caption_export_info}
            _emit(payload, as_json=args.json, human_summary=f"Exported captions independently: {list(caption_export_info['written'].keys())}")
            return EXIT_OK

    if not args.input_video or not args.output_video:
        raise ValidationError("MISSING_EXPORT_ARGS", "Specify --input-video and --output-video (or --captions-in for captions-only export).")
    src = ensure_within_root(ws, Path(args.input_video))
    dst = ensure_within_root(ws, Path(args.output_video))
    if not src.exists():
        raise ValidationError("MISSING_INPUT_VIDEO", f"Input video not found: {src}")
    if dst.exists() and not args.overwrite:
        raise ValidationError("OUTPUT_EXISTS", f"Refusing to overwrite existing export {dst} without --overwrite (preserves fallback cuts).")

    ffmpeg, _ = find_media_bins(args.ffmpeg_dir, ws)
    if not ffmpeg:
        _emit({"ok": False, "command": "export", "error_code": "FFMPEG_UNAVAILABLE", "message": "FFmpeg is required for export."}, as_json=args.json)
        return EXIT_DEPENDENCY_MISSING
    total_dur_s = float(proj.validate()["total_duration"].seconds)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(".part.mp4")
    r = run_subprocess_safe(
        [ffmpeg, "-y", "-hide_banner", "-i", str(src), "-c", "copy", "-t", f"{total_dur_s:.6f}", "-shortest", "-movflags", "+faststart", str(part)],
        timeout_s=args.timeout,
        policy=_caller_policy_from_args(args),
        cleanup_paths=[part],
    )
    if r.returncode != 0:
        raise ValidationError("EXPORT_FAILED", r.stderr.strip()[-300:])
    os.replace(part, dst)
    sha = compute_file_sha256(dst)
    manifest_path = dst.with_suffix(".export_manifest.json")
    manifest = {
        "project_id": proj.project_id,
        "revision": proj.revision,
        "export_path": str(dst),
        "sha256": sha,
        "bytes": dst.stat().st_size,
        "exact_duration_s": total_dur_s,
        "exported_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "human_approval_status": "PENDING_USER_REVIEW",
    }
    atomic_write_bytes(manifest_path, (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    otio_info: dict[str, Any] | None = None
    otio_path_obj: Path | None = None
    if getattr(args, "otio_out", None):
        otio_path_obj = ensure_within_root(ws, Path(args.otio_out))
        _, otio_info = export_project_to_otio(proj, output_path=otio_path_obj)

    package_info: dict[str, Any] | None = None
    if getattr(args, "package_dir", None):
        pkg_dir = ensure_within_root(ws, Path(args.package_dir))
        qa_p = Path(args.qa_report).resolve() if getattr(args, "qa_report", None) else None
        package_info = create_delivery_package(
            proj,
            ws,
            dst,
            pkg_dir,
            qa_report_path=qa_p,
            otio_path=otio_path_obj,
            interchange_report=otio_info,
            overwrite=bool(args.overwrite),
        )

    payload = {
        "ok": True,
        "command": "export",
        "manifest_path": str(manifest_path),
        "otio_interchange": otio_info,
        "captions": caption_export_info,
        "delivery_package": package_info,
        **manifest,
    }
    _emit(payload, as_json=args.json, human_summary=f"Exported {dst} (sha256={sha[:12]})")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m video_skills", description=f"Video Skills Unified Production Runtime v{__version__}")
    p.add_argument("--version", action="version", version=f"video_skills {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def _add_common(sp: argparse.ArgumentParser, need_project: bool = True) -> None:
        if need_project:
            sp.add_argument("--project", required=True, help="Path to film.project.json")
        sp.add_argument("--workspace", default=None, help="Workspace containment root (default: project parent dir)")
        sp.add_argument("--ffmpeg-dir", default=None, help="Optional FFmpeg/FFprobe binary directory")
        sp.add_argument("--remotion-node-modules", type=Path, default=None, help="Optional external Remotion node_modules dir")
        sp.add_argument("--timeout", type=float, default=300.0)
        sp.add_argument("--json", action="store_true", default=True, help="Emit strict JSON on stdout (default)")
        sp.add_argument("--human", dest="json", action="store_false", help="Emit concise human-readable summary")
        sp.add_argument("--allow-network", action="store_true", default=False)
        sp.add_argument("--allow-paid-services", action="store_true", default=False)
        sp.add_argument("--allow-model-downloads", action="store_true", default=False)
        sp.add_argument("--allow-no-timeout", action="store_true", default=False)

    sp_doc = sub.add_parser("doctor", help="Read-only capability discovery")
    _add_common(sp_doc, need_project=False)
    sp_doc.set_defaults(func=_cmd_doctor)

    sp_init = sub.add_parser("init", help="Initialize canonical FilmProject v2")
    _add_common(sp_init)
    sp_init.add_argument("--project-id", required=True)
    sp_init.add_argument("--title", required=True)
    sp_init.add_argument("--width", type=int, default=1920)
    sp_init.add_argument("--height", type=int, default=1080)
    sp_init.add_argument("--fps", default="30/1")
    sp_init.add_argument("--sample-rate", type=int, default=48000)
    sp_init.add_argument("--genre", default="product_film")
    sp_init.add_argument("--driver", default="visual_led")
    sp_init.add_argument("--renderer", default="remotion")
    sp_init.add_argument("--overwrite", action="store_true", default=False)
    sp_init.set_defaults(func=_cmd_init)

    sp_ing = sub.add_parser("ingest", help="Register local asset with SHA-256, provenance, and allowlisted probe")
    _add_common(sp_ing)
    sp_ing.add_argument("--asset-id", required=True)
    sp_ing.add_argument("--asset", required=True)
    sp_ing.add_argument("--kind", required=True, choices=["video", "audio", "image", "font", "caption", "code", "other"])
    sp_ing.add_argument("--source-kind", default="original")
    sp_ing.add_argument("--license", default="MIT")
    sp_ing.add_argument("--data-status", default="not_applicable")
    sp_ing.add_argument("--trust-level", default="user_local")
    sp_ing.add_argument("--attribution", default="")
    sp_ing.add_argument("--source-url", default=None)
    sp_ing.add_argument("--creator", default=None)
    sp_ing.add_argument("--acquisition-date", default=None)
    sp_ing.add_argument("--redistribution-status", choices=["cleared", "restricted", "unknown", "needs_human_review"], default=None)
    sp_ing.add_argument("--software-license", default="")
    sp_ing.add_argument("--model-weight-license", default="")
    sp_ing.add_argument("--output-rights-note", default="")
    sp_ing.add_argument("--inspect-c2pa", action="store_true", default=False)
    sp_ing.add_argument("--replace", action="store_true", default=False)
    sp_ing.set_defaults(func=_cmd_ingest)

    sp_ins = sub.add_parser("inspect", help="Allowlisted media inspection")
    _add_common(sp_ins, need_project=False)
    sp_ins.add_argument("media")
    sp_ins.add_argument("--scan-motion", action="store_true", default=False)
    sp_ins.add_argument("--silences", action="store_true", default=False)
    sp_ins.set_defaults(func=_cmd_inspect)

    sp_val = sub.add_parser("validate", help="Validate FilmProject schema, assets, timing, and permissions")
    _add_common(sp_val)
    sp_val.set_defaults(func=_cmd_validate)

    sp_plan = sub.add_parser("plan", help="Deterministic dry-run production planner")
    _add_common(sp_plan)
    sp_plan.add_argument("--cache-dir", default=None)
    sp_plan.add_argument("--out-dir-rel", default="out/runtime")
    sp_plan.add_argument("--concurrency", type=int, default=2)
    sp_plan.add_argument("--crf", type=int, default=16)
    sp_plan.set_defaults(func=_cmd_plan)

    sp_st = sub.add_parser("status", help="Inspect revision, approvals, and execution journal status")
    _add_common(sp_st)
    sp_st.set_defaults(func=_cmd_status)

    sp_diff = sub.add_parser("diff", help="Production impact analysis comparing project revisions")
    _add_common(sp_diff)
    sp_diff.add_argument("--against", default=None, help="Baseline film.project.json (defaults to <project>.bak)")
    sp_diff.add_argument("--cache-dir", default=None)
    sp_diff.add_argument("--bundle-dir", default=None)
    sp_diff.add_argument("--concurrency", type=int, default=2)
    sp_diff.add_argument("--crf", type=int, default=16)
    sp_diff.set_defaults(func=_cmd_diff)

    for cname, fn in (("render", _cmd_render), ("resume", _cmd_resume)):
        sp_r = sub.add_parser(cname, help=f"{cname.capitalize()} production tasks via ExecutionEngine")
        _add_common(sp_r)
        sp_r.add_argument("--out-dir", default=None)
        sp_r.add_argument("--cache-dir", default=None)
        sp_r.add_argument("--bundle-dir", default=None)
        sp_r.add_argument("--renderer", default=None)
        sp_r.add_argument("--concurrency", type=int, default=2)
        sp_r.add_argument("--crf", type=int, default=16)
        sp_r.add_argument("--full-render", action="store_true", default=False)
        sp_r.add_argument("--no-coalesce", action="store_true", default=False)
        sp_r.add_argument("--rebuild-bundle", action="store_true", default=False)
        sp_r.add_argument("--audio-profile", default=None, help="Optional mastering profile (general_web_video, dialogue_explainer, social_media, broadcast_ebu_r128, music_led)")
        if cname == "resume":
            sp_r.add_argument("--recover-only", action="store_true", default=False)
        sp_r.set_defaults(func=fn)

    sp_qa = sub.add_parser("qa", help="Unified technical QA interface (verify_render.py)")
    _add_common(sp_qa, need_project=False)
    sp_qa.add_argument("video")
    sp_qa.add_argument("--expected-width", type=int, default=None)
    sp_qa.add_argument("--expected-height", type=int, default=None)
    sp_qa.add_argument("--expected-fps", type=float, default=None)
    sp_qa.add_argument("--expected-frames", type=int, default=None)
    sp_qa.add_argument("--expected-duration", type=float, default=None)
    sp_qa.add_argument("--expected-color-space", default=None)
    sp_qa.add_argument("--measure-loudness", action="store_true", default=False)
    sp_qa.add_argument("--no-clipping", action="store_true", default=False)
    sp_qa.add_argument("--check-flashes", action="store_true", default=False)
    sp_qa.add_argument("--check-pacing", action="store_true", default=False)
    sp_qa.add_argument("--allow-no-audio", action="store_true", default=False)
    sp_qa.add_argument("--check-stereo", action="store_true", default=False, help="Check delivered stereo phase correlation and mono-sum loss (dB)")
    sp_qa.add_argument("--audio-profile", default=None, help="Optional mastering profile check")
    sp_qa.add_argument("--voice-stem", default=None, help="Optional isolated narration WAV stem for Dialogue Foreground Law DMR check")
    sp_qa.add_argument("--music-stem", default=None, help="Optional isolated music WAV stem for Dialogue Foreground Law DMR check")
    sp_qa.add_argument("--narration-intent", choices=["auto", "narrated", "music_led", "unknown"], default="auto", help="Explicit creative intent separating narrated vs intentionally music-led deliverables (default: auto from project/profile or unknown)")
    sp_qa.add_argument("--allow-silence-padding", action="store_true", default=False, help="Explicitly allow tail silence padding when isolated stems are confirmed t=0 aligned but shorter than full timeline")
    sp_qa.add_argument("--duration-tolerance", type=float, default=0.15, help="Allowed stem/timeline duration rounding tolerance in seconds (default: 0.15)")
    sp_qa.add_argument("--brief-allows-music-dominant", action="store_true", default=False, help="Explicitly exempt narrated check when brief authorizes music-dominant mix")
    sp_qa.add_argument("--captions", default=None, help="Optional caption file (.srt/.vtt/.json) for Unicode readability linting")
    sp_qa.add_argument("--caption-profile", default=None, help="Caption readability profile (netflix_adult_en, netflix_strict, bbc_online, cjk_compact, social_fast)")
    sp_qa.add_argument("--qa-profile", default=None, help="Unified 8-layer QA profile (quick_draft, standard_review, final_delivery, product_demo, dialogue_explainer, music_led, accessibility_review, seamless_loop)")
    sp_qa.add_argument("--project", default=None, help="Optional FilmProject JSON for artifact binding, claim checks, geometry & approvals")
    sp_qa.add_argument("--check-red-flashes", action="store_true", default=False, help="Run sliding 1s WCAG-inspired general & saturated-red flash pre-screen")
    sp_qa.add_argument("--loop-intent", choices=["not_loop", "seamless", "abrupt_ok"], default=None)
    sp_qa.add_argument("--evidence-dir", default=None, help="Optional portable quality evidence package output directory")
    sp_qa.add_argument("--overwrite", action="store_true", default=False, help="Allow overwriting non-empty --evidence-dir")
    sp_qa.set_defaults(func=_cmd_qa)

    sp_rep = sub.add_parser("repair", help="Generate safe bounded repair plan from QA report (or execute authorized Category B repairs)")
    _add_common(sp_rep, need_project=False)
    sp_rep.add_argument("--qa-report", required=True)
    sp_rep.add_argument("--target-artifact", default=None, help="Optional target MP4 path required when --execute-authorized is passed")
    sp_rep.add_argument("--execute-authorized", action="store_true", default=False, help="Execute authorized allowlisted Category B repairs transactionally (default: plan_only)")
    sp_rep.add_argument("--allow-category-b", action="store_true", default=False, help="Explicitly authorize measurable technical Category B adjustments (e.g. proven-BT.709 retag, audio loudness remaster)")
    sp_rep.add_argument("--confirm-source-bt709", action="store_true", default=False, help="Explicitly attest trustworthy source evidence that encoded pixels are SDR BT.709 (required before retag_bt709_container)")
    sp_rep.add_argument("--max-iterations", type=int, default=2, help="Bounded repair iteration cap (default: 2, max: 5)")
    sp_rep.set_defaults(func=_cmd_repair)

    sp_exp = sub.add_parser("export", help="Finalize verified delivery MP4 without overwriting fallback cuts")
    _add_common(sp_exp)
    sp_exp.add_argument("--input-video", default=None)
    sp_exp.add_argument("--output-video", default=None)
    sp_exp.add_argument("--captions-in", default=None, help="Optional caption source (.srt/.vtt/.json) for independent caption export")
    sp_exp.add_argument("--export-srt", default=None)
    sp_exp.add_argument("--export-vtt", default=None)
    sp_exp.add_argument("--export-captions-json", default=None)
    sp_exp.add_argument("--otio-out", default=None, help="Optional ASWF OpenTimelineIO (.otio) export path")
    sp_exp.add_argument("--package-dir", default=None, help="Optional portable editorial delivery package directory")
    sp_exp.add_argument("--qa-report", default=None, help="Optional QA JSON report to bundle into delivery package")
    sp_exp.add_argument("--overwrite", action="store_true", default=False)
    sp_exp.set_defaults(func=_cmd_export)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SecurityBoundaryError as exc:
        _emit({"ok": False, "error_class": "security_boundary", "error_code": exc.code, "message": exc.message, "details": exc.details}, as_json=True)
        return EXIT_SECURITY_ERROR
    except (ConcurrentModificationError, RecoveryError) as exc:
        _emit({"ok": False, "error_class": "concurrency_or_recovery", "error_code": exc.code, "message": exc.message, "details": exc.details}, as_json=True)
        return EXIT_CONFLICT
    except ValidationError as exc:
        _emit({"ok": False, "error_class": "validation", "error_code": exc.code, "message": exc.message, "details": exc.details}, as_json=True)
        return EXIT_VALIDATION_ERROR
    except VideoSkillsError as exc:
        _emit({"ok": False, "error_class": "runtime", "error_code": exc.code, "message": exc.message, "details": exc.details}, as_json=True)
        return exc.exit_code
    except Exception as exc:
        _emit({"ok": False, "error_class": "unexpected", "error_code": type(exc).__name__, "message": str(exc)}, as_json=True)
        return EXIT_VALIDATION_ERROR
