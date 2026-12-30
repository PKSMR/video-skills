"""FFmpegAssemblyAdapter for media-driven productions: strict duration checks, VFR->CFR,
color/HDR honesty, scaling/padding/cropping/rotation, transitions, overlays, and captions."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from .. import ValidationError
from ..executor import CancellationToken, TaskExecutionError
from ..media_utils import inspect_color_and_geometry, inspect_video_timing_vfr, probe_media_allowlisted
from ..schema import FilmProject, SceneSpec
from ..security import PermissionPolicy, ensure_within_root, run_subprocess_safe
from .base import RenderAdapter, RenderUnit, verify_rendered_video_artifact

SUPPORTED_XFADE_TRANSITIONS = frozenset({
    "fade",
    "dissolve",
    "wipeleft",
    "wiperight",
    "wipeup",
    "wipedown",
    "slideleft",
    "slideright",
    "smoothleft",
    "smoothright",
})


class FFmpegAssemblyAdapter(RenderAdapter):
    """Media-driven FFmpeg adapter with strict upfront source-duration, VFR, filter, and HDR checks."""

    name = "ffmpeg_assembly"

    def __init__(
        self,
        *,
        ffmpeg: str,
        ffprobe: str,
        intermediate_pix_fmt: str = "yuv420p",
    ) -> None:
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.intermediate_pix_fmt = intermediate_pix_fmt
        self._available_filters: set[str] | None = None

    def _query_filters(self) -> set[str]:
        if self._available_filters is None:
            r = run_subprocess_safe([self.ffmpeg, "-hide_banner", "-filters"], timeout_s=15.0)
            names: set[str] = set()
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    m = re.match(r"^\s*[TSC.]{2,4}\s+([A-Za-z0-9_]+)\s+[AVN|]+->[AVN|]+", line)
                    if m:
                        names.add(m.group(1))
            self._available_filters = names
        return self._available_filters

    def discover_capabilities(self) -> dict[str, Any]:
        filters = self._query_filters()
        r_ver = run_subprocess_safe([self.ffmpeg, "-version"], timeout_s=10.0)
        ver_line = r_ver.stdout.splitlines()[0].strip() if r_ver.returncode == 0 and r_ver.stdout else "unknown"
        return {
            "adapter": self.name,
            "available": bool(self.ffmpeg and self.ffprobe),
            "ffmpeg_version": ver_line,
            "filters": {
                "xfade": "xfade" in filters,
                "subtitles": "subtitles" in filters,
                "drawtext": "drawtext" in filters,
                "overlay": "overlay" in filters,
                "crop": "crop" in filters,
                "transpose": "transpose" in filters,
            },
            "supported_transitions": sorted(SUPPORTED_XFADE_TRANSITIONS),
            "intermediate_pix_fmt": self.intermediate_pix_fmt,
            "hdr_tone_mapping_supported": False,
        }

    def validate_inputs(self, project: FilmProject, workspace_root: Path) -> dict[str, Any]:
        """Validate every video/overlay/caption source BEFORE executing any render (Section 9, 10, 11).

        Explicitly rejects:
          - Trim + playback-rate span exceeding actual source duration (`SOURCE_DURATION_UNDERRUN`)
            unless `scene_config.allow_short_clip_pad` is explicitly True.
          - Missing video streams or invalid dimensions.
          - HDR / wide-gamut / >=10-bit inputs (`UNSUPPORTED_HDR_INPUT`) unless explicitly waived.
          - Missing subtitle/overlay files or unavailable FFmpeg filters (`UNAVAILABLE_FILTER`).
          - Incompatible transition overlaps (>= clip duration).
        """
        asset_by_id = {a.asset_id: a for a in project.assets}
        filters = self._query_filters()
        vfr_reports: dict[str, Any] = {}
        color_reports: dict[str, Any] = {}
        warnings: list[str] = []

        for sc in project.scenes:
            vid_aid = next((aid for aid in sc.asset_ids if aid in asset_by_id and asset_by_id[aid].kind == "video"), None)
            if vid_aid is None:
                raise ValidationError("MISSING_VIDEO_ASSET", f"Scene '{sc.scene_id}' has no video asset for ffmpeg_assembly.")
            src_p = ensure_within_root(workspace_root, asset_by_id[vid_aid].path)
            if not src_p.is_file():
                raise ValidationError("MISSING_ASSET_FILE", f"Video asset file missing: {src_p}")

            # Probe full metadata + VFR packet timing + colorimetry
            raw_probe = run_subprocess_safe(
                [self.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(src_p)],
                timeout_s=30.0,
            )
            if raw_probe.returncode != 0:
                raise ValidationError("CORRUPT_SOURCE_MEDIA", f"ffprobe failed on {src_p}: {raw_probe.stderr.strip()[:240]}")
            probe_data = json.loads(raw_probe.stdout)
            color = inspect_color_and_geometry(probe_data)
            if not color.get("has_video") or not (color.get("width") and color.get("height")):
                raise ValidationError("MISSING_VIDEO_STREAM", f"Source {src_p} has no valid video stream.")
            color_reports[vid_aid] = color

            if color.get("hdr_or_wide_gamut_detected") and not sc.scene_config.get("allow_unconverted_hdr_passthrough"):
                raise ValidationError(
                    "UNSUPPORTED_HDR_INPUT",
                    f"Asset '{vid_aid}' is HDR/wide-gamut/{color['bit_depth']}-bit ({color['color_primaries']}/{color['color_transfer']}); "
                    "SDR BT.709 pipeline does not perform automatic tone-mapping.",
                )

            vfr = inspect_video_timing_vfr(src_p, ffprobe=self.ffprobe, timeout_s=30.0)
            vfr_reports[vid_aid] = vfr
            if vfr["is_vfr"]:
                warnings.append(
                    f"Asset '{vid_aid}' is VFR (PTS spread {vfr['pts_delta_spread_s']}s); will normalize to CFR "
                    f"{project.delivery.fps.num}/{project.delivery.fps.den} via fps filter + -fps_mode cfr."
                )

            # Strict duration validation (never silently pad/freeze short clips)
            src_dur = vfr.get("stream_duration_s") or vfr.get("container_duration_s")
            required_end_s = float(sc.source_trim_before.seconds) + float(sc.duration.seconds) * float(sc.playback_rate)
            if src_dur is not None and required_end_s > src_dur + 0.02:
                if not sc.scene_config.get("allow_short_clip_pad"):
                    raise ValidationError(
                        "SOURCE_DURATION_UNDERRUN",
                        f"Scene '{sc.scene_id}' requires source span up to {required_end_s:.3f}s "
                        f"(trim={float(sc.source_trim_before.seconds):.3f}s + dur*rate={float(sc.duration.seconds) * float(sc.playback_rate):.3f}s), "
                        f"but '{vid_aid}' duration is only {src_dur:.3f}s.",
                    )

            # Transition overlap check
            if sc.transition_out_overlap.seconds > 0:
                if sc.transition_out_overlap.seconds >= sc.duration.seconds:
                    raise ValidationError("INVALID_TRANSITION_OVERLAP", f"Scene '{sc.scene_id}' transition overlap >= scene duration.")
                if "xfade" not in filters:
                    raise ValidationError("UNAVAILABLE_FILTER", f"FFmpeg build lacks 'xfade' filter required by scene '{sc.scene_id}'.")

            # Optional caption burn-in & overlay validation
            if sc.scene_config.get("burn_srt_asset_id"):
                srt_aid = sc.scene_config["burn_srt_asset_id"]
                if srt_aid not in asset_by_id:
                    raise ValidationError("MISSING_CAPTION_ASSET", f"Caption asset '{srt_aid}' not registered.")
                srt_p = ensure_within_root(workspace_root, asset_by_id[srt_aid].path)
                if not srt_p.is_file():
                    raise ValidationError("MISSING_CAPTION_FILE", f"Caption file missing: {srt_p}")
                if "subtitles" not in filters:
                    raise ValidationError("UNAVAILABLE_FILTER", "FFmpeg build lacks 'subtitles' filter (libass/stripped build).")

            if sc.scene_config.get("overlay_asset_id"):
                ov_aid = sc.scene_config["overlay_asset_id"]
                if ov_aid not in asset_by_id:
                    raise ValidationError("MISSING_OVERLAY_ASSET", f"Overlay asset '{ov_aid}' not registered.")
                ov_p = ensure_within_root(workspace_root, asset_by_id[ov_aid].path)
                if not ov_p.is_file():
                    raise ValidationError("MISSING_OVERLAY_FILE", f"Overlay file missing: {ov_p}")
                if "overlay" not in filters:
                    raise ValidationError("UNAVAILABLE_FILTER", "FFmpeg build lacks 'overlay' filter.")

        return {
            "valid": True,
            "vfr_reports": vfr_reports,
            "color_reports": color_reports,
            "warnings": warnings,
        }

    def fingerprint_dependencies(self, project: FilmProject, workspace_root: Path, **kwargs: Any) -> dict[str, str]:
        sig = json.dumps(
            {"adapter": self.name, "intermediate_pix_fmt": self.intermediate_pix_fmt},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return {"__ffmpeg_adapter_config__": hashlib.sha256(sig).hexdigest()}

    def _escape_subtitles_path(self, p: Path) -> str:
        s = p.resolve().as_posix()
        # Escape FFmpeg filtergraph metacharacters inside single-quoted subtitle path
        return s.replace("\\", "/").replace(":", "\\:").replace("'", "\\'").replace("[", "\\[").replace("]", "\\]").replace(",", "\\,").replace(";", "\\;")

    def _build_scene_vf(
        self,
        sc: SceneSpec,
        project: FilmProject,
        workspace_root: Path,
        asset_by_id: dict[str, Any],
        *,
        local_offset_s: float = 0.0,
    ) -> list[str]:
        vf: list[str] = [f"setpts=(PTS-STARTPTS)/{float(sc.playback_rate):.6f}"]
        rot = int(sc.scene_config.get("rotate_deg") or 0) % 360
        if rot == 90:
            vf.append("transpose=1")
        elif rot == 180:
            vf.append("transpose=1,transpose=1")
        elif rot == 270:
            vf.append("transpose=2")

        crop = sc.scene_config.get("crop")
        if isinstance(crop, dict):
            vf.append(f"crop={int(crop['w'])}:{int(crop['h'])}:{int(crop.get('x', 0))}:{int(crop.get('y', 0))}")

        w, h = project.delivery.width, project.delivery.height
        vf.extend([
            f"scale={w}:{h}:force_original_aspect_ratio=decrease",
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
            "setsar=1",
            f"fps={project.delivery.fps.num}/{project.delivery.fps.den}",
        ])
        if sc.scene_config.get("burn_srt_asset_id"):
            srt_p = ensure_within_root(workspace_root, asset_by_id[sc.scene_config["burn_srt_asset_id"]].path)
            escaped = self._escape_subtitles_path(srt_p)
            sub_opt = f"subtitles='{escaped}'"
            style_str = project.extensions.get("global_caption_style") or sc.scene_config.get("caption_force_style")
            if isinstance(style_str, str) and style_str.strip():
                safe_style = style_str.replace("'", "\\'")
                sub_opt += f":force_style='{safe_style}'"
            if local_offset_s > 1e-6:
                # Preserve exact scene-local SRT cue alignment across transition-bounded segment seeks!
                vf.append(f"setpts=PTS+{local_offset_s:.6f}/TB")
                vf.append(sub_opt)
                vf.append(f"setpts=PTS-{local_offset_s:.6f}/TB")
            else:
                vf.append(sub_opt)
        return vf

    def _render_single_atomic_span(
        self,
        project: FilmProject,
        frame_start: int,
        frame_end: int,
        dep_sids: tuple[str, ...],
        out_p: Path,
        *,
        workspace_root: Path,
        policy: PermissionPolicy,
        cancel_token: CancellationToken | None,
        crf: int,
        telemetry: dict[str, Any],
    ) -> None:
        scene_by_id = {s.scene_id: s for s in project.scenes}
        asset_by_id = {a.asset_id: a for a in project.assets}
        tl = {e["scene_id"]: e for e in project.validate()["scenes"]}
        fps_f = project.delivery.fps.num / project.delivery.fps.den
        frame_count = frame_end - frame_start
        seg_dur_s = frame_count / fps_f
        part_p = out_p.with_suffix(".part.mp4")

        if len(dep_sids) == 1:
            sc = scene_by_id[dep_sids[0]]
            vid_aid = next(aid for aid in sc.asset_ids if asset_by_id[aid].kind == "video")
            src_p = ensure_within_root(workspace_root, asset_by_id[vid_aid].path)
            local_offset_s = (frame_start - int(tl[sc.scene_id]["start_frame"])) / fps_f
            src_start_s = float(sc.source_trim_before.seconds) + local_offset_s * float(sc.playback_rate)
            src_read_s = seg_dur_s * float(sc.playback_rate) + 0.05
            vf_parts = self._build_scene_vf(sc, project, workspace_root, asset_by_id, local_offset_s=local_offset_s)

            ov_aid = sc.scene_config.get("overlay_asset_id")
            if ov_aid:
                ov_p = ensure_within_root(workspace_root, asset_by_id[ov_aid].path)
                ov_x = int(sc.scene_config.get("overlay_x", 0))
                ov_y = int(sc.scene_config.get("overlay_y", 0))
                ov_mode = "eof_action=repeat" if asset_by_id[ov_aid].kind == "image" else "shortest=1"
                fc = f"[0:v]{','.join(vf_parts)}[base];[base][1:v]overlay={ov_x}:{ov_y}:{ov_mode}[vout]"
                cmd = [
                    self.ffmpeg, "-y", "-hide_banner",
                    "-ss", f"{src_start_s:.6f}", "-t", f"{src_read_s:.6f}", "-i", str(src_p),
                    "-i", str(ov_p),
                    "-filter_complex", fc, "-map", "[vout]",
                    "-fps_mode", "cfr", "-an",
                    "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", self.intermediate_pix_fmt,
                    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-frames:v", str(frame_count),
                    str(part_p),
                ]
            else:
                cmd = [
                    self.ffmpeg, "-y", "-hide_banner",
                    "-ss", f"{src_start_s:.6f}", "-t", f"{src_read_s:.6f}", "-i", str(src_p),
                    "-vf", ",".join(vf_parts),
                    "-fps_mode", "cfr", "-an",
                    "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", self.intermediate_pix_fmt,
                    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-frames:v", str(frame_count),
                    str(part_p),
                ]
        elif len(dep_sids) == 2:
            # Overlapping transition between exactly two adjacent scenes via xfade
            sa, sb = scene_by_id[dep_sids[0]], scene_by_id[dep_sids[1]]
            va = ensure_within_root(workspace_root, asset_by_id[next(aid for aid in sa.asset_ids if asset_by_id[aid].kind == "video")].path)
            vb = ensure_within_root(workspace_root, asset_by_id[next(aid for aid in sb.asset_ids if asset_by_id[aid].kind == "video")].path)
            local_off_a = (frame_start - int(tl[sa.scene_id]["start_frame"])) / fps_f
            off_a = float(sa.source_trim_before.seconds) + local_off_a * float(sa.playback_rate)
            off_b = float(sb.source_trim_before.seconds)
            xfade_name = sa.transition_kind if sa.transition_kind in SUPPORTED_XFADE_TRANSITIONS else (
                "wipeleft" if "wipe" in sa.transition_kind else "fade"
            )
            vf_a = ",".join(self._build_scene_vf(sa, project, workspace_root, asset_by_id, local_offset_s=local_off_a))
            vf_b = ",".join(self._build_scene_vf(sb, project, workspace_root, asset_by_id, local_offset_s=0.0))
            fc = (
                f"[0:v]{vf_a},format={self.intermediate_pix_fmt}[v0];"
                f"[1:v]{vf_b},format={self.intermediate_pix_fmt}[v1];"
                f"[v0][v1]xfade=transition={xfade_name}:duration={seg_dur_s:.6f}:offset=0[vout]"
            )
            cmd = [
                self.ffmpeg, "-y", "-hide_banner",
                "-ss", f"{off_a:.6f}", "-t", f"{seg_dur_s * float(sa.playback_rate) + 0.1:.6f}", "-i", str(va),
                "-ss", f"{off_b:.6f}", "-t", f"{seg_dur_s * float(sb.playback_rate) + 0.1:.6f}", "-i", str(vb),
                "-filter_complex", fc, "-map", "[vout]",
                "-fps_mode", "cfr", "-an",
                "-c:v", "libx264", "-crf", str(crf), "-pix_fmt", self.intermediate_pix_fmt,
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-frames:v", str(frame_count),
                str(part_p),
            ]
        else:
            raise ValidationError(
                "UNSUPPORTED_COUPLED_SEGMENT",
                f"FFmpegAssemblyAdapter supports 1-scene spans and 2-scene xfade transitions only; got {len(dep_sids)} coupled scenes {dep_sids}.",
            )

        r = run_subprocess_safe(
            cmd,
            timeout_s=project.limits.render_timeout_s,
            policy=policy,
            cleanup_paths=[part_p],
            cancel_token=cancel_token,
            telemetry_out=telemetry,
        )
        if r.returncode != 0:
            raise TaskExecutionError("deterministic_permanent", f"FFmpeg assembly failed (rc={r.returncode}): {r.stderr.strip()[-400:]}")
        os.replace(part_p, out_p)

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
        out_p = ensure_within_root(workspace_root, out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        telemetry: dict[str, Any] = {}
        t0 = time.perf_counter()
        self._render_single_atomic_span(
            project,
            unit.frame_start,
            unit.frame_end,
            unit.dependent_scene_ids,
            out_p,
            workspace_root=workspace_root,
            policy=policy,
            cancel_token=cancel_token,
            crf=crf,
            telemetry=telemetry,
        )
        wall_s = time.perf_counter() - t0
        fps_f = project.delivery.fps.num / project.delivery.fps.den
        verified = self.verify_artifact(
            out_p,
            expected_frames=unit.frame_count,
            expected_width=project.delivery.width,
            expected_height=project.delivery.height,
            expected_duration_s=unit.frame_count / fps_f,
        )
        return {
            "adapter": self.name,
            "unit_id": unit.unit_id,
            "half_open_range": [unit.frame_start, unit.frame_end],
            "wall_s": round(wall_s, 3),
            "telemetry": telemetry,
            "artifact": verified,
        }

    def verify_artifact(
        self,
        output_path: Path,
        *,
        expected_frames: int,
        expected_width: int,
        expected_height: int,
        expected_duration_s: float | None = None,
    ) -> dict[str, Any]:
        return verify_rendered_video_artifact(
            output_path,
            ffprobe=self.ffprobe,
            expected_frames=expected_frames,
            expected_width=expected_width,
            expected_height=expected_height,
            expected_duration_s=expected_duration_s,
        )
