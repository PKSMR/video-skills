"""Transition-bounded, dependency-aware render segment planner.

Promotes the WP01.5 VERNIER experiment into a conservative, exact-rational core planner:
  - Never assumes logical SceneSpec boundaries are safe render boundaries.
  - Accounts for overlapping transitions (dissolves, wipes, optical shutters), shared scene
    elements, global visual/temporal effects, motion blur / frame-history dependencies, source
    trims & playback rates, and renderer-specific frame context.
  - Conservatively falls back to a full-timeline single segment [0, total_frames) whenever
    cross-boundary temporal effects or incomplete dependency metadata prevent safe segmentation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import ValidationError
from .schema import FilmProject
from .timing import compute_scene_timeline_layout

FULL_TIMELINE_TEMPORAL_FLAGS = frozenset({
    "full_timeline_history",
    "incomplete_dependencies",
    "global_temporal_feedback",
})

BOUNDARY_COUPLING_TEMPORAL_FLAGS = frozenset({
    "frame_history",
    "motion_blur_cross_boundary",
    "optical_flow_trail",
    "temporal_echo",
})


@dataclass(frozen=True)
class RenderSegment:
    """Contiguous half-open output frame range [frame_start, frame_end) with exact scene deps."""

    segment_id: str
    frame_start: int
    frame_end: int  # exclusive
    dependent_scene_ids: tuple[str, ...]
    kind: str  # "scene_interior" | "transition_overlap" | "coupled_group" | "full_timeline_fallback"
    transition_kinds: tuple[str, ...] = ()
    coupling_reasons: tuple[str, ...] = ()

    @property
    def frame_count(self) -> int:
        return self.frame_end - self.frame_start

    @property
    def remotion_frames_arg(self) -> str:
        return f"{self.frame_start}-{self.frame_end - 1}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "segment_id": self.segment_id,
            "frame_start": self.frame_start,
            "frame_end": self.frame_end,
            "frame_count": self.frame_count,
            "remotion_frames_arg": self.remotion_frames_arg,
            "dependent_scene_ids": list(self.dependent_scene_ids),
            "kind": self.kind,
            "transition_kinds": list(self.transition_kinds),
            "coupling_reasons": list(self.coupling_reasons),
        }


@dataclass(frozen=True)
class RenderSegmentPlan:
    """Deterministic partition of [0, total_frames) into safe render segments."""

    total_frames: int
    can_segment: bool
    fallback_reason: str | None
    segments: tuple[RenderSegment, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_frames": self.total_frames,
            "can_segment": self.can_segment,
            "fallback_reason": self.fallback_reason,
            "segment_count": len(self.segments),
            "segments": [s.to_dict() for s in self.segments],
        }


def _check_full_render_fallback(
    project: FilmProject,
    *,
    renderer_requires_full_context: bool,
    incomplete_dependency_info: bool,
) -> str | None:
    if renderer_requires_full_context:
        return "renderer_requires_full_frame_context"
    if incomplete_dependency_info:
        return "incomplete_dependency_information"
    for idx, eff in enumerate(project.global_visual_effects):
        if not isinstance(eff, dict):
            return f"malformed_global_visual_effect:{idx}"
        eff_id = str(eff.get("effect_id") or f"effect_{idx}")
        if eff.get("crosses_boundaries") is True or int(eff.get("temporal_window_frames") or 0) > 0:
            return f"global_temporal_effect:{eff_id}"
        if eff.get("temporal_dependent") is True:
            return f"global_temporal_effect:{eff_id}"
    for s in project.scenes:
        for td in s.temporal_dependencies:
            if td in FULL_TIMELINE_TEMPORAL_FLAGS:
                return f"scene_full_timeline_dependency:{s.scene_id}:{td}"
    return None


def partition_render_segments(
    project: FilmProject,
    *,
    renderer_requires_full_context: bool = False,
    incomplete_dependency_info: bool = False,
    coalesce_dirty_scene_ids: set[str] | frozenset[str] | None = None,
) -> RenderSegmentPlan:
    """Partition a validated FilmProject into exact, transition-safe half-open render segments.

    Algorithm:
      1. Validate timeline layout using exact RationalTime arithmetic.
      2. Conservatively fall back to a single full-timeline segment if global temporal effects,
         renderer frame-history constraints, or incomplete dependency info prevent safe splitting.
      3. Partition [0, total_frames) at exact scene start/end boundaries so every frame interval
         knows the exact set of active scenes (pure interiors vs overlapping transition windows).
      4. Merge any adjacent spans coupled by shared_elements or boundary-crossing temporal
         dependencies (e.g., frame_history, motion_blur_cross_boundary).
      5. Optionally coalesce contiguous dirty spans (e.g., transition_in + scene_02 + transition_out
         into one contiguous [180, 435) render call) when coalesce_dirty_scene_ids is provided.
    """
    if not project.scenes:
        raise ValidationError("EMPTY_TIMELINE", "Cannot partition render segments for a project with zero scenes.")

    layout, _total_dur, total_frames = compute_scene_timeline_layout(
        [(s.scene_id, s.duration, s.transition_out_overlap) for s in project.scenes],
        project.delivery.fps,
    )
    all_scene_ids = tuple(s.scene_id for s in project.scenes)
    scene_by_id = {s.scene_id: s for s in project.scenes}

    fallback = _check_full_render_fallback(
        project,
        renderer_requires_full_context=renderer_requires_full_context,
        incomplete_dependency_info=incomplete_dependency_info,
    )
    if fallback is not None or len(project.scenes) == 1:
        seg = RenderSegment(
            segment_id="seg_full_timeline",
            frame_start=0,
            frame_end=total_frames,
            dependent_scene_ids=all_scene_ids,
            kind="full_timeline_fallback" if fallback else "scene_interior",
            coupling_reasons=(fallback,) if fallback else (),
        )
        return RenderSegmentPlan(
            total_frames=total_frames,
            can_segment=(fallback is None),
            fallback_reason=fallback,
            segments=(seg,),
        )

    # Collect exact scene frame intervals [start_f, end_f)
    scene_ranges: list[tuple[str, int, int, str]] = []
    cut_points: set[int] = {0, total_frames}
    for entry in layout:
        sid = str(entry["scene_id"])
        sf = int(entry["start_frame"])
        ef = int(entry["end_frame"])
        scene_ranges.append((sid, sf, ef, scene_by_id[sid].transition_kind))
        cut_points.add(sf)
        cut_points.add(ef)

    sorted_cuts = sorted(c for c in cut_points if 0 <= c <= total_frames)

    # Build atomic non-overlapping half-open spans [a, b) with exact active scenes
    raw_spans: list[dict[str, Any]] = []
    for a, b in zip(sorted_cuts, sorted_cuts[1:]):
        if b <= a:
            continue
        active = tuple(sid for sid, sf, ef, _tk in scene_ranges if sf <= a and b <= ef)
        if not active:
            raise ValidationError("TIMELINE_GAP", f"Unexpected uncovered frame interval [{a}, {b})")
        trans_kinds = tuple(
            scene_by_id[sid].transition_kind
            for sid in active[:-1]
            if scene_by_id[sid].transition_kind != "cut"
        ) if len(active) > 1 else ()
        raw_spans.append({
            "start": a,
            "end": b,
            "scenes": active,
            "kind": "transition_overlap" if len(active) > 1 else "scene_interior",
            "trans": trans_kinds,
            "reasons": [],
        })

    # Determine coupled scene pairs via shared_elements or boundary-crossing temporal_dependencies
    coupled_pairs: set[tuple[str, str]] = set()
    for i in range(len(project.scenes) - 1):
        sa, sb = project.scenes[i], project.scenes[i + 1]
        shared = set(sa.shared_elements) & set(sb.shared_elements)
        temp_cross = (set(sa.temporal_dependencies) | set(sb.temporal_dependencies)) & BOUNDARY_COUPLING_TEMPORAL_FLAGS
        if shared or temp_cross:
            coupled_pairs.add((sa.scene_id, sb.scene_id))

    def _spans_coupled(sp1: dict[str, Any], sp2: dict[str, Any]) -> str | None:
        s1_set = set(sp1["scenes"])
        s2_set = set(sp2["scenes"])
        for a_id, b_id in coupled_pairs:
            if (a_id in s1_set and b_id in s2_set) or (b_id in s1_set and a_id in s2_set):
                return f"coupled_scenes:{a_id}+{b_id}"
        return None

    # Merge spans coupled by shared elements or cross-boundary temporal dependencies
    merged: list[dict[str, Any]] = []
    for sp in raw_spans:
        if merged:
            reason = _spans_coupled(merged[-1], sp)
            if reason is not None:
                prev = merged[-1]
                prev["end"] = sp["end"]
                prev["scenes"] = tuple(dict.fromkeys((*prev["scenes"], *sp["scenes"])))
                prev["kind"] = "coupled_group"
                prev["trans"] = tuple(dict.fromkeys((*prev["trans"], *sp["trans"])))
                if reason not in prev["reasons"]:
                    prev["reasons"].append(reason)
                continue
        merged.append(sp)

    # Optional coalescing of contiguous dirty spans (e.g. trans_in + dirty_scene + trans_out -> 1 render call)
    if coalesce_dirty_scene_ids is not None:
        dirty = set(coalesce_dirty_scene_ids)
        coalesced: list[dict[str, Any]] = []
        for sp in merged:
            sp_dirty = bool(set(sp["scenes"]) & dirty)
            if coalesced and sp_dirty and coalesced[-1].get("_dirty"):
                prev = coalesced[-1]
                prev["end"] = sp["end"]
                prev["scenes"] = tuple(dict.fromkeys((*prev["scenes"], *sp["scenes"])))
                prev["kind"] = "coupled_group"
                prev["trans"] = tuple(dict.fromkeys((*prev["trans"], *sp["trans"])))
                prev["reasons"] = list(dict.fromkeys((*prev["reasons"], *sp["reasons"], "coalesced_dirty_window")))
                continue
            sp["_dirty"] = sp_dirty
            coalesced.append(sp)
        merged = coalesced

    # Assign stable, deterministic segment IDs
    segments: list[RenderSegment] = []
    for idx, sp in enumerate(merged):
        seg_id = f"seg_{idx:02d}_{sp['start']}_{sp['end']}"
        segments.append(
            RenderSegment(
                segment_id=seg_id,
                frame_start=sp["start"],
                frame_end=sp["end"],
                dependent_scene_ids=sp["scenes"],
                kind=sp["kind"],
                transition_kinds=tuple(sp["trans"]),
                coupling_reasons=tuple(sp["reasons"]),
            )
        )

    can_seg = len(segments) > 1
    return RenderSegmentPlan(
        total_frames=total_frames,
        can_segment=can_seg,
        fallback_reason=None if can_seg else "all_scenes_coupled_into_single_segment",
        segments=tuple(segments),
    )
