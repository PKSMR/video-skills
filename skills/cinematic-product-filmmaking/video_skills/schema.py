"""Minimal canonical FilmProject v2 schema, strict validator, and migration hook.

Kept strictly independent from editorial interchange formats (such as OpenTimelineIO) and
optional rendering engines. Avoids speculative entities without concrete vertical-slice use cases.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import math
import re
from typing import Any

from . import SCHEMA_VERSION, ValidationError
from .security import PermissionPolicy, ResourceLimits, TRUST_ORDER
from .timing import FrameRate, RationalTime, compute_scene_timeline_layout, to_fraction

STABLE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")

SUPPORTED_SCHEMA_VERSIONS = frozenset({"2.0"})
VALID_ASSET_KINDS = frozenset({"video", "audio", "image", "font", "caption", "code", "other"})
VALID_PROVENANCE_SOURCES = frozenset({"original", "recorded", "licensed_third_party", "procedural", "synthetic_ai"})
VALID_DATA_STATUS = frozenset({"real", "historical", "synthetic", "conceptual", "not_applicable"})
VALID_CLAIM_STATUS = frozenset({"approved", "pending", "forbidden"})
VALID_REVIEWER_KINDS = frozenset({"human", "test_fixture_synthetic"})
VALID_APPROVAL_ORIGINS = frozenset({
    "unverified_imported_claim",
    "local_unverified_acknowledgment",
    "test_fixture_synthetic",
    "independently_verified_external",
    "repair_generated",
})
VALID_FIT_MODES = frozenset({"cover", "contain", "fill"})
VALID_GLOBAL_AUDIO_KINDS = frozenset({
    "global_music",
    "continuous_narration",
    "dialogue",
    "ambient",
    "foley",
    "sfx",
    "sfx_bus",
    "music_bus",
    "ambience_bus",
    "final_master",
})


def validate_stable_id(val: Any, field_name: str) -> str:
    if not isinstance(val, str) or not STABLE_ID_RE.match(val):
        raise ValidationError(
            "INVALID_ID",
            f"{field_name} must match {STABLE_ID_RE.pattern!r}, got {val!r}",
        )
    return val


def validate_sha256(val: Any, field_name: str) -> str:
    if not isinstance(val, str) or not SHA256_RE.match(val.lower()):
        raise ValidationError("INVALID_HASH", f"{field_name} must be a 64-hex SHA-256 digest, got {val!r}")
    return val.lower()


@dataclass(frozen=True)
class CoordinateSpace:
    width: int
    height: int
    rotation_deg: int = 0
    fit_mode: str = "cover"

    def __post_init__(self) -> None:
        if isinstance(self.width, bool) or not isinstance(self.width, int) or self.width <= 0:
            raise ValidationError("INVALID_COORDINATES", f"width must be positive int, got {self.width!r}")
        if isinstance(self.height, bool) or not isinstance(self.height, int) or self.height <= 0:
            raise ValidationError("INVALID_COORDINATES", f"height must be positive int, got {self.height!r}")
        if self.rotation_deg not in (0, 90, 180, 270):
            raise ValidationError("INVALID_COORDINATES", f"rotation_deg must be 0|90|180|270, got {self.rotation_deg!r}")
        if self.fit_mode not in VALID_FIT_MODES:
            raise ValidationError("INVALID_COORDINATES", f"fit_mode must be in {sorted(VALID_FIT_MODES)}, got {self.fit_mode!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "rotation_deg": self.rotation_deg,
            "fit_mode": self.fit_mode,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CoordinateSpace:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_COORDINATES", "CoordinateSpace must be an object")
        return cls(
            width=data.get("width"),  # type: ignore[arg-type]
            height=data.get("height"),  # type: ignore[arg-type]
            rotation_deg=int(data.get("rotation_deg", 0)),
            fit_mode=str(data.get("fit_mode", "cover")),
        )


@dataclass(frozen=True)
class AssetProvenance:
    """Internal JSON provenance record (explicitly NOT C2PA conformance)."""

    source_kind: str
    asset_license: str
    data_status: str = "not_applicable"
    attribution_required: bool = False
    attribution_text: str = ""
    software_license: str = ""
    model_weight_license: str = ""
    output_rights_note: str = ""
    c2pa_conformance: bool = False

    def __post_init__(self) -> None:
        if self.source_kind not in VALID_PROVENANCE_SOURCES:
            raise ValidationError("INVALID_PROVENANCE", f"Invalid source_kind: {self.source_kind!r}")
        if not isinstance(self.asset_license, str) or not self.asset_license.strip():
            raise ValidationError("INVALID_PROVENANCE", "asset_license is required")
        if self.data_status not in VALID_DATA_STATUS:
            raise ValidationError("INVALID_PROVENANCE", f"Invalid data_status: {self.data_status!r}")
        if self.attribution_required and not self.attribution_text.strip():
            raise ValidationError("INVALID_PROVENANCE", "attribution_text is required when attribution_required=True")
        if self.c2pa_conformance:
            raise ValidationError(
                "UNVERIFIED_C2PA_CLAIM",
                "Internal JSON provenance records must set c2pa_conformance=False unless verified cryptographic C2PA conformance is implemented.",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_kind": self.source_kind,
            "asset_license": self.asset_license,
            "data_status": self.data_status,
            "attribution_required": self.attribution_required,
            "attribution_text": self.attribution_text,
            "software_license": self.software_license,
            "model_weight_license": self.model_weight_license,
            "output_rights_note": self.output_rights_note,
            "c2pa_conformance": False,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AssetProvenance:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_PROVENANCE", "provenance must be an object")
        return cls(
            source_kind=str(data.get("source_kind", "")),
            asset_license=str(data.get("asset_license", "")),
            data_status=str(data.get("data_status", "not_applicable")),
            attribution_required=bool(data.get("attribution_required", False)),
            attribution_text=str(data.get("attribution_text", "")),
            software_license=str(data.get("software_license", "")),
            model_weight_license=str(data.get("model_weight_license", "")),
            output_rights_note=str(data.get("output_rights_note", "")),
            c2pa_conformance=bool(data.get("c2pa_conformance", False)),
        )


@dataclass(frozen=True)
class AssetRecord:
    asset_id: str
    path: str
    sha256: str
    kind: str
    trust_level: str
    provenance: AssetProvenance
    timing_mode: str = "cfr"
    source_coordinates: CoordinateSpace | None = None
    untrusted_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_stable_id(self.asset_id, "asset_id")
        if not isinstance(self.path, str) or not self.path.strip():
            raise ValidationError("INVALID_ASSET", f"Asset '{self.asset_id}' requires non-empty relative path")
        validate_sha256(self.sha256, f"asset '{self.asset_id}' sha256")
        if self.kind not in VALID_ASSET_KINDS:
            raise ValidationError("INVALID_ASSET", f"Asset '{self.asset_id}' invalid kind: {self.kind!r}")
        if self.trust_level not in TRUST_ORDER:
            raise ValidationError("INVALID_ASSET", f"Asset '{self.asset_id}' invalid trust_level: {self.trust_level!r}")
        if self.timing_mode not in ("cfr", "vfr", "not_applicable"):
            raise ValidationError("INVALID_ASSET", f"Asset '{self.asset_id}' invalid timing_mode: {self.timing_mode!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "path": self.path,
            "sha256": self.sha256,
            "kind": self.kind,
            "trust_level": self.trust_level,
            "timing_mode": self.timing_mode,
            "source_coordinates": self.source_coordinates.to_dict() if self.source_coordinates else None,
            "provenance": self.provenance.to_dict(),
            "untrusted_metadata": self.untrusted_metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AssetRecord:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_ASSET", "Asset entry must be an object")
        sc = data.get("source_coordinates")
        return cls(
            asset_id=data.get("asset_id"),  # type: ignore[arg-type]
            path=data.get("path"),  # type: ignore[arg-type]
            sha256=data.get("sha256"),  # type: ignore[arg-type]
            kind=str(data.get("kind", "")),
            trust_level=str(data.get("trust_level", "user_local")),
            timing_mode=str(data.get("timing_mode", "cfr")),
            source_coordinates=CoordinateSpace.from_dict(sc) if sc is not None else None,
            provenance=AssetProvenance.from_dict(data.get("provenance")),  # type: ignore[arg-type]
            untrusted_metadata=dict(data.get("untrusted_metadata") or {}),
        )


@dataclass(frozen=True)
class GlobalAudioTrack:
    """Project-level continuous audio track decoupled from non-audio-reactive video fingerprints."""

    track_id: str
    kind: str
    asset_id: str
    sample_rate: int = 48000
    start_time: RationalTime = field(default_factory=lambda: RationalTime(Fraction(0, 1)))
    crossfade_s: float = 0.0
    tail_s: float = 0.0
    ducking_profile: str = "none"
    drives_video_scenes: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    # WP05 minimal canonical audio timeline extensions (all optional for full backward compat)
    gain_db: float = 0.0
    source_trim_before: RationalTime = field(default_factory=lambda: RationalTime(Fraction(0, 1)))
    duration: RationalTime | None = None
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0
    gain_automation: tuple[dict[str, Any], ...] = ()
    bus: str = "master"
    ducking_config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_stable_id(self.track_id, "track_id")
        if self.kind not in VALID_GLOBAL_AUDIO_KINDS:
            raise ValidationError("INVALID_AUDIO_TRACK", f"GlobalAudioTrack '{self.track_id}' invalid kind: {self.kind!r}")
        validate_stable_id(self.asset_id, "audio track asset_id")
        if isinstance(self.sample_rate, bool) or not isinstance(self.sample_rate, int) or self.sample_rate < 8000:
            raise ValidationError("INVALID_AUDIO_TRACK", f"Invalid sample_rate: {self.sample_rate!r}")
        for fname, fval in (
            ("crossfade_s", self.crossfade_s),
            ("tail_s", self.tail_s),
            ("fade_in_s", self.fade_in_s),
            ("fade_out_s", self.fade_out_s),
            ("gain_db", self.gain_db),
        ):
            if isinstance(fval, bool) or not isinstance(fval, (int, float)) or not math.isfinite(float(fval)):
                raise ValidationError("INVALID_AUDIO_TRACK", f"GlobalAudioTrack '{self.track_id}' {fname} must be finite numeric, got {fval!r}")
        if self.crossfade_s < 0 or self.tail_s < 0 or self.fade_in_s < 0 or self.fade_out_s < 0:
            raise ValidationError("INVALID_AUDIO_TRACK", "crossfade_s, tail_s, fade_in_s, and fade_out_s must be >= 0")
        if self.duration is not None and self.duration.seconds <= 0:
            raise ValidationError("INVALID_AUDIO_TRACK", f"GlobalAudioTrack '{self.track_id}' duration must be > 0 when set")

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "kind": self.kind,
            "asset_id": self.asset_id,
            "sample_rate": self.sample_rate,
            "start_time": self.start_time.to_dict(),
            "crossfade_s": self.crossfade_s,
            "tail_s": self.tail_s,
            "ducking_profile": self.ducking_profile,
            "drives_video_scenes": list(self.drives_video_scenes),
            "metadata": self.metadata,
            "gain_db": self.gain_db,
            "source_trim_before": self.source_trim_before.to_dict(),
            "duration": self.duration.to_dict() if self.duration is not None else None,
            "fade_in_s": self.fade_in_s,
            "fade_out_s": self.fade_out_s,
            "gain_automation": list(self.gain_automation),
            "bus": self.bus,
            "ducking_config": dict(self.ducking_config),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GlobalAudioTrack:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_AUDIO_TRACK", "GlobalAudioTrack must be an object")
        st = data.get("start_time")
        tb = data.get("source_trim_before")
        dur = data.get("duration")
        return cls(
            track_id=data.get("track_id"),  # type: ignore[arg-type]
            kind=str(data.get("kind", "")),
            asset_id=data.get("asset_id"),  # type: ignore[arg-type]
            sample_rate=int(data.get("sample_rate", 48000)),
            start_time=RationalTime.from_dict(st) if st is not None else RationalTime(Fraction(0, 1)),
            crossfade_s=float(data.get("crossfade_s", 0.0)),
            tail_s=float(data.get("tail_s", 0.0)),
            ducking_profile=str(data.get("ducking_profile", "none")),
            drives_video_scenes=tuple(data.get("drives_video_scenes") or ()),
            metadata=dict(data.get("metadata") or {}),
            gain_db=float(data.get("gain_db", 0.0)),
            source_trim_before=RationalTime.from_dict(tb) if tb is not None else RationalTime(Fraction(0, 1)),
            duration=RationalTime.from_dict(dur) if dur is not None else None,
            fade_in_s=float(data.get("fade_in_s", 0.0)),
            fade_out_s=float(data.get("fade_out_s", 0.0)),
            gain_automation=tuple(data.get("gain_automation") or ()),
            bus=str(data.get("bus", "master")),
            ducking_config=dict(data.get("ducking_config") or {}),
        )


@dataclass(frozen=True)
class SceneSpec:
    scene_id: str
    title: str
    duration: RationalTime
    transition_out_overlap: RationalTime = field(default_factory=lambda: RationalTime(Fraction(0, 1)))
    transition_kind: str = "cut"
    asset_ids: tuple[str, ...] = ()
    audio_asset_ids: tuple[str, ...] = ()
    caption_asset_ids: tuple[str, ...] = ()
    font_asset_ids: tuple[str, ...] = ()
    code_paths: tuple[str, ...] = ()
    claim_ids: tuple[str, ...] = ()
    source_coordinates: CoordinateSpace | None = None
    output_coordinates: CoordinateSpace | None = None
    scene_config: dict[str, Any] = field(default_factory=dict)
    shared_elements: tuple[str, ...] = ()
    temporal_dependencies: tuple[str, ...] = ()
    audio_reactive_track_ids: tuple[str, ...] = ()
    source_trim_before: RationalTime = field(default_factory=lambda: RationalTime(Fraction(0, 1)))
    playback_rate: Fraction = field(default_factory=lambda: Fraction(1, 1))
    energy_profile: str | None = None
    beats: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        validate_stable_id(self.scene_id, "scene_id")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValidationError("INVALID_SCENE", f"Scene '{self.scene_id}' requires non-empty title")
        if self.duration.seconds <= 0:
            raise ValidationError("INVALID_SCENE", f"Scene '{self.scene_id}' duration must be > 0")
        if self.transition_out_overlap.seconds >= self.duration.seconds:
            raise ValidationError("INVALID_SCENE", f"Scene '{self.scene_id}' overlap must be < duration")
        rate = to_fraction(self.playback_rate)
        if rate <= 0:
            raise ValidationError("INVALID_SCENE", f"Scene '{self.scene_id}' playback_rate must be > 0")
        object.__setattr__(self, "playback_rate", rate)
        if self.energy_profile is not None and (not isinstance(self.energy_profile, str) or not self.energy_profile.strip()):
            raise ValidationError("INVALID_SCENE", f"Scene '{self.scene_id}' energy_profile must be a non-empty string when set")
        # Advisory beat-sheet metadata (planning/choreography guidance; canonical timeline remains RationalTime)
        seen_beats: set[str] = set()
        dur_s = float(self.duration.seconds)
        for b in self.beats:
            if not isinstance(b, dict):
                raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' beat entries must be objects")
            bid = b.get("beat_id")
            if not isinstance(bid, str) or not bid.strip():
                raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' beat requires non-empty 'beat_id'")
            if bid in seen_beats:
                raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' duplicate beat_id '{bid}'")
            seen_beats.add(bid)
            has_s = "start_s" in b
            has_e = "end_s" in b
            if has_s != has_e:
                raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' beat '{bid}' must provide both 'start_s' and 'end_s' together")
            if has_s and has_e:
                raw_s, raw_e = b["start_s"], b["end_s"]
                if isinstance(raw_s, bool) or isinstance(raw_e, bool) or not isinstance(raw_s, (int, float)) or not isinstance(raw_e, (int, float)):
                    raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' beat '{bid}' timing must be finite numbers")
                s_val, e_val = float(raw_s), float(raw_e)
                if not (math.isfinite(s_val) and math.isfinite(e_val)):
                    raise ValidationError("INVALID_BEAT", f"Scene '{self.scene_id}' beat '{bid}' timing must be finite")
                if s_val < 0 or e_val <= s_val or e_val > dur_s + 1e-6:
                    raise ValidationError(
                        "INVALID_BEAT",
                        f"Scene '{self.scene_id}' beat '{bid}' timing [{s_val}, {e_val}) must satisfy 0 <= start_s < end_s <= scene.duration ({dur_s:.4f}s)",
                    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "title": self.title,
            "duration": self.duration.to_dict(),
            "transition_out_overlap": self.transition_out_overlap.to_dict(),
            "transition_kind": self.transition_kind,
            "asset_ids": list(self.asset_ids),
            "audio_asset_ids": list(self.audio_asset_ids),
            "caption_asset_ids": list(self.caption_asset_ids),
            "font_asset_ids": list(self.font_asset_ids),
            "code_paths": list(self.code_paths),
            "claim_ids": list(self.claim_ids),
            "source_coordinates": self.source_coordinates.to_dict() if self.source_coordinates else None,
            "output_coordinates": self.output_coordinates.to_dict() if self.output_coordinates else None,
            "scene_config": self.scene_config,
            "shared_elements": list(self.shared_elements),
            "temporal_dependencies": list(self.temporal_dependencies),
            "audio_reactive_track_ids": list(self.audio_reactive_track_ids),
            "source_trim_before": self.source_trim_before.to_dict(),
            "playback_rate": {"num": self.playback_rate.numerator, "den": self.playback_rate.denominator},
            **({"energy_profile": self.energy_profile} if self.energy_profile is not None else {}),
            **({"beats": [dict(b) for b in self.beats]} if self.beats else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SceneSpec:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_SCENE", "Scene entry must be an object")
        sc = data.get("source_coordinates")
        oc = data.get("output_coordinates")
        pr_raw = data.get("playback_rate")
        if isinstance(pr_raw, dict):
            pr = Fraction(int(pr_raw["num"]), int(pr_raw["den"]))
        elif pr_raw is not None:
            pr = to_fraction(pr_raw)
        else:
            pr = Fraction(1, 1)
        stb = data.get("source_trim_before")
        return cls(
            scene_id=data.get("scene_id"),  # type: ignore[arg-type]
            title=data.get("title"),  # type: ignore[arg-type]
            duration=RationalTime.from_dict(data.get("duration")),  # type: ignore[arg-type]
            transition_out_overlap=RationalTime.from_dict(data["transition_out_overlap"]) if "transition_out_overlap" in data else RationalTime(Fraction(0, 1)),
            transition_kind=str(data.get("transition_kind", "cut")),
            asset_ids=tuple(data.get("asset_ids") or ()),
            audio_asset_ids=tuple(data.get("audio_asset_ids") or ()),
            caption_asset_ids=tuple(data.get("caption_asset_ids") or ()),
            font_asset_ids=tuple(data.get("font_asset_ids") or ()),
            code_paths=tuple(data.get("code_paths") or ()),
            claim_ids=tuple(data.get("claim_ids") or ()),
            source_coordinates=CoordinateSpace.from_dict(sc) if sc is not None else None,
            output_coordinates=CoordinateSpace.from_dict(oc) if oc is not None else None,
            scene_config=dict(data.get("scene_config") or {}),
            shared_elements=tuple(data.get("shared_elements") or ()),
            temporal_dependencies=tuple(data.get("temporal_dependencies") or ()),
            audio_reactive_track_ids=tuple(data.get("audio_reactive_track_ids") or ()),
            source_trim_before=RationalTime.from_dict(stb) if stb is not None else RationalTime(Fraction(0, 1)),
            playback_rate=pr,
            energy_profile=data.get("energy_profile"),
            beats=tuple(dict(b) for b in (data.get("beats") or ())),
        )


@dataclass(frozen=True)
class ClaimRecord:
    claim_id: str
    statement: str
    status: str
    evidence_refs: tuple[str, ...] = ()
    required_qualifier: str = ""

    def __post_init__(self) -> None:
        validate_stable_id(self.claim_id, "claim_id")
        if not isinstance(self.statement, str) or not self.statement.strip():
            raise ValidationError("INVALID_CLAIM", f"Claim '{self.claim_id}' requires statement")
        if self.status not in VALID_CLAIM_STATUS:
            raise ValidationError("INVALID_CLAIM", f"Claim '{self.claim_id}' invalid status: {self.status!r}")
        if self.status == "approved" and not self.evidence_refs:
            raise ValidationError("INVALID_CLAIM", f"Approved claim '{self.claim_id}' requires at least one evidence_ref")

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "statement": self.statement,
            "status": self.status,
            "evidence_refs": list(self.evidence_refs),
            "required_qualifier": self.required_qualifier,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ClaimRecord:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_CLAIM", "Claim entry must be an object")
        return cls(
            claim_id=data.get("claim_id"),  # type: ignore[arg-type]
            statement=data.get("statement"),  # type: ignore[arg-type]
            status=str(data.get("status", "")),
            evidence_refs=tuple(data.get("evidence_refs") or ()),
            required_qualifier=str(data.get("required_qualifier", "")),
        )


@dataclass(frozen=True)
class RenderArtifact:
    artifact_id: str
    target_id: str  # scene_id or "master"
    path: str
    sha256: str
    dependency_fingerprint: str
    created_at_utc: str
    frame_range: tuple[int, int] | None = None
    renderer_version: str = ""

    def __post_init__(self) -> None:
        validate_stable_id(self.artifact_id, "artifact_id")
        validate_stable_id(self.target_id, "target_id")
        validate_sha256(self.sha256, f"artifact '{self.artifact_id}' sha256")
        validate_sha256(self.dependency_fingerprint, f"artifact '{self.artifact_id}' dependency_fingerprint")
        if self.frame_range is not None:
            if len(self.frame_range) != 2 or self.frame_range[0] < 0 or self.frame_range[1] <= self.frame_range[0]:
                raise ValidationError("INVALID_ARTIFACT", f"Invalid half-open frame_range {self.frame_range!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "target_id": self.target_id,
            "path": self.path,
            "sha256": self.sha256,
            "dependency_fingerprint": self.dependency_fingerprint,
            "created_at_utc": self.created_at_utc,
            "frame_range": list(self.frame_range) if self.frame_range is not None else None,
            "renderer_version": self.renderer_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RenderArtifact:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_ARTIFACT", "RenderArtifact must be an object")
        fr = data.get("frame_range")
        return cls(
            artifact_id=data.get("artifact_id"),  # type: ignore[arg-type]
            target_id=data.get("target_id"),  # type: ignore[arg-type]
            path=str(data.get("path", "")),
            sha256=data.get("sha256"),  # type: ignore[arg-type]
            dependency_fingerprint=data.get("dependency_fingerprint"),  # type: ignore[arg-type]
            created_at_utc=str(data.get("created_at_utc", "")),
            frame_range=(int(fr[0]), int(fr[1])) if fr is not None else None,
            renderer_version=str(data.get("renderer_version", "")),
        )


@dataclass(frozen=True)
class ApprovalRecord:
    """Approval explicitly bound to a reviewed artifact hash and dependency fingerprint."""

    approval_id: str
    target_id: str  # scene_id or "master"
    reviewed_artifact_id: str
    reviewed_artifact_sha256: str
    dependency_fingerprint: str
    reviewer_kind: str  # "human" | "test_fixture_synthetic"
    reviewer_id: str
    approved_at_utc: str
    notes: str = ""
    approval_origin: str = "unverified_imported_claim"  # fail-closed: JSON cannot self-authenticate

    def __post_init__(self) -> None:
        validate_stable_id(self.approval_id, "approval_id")
        validate_stable_id(self.target_id, "target_id")
        validate_stable_id(self.reviewed_artifact_id, "reviewed_artifact_id")
        validate_sha256(self.reviewed_artifact_sha256, "reviewed_artifact_sha256")
        validate_sha256(self.dependency_fingerprint, "approval dependency_fingerprint")
        if self.reviewer_kind not in VALID_REVIEWER_KINDS:
            raise ValidationError("INVALID_APPROVAL", f"reviewer_kind must be in {sorted(VALID_REVIEWER_KINDS)}, got {self.reviewer_kind!r}")
        if not isinstance(self.reviewer_id, str) or not self.reviewer_id.strip():
            raise ValidationError("INVALID_APPROVAL", "reviewer_id is required")
        if self.approval_origin not in VALID_APPROVAL_ORIGINS:
            raise ValidationError("INVALID_APPROVAL", f"approval_origin must be in {sorted(VALID_APPROVAL_ORIGINS)}, got {self.approval_origin!r}")
        if self.approval_origin == "repair_generated":
            raise ValidationError("INVALID_APPROVAL", "Repair operations may never generate approval records.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "target_id": self.target_id,
            "reviewed_artifact_id": self.reviewed_artifact_id,
            "reviewed_artifact_sha256": self.reviewed_artifact_sha256,
            "dependency_fingerprint": self.dependency_fingerprint,
            "reviewer_kind": self.reviewer_kind,
            "reviewer_id": self.reviewer_id,
            "approved_at_utc": self.approved_at_utc,
            "notes": self.notes,
            "approval_origin": self.approval_origin,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ApprovalRecord:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_APPROVAL", "ApprovalRecord must be an object")
        raw_origin = str(data.get("approval_origin") or "unverified_imported_claim")
        if raw_origin == "repair_generated":
            raise ValidationError("INVALID_APPROVAL", "Repair operations may never generate approval records.")
        # IR-01: Deserialized JSON may NEVER self-assert elevated authorization (`independently_verified_external`
        # or `local_unverified_acknowledgment`); preserve only synthetic marker or downgrade to unverified claim!
        safe_origin = "test_fixture_synthetic" if raw_origin == "test_fixture_synthetic" else "unverified_imported_claim"
        return cls(
            approval_id=data.get("approval_id"),  # type: ignore[arg-type]
            target_id=data.get("target_id"),  # type: ignore[arg-type]
            reviewed_artifact_id=data.get("reviewed_artifact_id"),  # type: ignore[arg-type]
            reviewed_artifact_sha256=data.get("reviewed_artifact_sha256"),  # type: ignore[arg-type]
            dependency_fingerprint=data.get("dependency_fingerprint"),  # type: ignore[arg-type]
            reviewer_kind=str(data.get("reviewer_kind", "")),
            reviewer_id=str(data.get("reviewer_id", "")),
            approved_at_utc=str(data.get("approved_at_utc", "")),
            notes=str(data.get("notes", "")),
            approval_origin=safe_origin,
        )


@dataclass(frozen=True)
class DeliverySpec:
    width: int
    height: int
    fps: FrameRate
    audio_sample_rate: int = 48000
    color_space: str = "bt709"
    max_duration: RationalTime | None = None

    def __post_init__(self) -> None:
        if isinstance(self.width, bool) or not isinstance(self.width, int) or self.width <= 0:
            raise ValidationError("INVALID_DELIVERY", f"width must be > 0, got {self.width!r}")
        if isinstance(self.height, bool) or not isinstance(self.height, int) or self.height <= 0:
            raise ValidationError("INVALID_DELIVERY", f"height must be > 0, got {self.height!r}")
        if isinstance(self.audio_sample_rate, bool) or not isinstance(self.audio_sample_rate, int) or self.audio_sample_rate < 8000:
            raise ValidationError("INVALID_DELIVERY", f"audio_sample_rate invalid: {self.audio_sample_rate!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "fps": self.fps.to_dict(),
            "audio_sample_rate": self.audio_sample_rate,
            "color_space": self.color_space,
            "max_duration": self.max_duration.to_dict() if self.max_duration else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeliverySpec:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_DELIVERY", "delivery must be an object")
        md = data.get("max_duration")
        return cls(
            width=data.get("width"),  # type: ignore[arg-type]
            height=data.get("height"),  # type: ignore[arg-type]
            fps=FrameRate.from_dict(data.get("fps")),  # type: ignore[arg-type]
            audio_sample_rate=int(data.get("audio_sample_rate", 48000)),
            color_space=str(data.get("color_space", "bt709")),
            max_duration=RationalTime.from_dict(md) if md is not None else None,
        )


@dataclass(frozen=True)
class CreativeMemory:
    """Lightweight project-local creative production memory (no external DB).

    Preserves project-scoped creative decisions, user preferences, rejected concepts,
    feedback history, open questions, and revision rationale across iterations without
    ever acting as permanent global instructions that override a new creative brief.
    """

    approved_visual_direction: dict[str, Any] = field(default_factory=dict)
    user_preferences: list[dict[str, Any]] = field(default_factory=list)
    rejected_concepts: list[dict[str, Any]] = field(default_factory=list)
    narrative_decisions: list[str] = field(default_factory=list)
    typography_and_color: dict[str, Any] = field(default_factory=dict)
    feedback_history: list[dict[str, Any]] = field(default_factory=list)
    open_creative_questions: list[str] = field(default_factory=list)
    revision_rationale: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        for idx, pref in enumerate(self.user_preferences):
            if not isinstance(pref, dict):
                raise ValidationError("INVALID_CREATIVE_MEMORY", f"user_preferences[{idx}] must be an object")
            if pref.get("permanent_override") is True:
                raise ValidationError(
                    "PERMANENT_PREFERENCE_OVERRIDE_FORBIDDEN",
                    "Project user preferences cannot set permanent_override=True; current brief always takes precedence.",
                )
            if pref.get("bypass_human_approval") is True or pref.get("approval_authority") == "human":
                raise ValidationError(
                    "APPROVAL_AUTHORITY_FORBIDDEN",
                    "CreativeMemory cannot grant human approval authority; use verified ApprovalRecord entries.",
                )
        if self.approved_visual_direction.get("bypass_human_approval") is True:
            raise ValidationError("APPROVAL_AUTHORITY_FORBIDDEN", "CreativeMemory cannot bypass human approvals.")
        for idx, rej in enumerate(self.rejected_concepts):
            if not isinstance(rej, dict) or not str(rej.get("summary", "")).strip():
                raise ValidationError("INVALID_CREATIVE_MEMORY", f"rejected_concepts[{idx}] requires non-empty 'summary'")
        for idx, rat in enumerate(self.revision_rationale):
            if not isinstance(rat, dict) or not str(rat.get("problem", "")).strip():
                raise ValidationError("INVALID_CREATIVE_MEMORY", f"revision_rationale[{idx}] requires non-empty 'problem'")

    def resolve_preference(self, key: str, *, current_brief_value: Any = None) -> tuple[Any, str]:
        """Resolve a creative preference with explicit current-brief precedence."""
        if current_brief_value is not None:
            return current_brief_value, "current_brief_override"
        for pref in reversed(self.user_preferences):
            if key in pref:
                return pref[key], "project_creative_memory"
        if key in self.approved_visual_direction:
            return self.approved_visual_direction[key], "approved_visual_direction"
        return None, "unset"

    def to_dict(self) -> dict[str, Any]:
        return {
            "approved_visual_direction": self.approved_visual_direction,
            "user_preferences": self.user_preferences,
            "rejected_concepts": self.rejected_concepts,
            "narrative_decisions": self.narrative_decisions,
            "typography_and_color": self.typography_and_color,
            "feedback_history": self.feedback_history,
            "open_creative_questions": self.open_creative_questions,
            "revision_rationale": self.revision_rationale,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> CreativeMemory:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValidationError("INVALID_CREATIVE_MEMORY", "creative_memory must be an object")
        return cls(
            approved_visual_direction=dict(data.get("approved_visual_direction") or {}),
            user_preferences=list(data.get("user_preferences") or []),
            rejected_concepts=list(data.get("rejected_concepts") or []),
            narrative_decisions=list(data.get("narrative_decisions") or []),
            typography_and_color=dict(data.get("typography_and_color") or {}),
            feedback_history=list(data.get("feedback_history") or []),
            open_creative_questions=list(data.get("open_creative_questions") or []),
            revision_rationale=list(data.get("revision_rationale") or []),
        )


@dataclass
class FilmProject:
    """Minimal canonical FilmProject v2 representation (independent from OTIO)."""

    project_id: str
    title: str
    schema_version: str = SCHEMA_VERSION
    revision: int = 1
    brief: dict[str, Any] = field(default_factory=dict)
    delivery: DeliverySpec = field(default_factory=lambda: DeliverySpec(1920, 1080, FrameRate(30, 1)))
    creative_direction: dict[str, Any] = field(default_factory=dict)
    creative_memory: CreativeMemory = field(default_factory=CreativeMemory)
    assets: list[AssetRecord] = field(default_factory=list)
    global_audio_tracks: list[GlobalAudioTrack] = field(default_factory=list)
    global_visual_effects: list[dict[str, Any]] = field(default_factory=list)
    scenes: list[SceneSpec] = field(default_factory=list)
    claims: list[ClaimRecord] = field(default_factory=list)
    render_artifacts: list[RenderArtifact] = field(default_factory=list)
    approvals: list[ApprovalRecord] = field(default_factory=list)
    revision_history: list[dict[str, Any]] = field(default_factory=list)
    permissions: PermissionPolicy = field(default_factory=PermissionPolicy)
    limits: ResourceLimits = field(default_factory=ResourceLimits)
    extensions: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> dict[str, Any]:
        """Run full structural, referential, and exact timing validation; return computed timeline summary."""
        if self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise ValidationError(
                "UNSUPPORTED_SCHEMA_VERSION",
                f"Unsupported schema_version {self.schema_version!r}; supported: {sorted(SUPPORTED_SCHEMA_VERSIONS)}",
            )
        validate_stable_id(self.project_id, "project_id")
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValidationError("INVALID_PROJECT", "title is required")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise ValidationError("INVALID_PROJECT", f"revision must be int >= 1, got {self.revision!r}")

        # Duplicate ID checks
        asset_ids: set[str] = set()
        for a in self.assets:
            if a.asset_id in asset_ids:
                raise ValidationError("DUPLICATE_ID", f"Duplicate asset_id: '{a.asset_id}'")
            asset_ids.add(a.asset_id)

        claim_ids: set[str] = set()
        for c in self.claims:
            if c.claim_id in claim_ids:
                raise ValidationError("DUPLICATE_ID", f"Duplicate claim_id: '{c.claim_id}'")
            claim_ids.add(c.claim_id)

        track_ids: set[str] = set()
        for tr in self.global_audio_tracks:
            if tr.track_id in track_ids:
                raise ValidationError("DUPLICATE_ID", f"Duplicate global audio track_id: '{tr.track_id}'")
            if tr.asset_id not in asset_ids:
                raise ValidationError("DANGLING_REFERENCE", f"GlobalAudioTrack '{tr.track_id}' references unknown asset_id '{tr.asset_id}'")
            track_ids.add(tr.track_id)

        scene_ids: set[str] = set()
        for s in self.scenes:
            if s.scene_id in scene_ids:
                raise ValidationError("DUPLICATE_ID", f"Duplicate scene_id: '{s.scene_id}'")
            scene_ids.add(s.scene_id)
            for ref in (*s.asset_ids, *s.audio_asset_ids, *s.caption_asset_ids, *s.font_asset_ids):
                if ref not in asset_ids:
                    raise ValidationError("DANGLING_REFERENCE", f"Scene '{s.scene_id}' references unknown asset_id '{ref}'")
            for tref in s.audio_reactive_track_ids:
                if tref not in track_ids:
                    raise ValidationError("DANGLING_REFERENCE", f"Scene '{s.scene_id}' audio_reactive_track_ids references unknown track_id '{tref}'")
            for cref in s.claim_ids:
                if cref not in claim_ids:
                    raise ValidationError("DANGLING_REFERENCE", f"Scene '{s.scene_id}' references unknown claim_id '{cref}'")

        for tr in self.global_audio_tracks:
            for dsid in tr.drives_video_scenes:
                if dsid not in scene_ids:
                    raise ValidationError("DANGLING_REFERENCE", f"GlobalAudioTrack '{tr.track_id}' drives_video_scenes references unknown scene '{dsid}'")

        artifact_map: dict[str, RenderArtifact] = {}
        for art in self.render_artifacts:
            if art.artifact_id in artifact_map:
                raise ValidationError("DUPLICATE_ID", f"Duplicate artifact_id: '{art.artifact_id}'")
            if art.target_id != "master" and art.target_id not in scene_ids:
                raise ValidationError("DANGLING_REFERENCE", f"Artifact '{art.artifact_id}' references unknown target '{art.target_id}'")
            artifact_map[art.artifact_id] = art

        approval_ids: set[str] = set()
        for ap in self.approvals:
            if ap.approval_id in approval_ids:
                raise ValidationError("DUPLICATE_ID", f"Duplicate approval_id: '{ap.approval_id}'")
            approval_ids.add(ap.approval_id)
            if ap.target_id != "master" and ap.target_id not in scene_ids:
                raise ValidationError("DANGLING_REFERENCE", f"Approval '{ap.approval_id}' references unknown target '{ap.target_id}'")
            if ap.reviewed_artifact_id not in artifact_map:
                raise ValidationError("DANGLING_REFERENCE", f"Approval '{ap.approval_id}' references unknown artifact '{ap.reviewed_artifact_id}'")

        timeline_summary: dict[str, Any] = {"scenes": [], "total_duration": None, "total_frames": 0}
        if self.scenes:
            layout, total_dur, total_frames = compute_scene_timeline_layout(
                [(s.scene_id, s.duration, s.transition_out_overlap) for s in self.scenes],
                self.delivery.fps,
            )
            if self.delivery.max_duration is not None and total_dur.seconds > self.delivery.max_duration.seconds:
                raise ValidationError(
                    "DURATION_EXCEEDS_MAX",
                    f"Computed timeline duration ({total_dur.seconds}s) exceeds delivery.max_duration ({self.delivery.max_duration.seconds}s)",
                )
            timeline_summary = {
                "scenes": layout,
                "total_duration": total_dur,
                "total_frames": total_frames,
            }
        return timeline_summary

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project_id": self.project_id,
            "title": self.title,
            "revision": self.revision,
            "brief": self.brief,
            "delivery": self.delivery.to_dict(),
            "creative_direction": self.creative_direction,
            "creative_memory": self.creative_memory.to_dict(),
            "assets": [a.to_dict() for a in self.assets],
            "global_audio_tracks": [t.to_dict() for t in self.global_audio_tracks],
            "global_visual_effects": self.global_visual_effects,
            "scenes": [s.to_dict() for s in self.scenes],
            "claims": [c.to_dict() for c in self.claims],
            "render_artifacts": [r.to_dict() for r in self.render_artifacts],
            "approvals": [ap.to_dict() for ap in self.approvals],
            "revision_history": self.revision_history,
            "permissions": self.permissions.to_dict(),
            "limits": self.limits.to_dict(),
            "extensions": self.extensions,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> FilmProject:
        data = migrate_project_dict(raw)
        proj = cls(
            schema_version=str(data["schema_version"]),
            project_id=data.get("project_id"),  # type: ignore[arg-type]
            title=data.get("title"),  # type: ignore[arg-type]
            revision=int(data.get("revision", 1)),
            brief=dict(data.get("brief") or {}),
            delivery=DeliverySpec.from_dict(data.get("delivery")),  # type: ignore[arg-type]
            creative_direction=dict(data.get("creative_direction") or {}),
            creative_memory=CreativeMemory.from_dict(data.get("creative_memory")),
            assets=[AssetRecord.from_dict(x) for x in (data.get("assets") or [])],
            global_audio_tracks=[GlobalAudioTrack.from_dict(x) for x in (data.get("global_audio_tracks") or [])],
            global_visual_effects=list(data.get("global_visual_effects") or []),
            scenes=[SceneSpec.from_dict(x) for x in (data.get("scenes") or [])],
            claims=[ClaimRecord.from_dict(x) for x in (data.get("claims") or [])],
            render_artifacts=[RenderArtifact.from_dict(x) for x in (data.get("render_artifacts") or [])],
            approvals=[ApprovalRecord.from_dict(x) for x in (data.get("approvals") or [])],
            revision_history=list(data.get("revision_history") or []),
            permissions=PermissionPolicy.from_dict(data.get("permissions") or {}),
            limits=ResourceLimits.from_dict(data.get("limits") or {}),
            extensions=dict(data.get("extensions") or {}),
        )
        proj.validate()
        return proj


def migrate_project_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Explicit schema version gate & forward migration hook (rejects unsupported versions cleanly)."""
    if not isinstance(raw, dict):
        raise ValidationError("MALFORMED_PROJECT", "Project root must be a JSON object")
    ver = raw.get("schema_version")
    if not isinstance(ver, str) or not ver.strip():
        raise ValidationError("MISSING_SCHEMA_VERSION", "Project JSON missing required 'schema_version'")
    if ver in SUPPORTED_SCHEMA_VERSIONS:
        migrated = dict(raw)
        # Preserve existing scene.audio_asset_ids cleanly while defaulting WP03 additive fields
        migrated.setdefault("global_audio_tracks", [])
        migrated.setdefault("global_visual_effects", [])
        migrated.setdefault("creative_memory", {})
        return migrated
    # Example future migration path: "2.0" -> "2.1" would be added here explicitly
    raise ValidationError(
        "UNSUPPORTED_SCHEMA_VERSION",
        f"Schema version {ver!r} is not supported by this runtime (supported: {sorted(SUPPORTED_SCHEMA_VERSIONS)}).",
    )
