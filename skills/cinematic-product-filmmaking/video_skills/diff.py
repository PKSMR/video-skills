"""Production impact analysis (diff) explaining exact selective vs full-render consequences of a revision."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .cache import LocalArtifactCache
from .dag import build_segment_cache_descriptor, intersect_permissions
from .schema import FilmProject
from .security import PermissionPolicy
from .segments import partition_render_segments
from .state import compute_audio_fingerprint, compute_scene_fingerprint, evaluate_approval_status


def compute_production_diff(
    baseline: FilmProject,
    proposed: FilmProject,
    workspace_root: Path,
    *,
    cache: LocalArtifactCache | None = None,
    tool_versions: dict[str, str] | None = None,
    caller_policy: PermissionPolicy | None = None,
    renderer_settings: dict[str, Any] | None = None,
    extra_code_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Compare baseline vs proposed FilmProject and explain exact downstream rerender/remux/QA impact."""
    baseline.validate()
    proposed.validate()
    tools = dict(sorted((tool_versions or {}).items()))
    eff_policy = intersect_permissions(caller_policy or PermissionPolicy(), proposed.permissions)
    r_settings = dict(renderer_settings or {
        "renderer": str(proposed.extensions.get("renderer", "remotion")),
        "width": proposed.delivery.width,
        "height": proposed.delivery.height,
        "fps": f"{proposed.delivery.fps.num}/{proposed.delivery.fps.den}",
        "color_space": proposed.delivery.color_space,
    })

    # 1. Detect changed inputs
    changed_inputs: list[str] = []
    if baseline.delivery.to_dict() != proposed.delivery.to_dict():
        changed_inputs.append("delivery_spec")
    if baseline.creative_direction != proposed.creative_direction:
        changed_inputs.append("global_creative_direction")
    if baseline.global_visual_effects != proposed.global_visual_effects:
        changed_inputs.append("global_visual_effects")

    base_assets = {a.asset_id: a.to_dict() for a in baseline.assets}
    prop_assets = {a.asset_id: a.to_dict() for a in proposed.assets}
    for aid in sorted(set(base_assets) | set(prop_assets)):
        if base_assets.get(aid) != prop_assets.get(aid):
            changed_inputs.append(f"asset:{aid}")

    base_tracks = {t.track_id: t.to_dict() for t in baseline.global_audio_tracks}
    prop_tracks = {t.track_id: t.to_dict() for t in proposed.global_audio_tracks}
    affected_audio_tracks: list[str] = []
    for tid in sorted(set(base_tracks) | set(prop_tracks)):
        if base_tracks.get(tid) != prop_tracks.get(tid):
            affected_audio_tracks.append(tid)
            changed_inputs.append(f"global_audio_track:{tid}")

    # 2. Scene video fingerprints (excludes non-reactive global audio tracks)
    base_scene_fps: dict[str, str] = {}
    for s in baseline.scenes:
        try:
            base_scene_fps[s.scene_id] = compute_scene_fingerprint(baseline, s.scene_id, workspace_root, tools)[0]
        except Exception:
            base_scene_fps[s.scene_id] = "unavailable"

    prop_scene_fps: dict[str, tuple[str, dict[str, Any]]] = {
        s.scene_id: compute_scene_fingerprint(proposed, s.scene_id, workspace_root, tools)
        for s in proposed.scenes
    }

    base_order = [s.scene_id for s in baseline.scenes]
    prop_order = [s.scene_id for s in proposed.scenes]
    order_changed = base_order != prop_order
    if order_changed:
        changed_inputs.append("scene_order_or_membership")

    affected_scenes: list[str] = []
    unaffected_scenes: list[str] = []
    for s in proposed.scenes:
        sid = s.scene_id
        if base_scene_fps.get(sid) != prop_scene_fps[sid][0]:
            affected_scenes.append(sid)
            changed_inputs.append(f"scene:{sid}")
        else:
            unaffected_scenes.append(sid)

    # 3. Audio fingerprint delta (use recorded asset hashes for baseline snapshot vs live disk for proposed)
    base_audio_asset_map = {a.asset_id: a.sha256 for a in baseline.assets}
    base_audio_snapshot = {
        "sample_rate": baseline.delivery.audio_sample_rate,
        "global_tracks": [
            {**t.to_dict(), "asset_sha256": base_audio_asset_map.get(t.asset_id)}
            for t in baseline.global_audio_tracks
        ],
        "scene_local_audio": {
            s.scene_id: {aid: base_audio_asset_map.get(aid) for aid in sorted(set(s.audio_asset_ids))}
            for s in baseline.scenes if s.audio_asset_ids
        },
    }
    prop_audio_fp, prop_audio_inputs = compute_audio_fingerprint(proposed, workspace_root, tools)
    prop_audio_snapshot = {
        "sample_rate": proposed.delivery.audio_sample_rate,
        "global_tracks": [
            {**t.to_dict(), "asset_sha256": next((g["asset_sha256"] for g in prop_audio_inputs["global_audio_tracks"] if g["track_id"] == t.track_id), None)}
            for t in proposed.global_audio_tracks
        ],
        "scene_local_audio": prop_audio_inputs["scene_local_audio"],
    }
    audio_changed = base_audio_snapshot != prop_audio_snapshot

    # 4. Approvals & segment impact
    approval_statuses = {
        s.scene_id: evaluate_approval_status(proposed, s.scene_id, workspace_root, tools)
        for s in proposed.scenes
    }
    approval_statuses["master"] = evaluate_approval_status(proposed, "master", workspace_root, tools)
    stale_approvals = [k for k, v in approval_statuses.items() if v["status"].startswith("stale")]

    seg_plan = partition_render_segments(proposed)
    affected_segments: list[str] = []
    reusable_segments: list[str] = []
    affected_set = set(affected_scenes)

    for seg in seg_plan.segments:
        desc = build_segment_cache_descriptor(
            proposed,
            seg,
            prop_scene_fps,
            renderer_settings=r_settings,
            tool_versions=tools,
            effective_policy=eff_policy,
            extra_code_hashes=extra_code_hashes,
        )
        cache_hit = False
        if cache is not None:
            lk = cache.get(desc, required_trust="user_local")
            cache_hit = lk.hit
        if (set(seg.dependent_scene_ids) & affected_set) or order_changed or not seg_plan.can_segment or (cache is not None and not cache_hit):
            affected_segments.append(seg.segment_id)
        else:
            reusable_segments.append(seg.segment_id)

    requires_full_render = (not seg_plan.can_segment) or (len(affected_segments) == len(seg_plan.segments) and len(seg_plan.segments) > 0)
    full_render_reasons: list[str] = []
    if not seg_plan.can_segment and seg_plan.fallback_reason:
        full_render_reasons.append(f"Conservative full-render fallback: {seg_plan.fallback_reason}")
    if baseline.creative_direction != proposed.creative_direction:
        full_render_reasons.append("Global creative_direction changed (affects every scene's visual styling).")
    if baseline.delivery.to_dict() != proposed.delivery.to_dict():
        full_render_reasons.append("Output delivery spec changed (resolution, FPS, or color space).")
    if order_changed:
        full_render_reasons.append("Scene membership or ordering changed.")

    audio_only_revision = (len(affected_scenes) == 0 and not order_changed and audio_changed and not full_render_reasons)
    required_rerenders = [] if audio_only_revision and len(affected_segments) == 0 else affected_segments
    required_remux = bool(required_rerenders) or audio_changed
    required_qa = ["verify_render_technical_qa"] if required_remux else []
    if required_rerenders:
        required_qa.append("visual_still_and_transition_boundary_inspection")

    rerender_frames = sum(seg.frame_count for seg in seg_plan.segments if seg.segment_id in required_rerenders)
    total_frames = seg_plan.total_frames

    return {
        "baseline_revision": baseline.revision,
        "proposed_revision": proposed.revision,
        "changed_inputs": sorted(set(changed_inputs)),
        "affected_scenes": affected_scenes,
        "unaffected_scenes": unaffected_scenes,
        "affected_render_segments": affected_segments,
        "reusable_artifacts": reusable_segments,
        "affected_audio_tracks": affected_audio_tracks,
        "audio_only_revision": audio_only_revision,
        "stale_approvals": stale_approvals,
        "requires_full_render": requires_full_render,
        "full_render_explanation": full_render_reasons if requires_full_render else ["Selective revision eligible: unaffected segments can be reused."],
        "required_rerenders": required_rerenders,
        "required_remux": required_remux,
        "required_quality_checks": required_qa,
        "frame_work_estimate": {
            "kind": "deterministic_frame_count_estimate_not_measured_wall_time",
            "total_frames": total_frames,
            "frames_to_rerender": rerender_frames,
            "frames_reusable": total_frames - rerender_frames,
            "estimated_frame_reduction_pct": round((1.0 - (rerender_frames / total_frames)) * 100.0, 2) if total_frames else 0.0,
        },
        "segment_plan": seg_plan.to_dict(),
    }
