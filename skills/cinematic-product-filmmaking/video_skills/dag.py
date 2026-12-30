"""Minimal dependency-aware production task model and deterministic production planner."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any

from . import ValidationError
from .cache import LocalArtifactCache, build_cache_key
from .schema import FilmProject
from .security import PermissionPolicy, ensure_within_root
from .segments import RenderSegment, RenderSegmentPlan, partition_render_segments
from .state import compute_audio_fingerprint, compute_scene_fingerprint, evaluate_approval_status

VALID_TASK_STATES = frozenset({
    "pending",
    "ready",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "stale",
    "skipped",
})

VALID_FAILURE_CLASSES = frozenset({
    "none",
    "transient_recoverable",
    "deterministic_permanent",
    "permission_denied",
    "cancelled",
})

VALID_STATE_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"ready", "skipped", "cancelled", "stale"}),
    "ready": frozenset({"running", "skipped", "cancelled", "stale"}),
    "running": frozenset({"succeeded", "failed", "cancelled"}),
    "failed": frozenset({"ready", "stale", "cancelled"}),
    "stale": frozenset({"ready", "pending", "skipped", "cancelled"}),
    "succeeded": frozenset({"stale"}),
    "cancelled": frozenset({"ready", "pending"}),
    "skipped": frozenset({"stale", "ready"}),
}


def intersect_permissions(caller: PermissionPolicy, project: PermissionPolicy) -> PermissionPolicy:
    """Enforce non-escalation: a project file can NEVER grant itself permissions denied by the caller."""
    return PermissionPolicy(
        allow_network=caller.allow_network and project.allow_network,
        allow_paid_services=caller.allow_paid_services and project.allow_paid_services,
        allow_model_downloads=caller.allow_model_downloads and project.allow_model_downloads,
        allow_no_timeout=caller.allow_no_timeout and project.allow_no_timeout,
    )


@dataclass
class ProductionTask:
    task_id: str
    task_type: str
    inputs: dict[str, Any]
    outputs: list[str]
    dependencies: list[str] = field(default_factory=list)
    resource_requirements: dict[str, Any] = field(default_factory=dict)
    permission_requirements: dict[str, bool] = field(default_factory=dict)
    state: str = "pending"
    artifact_fingerprints: dict[str, str] = field(default_factory=dict)
    attempt_history: list[dict[str, Any]] = field(default_factory=list)
    failure_class: str = "none"
    cache_descriptor: dict[str, Any] | None = None
    cache_status: str = "not_applicable"  # "hit_verified" | "miss" | "not_applicable"
    notes: str = ""

    def __post_init__(self) -> None:
        if not self.task_id or not isinstance(self.task_id, str):
            raise ValidationError("INVALID_TASK", "task_id must be a non-empty string")
        if self.state not in VALID_TASK_STATES:
            raise ValidationError("INVALID_TASK_STATE", f"Invalid state '{self.state}' on task '{self.task_id}'")
        if self.failure_class not in VALID_FAILURE_CLASSES:
            raise ValidationError("INVALID_FAILURE_CLASS", f"Invalid failure_class '{self.failure_class}'")

    def transition(self, new_state: str, *, failure_class: str | None = None) -> None:
        if new_state not in VALID_TASK_STATES:
            raise ValidationError("INVALID_TASK_STATE", f"Unknown task state: {new_state!r}")
        allowed = VALID_STATE_TRANSITIONS.get(self.state, frozenset())
        if new_state not in allowed:
            raise ValidationError(
                "INVALID_STATE_TRANSITION",
                f"Task '{self.task_id}' cannot transition from '{self.state}' to '{new_state}' (allowed: {sorted(allowed)})",
            )
        self.state = new_state
        if failure_class is not None:
            if failure_class not in VALID_FAILURE_CLASSES:
                raise ValidationError("INVALID_FAILURE_CLASS", f"Unknown failure_class: {failure_class!r}")
            self.failure_class = failure_class

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "dependencies": self.dependencies,
            "resource_requirements": self.resource_requirements,
            "permission_requirements": self.permission_requirements,
            "state": self.state,
            "artifact_fingerprints": self.artifact_fingerprints,
            "attempt_history": self.attempt_history,
            "failure_class": self.failure_class,
            "cache_status": self.cache_status,
            "notes": self.notes,
        }


class TaskGraph:
    """Validated acyclic task graph rejecting cycles, duplicates, missing deps, and output collisions."""

    def __init__(self, tasks: list[ProductionTask]) -> None:
        self.tasks: dict[str, ProductionTask] = {}
        self._order: list[str] = []
        for t in tasks:
            if t.task_id in self.tasks:
                raise ValidationError("DUPLICATE_TASK_ID", f"Duplicate task_id: '{t.task_id}'")
            self.tasks[t.task_id] = t
            self._order.append(t.task_id)
        self.topological_order = self.validate()

    def validate(self) -> list[str]:
        # 1. Missing dependency & duplicate output path checks
        claimed_outputs: dict[str, str] = {}
        for tid in self._order:
            t = self.tasks[tid]
            for dep in t.dependencies:
                if dep == tid:
                    raise ValidationError("DEPENDENCY_CYCLE", f"Task '{tid}' depends on itself")
                if dep not in self.tasks:
                    raise ValidationError("MISSING_DEPENDENCY", f"Task '{tid}' references missing dependency '{dep}'")
            for out in t.outputs:
                norm_out = out.replace("\\", "/")
                if norm_out in claimed_outputs:
                    raise ValidationError(
                        "INCONSISTENT_OUTPUT_DECLARATION",
                        f"Output '{norm_out}' declared by both '{claimed_outputs[norm_out]}' and '{tid}'",
                    )
                claimed_outputs[norm_out] = tid

        # 2. Cycle detection & deterministic Kahn topological sort
        in_deg: dict[str, int] = {tid: len(self.tasks[tid].dependencies) for tid in self._order}
        dependents: dict[str, list[str]] = {tid: [] for tid in self._order}
        for tid in self._order:
            for dep in self.tasks[tid].dependencies:
                dependents[dep].append(tid)

        queue = sorted(tid for tid, deg in in_deg.items() if deg == 0)
        topo: list[str] = []
        while queue:
            cur = queue.pop(0)
            topo.append(cur)
            for nxt in sorted(dependents[cur]):
                in_deg[nxt] -= 1
                if in_deg[nxt] == 0:
                    queue.append(nxt)
                    queue.sort()

        if len(topo) != len(self.tasks):
            remaining = sorted(set(self.tasks) - set(topo))
            raise ValidationError("DEPENDENCY_CYCLE", f"Task dependency cycle detected involving: {remaining}")
        return topo

    def to_dict(self) -> list[dict[str, Any]]:
        return [self.tasks[tid].to_dict() for tid in self.topological_order]


def build_segment_cache_descriptor(
    project: FilmProject,
    seg: RenderSegment,
    scene_fps: dict[str, tuple[str, dict[str, Any]]],
    *,
    renderer_settings: dict[str, Any],
    tool_versions: dict[str, str],
    effective_policy: PermissionPolicy,
    trust_context: str = "user_local",
    extra_code_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    asset_hashes: dict[str, str] = {}
    code_hashes: dict[str, str] = dict(extra_code_hashes or {})
    font_hashes: dict[str, str] = {}
    scene_summary: dict[str, Any] = {}

    for sid in seg.dependent_scene_ids:
        fp, dep = scene_fps[sid]
        scene_summary[sid] = {
            "fingerprint": fp,
            "timing": dep["timing"],
            "scene_config": dep["scene_config"],
            "audio_reactive_tracks": dep["audio_reactive_tracks"],
        }
        asset_hashes.update(dep["asset_hashes"])
        code_hashes.update(dep["code_hashes"])
        font_hashes.update(dep["font_hashes"])

    return {
        "node_kind": f"render_segment:{seg.segment_id}",
        "schema_version": project.schema_version,
        "source_asset_hashes": asset_hashes,
        "scene_config": {
            "frame_range": [seg.frame_start, seg.frame_end],
            "kind": seg.kind,
            "scenes": scene_summary,
            "global_creative_direction": project.creative_direction,
            "global_visual_effects": project.global_visual_effects,
        },
        "code_hashes": code_hashes,
        "font_hashes": font_hashes,
        "renderer_settings": renderer_settings,
        "tool_versions": dict(sorted(tool_versions.items())),
        "permission_scope": effective_policy.to_dict(),
        "trust_context": trust_context,
    }


def plan_production(
    project: FilmProject,
    workspace_root: Path,
    *,
    cache: LocalArtifactCache | None = None,
    tool_versions: dict[str, str] | None = None,
    caller_policy: PermissionPolicy | None = None,
    renderer_settings: dict[str, Any] | None = None,
    out_dir_rel: str = "out/runtime",
    extra_code_hashes: dict[str, str] | None = None,
    renderer_requires_full_context: bool = False,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Deterministically plan production tasks from a validated FilmProject without destructive side effects.

    Unavoidable read-only side effects: hashes referenced local assets/code files inside workspace_root
    and reads cache metadata (when cache is provided) to classify hits vs misses.
    """
    project.validate()
    tools = dict(sorted((tool_versions or {}).items()))
    eff_policy = intersect_permissions(caller_policy or PermissionPolicy(), project.permissions)
    r_settings = dict(renderer_settings or {
        "renderer": str(project.extensions.get("renderer", "remotion")),
        "width": project.delivery.width,
        "height": project.delivery.height,
        "fps": f"{project.delivery.fps.num}/{project.delivery.fps.den}",
        "color_space": project.delivery.color_space,
    })

    # 1. Check prerequisites (missing assets/code on disk)
    missing_prereqs: list[dict[str, str]] = []
    assets_needing_inspection: list[str] = []
    for a in project.assets:
        resolved = ensure_within_root(workspace_root, a.path)
        if not resolved.exists():
            missing_prereqs.append({"kind": "asset", "id": a.asset_id, "path": a.path})
        elif a.kind in ("video", "audio") and not a.untrusted_metadata:
            assets_needing_inspection.append(a.asset_id)
    for s in project.scenes:
        for cp in s.code_paths:
            resolved_cp = ensure_within_root(workspace_root, cp)
            if not resolved_cp.exists():
                missing_prereqs.append({"kind": "code", "id": s.scene_id, "path": cp})

    # 2. Compute scene video fingerprints, audio fingerprint, and approval statuses (if files exist)
    scene_fps: dict[str, tuple[str, dict[str, Any]]] = {}
    approval_statuses: dict[str, dict[str, Any]] = {}
    audio_fp: str | None = None
    incomplete_deps = bool(missing_prereqs)
    if not missing_prereqs:
        for s in project.scenes:
            scene_fps[s.scene_id] = compute_scene_fingerprint(project, s.scene_id, workspace_root, tools)
            approval_statuses[s.scene_id] = evaluate_approval_status(project, s.scene_id, workspace_root, tools)
        audio_fp, _ = compute_audio_fingerprint(project, workspace_root, tools)
        approval_statuses["master"] = evaluate_approval_status(project, "master", workspace_root, tools)

    # 3. Partition transition-bounded render segments
    seg_plan: RenderSegmentPlan = partition_render_segments(
        project,
        renderer_requires_full_context=renderer_requires_full_context,
        incomplete_dependency_info=incomplete_deps,
    )

    # 4. Build deterministic TaskGraph
    tasks: list[ProductionTask] = []
    val_task = ProductionTask(
        task_id="validate_project",
        task_type="validate_project",
        inputs={"project_id": project.project_id, "revision": project.revision},
        outputs=[],
        state="ready" if not missing_prereqs else "pending",
        notes="Validates schema, rational timing, asset existence, and permissions.",
    )
    tasks.append(val_task)

    inspect_task_ids: list[str] = []
    for aid in sorted(assets_needing_inspection):
        tid = f"inspect_{aid}"
        inspect_task_ids.append(tid)
        tasks.append(
            ProductionTask(
                task_id=tid,
                task_type="inspect_asset",
                inputs={"asset_id": aid},
                outputs=[],
                dependencies=["validate_project"],
                state="pending",
                notes="Allowlisted ffprobe inspection of unprobed media asset.",
            )
        )

    seg_task_ids: list[str] = []
    cached_segments: list[str] = []
    rerender_segments: list[str] = []
    for seg in seg_plan.segments:
        tid = f"render_{seg.segment_id}"
        seg_task_ids.append(tid)
        out_path = f"{out_dir_rel}/segments/{seg.segment_id}.mp4"
        desc: dict[str, Any] | None = None
        c_status = "miss"
        c_key: str | None = None
        if not incomplete_deps:
            desc = build_segment_cache_descriptor(
                project,
                seg,
                scene_fps,
                renderer_settings=r_settings,
                tool_versions=tools,
                effective_policy=eff_policy,
                extra_code_hashes=extra_code_hashes,
            )
            c_key, _ = build_cache_key(desc)
            if cache is not None:
                lk = cache.get(desc, required_trust="user_local")
                if lk.hit:
                    c_status = "hit_verified"
                    cached_segments.append(seg.segment_id)
                else:
                    c_status = f"miss:{lk.reason}"
                    rerender_segments.append(seg.segment_id)
            else:
                rerender_segments.append(seg.segment_id)
        else:
            c_status = "incomplete_dependencies"
            rerender_segments.append(seg.segment_id)

        tasks.append(
            ProductionTask(
                task_id=tid,
                task_type="render_segment" if seg_plan.can_segment else "render_full",
                inputs={
                    "segment_id": seg.segment_id,
                    "frame_range": [seg.frame_start, seg.frame_end],
                    "dependent_scenes": list(seg.dependent_scene_ids),
                    "cache_key": c_key,
                },
                outputs=[out_path],
                dependencies=["validate_project", *inspect_task_ids],
                resource_requirements={"concurrency": project.limits.max_concurrency, "timeout_s": project.limits.render_timeout_s},
                permission_requirements={"allow_network": False, "allow_paid_services": False},
                state="skipped" if c_status == "hit_verified" else "pending",
                cache_descriptor=desc,
                cache_status=c_status,
                notes="Reused from verified SHA-256 cache" if c_status == "hit_verified" else "Requires video rendering",
            )
        )

    audio_task_id: str | None = None
    has_audio = bool(project.global_audio_tracks) or any(s.audio_asset_ids for s in project.scenes)
    if has_audio:
        audio_task_id = "prepare_audio_master"
        tasks.append(
            ProductionTask(
                task_id=audio_task_id,
                task_type="mix_audio",
                inputs={"audio_fingerprint": audio_fp, "sample_rate": project.delivery.audio_sample_rate},
                outputs=[f"{out_dir_rel}/audio_master.wav"],
                dependencies=["validate_project", *inspect_task_ids],
                resource_requirements={"timeout_s": project.limits.default_timeout_s},
                state="pending",
                notes="Continuous sample-accurate audio bus decoupled from non-reactive video segments.",
            )
        )

    asm_deps = [*seg_task_ids, *([audio_task_id] if audio_task_id else [])]
    master_out = f"{out_dir_rel}/master.mp4"
    tasks.append(
        ProductionTask(
            task_id="assemble_master",
            task_type="assemble_mux",
            inputs={"segments": [s.segment_id for s in seg_plan.segments], "audio_fingerprint": audio_fp},
            outputs=[master_out],
            dependencies=asm_deps,
            resource_requirements={"timeout_s": project.limits.default_timeout_s},
            state="pending",
            notes="Lossless -c:v copy segment concat + single-pass continuous audio mux.",
        )
    )
    tasks.append(
        ProductionTask(
            task_id="qa_verify_master",
            task_type="qa_verify",
            inputs={"target": master_out},
            outputs=[f"{out_dir_rel}/qa_report.json"],
            dependencies=["assemble_master"],
            resource_requirements={"timeout_s": project.limits.default_timeout_s},
            state="pending",
            notes="Deterministic technical QA via verify_render.py (does not replace visual/human review).",
        )
    )

    graph = TaskGraph(tasks)
    plan_digest_payload = {
        "project_id": project.project_id,
        "revision": project.revision,
        "segments": seg_plan.to_dict(),
        "audio_fp": audio_fp,
        "tasks": graph.to_dict(),
    }
    plan_hash = hashlib.sha256(json.dumps(plan_digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

    return {
        "dry_run": dry_run,
        "plan_hash": plan_hash,
        "project_id": project.project_id,
        "revision": project.revision,
        "effective_permissions": eff_policy.to_dict(),
        "read_only_side_effects_note": "Read local project/asset/code bytes for SHA-256 fingerprinting and verified cache metadata; no media rendered, no network or paid calls.",
        "missing_prerequisites": missing_prereqs,
        "assets_needing_inspection": sorted(assets_needing_inspection),
        "approved_creative_direction": project.creative_memory.approved_visual_direction,
        "approval_statuses": approval_statuses,
        "segment_plan": seg_plan.to_dict(),
        "cached_segments": cached_segments,
        "rerender_segments": rerender_segments,
        "audio_fingerprint": audio_fp,
        "tasks": graph.to_dict(),
        "_graph": graph,
    }
