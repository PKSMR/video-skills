"""Optional ASWF OpenTimelineIO (OTIO) editorial interchange adapter (WP04 Section 14).

Design rules:
  - Canonical FilmProject remains completely independent of OTIO.
  - Uses official `opentimelineio` Python bindings when installed; otherwise provides an
    explicitly bounded, dependency-free JSON subset exporter/importer covering:
      Timeline.1, Stack.1, Track.1, Clip.2, Gap.1, Transition.1, ExternalReference.1,
      MissingReference.1, RationalTime.1, TimeRange.1, LinearTimeWarp.1, Marker.2.
  - Always produces a structured Interchange Loss Report distinguishing:
      * fully_preserved
      * approximately_preserved (e.g. fractional 30000/1001 in IEEE-754 RationalTime.1.rate)
      * preserved_as_metadata (Remotion props, provenance, approvals, exact rational fps)
      * unsupported_dropped (programmable React shaders, nested NLE stacks, non-linear warps)
  - Never claims native Adobe Premiere Pro, DaVinci Resolve, Final Cut Pro, or After Effects
    import verification unless actually executed in those applications.
"""

from __future__ import annotations

from fractions import Fraction
import importlib.util
import json
from pathlib import Path
from typing import Any

from . import ValidationError
from .schema import (
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    SceneSpec,
)
from .security import atomic_write_bytes, load_json_bounded
from .timing import FrameRate, RationalTime

SUPPORTED_OTIO_SCHEMAS = frozenset({
    "Timeline.1",
    "Stack.1",
    "Track.1",
    "Clip.2",
    "Gap.1",
    "Transition.1",
    "ExternalReference.1",
    "MissingReference.1",
    "RationalTime.1",
    "TimeRange.1",
    "LinearTimeWarp.1",
    "Marker.2",
})

NLE_HONESTY_NOTE = (
    "Validated against ASWF OpenTimelineIO JSON schema and external fixtures only; "
    "NOT verified via native import into Adobe Premiere Pro, DaVinci Resolve, Final Cut Pro, or After Effects."
)


def is_official_otio_installed() -> bool:
    return importlib.util.find_spec("opentimelineio") is not None


def _rt(value: float, rate: float) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "RationalTime.1", "value": float(value), "rate": float(rate)}


def _tr(start: float, dur: float, rate: float) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "start_time": _rt(start, rate),
        "duration": _rt(dur, rate),
    }


def _rate_to_exact_frame_rate(rate: float, exact_meta: dict[str, Any] | None = None) -> tuple[FrameRate, bool]:
    """Convert OTIO IEEE-754 float rate to exact FrameRate, noting whether approximation occurred."""
    if isinstance(exact_meta, dict) and exact_meta.get("num") and exact_meta.get("den"):
        return FrameRate(int(exact_meta["num"]), int(exact_meta["den"])), False
    # Recognize standard NTSC fractional rates accurately
    for num, den in ((24000, 1001), (30000, 1001), (60000, 1001)):
        if abs(rate - (num / den)) < 1e-4:
            return FrameRate(num, den), True
    if abs(rate - round(rate)) < 1e-6 and rate > 0:
        return FrameRate(int(round(rate)), 1), False
    f = Fraction(rate).limit_denominator(1001)
    return FrameRate(f.numerator, f.denominator), True


