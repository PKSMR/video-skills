"""Minimal RenderAdapter contract, explicit frame-range mapping, and F-023 dirty-span coalescing."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from .. import ValidationError
from ..cache import build_cache_key
from ..dag import build_segment_cache_descriptor
from ..executor import CancellationToken
from ..media_utils import count_video_packets_fallback
from ..schema import FilmProject
from ..security import PermissionPolicy, run_subprocess_safe
from ..segments import RenderSegment


def half_open_to_remotion_inclusive(frame_start: int, frame_end: int) -> tuple[int, int]:
    """Convert a canonical half-open frame span [frame_start, frame_end) to Remotion's inclusive [start, end].

    Remotion's CLI `--frames=A-B` and `@remotion/renderer` `frameRange: [A, B]` render frames
    A, A+1, ..., B inclusively (B - A + 1 frames total). Canonical RenderSegments use half-open
    intervals [frame_start, frame_end) (frame_end - frame_start frames total).
    """
    if not (isinstance(frame_start, int) and isinstance(frame_end, int)):
        raise ValidationError("INVALID_FRAME_RANGE", f"Frame bounds must be ints, got ({frame_start!r}, {frame_end!r})")
    if frame_start < 0 or frame_end <= frame_start:
        raise ValidationError(
            "INVALID_FRAME_RANGE",
            f"Half-open frame interval [{frame_start}, {frame_end}) must satisfy 0 <= start < end.",
        )
    return frame_start, frame_end - 1


@dataclass(frozen=True)
class RenderUnit:
    """Executable contiguous render unit: either a cached atomic segment or a (possibly coalesced) dirty span."""

    unit_id: str
    frame_start: int
    frame_end: int  # exclusive
    atomic_segment_ids: tuple[str, ...]
    dependent_scene_ids: tuple[str, ...]
    is_cached: bool
    is_coalesced: bool
    output_rel: str
    cache_descriptor: dict[str, Any] | None = None
    coupling_reasons: tuple[str, ...] = ()

    @property
    def frame_count(self) -> int:
        return self.frame_end - self.frame_start

    @property
    def remotion_inclusive_range(self) -> tuple[int, int]:
        return half_open_to_remotion_inclusive(self.frame_start, self.frame_end)

    @property
    def remotion_frames_arg(self) -> str:
        s, e = self.remotion_inclusive_range
        return f"{s}-{e}"

    def to_dict(self) -> dict[str, Any]:
        inc_s, inc_e = self.remotion_inclusive_range
        c_key = build_cache_key(self.cache_descriptor)[0] if self.cache_descriptor else None
        return {
            "unit_id": self.unit_id,
            "frame_start": self.frame_start,
            "frame_end": self.frame_end,
            "frame_count": self.frame_count,
            "remotion_inclusive_range": [inc_s, inc_e],
            "remotion_frames_arg": self.remotion_frames_arg,
            "atomic_segment_ids": list(self.atomic_segment_ids),
            "dependent_scene_ids": list(self.dependent_scene_ids),
            "is_cached": self.is_cached,
            "is_coalesced": self.is_coalesced,
            "output_rel": self.output_rel,
            "cache_key": c_key,
            "coupling_reasons": list(self.coupling_reasons),
        }


def coalesce_dirty_render_units(
    project: FilmProject,
    segments: tuple[RenderSegment, ...],
    atomic_descriptors: dict[str, dict[str, Any]],
    cached_segment_ids: set[str],
    scene_fps: dict[str, tuple[str, dict[str, Any]]],
    *,
    out_dir_rel: str,
    tool_versions: dict[str, str],
    effective_policy: PermissionPolicy,
    renderer_settings: dict[str, Any],
    extra_code_hashes: dict[str, str] | None = None,
    allow_coalesce: bool = True,
) -> list[RenderUnit]:
    """Coalesce adjacent dirty atomic RenderSegments into single contiguous RenderUnits (F-023).

    Guarantees:
      - Clean (cached) atomic segments remain untouched and are reused directly without re-encoding.
      - Contiguous dirty segments (s[i].frame_end == s[i+1].frame_start) are merged into ONE
        contiguous renderer invocation [s0.frame_start, sk.frame_end) when allow_coalesce=True.
      - No compressed H.264 stream-copy splitting is ever performed mid-GOP; the coalesced span
        is concatenated directly alongside clean cached segments at exact GOP-aligned boundaries.
      - Cache descriptor for any coalesced unit binds ALL dependent scenes, exact frame range,
        assets, code, fonts, renderer settings, tool versions, permission scope, and trust context.
    """
    units: list[RenderUnit] = []
    i = 0
    n = len(segments)
    while i < n:
        seg = segments[i]
        is_hit = seg.segment_id in cached_segment_ids
        if is_hit or not allow_coalesce:
            units.append(
                RenderUnit(
                    unit_id=seg.segment_id,
                    frame_start=seg.frame_start,
                    frame_end=seg.frame_end,
                    atomic_segment_ids=(seg.segment_id,),
                    dependent_scene_ids=seg.dependent_scene_ids,
                    is_cached=is_hit,
                    is_coalesced=False,
                    output_rel=f"{out_dir_rel}/segments/{seg.segment_id}.mp4",
                    cache_descriptor=atomic_descriptors.get(seg.segment_id),
                    coupling_reasons=seg.coupling_reasons,
                )
            )
            i += 1
            continue

        # Gather maximal contiguous run of dirty segments
        run: list[RenderSegment] = [seg]
        j = i + 1
        while j < n:
            nxt = segments[j]
            if nxt.segment_id in cached_segment_ids:
                break
            if nxt.frame_start != run[-1].frame_end:
                break
            run.append(nxt)
            j += 1

        if len(run) == 1:
            units.append(
                RenderUnit(
                    unit_id=seg.segment_id,
                    frame_start=seg.frame_start,
                    frame_end=seg.frame_end,
                    atomic_segment_ids=(seg.segment_id,),
                    dependent_scene_ids=seg.dependent_scene_ids,
                    is_cached=False,
                    is_coalesced=False,
                    output_rel=f"{out_dir_rel}/segments/{seg.segment_id}.mp4",
                    cache_descriptor=atomic_descriptors.get(seg.segment_id),
                    coupling_reasons=seg.coupling_reasons,
                )
            )
        else:
            f_start = run[0].frame_start
            f_end = run[-1].frame_end
            merged_scenes = tuple(dict.fromkeys(sid for r in run for sid in r.dependent_scene_ids))
            merged_reasons = tuple(
                dict.fromkeys((*tuple(rc for r in run for rc in r.coupling_reasons), "f023_coalesced_dirty_span"))
            )
            unit_id = f"coalesced_{f_start}_{f_end}"
            synthetic_seg = RenderSegment(
                segment_id=unit_id,
                frame_start=f_start,
                frame_end=f_end,
                dependent_scene_ids=merged_scenes,
                kind="coupled_group",
                transition_kinds=tuple(dict.fromkeys(tk for r in run for tk in r.transition_kinds)),
                coupling_reasons=merged_reasons,
            )
            desc = build_segment_cache_descriptor(
                project,
                synthetic_seg,
                scene_fps,
                renderer_settings=renderer_settings,
                tool_versions=tool_versions,
                effective_policy=effective_policy,
                extra_code_hashes=extra_code_hashes,
            )
            units.append(
                RenderUnit(
                    unit_id=unit_id,
                    frame_start=f_start,
                    frame_end=f_end,
                    atomic_segment_ids=tuple(r.segment_id for r in run),
                    dependent_scene_ids=merged_scenes,
                    is_cached=False,
                    is_coalesced=True,
                    output_rel=f"{out_dir_rel}/segments/{unit_id}.mp4",
                    cache_descriptor=desc,
                    coupling_reasons=merged_reasons,
                )
            )
        i = j

    return units


def verify_rendered_video_artifact(
    output_path: Path,
    *,
    ffprobe: str,
    expected_frames: int | None = None,
    expected_width: int | None = None,
    expected_height: int | None = None,
    expected_duration_s: float | None = None,
    duration_tolerance_s: float = 0.08,
    timeout_s: float = 30.0,
) -> dict[str, Any]:
    """Bounded media-structure validation for rendered segments & masters (Section 2D / 5)."""
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise ValidationError("EMPTY_MEDIA_ARTIFACT", f"Rendered artifact missing or empty: {output_path}")
    r = run_subprocess_safe(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(output_path)],
        timeout_s=timeout_s,
    )
    if r.returncode != 0:
        raise ValidationError("CORRUPT_MEDIA_ARTIFACT", f"ffprobe failed on {output_path}: {r.stderr.strip()[:240]}")
    try:
        data = json.loads(r.stdout)
    except json.JSONDecodeError as exc:
        raise ValidationError("CORRUPT_MEDIA_ARTIFACT", f"ffprobe returned invalid JSON for {output_path}") from exc

    v = next((s for s in (data.get("streams") or []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ValidationError("MISSING_VIDEO_STREAM", f"Artifact {output_path} has no video stream.")

    w = int(v.get("width") or 0)
    h = int(v.get("height") or 0)
    nb_raw = v.get("nb_frames")
    nb_frames = int(nb_raw) if (nb_raw is not None and str(nb_raw).isdigit()) else count_video_packets_fallback(ffprobe, output_path, timeout_s=timeout_s)
    dur_raw = v.get("duration") or (data.get("format") or {}).get("duration")
    dur_s = float(dur_raw) if dur_raw not in (None, "N/A") else None

    if expected_width is not None and w != expected_width:
        raise ValidationError("ARTIFACT_WIDTH_MISMATCH", f"Expected width {expected_width}, got {w} in {output_path}")
    if expected_height is not None and h != expected_height:
        raise ValidationError("ARTIFACT_HEIGHT_MISMATCH", f"Expected height {expected_height}, got {h} in {output_path}")
    if expected_frames is not None:
        if nb_frames is None or nb_frames != expected_frames:
            raise ValidationError("ARTIFACT_FRAME_COUNT_MISMATCH", f"Expected {expected_frames} frames, got {nb_frames} in {output_path}")
    if expected_duration_s is not None:
        if dur_s is None or abs(dur_s - expected_duration_s) > duration_tolerance_s:
            raise ValidationError(
                "ARTIFACT_DURATION_MISMATCH",
                f"Expected duration {expected_duration_s:.4f}s ± {duration_tolerance_s}s, got {dur_s} in {output_path}",
            )

    return {
        "valid": True,
        "codec": v.get("codec_name"),
        "width": w,
        "height": h,
        "pix_fmt": v.get("pix_fmt"),
        "nb_frames": nb_frames,
        "duration_s": round(dur_s, 6) if dur_s is not None else None,
        "bytes": output_path.stat().st_size,
    }


class RenderAdapter(ABC):
    """Minimal renderer-independent adapter interface for Remotion and FFmpeg backends."""

    name: str = "abstract"

    @abstractmethod
    def discover_capabilities(self) -> dict[str, Any]:
        """Report backend availability, binary versions, and supported features without side effects."""

    @abstractmethod
    def validate_inputs(self, project: FilmProject, workspace_root: Path) -> dict[str, Any]:
        """Validate renderer-specific prerequisites and media compatibility before launching work."""

    @abstractmethod
    def fingerprint_dependencies(self, project: FilmProject, workspace_root: Path, **kwargs: Any) -> dict[str, str]:
        """Return deterministic dependency fingerprints (e.g. bundle hash, filter/tool versions)."""

    @abstractmethod
    def render_frame_range(
        self,
        project: FilmProject,
        unit: RenderUnit,
        out_path: Path,
        *,
        workspace_root: Path,
        policy: PermissionPolicy,
        cancel_token: CancellationToken | None = None,
        crf: int = 16,
        concurrency: int = 2,
    ) -> dict[str, Any]:
        """Render a single half-open RenderUnit [frame_start, frame_end) atomically into out_path."""

    @abstractmethod
    def verify_artifact(
        self,
        output_path: Path,
        *,
        expected_frames: int,
        expected_width: int,
        expected_height: int,
        expected_duration_s: float | None = None,
    ) -> dict[str, Any]:
        """Verify structural media integrity, dimensions, frame count, and duration."""
