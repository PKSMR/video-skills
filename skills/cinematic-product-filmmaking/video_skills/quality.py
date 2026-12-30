"""WP06 Unified 8-Layer Quality Intelligence Schema, Evidence Hierarchy, Profiles & Review Frame Selector.

Design rules:
  - Keeps 5 distinct evidence tiers (never collapses them into a fake universal quality score!).
  - Every finding carries explicit target, evidence, limitations, repair eligibility, and status.
  - Missing tools emit NOT_EXECUTED or INCONCLUSIVE — NEVER silent PASS.
  - Quality reports bind to project revision, artifact SHA-256, dependency fingerprints, profile, and env.
  - CreativeMemory, imported metadata, QA passes, and repair runs can NEVER manufacture human approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
import time
from typing import Any

from . import ValidationError, __version__
from .schema import FilmProject
from .state import compute_audio_fingerprint, compute_file_sha256, compute_scene_fingerprint

QA_SCHEMA_VERSION = "1.0.0"
DETECTOR_VERSION = f"video_skills_qa/{__version__}"

VALID_LAYERS = (
    "layer_1_media_integrity",
    "layer_2_temporal",
    "layer_3_visual_composition",
    "layer_4_audio_quality",
    "layer_5_caption_intelligence",
    "layer_6_semantic_factual",
    "layer_7_creative_quality",
    "layer_8_human_approval",
)

VALID_EVIDENCE_TIERS = frozenset({
    "deterministic_structural",
    "instrumented_quantitative",
    "context_heuristic",
    "multimodal_agent_assessment",
    "human_review",
})

VALID_STATUSES = frozenset({
    "PASS",
    "FAIL",
    "WARNING",
    "NOT_APPLICABLE",
    "NOT_EXECUTED",
    "INCONCLUSIVE",
    "PENDING_USER_REVIEW",
})

VALID_REPAIR_CATEGORIES = frozenset({
    "category_a",  # narrow deterministic (rebuild corrupted/missing derived artifact)
    "category_b",  # measurable technical adjustment (loudness/retag; needs auth + verify)
    "category_c",  # creative/semantic revision (requires explicit human authorization)
    "category_d",  # prohibited (forged approval, disable safety, untrusted shell, overwrite raw)
    "none",
})

APPROVAL_SCOPES = (
    "creative_direction",
    "narration",
    "visual_composition",
    "audio",
    "captions",
    "factual_claims",
    "master",
)


@dataclass(frozen=True)
class QualityProfile:
    profile_id: str
    label: str
    check_media_deep_decode: bool
    check_temporal_flashes: bool
    check_loop_seam: bool
    check_composition_geometry: bool
    check_audio_loudness: bool
    check_audio_clipping: bool
    check_captions: bool
    check_claims: bool
    audio_profile_id: str | None
    caption_profile_id: str
    max_batch_stills: int
    safety_checks_mandatory: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "label": self.label,
            "check_media_deep_decode": self.check_media_deep_decode,
            "check_temporal_flashes": self.check_temporal_flashes,
            "check_loop_seam": self.check_loop_seam,
            "check_composition_geometry": self.check_composition_geometry,
            "check_audio_loudness": self.check_audio_loudness,
            "check_audio_clipping": self.check_audio_clipping,
            "check_captions": self.check_captions,
            "check_claims": self.check_claims,
            "audio_profile_id": self.audio_profile_id,
            "caption_profile_id": self.caption_profile_id,
            "max_batch_stills": self.max_batch_stills,
            "safety_checks_mandatory": self.safety_checks_mandatory,
        }


QUALITY_PROFILES: dict[str, QualityProfile] = {
    "quick_draft": QualityProfile("quick_draft", "Quick Draft", False, False, False, True, False, True, True, False, None, "netflix_adult_en", 4, False),
    "standard_review": QualityProfile("standard_review", "Standard Review", True, True, False, True, True, True, True, True, "general_web_video", "netflix_adult_en", 8, True),
    "final_delivery": QualityProfile("final_delivery", "Final Delivery", True, True, False, True, True, True, True, True, "general_web_video", "netflix_adult_en", 12, True),
    "product_demo": QualityProfile("product_demo", "Product Demonstration", True, True, False, True, True, True, True, True, "dialogue_explainer", "netflix_adult_en", 10, True),
    "dialogue_explainer": QualityProfile("dialogue_explainer", "Dialogue-Focused Explainer", True, True, False, True, True, True, True, True, "dialogue_explainer", "netflix_strict", 8, True),
    "music_led": QualityProfile("music_led", "Music-Led Production", True, True, False, True, True, True, False, False, "music_led", "netflix_adult_en", 10, True),
    "accessibility_review": QualityProfile("accessibility_review", "Accessibility-Oriented Review", True, True, False, True, True, True, True, True, "dialogue_explainer", "netflix_strict", 12, True),
    "seamless_loop": QualityProfile("seamless_loop", "Seamless Loop", True, True, True, True, True, True, False, False, "general_web_video", "netflix_adult_en", 6, True),
}


def resolve_quality_profile(profile_id: str | None, **overrides: Any) -> QualityProfile:
    pid = profile_id or "standard_review"
    if pid == "custom":
        base = QUALITY_PROFILES["standard_review"]
    elif pid in QUALITY_PROFILES:
        base = QUALITY_PROFILES[pid]
    else:
        raise ValidationError("UNKNOWN_QA_PROFILE", f"Unknown QA profile '{pid}'; available: {sorted(QUALITY_PROFILES)} or 'custom'.")
    if not overrides:
        return base
    # Relaxed/custom profiles may NOT silently disable safety flash checks if explicitly mandated.
    return QualityProfile(
        profile_id=pid,
        label=base.label,
        check_media_deep_decode=bool(overrides.get("check_media_deep_decode", base.check_media_deep_decode)),
        check_temporal_flashes=bool(overrides.get("check_temporal_flashes", base.check_temporal_flashes)) if not overrides.get("force_safety_on") else True,
        check_loop_seam=bool(overrides.get("check_loop_seam", base.check_loop_seam)),
        check_composition_geometry=bool(overrides.get("check_composition_geometry", base.check_composition_geometry)),
        check_audio_loudness=bool(overrides.get("check_audio_loudness", base.check_audio_loudness)),
        check_audio_clipping=bool(overrides.get("check_audio_clipping", base.check_audio_clipping)),
        check_captions=bool(overrides.get("check_captions", base.check_captions)),
        check_claims=bool(overrides.get("check_claims", base.check_claims)),
        audio_profile_id=overrides.get("audio_profile_id", base.audio_profile_id),
        caption_profile_id=str(overrides.get("caption_profile_id", base.caption_profile_id)),
        max_batch_stills=max(1, int(overrides.get("max_batch_stills", base.max_batch_stills))),
        safety_checks_mandatory=True,
    )


@dataclass(frozen=True)
class QualityFinding:
    finding_code: str
    layer: str
    severity: str  # "critical" | "error" | "warning" | "advisory" | "info"
    evidence_tier: str
    status: str
    affected_artifact: str
    target: dict[str, Any]
    measurement_method: str
    observed_value: Any
    threshold_or_profile: dict[str, Any]
    evidence_refs: tuple[str, ...]
    confidence_limitations: str
    suggested_action: str
    repair_eligibility: str  # category_a | category_b | category_c | category_d | none
    required_authorization: str
    detector_version: str = DETECTOR_VERSION

    def __post_init__(self) -> None:
        if self.layer not in VALID_LAYERS:
            raise ValidationError("INVALID_QA_LAYER", f"Invalid layer: {self.layer!r}")
        if self.evidence_tier not in VALID_EVIDENCE_TIERS:
            raise ValidationError("INVALID_EVIDENCE_TIER", f"Invalid evidence_tier: {self.evidence_tier!r}")
        if self.status not in VALID_STATUSES:
            raise ValidationError("INVALID_QA_STATUS", f"Invalid status: {self.status!r}")
        if self.repair_eligibility not in VALID_REPAIR_CATEGORIES:
            raise ValidationError("INVALID_REPAIR_CATEGORY", f"Invalid repair_eligibility: {self.repair_eligibility!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_code": self.finding_code,
            "layer": self.layer,
            "severity": self.severity,
            "evidence_tier": self.evidence_tier,
            "status": self.status,
            "affected_artifact": self.affected_artifact,
            "target": self.target,
            "measurement_method": self.measurement_method,
            "observed_value": self.observed_value,
            "threshold_or_profile": self.threshold_or_profile,
            "evidence_refs": list(self.evidence_refs),
            "confidence_limitations": self.confidence_limitations,
            "suggested_action": self.suggested_action,
            "repair_eligibility": self.repair_eligibility,
            "required_authorization": self.required_authorization,
            "detector_version": self.detector_version,
        }


def compute_report_environment() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "runtime_version": __version__,
    }


def evaluate_claim_evidence_layer(project: FilmProject, artifact_label: str = "project") -> tuple[str, list[QualityFinding]]:
    """Layer 6: Evaluate factual/product claims against verified evidence (never treats bare citations as proof)."""
    if not project.claims:
        return "NOT_APPLICABLE", [
            QualityFinding(
                finding_code="CLAIMS_NONE_DECLARED",
                layer="layer_6_semantic_factual",
                severity="info",
                evidence_tier="deterministic_structural",
                status="NOT_APPLICABLE",
                affected_artifact=artifact_label,
                target={"kind": "project", "project_id": project.project_id},
                measurement_method="canonical_claim_registry_check",
                observed_value=0,
                threshold_or_profile={},
                evidence_refs=(),
                confidence_limitations="No claims declared; automated check does not extract unstated spoken/visual claims from media.",
                suggested_action="Declare factual, numerical, performance, or scientific claims for factual productions.",
                repair_eligibility="none",
                required_authorization="none",
            )
        ]

    referenced_in_scenes: set[str] = {cid for s in project.scenes for cid in s.claim_ids}
    findings: list[QualityFinding] = []
    has_fail = False
    has_pending = False

    for c in project.claims:
        is_ref = c.claim_id in referenced_in_scenes
        ev_refs = tuple(str(x).strip() for x in (c.evidence_refs or ()) if str(x).strip())
        if c.status == "forbidden" and is_ref:
            has_fail = True
            findings.append(QualityFinding(
                finding_code="CLAIM_FORBIDDEN_USED",
                layer="layer_6_semantic_factual",
                severity="critical",
                evidence_tier="deterministic_structural",
                status="FAIL",
                affected_artifact=artifact_label,
                target={"kind": "claim", "claim_id": c.claim_id},
                measurement_method="claim_status_vs_scene_refs",
                observed_value={"status": c.status, "referenced_in_scenes": True, "statement": c.statement[:80]},
                threshold_or_profile={"forbidden_claims_referenced": 0},
                evidence_refs=ev_refs,
                confidence_limitations="Structural registry check only; verify spoken narration and burned-in graphics manually.",
                suggested_action="Remove forbidden claim reference or update scene script with verified wording.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
        elif c.status == "pending":
            has_pending = True
            findings.append(QualityFinding(
                finding_code="CLAIM_UNVERIFIED_PENDING",
                layer="layer_6_semantic_factual",
                severity="warning",
                evidence_tier="human_review",
                status="PENDING_USER_REVIEW",
                affected_artifact=artifact_label,
                target={"kind": "claim", "claim_id": c.claim_id},
                measurement_method="claim_evidence_registry_status",
                observed_value={"status": c.status, "has_evidence_ref": bool(ev_refs)},
                threshold_or_profile={"required_status": "approved"},
                evidence_refs=ev_refs,
                confidence_limitations="Presence of an evidence_ref string alone does NOT prove the source supports the claim.",
                suggested_action="Verify primary source directly and obtain human sign-off before publication.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
        elif c.status == "approved" and not ev_refs:
            has_pending = True
            findings.append(QualityFinding(
                finding_code="CLAIM_APPROVED_WITHOUT_EVIDENCE_REF",
                layer="layer_6_semantic_factual",
                severity="warning",
                evidence_tier="deterministic_structural",
                status="INCONCLUSIVE",
                affected_artifact=artifact_label,
                target={"kind": "claim", "claim_id": c.claim_id},
                measurement_method="claim_evidence_presence_check",
                observed_value={"status": "approved", "evidence_refs": []},
                threshold_or_profile={"non_empty_evidence_ref": True},
                evidence_refs=(),
                confidence_limitations="Claim marked approved without an attached evidence pointer.",
                suggested_action="Attach verifiable source path, URL, test result, or recording reference.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))

    if has_fail:
        return "FAIL", findings
    if has_pending:
        return "PENDING_USER_REVIEW", findings
    return "PASS", findings


def check_composition_geometry(
    width: int,
    height: int,
    elements: list[dict[str, Any]],
    *,
    safe_margin_pct: float = 0.04,
    min_text_px: int = 16,
    artifact_label: str = "composition",
) -> tuple[str, list[QualityFinding]]:
    """Layer 3: Structured geometry & safe-area validation (bounds, overlap, caption/UI obstruction, text size).

    Honors `intentional_overlap: true` on elements to avoid false positives on deliberate layering.
    """
    if not elements:
        return "NOT_EXECUTED", [
            QualityFinding(
                finding_code="LAYOUT_NO_GEOMETRY_METADATA",
                layer="layer_3_visual_composition",
                severity="info",
                evidence_tier="deterministic_structural",
                status="NOT_EXECUTED",
                affected_artifact=artifact_label,
                target={"kind": "composition", "dimensions": [width, height]},
                measurement_method="structured_geometry_check",
                observed_value=None,
                threshold_or_profile={},
                evidence_refs=(),
                confidence_limitations="No structured element bounding boxes supplied; pixel stats alone cannot infer semantic layout defects.",
                suggested_action="Inspect batch review stills visually or supply structured element geometry metadata.",
                repair_eligibility="none",
                required_authorization="none",
            )
        ]

    mx = width * safe_margin_pct
    my = height * safe_margin_pct
    findings: list[QualityFinding] = []
    has_fail = False
    has_warn = False

    def _rect(el: dict[str, Any]) -> tuple[float, float, float, float] | None:
        try:
            x, y, w, h = float(el.get("x", 0)), float(el.get("y", 0)), float(el.get("w", 0)), float(el.get("h", 0))
        except (TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in (x, y, w, h)) or w <= 0 or h <= 0:
            return None
        return x, y, x + w, y + h

    valid_rects: list[tuple[dict[str, Any], tuple[float, float, float, float]]] = []
    for el in elements:
        eid = str(el.get("id") or "unnamed")
        rect = _rect(el)
        if rect is None:
            has_fail = True
            findings.append(QualityFinding(
                finding_code="LAYOUT_INVALID_GEOMETRY",
                layer="layer_3_visual_composition",
                severity="error",
                evidence_tier="deterministic_structural",
                status="FAIL",
                affected_artifact=artifact_label,
                target={"kind": "element", "id": eid},
                measurement_method="structured_geometry_finite_positive_check",
                observed_value={k: el.get(k) for k in ("x", "y", "w", "h")},
                threshold_or_profile={"finite": True, "positive_wh": True},
                evidence_refs=(),
                confidence_limitations="Checks declared bounding boxes only.",
                suggested_action="Provide finite coordinates and positive width/height.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
            continue
        valid_rects.append((el, rect))
        x0, y0, x1, y1 = rect
        if x0 < 0 or y0 < 0 or x1 > width or y1 > height:
            has_fail = True
            findings.append(QualityFinding(
                finding_code="LAYOUT_OUT_OF_BOUNDS_CLIP",
                layer="layer_3_visual_composition",
                severity="error",
                evidence_tier="deterministic_structural",
                status="FAIL",
                affected_artifact=artifact_label,
                target={"kind": "element", "id": eid, "bounds": [x0, y0, x1, y1]},
                measurement_method="structured_geometry_bounds",
                observed_value=[x0, y0, x1, y1],
                threshold_or_profile={"canvas": [width, height]},
                evidence_refs=(),
                confidence_limitations="Checks declared bounding boxes only; rendered font metrics or CSS overflow require visual check.",
                suggested_action="Adjust element position/size inside canvas boundaries.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
        elif (x0 < mx or y0 < my or x1 > width - mx or y1 > height - my) and not el.get("full_bleed"):
            has_warn = True
            findings.append(QualityFinding(
                finding_code="LAYOUT_SAFE_AREA_VIOLATION",
                layer="layer_3_visual_composition",
                severity="warning",
                evidence_tier="context_heuristic",
                status="WARNING",
                affected_artifact=artifact_label,
                target={"kind": "element", "id": eid},
                measurement_method="structured_safe_area_margin",
                observed_value=[x0, y0, x1, y1],
                threshold_or_profile={"safe_margin_pct": safe_margin_pct},
                evidence_refs=(),
                confidence_limitations="Margin heuristic depends on platform UI overlays (e.g. Reels/Shorts icons).",
                suggested_action="Pull critical text/UI inside safe area or mark full_bleed=true if intentional.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))
        font_px = el.get("font_px")
        if font_px is not None and float(font_px) < min_text_px:
            has_warn = True
            findings.append(QualityFinding(
                finding_code="LAYOUT_SMALL_TEXT",
                layer="layer_3_visual_composition",
                severity="warning",
                evidence_tier="context_heuristic",
                status="WARNING",
                affected_artifact=artifact_label,
                target={"kind": "element", "id": eid},
                measurement_method="declared_font_size_check",
                observed_value=font_px,
                threshold_or_profile={"min_text_px": min_text_px},
                evidence_refs=(),
                confidence_limitations="Legibility depends on viewing distance, contrast, and display size.",
                suggested_action="Increase text size for mobile/small-viewport legibility.",
                repair_eligibility="category_c",
                required_authorization="explicit_human_approval",
            ))

    # Pairwise overlap check (ignoring intentional_overlap=True and full_bleed backgrounds)
    for i in range(len(valid_rects)):
        ea, (ax0, ay0, ax1, ay1) = valid_rects[i]
        if ea.get("full_bleed") or ea.get("intentional_overlap"):
            continue
        for j in range(i + 1, len(valid_rects)):
            eb, (bx0, by0, bx1, by1) = valid_rects[j]
            if eb.get("full_bleed") or eb.get("intentional_overlap"):
                continue
            ix0, iy0 = max(ax0, bx0), max(ay0, by0)
            ix1, iy1 = min(ax1, bx1), min(ay1, by1)
            if ix1 > ix0 and iy1 > iy0:
                is_cap_ui = {ea.get("role"), eb.get("role")} == {"caption", "critical_ui"}
                code = "LAYOUT_CAPTION_OBSTRUCTS_UI" if is_cap_ui else "LAYOUT_UNINTENDED_OVERLAP"
                sev = "error" if is_cap_ui else "warning"
                if is_cap_ui:
                    has_fail = True
                else:
                    has_warn = True
                findings.append(QualityFinding(
                    finding_code=code,
                    layer="layer_3_visual_composition",
                    severity=sev,
                    evidence_tier="deterministic_structural",
                    status="FAIL" if is_cap_ui else "WARNING",
                    affected_artifact=artifact_label,
                    target={"kind": "element_pair", "ids": [str(ea.get("id")), str(eb.get("id"))]},
                    measurement_method="axis_aligned_bbox_intersection",
                    observed_value={"overlap_px": [round(ix1 - ix0, 1), round(iy1 - iy0, 1)]},
                    threshold_or_profile={"allow_overlap": False},
                    evidence_refs=(),
                    confidence_limitations="AABB check cannot distinguish transparent PNG padding from visible glyphs.",
                    suggested_action="Reposition caption/element or set intentional_overlap=true if deliberate.",
                    repair_eligibility="category_c",
                    required_authorization="explicit_human_approval",
                ))

    status = "FAIL" if has_fail else ("WARNING" if has_warn else "PASS")
    return status, findings


def evaluate_scoped_approvals(
    project: FilmProject,
    artifact_sha256: str,
    dependency_fingerprints: dict[str, str],
    *,
    authorization_verifier: Any | None = None,
) -> tuple[str, dict[str, Any]]:
    """Layer 8: Fail-closed approval boundary (IR-01 & IR-02).

    TRUST BOUNDARY (Local Filesystem Assumptions):
      - Serialized JSON records can NEVER self-authenticate (`from_dict` forces `unverified_imported_claim`).
      - Local `ProjectStore.record_approval()` writes `local_unverified_acknowledgment` — a caller-supplied
        boolean (`explicit_human_confirmation=True`) does NOT prove human identity against an agent/local caller.
      - Without an external trusted `authorization_verifier(approval, artifact_sha256, expected_fp) -> bool`
        supplied by a host outside the JSON/agent boundary, Layer 8 remains `PENDING_USER_REVIEW` (never `PASS`).
      - Missing `dependency_fingerprints` for a scope fails closed as `INCONCLUSIVE`.
    """
    scopes: dict[str, Any] = {}
    for sc in APPROVAL_SCOPES:
        matching = [ap for ap in project.approvals if ap.target_id == sc]
        if not matching:
            scopes[sc] = {"status": "PENDING_USER_REVIEW", "approval_id": None}
            continue
        latest = matching[-1]
        if latest.reviewer_kind != "human":
            scopes[sc] = {
                "status": "PENDING_USER_REVIEW",
                "reason": "non_human_reviewer_kind",
                "approval_id": latest.approval_id,
                "reviewer_kind": latest.reviewer_kind,
            }
            continue
        origin = getattr(latest, "approval_origin", "unverified_imported_claim")
        expected_fp = dependency_fingerprints.get(sc, "")
        if not expected_fp:
            scopes[sc] = {
                "status": "INCONCLUSIVE",
                "reason": "missing_dependency_fingerprint_for_scope",
                "approval_id": latest.approval_id,
            }
            continue
        if sc == "master" and latest.reviewed_artifact_sha256 != artifact_sha256:
            scopes[sc] = {"status": "INCONCLUSIVE", "reason": "artifact_sha256_changed_since_approval", "approval_id": latest.approval_id}
            continue
        if latest.dependency_fingerprint != expected_fp:
            scopes[sc] = {"status": "INCONCLUSIVE", "reason": "dependencies_changed_since_approval", "approval_id": latest.approval_id}
            continue

        # Only an independently injected host authorization verifier can promote to PASS.
        if authorization_verifier is not None and bool(authorization_verifier(latest, artifact_sha256, expected_fp)):
            scopes[sc] = {
                "status": "PASS",
                "approval_id": latest.approval_id,
                "reviewer_id": latest.reviewer_id,
                "approval_origin": "independently_verified_external",
                "trust_note": "Verified by host-supplied external authorization_verifier.",
            }
        elif origin == "local_unverified_acknowledgment":
            scopes[sc] = {
                "status": "PENDING_USER_REVIEW",
                "reason": "local_unverified_acknowledgment",
                "approval_id": latest.approval_id,
                "trust_note": "Local acknowledgment recorded without external identity verification; human sign-off still pending.",
            }
        else:
            scopes[sc] = {
                "status": "INCONCLUSIVE",
                "reason": f"unverified_imported_claim:{origin}",
                "approval_id": latest.approval_id,
                "trust_note": "Imported/external JSON approval record cannot self-authenticate.",
            }

    master_st = scopes["master"]["status"]
    return ("PASS" if master_st == "PASS" else "PENDING_USER_REVIEW"), scopes


def select_review_frames(
    total_frames: int,
    fps: float,
    *,
    scene_ranges: list[tuple[str, int, int]] | None = None,
    transition_windows: list[tuple[int, int]] | None = None,
    caption_change_frames: list[int] | None = None,
    anomaly_frames: list[int] | None = None,
    user_frames: list[int] | None = None,
    max_frames: int = 12,
) -> list[dict[str, Any]]:
    """Deterministically pick bounded high-signal review frames preserving indices and timestamps."""
    if total_frames <= 0:
        return []
    candidates: list[tuple[int, int, str]] = []  # (priority, frame_idx, reason)
    for f in user_frames or []:
        candidates.append((0, f, "user_requested"))
    for f in anomaly_frames or []:
        candidates.append((1, f, "detected_anomaly"))
    for s, e in transition_windows or []:
        candidates.append((2, s, "transition_start"))
        candidates.append((2, (s + e) // 2, "transition_midpoint"))
    for sid, s, e in scene_ranges or []:
        candidates.append((3, min(e - 1, s + 2), f"scene_open:{sid}"))
        candidates.append((4, (s + e) // 2, f"scene_mid:{sid}"))
        candidates.append((5, max(s, e - 3), f"scene_end:{sid}"))
    for f in caption_change_frames or []:
        candidates.append((4, f, "caption_change"))
    if not candidates:
        step = max(1, total_frames // min(max_frames, 6))
        for f in range(0, total_frames, step):
            candidates.append((5, f, "uniform_sample"))
        candidates.append((3, total_frames - 1, "final_frame"))

    chosen: dict[int, str] = {}
    for _prio, f, reason in sorted(candidates, key=lambda x: (x[0], x[1])):
        cf = max(0, min(total_frames - 1, int(f)))
        if cf not in chosen:
            chosen[cf] = reason
        if len(chosen) >= max(1, max_frames):
            break

    return [
        {"frame_index": fi, "timestamp_s": round(fi / max(0.001, fps), 4), "reason": chosen[fi]}
        for fi in sorted(chosen)
    ]


@dataclass
class UnifiedQualityReport:
    artifact_path: str
    artifact_sha256: str
    project_id: str | None
    project_revision: int | None
    dependency_fingerprints: dict[str, str]
    qa_profile: QualityProfile
    layers: dict[str, str]
    findings: list[QualityFinding]
    approval_scopes: dict[str, Any] = field(default_factory=dict)
    legacy_verify_render: dict[str, Any] | None = None
    review_frames: list[dict[str, Any]] = field(default_factory=list)
    schema_version: str = QA_SCHEMA_VERSION
    generated_at_utc: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    environment: dict[str, Any] = field(default_factory=compute_report_environment)

    def overall_ok(self) -> bool:
        if any(f.status == "FAIL" for f in self.findings):
            return False
        if self.layers.get("layer_4_audio_quality") == "INCONCLUSIVE":
            return False
        return True

    def is_current(self, live_artifact_sha256: str, live_dependency_fingerprints: dict[str, str] | None = None) -> tuple[bool, str]:
        """Determine whether this QA report remains current relative to live artifact & dependencies."""
        if live_artifact_sha256 != self.artifact_sha256:
            return False, "artifact_sha256_mismatch"
        if live_dependency_fingerprints is not None and live_dependency_fingerprints != self.dependency_fingerprints:
            return False, "dependency_fingerprints_changed"
        return True, "current"

    def evidence_summary_by_tier(self) -> dict[str, dict[str, int]]:
        summary: dict[str, dict[str, int]] = {}
        for f in self.findings:
            bucket = summary.setdefault(f.evidence_tier, {})
            bucket[f.status] = bucket.get(f.status, 0) + 1
        return summary

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "ok": self.overall_ok(),
            "has_inconclusive_layers": any(v == "INCONCLUSIVE" for v in self.layers.values()),
            "generated_at_utc": self.generated_at_utc,
            "detector_version": DETECTOR_VERSION,
            "artifact_binding": {
                "artifact_name": Path(self.artifact_path).name,
                "artifact_sha256": self.artifact_sha256,
                "project_id": self.project_id,
                "project_revision": self.project_revision,
                "dependency_fingerprints": self.dependency_fingerprints,
            },
            "qa_profile": self.qa_profile.to_dict(),
            "environment": self.environment,
            "layers": self.layers,
            "evidence_tier_summary": self.evidence_summary_by_tier(),
            "no_universal_score_note": (
                "Deterministic checks, quantitative metrics, heuristics, agent assessments, and human sign-off "
                "are kept strictly separate and NEVER merged into a single universal creative score."
            ),
            "human_approval_status": self.layers.get("layer_8_human_approval", "PENDING_USER_REVIEW"),
            "approval_scopes": self.approval_scopes,
            "review_frames": self.review_frames,
            "findings_count": len(self.findings),
            "findings": [f.to_dict() for f in self.findings],
            "legacy_verify_render": self.legacy_verify_render,
        }