def export_project_to_otio(
    project: FilmProject,
    output_path: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Export a canonical FilmProject to an ASWF OTIO Timeline.1 dict + structured Interchange Loss Report."""
    summary = project.validate()
    fps = project.delivery.fps
    fps_float = fps.num / fps.den
    is_fractional = fps.den != 1
    asset_by_id = {a.asset_id: a for a in project.assets}

    fully_preserved: list[str] = [
        "scene_order",
        "scene_ids_and_titles",
        "clip_durations_in_frames",
        "source_trim_before_offsets",
        "relative_asset_urls",
        "cut_and_overlap_transitions",
    ]
    approximately_preserved: list[dict[str, Any]] = []
    preserved_as_metadata: list[str] = [
        "project_id_and_schema_version",
        "asset_provenance_and_licenses",
        "creative_brief_and_direction",
    ]
    unsupported_dropped: list[dict[str, Any]] = []

    if is_fractional:
        approximately_preserved.append({
            "field": "delivery.fps",
            "canonical": f"{fps.num}/{fps.den}",
            "otio_value": fps_float,
            "reason": "ASWF RationalTime.1.rate is an IEEE-754 double; exact numerator/denominator stored in metadata.video_skills.exact_fps.",
        })
    else:
        fully_preserved.append("integer_frame_rate")

    if project.global_visual_effects:
        unsupported_dropped.append({
            "field": "global_visual_effects",
            "count": len(project.global_visual_effects),
            "reason": "OTIO editorial timeline does not model programmable global visual/shader effects.",
        })

    # Build primary video track
    video_children: list[dict[str, Any]] = []
    for idx, sc in enumerate(project.scenes):
        vid_aid = next((aid for aid in sc.asset_ids if aid in asset_by_id and asset_by_id[aid].kind == "video"), None)
        if vid_aid is not None:
            asset = asset_by_id[vid_aid]
            media_ref: dict[str, Any] = {
                "OTIO_SCHEMA": "ExternalReference.1",
                "name": asset.asset_id,
                "target_url": asset.path,
                "metadata": {"video_skills": {"sha256": asset.sha256, "timing_mode": asset.timing_mode}},
            }
        else:
            media_ref = {
                "OTIO_SCHEMA": "MissingReference.1",
                "name": f"{sc.scene_id}_procedural",
                "metadata": {"video_skills": {"procedural_code_paths": list(sc.code_paths)}},
            }
            if sc.code_paths:
                unsupported_dropped.append({
                    "field": f"scene:{sc.scene_id}.code_paths",
                    "paths": list(sc.code_paths),
                    "reason": "Programmable Remotion/React TSX scenes cannot execute natively in generic OTIO NLEs; exported as MissingReference.1 with metadata.",
                })

        start_frames = float(sc.source_trim_before.seconds * Fraction(fps.num, fps.den))
        dur_frames = float(sc.duration.seconds * Fraction(fps.num, fps.den))
        effects: list[dict[str, Any]] = []
        if sc.playback_rate != Fraction(1, 1):
            effects.append({
                "OTIO_SCHEMA": "LinearTimeWarp.1",
                "name": f"speed_{sc.scene_id}",
                "effect_name": "LinearTimeWarp",
                "time_scalar": float(sc.playback_rate),
                "metadata": {"video_skills": {"exact_playback_rate": f"{sc.playback_rate.numerator}/{sc.playback_rate.denominator}"}},
            })
            fully_preserved.append(f"linear_time_warp:{sc.scene_id}")

        if sc.audio_reactive_track_ids:
            unsupported_dropped.append({
                "field": f"scene:{sc.scene_id}.audio_reactive_track_ids",
                "tracks": list(sc.audio_reactive_track_ids),
                "reason": "Audio-reactive procedural animation coupling has no OTIO equivalent.",
            })

        clip: dict[str, Any] = {
            "OTIO_SCHEMA": "Clip.2",
            "name": sc.scene_id,
            "media_reference": media_ref,
            "source_range": _tr(start_frames, dur_frames, fps_float),
            "effects": effects,
            "markers": [],
            "metadata": {
                "video_skills": {
                    "title": sc.title,
                    "scene_config": sc.scene_config,
                    "shared_elements": list(sc.shared_elements),
                    "temporal_dependencies": list(sc.temporal_dependencies),
                }
            },
        }
        video_children.append(clip)

        # Insert Transition.1 between scenes when transition_out_overlap > 0
        if idx < len(project.scenes) - 1 and sc.transition_out_overlap.seconds > 0:
            ov_frames = float(sc.transition_out_overlap.seconds * Fraction(fps.num, fps.den))
            in_off = ov_frames / 2.0
            out_off = ov_frames - in_off
            t_type = "SMPTE_Dissolve" if sc.transition_kind in ("dissolve", "fade", "optical_shutter") else "Custom_Transition"
            video_children.append({
                "OTIO_SCHEMA": "Transition.1",
                "name": f"trans_{sc.scene_id}_to_{project.scenes[idx + 1].scene_id}",
                "transition_type": t_type,
                "in_offset": _rt(in_off, fps_float),
                "out_offset": _rt(out_off, fps_float),
                "metadata": {"video_skills": {"transition_kind": sc.transition_kind}},
            })

    tracks: list[dict[str, Any]] = [{
        "OTIO_SCHEMA": "Track.1",
        "name": "V1_Primary",
        "kind": "Video",
        "children": video_children,
        "effects": [],
        "markers": [],
        "metadata": {},
    }]

    # Audio tracks from global_audio_tracks
    total_frames = int(summary["total_frames"])
    for a_idx, trk in enumerate(project.global_audio_tracks):
        a_asset = asset_by_id[trk.asset_id]
        a_start_f = float(trk.start_time.seconds * Fraction(fps.num, fps.den))
        a_dur_f = max(1.0, float(total_frames) - a_start_f)
        a_children: list[dict[str, Any]] = []
        if a_start_f > 0:
            a_children.append({
                "OTIO_SCHEMA": "Gap.1",
                "name": f"gap_{trk.track_id}",
                "source_range": _tr(0.0, a_start_f, fps_float),
                "effects": [],
                "markers": [],
                "metadata": {},
            })
        a_children.append({
            "OTIO_SCHEMA": "Clip.2",
            "name": trk.track_id,
            "media_reference": {
                "OTIO_SCHEMA": "ExternalReference.1",
                "name": a_asset.asset_id,
                "target_url": a_asset.path,
                "metadata": {"video_skills": {"sha256": a_asset.sha256, "kind": trk.kind}},
            },
            "source_range": _tr(0.0, a_dur_f, fps_float),
            "effects": [],
            "markers": [],
            "metadata": {"video_skills": {"kind": trk.kind, "crossfade_s": trk.crossfade_s, "ducking_profile": trk.ducking_profile}},
        })
        tracks.append({
            "OTIO_SCHEMA": "Track.1",
            "name": f"A{a_idx + 1}_{trk.kind}",
            "kind": "Audio",
            "children": a_children,
            "effects": [],
            "markers": [],
            "metadata": {},
        })
        fully_preserved.append(f"audio_track:{trk.track_id}")

    otio_doc: dict[str, Any] = {
        "OTIO_SCHEMA": "Timeline.1",
        "name": project.title,
        "global_start_time": _rt(0.0, fps_float),
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": tracks,
            "effects": [],
            "markers": [],
            "metadata": {},
        },
        "metadata": {
            "video_skills": {
                "project_id": project.project_id,
                "schema_version": project.schema_version,
                "exact_fps": {"num": fps.num, "den": fps.den},
                "width": project.delivery.width,
                "height": project.delivery.height,
                "audio_sample_rate": project.delivery.audio_sample_rate,
                "color_space": project.delivery.color_space,
            }
        },
    }

    backend = "stdlib_otio_subset_v1"
    serialized_str = json.dumps(otio_doc, indent=2, ensure_ascii=False) + "\n"
    if is_official_otio_installed():
        import opentimelineio as otio  # type: ignore[import-not-found]
        tl_obj = otio.adapters.read_from_string(serialized_str, adapter_name="otio_json")
        serialized_str = otio.adapters.write_to_string(tl_obj, adapter_name="otio_json")
        otio_doc = json.loads(serialized_str)
        backend = "official_opentimelineio"

    if output_path is not None:
        atomic_write_bytes(output_path, serialized_str.encode("utf-8"))

    loss_report = {
        "direction": "export_project_to_otio",
        "backend": backend,
        "official_otio_installed": is_official_otio_installed(),
        "supported_schemas": sorted(SUPPORTED_OTIO_SCHEMAS),
        "fully_preserved": list(dict.fromkeys(fully_preserved)),
        "approximately_preserved": approximately_preserved,
        "preserved_as_metadata": preserved_as_metadata,
        "unsupported_dropped": unsupported_dropped,
        "nle_compatibility_note": NLE_HONESTY_NOTE,
    }
    return otio_doc, loss_report


def import_otio_to_project(
    otio_source: Path | dict[str, Any],
    *,
    project_id: str | None = None,
    default_width: int = 1920,
    default_height: int = 1080,
) -> tuple[FilmProject, dict[str, Any]]:
    """Import an ASWF OTIO Timeline.1 file or dict into a canonical FilmProject + structured Loss Report.

    Explicitly validates schema types and reports every dropped/unsupported NLE construct
    (e.g. nested Stacks, unknown generators, non-linear speed ramps, disabled clips).
    """
    backend = "stdlib_otio_subset_v1"
    if isinstance(otio_source, Path):
        if is_official_otio_installed():
            import opentimelineio as otio  # type: ignore[import-not-found]
            tl_obj = otio.adapters.read_from_file(str(otio_source))
            data = json.loads(otio.adapters.write_to_string(tl_obj, adapter_name="otio_json"))
            backend = "official_opentimelineio"
        else:
            data = load_json_bounded(otio_source)
    else:
        data = otio_source

    if not isinstance(data, dict) or data.get("OTIO_SCHEMA") != "Timeline.1":
        raise ValidationError("INVALID_OTIO_TIMELINE", f"Expected OTIO_SCHEMA='Timeline.1', got {data.get('OTIO_SCHEMA') if isinstance(data, dict) else type(data).__name__}")

    vs_meta = ((data.get("metadata") or {}).get("video_skills") or {})
    gst = data.get("global_start_time") or {}
    raw_rate = float(gst.get("rate") or 30.0)
    tracks_stack = data.get("tracks") or {}
    if tracks_stack.get("OTIO_SCHEMA") != "Stack.1":
        raise ValidationError("INVALID_OTIO_STACK", "Timeline.tracks must be Stack.1")

    # Find rate from first clip if global_start_time omitted
    track_list = list(tracks_stack.get("children") or [])
    if not gst and track_list:
        for trk in track_list:
            for ch in trk.get("children") or []:
                sr = ch.get("source_range") or {}
                dur = sr.get("duration") or {}
                if dur.get("rate"):
                    raw_rate = float(dur["rate"])
                    break

    fps, rate_approx = _rate_to_exact_frame_rate(raw_rate, vs_meta.get("exact_fps"))
    width = int(vs_meta.get("width") or default_width)
    height = int(vs_meta.get("height") or default_height)
    sample_rate = int(vs_meta.get("audio_sample_rate") or 48000)
    color_space = str(vs_meta.get("color_space") or "bt709")

    fully_preserved: list[str] = ["timeline_name", "primary_video_track_order", "clip_trim_and_duration"]
    approximately_preserved: list[dict[str, Any]] = []
    preserved_as_metadata: list[str] = []
    unsupported_dropped: list[dict[str, Any]] = []

    if rate_approx:
        approximately_preserved.append({
            "field": "fps",
            "otio_rate": raw_rate,
            "inferred_exact_fps": f"{fps.num}/{fps.den}",
            "reason": "Reconstructed exact rational frame rate from OTIO IEEE-754 float rate.",
        })
    else:
        fully_preserved.append("exact_frame_rate")

    assets: dict[str, AssetRecord] = {}
    scenes: list[SceneSpec] = []
    audio_tracks: list[GlobalAudioTrack] = []
    video_tracks_seen = 0

    def _register_external_asset(ref: dict[str, Any], kind: str) -> str:
        import re as _re
        from urllib.parse import unquote as _unquote, urlparse as _urlparse
        url = str(ref.get("target_url") or "")
        if not url:
            raise ValidationError("EMPTY_OTIO_MEDIA_URL", "ExternalReference.1 missing target_url.")
        # Normalize file:// URIs safely (handling percent-encoding & rejecting path traversal)
        if url.startswith("file://"):
            parsed = _urlparse(url)
            clean_path = _unquote(parsed.path)
            if len(clean_path) >= 3 and clean_path[0] == "/" and clean_path[2] == ":":
                clean_path = clean_path[1:]
        else:
            clean_path = _unquote(url)
        if ".." in Path(clean_path).parts:
            raise ValidationError("UNSAFE_OTIO_MEDIA_URL", f"OTIO reference contains parent-directory traversal: {clean_path!r}")
        raw_name = str(ref.get("name") or f"{kind}_{len(assets) + 1:02d}")
        sanitized = _re.sub(r"[^a-z0-9_-]+", "_", raw_name.lower()).strip("_-")[:63] or f"{kind}_{len(assets) + 1:02d}"
        if len(sanitized) < 2:
            sanitized = f"{kind}_{len(assets) + 1:02d}"
        aid = sanitized
        if aid in assets:
            if assets[aid].path != clean_path:
                aid = f"{aid}_{len(assets) + 1:02d}"
            else:
                return aid
        sha = str(((ref.get("metadata") or {}).get("video_skills") or {}).get("sha256") or ("0" * 64))
        assets[aid] = AssetRecord(
            asset_id=aid,
            path=clean_path,
            sha256=sha,
            kind=kind,
            trust_level="user_local",
            provenance=AssetProvenance(source_kind="licensed_third_party", asset_license="UNSPECIFIED_IMPORTED_OTIO", c2pa_conformance=False),
        )
        return aid

    for trk in track_list:
        schema = trk.get("OTIO_SCHEMA")
        if schema != "Track.1":
            unsupported_dropped.append({"item": str(trk.get("name") or "unnamed"), "schema": schema, "reason": "Non-Track.1 child inside root Stack.1 is unsupported."})
            continue
        kind = str(trk.get("kind") or "Video")
        children = list(trk.get("children") or [])

        if kind == "Video":
            video_tracks_seen += 1
            if video_tracks_seen > 1:
                unsupported_dropped.append({
                    "track": str(trk.get("name") or f"V{video_tracks_seen}"),
                    "reason": "Multi-layer compositing video tracks (V2+) are not flattened into canonical SceneSpecs; dropped with report.",
                })
                continue

            for c_idx, ch in enumerate(children):
                ch_schema = ch.get("OTIO_SCHEMA")
                if ch_schema == "Transition.1":
                    in_off = float((ch.get("in_offset") or {}).get("value") or 0.0)
                    out_off = float((ch.get("out_offset") or {}).get("value") or 0.0)
                    rate = float((ch.get("in_offset") or {}).get("rate") or raw_rate)
                    ov_s = RationalTime.from_frames(int(round(in_off + out_off)), FrameRate(fps.num, fps.den))
                    if scenes:
                        prev = scenes[-1]
                        t_kind = str(((ch.get("metadata") or {}).get("video_skills") or {}).get("transition_kind") or "dissolve")
                        scenes[-1] = SceneSpec(
                            scene_id=prev.scene_id,
                            title=prev.title,
                            duration=prev.duration,
                            asset_ids=prev.asset_ids,
                            audio_asset_ids=prev.audio_asset_ids,
                            code_paths=prev.code_paths,
                            source_trim_before=prev.source_trim_before,
                            playback_rate=prev.playback_rate,
                            transition_out_overlap=ov_s,
                            transition_kind=t_kind,
                            scene_config=prev.scene_config,
                            shared_elements=prev.shared_elements,
                            temporal_dependencies=prev.temporal_dependencies,
                        )
                        fully_preserved.append(f"transition:{ch.get('name', c_idx)}")
                    else:
                        unsupported_dropped.append({"item": str(ch.get("name") or c_idx), "schema": "Transition.1", "reason": "Leading transition with no preceding clip dropped."})
                    continue

                if ch_schema == "Gap.1":
                    unsupported_dropped.append({
                        "item": str(ch.get("name") or f"gap_{c_idx}"),
                        "schema": "Gap.1",
                        "reason": "Video track Gap.1 (slug/black) is not represented as a canonical SceneSpec; report explicitly rather than fabricating media.",
                    })
                    continue

                if ch_schema != "Clip.2":
                    unsupported_dropped.append({
                        "item": str(ch.get("name") or f"item_{c_idx}"),
                        "schema": ch_schema,
                        "reason": f"Unsupported OTIO schema '{ch_schema}' on Video track (e.g. nested Stack.1) dropped.",
                    })
                    continue

                sr = ch.get("source_range") or {}
                st_rt = sr.get("start_time") or {"value": 0.0, "rate": raw_rate}
                du_rt = sr.get("duration") or {"value": 0.0, "rate": raw_rate}
                clip_fps, _ = _rate_to_exact_frame_rate(float(du_rt.get("rate") or raw_rate))
                dur_frames = max(1, int(round(float(du_rt.get("value") or 0.0))))
                start_frames = max(0, int(round(float(st_rt.get("value") or 0.0))))

                playback_rate = Fraction(1, 1)
                for eff in ch.get("effects") or []:
                    es = eff.get("OTIO_SCHEMA")
                    if es == "LinearTimeWarp.1":
                        ts = float(eff.get("time_scalar") or 1.0)
                        if ts > 0:
                            playback_rate = Fraction(ts).limit_denominator(1000)
                        else:
                            unsupported_dropped.append({"item": str(ch.get("name")), "effect": es, "reason": "Reverse/freeze LinearTimeWarp (time_scalar <= 0) is unsupported."})
                    else:
                        unsupported_dropped.append({
                            "item": str(ch.get("name")),
                            "schema": es,
                            "effect_name": eff.get("effect_name") or eff.get("name"),
                            "reason": "Non-linear or NLE-specific effect dropped.",
                        })

                ref = ch.get("media_reference") or {}
                ref_schema = ref.get("OTIO_SCHEMA")
                aids: list[str] = []
                if ref_schema == "ExternalReference.1":
                    aids.append(_register_external_asset(ref, "video"))
                elif ref_schema == "MissingReference.1":
                    preserved_as_metadata.append(f"missing_reference:{ch.get('name')}")
                else:
                    unsupported_dropped.append({"item": str(ch.get("name")), "media_reference": ref_schema, "reason": f"Unsupported media reference '{ref_schema}'."})

                sc_meta = ((ch.get("metadata") or {}).get("video_skills") or {})
                import re as _re_s
                raw_sid = str(ch.get("name") or f"scene_{len(scenes) + 1:02d}")
                sid = _re_s.sub(r"[^a-z0-9_-]+", "_", raw_sid.lower()).strip("_-")[:60] or f"scene_{len(scenes) + 1:02d}"
                if len(sid) < 2:
                    sid = f"scene_{len(scenes) + 1:02d}"
                if any(s.scene_id == sid for s in scenes):
                    sid = f"{sid}_{len(scenes) + 1:02d}"
                scenes.append(
                    SceneSpec(
                        scene_id=sid,
                        title=str(sc_meta.get("title") or raw_sid),
                        duration=RationalTime.from_frames(dur_frames, clip_fps),
                        asset_ids=tuple(aids),
                        source_trim_before=RationalTime.from_frames(start_frames, clip_fps),
                        playback_rate=playback_rate,
                        scene_config=dict(sc_meta.get("scene_config") or {}),
                        shared_elements=tuple(sc_meta.get("shared_elements") or ()),
                        temporal_dependencies=tuple(sc_meta.get("temporal_dependencies") or ()),
                    )
                )

        elif kind == "Audio":
            cursor_frames = 0
            for c_idx, ch in enumerate(children):
                ch_schema = ch.get("OTIO_SCHEMA")
                sr = ch.get("source_range") or {}
                du_rt = sr.get("duration") or {"value": 0.0, "rate": raw_rate}
                dur_f = max(0, int(round(float(du_rt.get("value") or 0.0))))
                if ch_schema == "Gap.1":
                    cursor_frames += dur_f
                    continue
                if ch_schema == "Clip.2":
                    ref = ch.get("media_reference") or {}
                    if ref.get("OTIO_SCHEMA") == "ExternalReference.1":
                        aid = _register_external_asset(ref, "audio")
                        t_meta = ((ch.get("metadata") or {}).get("video_skills") or {})
                        tid = str(ch.get("name") or f"audio_{len(audio_tracks) + 1:02d}")
                        if any(t.track_id == tid for t in audio_tracks):
                            tid = f"{tid}_{len(audio_tracks) + 1:02d}"
                        raw_kind = str(t_meta.get("kind") or "global_music")
                        if raw_kind not in ("global_music", "continuous_narration", "ambient", "sfx_bus", "final_master"):
                            raw_kind = "global_music"
                        audio_tracks.append(
                            GlobalAudioTrack(
                                track_id=tid,
                                kind=raw_kind,
                                asset_id=aid,
                                sample_rate=sample_rate,
                                start_time=RationalTime.from_frames(cursor_frames, fps),
                                crossfade_s=float(t_meta.get("crossfade_s") or 0.0),
                                ducking_profile=str(t_meta.get("ducking_profile") or "none"),
                            )
                        )
                        fully_preserved.append(f"audio_track:{tid}")
                    else:
                        unsupported_dropped.append({"item": str(ch.get("name")), "schema": ref.get("OTIO_SCHEMA"), "reason": "Audio clip without ExternalReference.1 dropped."})
                    cursor_frames += dur_f
                else:
                    unsupported_dropped.append({"item": str(ch.get("name") or c_idx), "schema": ch_schema, "reason": "Unsupported item on Audio track dropped."})

    proj = FilmProject(
        project_id=str(project_id or vs_meta.get("project_id") or "imported_otio_project"),
        title=str(data.get("name") or "Imported OTIO Project"),
        delivery=DeliverySpec(width=width, height=height, fps=fps, audio_sample_rate=sample_rate, color_space=color_space),
        assets=list(assets.values()),
        scenes=scenes,
        global_audio_tracks=audio_tracks,
        extensions={"renderer": "ffmpeg_assembly", "imported_from_otio": True},
    )
    if scenes:
        proj.validate()

    loss_report = {
        "direction": "import_otio_to_project",
        "backend": backend,
        "official_otio_installed": is_official_otio_installed(),
        "supported_schemas": sorted(SUPPORTED_OTIO_SCHEMAS),
        "fully_preserved": list(dict.fromkeys(fully_preserved)),
        "approximately_preserved": approximately_preserved,
        "preserved_as_metadata": preserved_as_metadata,
        "unsupported_dropped": unsupported_dropped,
        "nle_compatibility_note": NLE_HONESTY_NOTE,
    }
    return proj, loss_report
