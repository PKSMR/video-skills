"""WP05 Asset Intelligence: lightweight local inventory, four-way license classifier, and optional C2PA reader.

Design rules:
  - Strictly distinguishes 4 non-interchangeable licensing axes:
      1. software_license
      2. model_weight_license
      3. generated_output_terms
      4. third_party_asset_license
  - Never manufactures license identifiers when terms are unknown; never claims legal clearance.
  - Never assumes user-provided media is automatically cleared for public redistribution.
  - Optional C2PA inspection uses `c2pa-python` read-only ONLY when installed; missing credentials
    never imply manipulation, and valid signatures never prove factual truth or copyright permission.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
from typing import Any

from .schema import AssetProvenance, FilmProject

KNOWN_PERMISSIVE_SPDX = frozenset({
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense", "CC0-1.0",
    "OFL-1.1", "CC-BY-4.0", "CC-BY-3.0", "Zlib", "MPL-2.0",
})
KNOWN_SHAREALIKE = frozenset({"CC-BY-SA-4.0", "CC-BY-SA-3.0", "GPL-3.0-only", "GPL-3.0-or-later", "ODbL-1.0"})
KNOWN_NONCOMMERCIAL = frozenset({"CC-BY-NC-4.0", "CC-BY-NC-3.0", "CC-BY-NC-SA-4.0", "CC-BY-NC-ND-4.0"})
KNOWN_NO_DERIVS = frozenset({"CC-BY-ND-4.0", "CC-BY-NC-ND-4.0"})
UNKNOWN_TOKENS = frozenset({"", "UNKNOWN", "UNSPECIFIED", "UNSPECIFIED_IMPORTED_OTIO", "TBD", "PENDING", "CUSTOM"})


def evaluate_license_token(raw_license: str) -> dict[str, Any]:
    """Classify an SPDX/Creative Commons/custom license string without claiming automated legal clearance."""
    s = (raw_license or "").strip()
    if s.upper() in UNKNOWN_TOKENS:
        return {
            "raw": s or None,
            "classification": "unknown_or_unspecified",
            "commercial_use": "unknown",
            "redistribution": "needs_human_review",
            "modification": "unknown",
            "needs_human_review": True,
            "legal_clearance_claimed": False,
        }

    # Parse simple SPDX compound expressions (AND / OR)
    tokens = [t.strip("() ") for t in re.split(r"\s+(?:AND|OR|WITH)\s+", s) if t.strip("() ")]
    has_nc = any(t in KNOWN_NONCOMMERCIAL or "-NC" in t.upper() for t in tokens)
    has_nd = any(t in KNOWN_NO_DERIVS or "-ND" in t.upper() for t in tokens)
    has_sa = any(t in KNOWN_SHAREALIKE or "-SA" in t.upper() for t in tokens)
    all_known = all(
        (t in KNOWN_PERMISSIVE_SPDX or t in KNOWN_SHAREALIKE or t in KNOWN_NONCOMMERCIAL or t in KNOWN_NO_DERIVS)
        for t in tokens
    )
    if has_nc:
        cls_name = "non_commercial_restricted"
        comm = "prohibited_without_separate_license"
        redist = "restricted_noncommercial"
    elif has_nd:
        cls_name = "no_derivatives_restricted"
        comm = "conditional" if all_known else "unknown"
        redist = "restricted_no_derivatives"
    elif has_sa:
        cls_name = "share_alike_copyleft"
        comm = "allowed_with_obligations"
        redist = "conditional_share_alike"
    elif all_known:
        cls_name = "recognized_permissive_spdx"
        comm = "generally_permitted_subject_to_terms"
        redist = "permitted_with_notices"
    else:
        cls_name = "custom_or_unrecognized"
        comm = "unknown"
        redist = "needs_human_review"

    return {
        "raw": s,
        "spdx_tokens": tokens,
        "classification": cls_name,
        "commercial_use": comm,
        "redistribution": redist,
        "modification": "prohibited_without_separate_license" if has_nd else ("allowed_subject_to_terms" if all_known else "unknown"),
        "needs_human_review": (not all_known) or has_nc or has_nd or has_sa,
        "legal_clearance_claimed": False,
    }


def classify_four_way_license(prov: AssetProvenance) -> dict[str, Any]:
    """Explicitly evaluate all 4 distinct licensing categories (never conflating repo MIT with weights/output)."""
    axis_asset = evaluate_license_token(prov.asset_license)
    axis_software = evaluate_license_token(prov.software_license) if prov.software_license else {"raw": None, "classification": "not_applicable", "needs_human_review": False, "legal_clearance_claimed": False}
    axis_weights = evaluate_license_token(prov.model_weight_license) if prov.model_weight_license else {"raw": None, "classification": "not_applicable", "needs_human_review": False, "legal_clearance_claimed": False}
    output_unknown = (prov.source_kind == "synthetic_ai" and not prov.output_rights_note.strip())
    axis_output = {
        "raw": prov.output_rights_note or None,
        "classification": "documented_output_terms" if prov.output_rights_note.strip() else ("missing_generated_output_terms" if prov.source_kind == "synthetic_ai" else "not_applicable"),
        "needs_human_review": output_unknown,
        "legal_clearance_claimed": False,
    }
    return {
        "software_license": axis_software,
        "model_weight_license": axis_weights,
        "generated_output_terms": axis_output,
        "third_party_asset_license": axis_asset,
        "needs_human_review": any(
            ax.get("needs_human_review") for ax in (axis_software, axis_weights, axis_output, axis_asset)
        ),
        "legal_clearance_claimed": False,
        "legal_clearance_note": "Automated classification assists triage only; it is NOT legal advice or clearance.",
    }


def inspect_c2pa_optional(media_path: Path) -> dict[str, Any]:
    """Optional read-only C2PA inspection using `c2pa-python` ONLY when installed."""
    if importlib.util.find_spec("c2pa") is None:
        return {
            "status": "validation_unavailable",
            "installed": False,
            "manifest_present": None,
            "signature_verified": None,
            "trust_status": "not_evaluated",
            "c2pa_conformance_claimed": False,
            "note": (
                "Optional 'c2pa-python' package is not installed; inspection skipped cleanly. "
                "Absence of C2PA credentials does NOT imply manipulation, and valid signatures do NOT prove "
                "factual truth, ownership, or copyright permission."
            ),
        }
    if not media_path.is_file():
        return {"status": "missing_file", "installed": True, "manifest_present": None, "c2pa_conformance_claimed": False}

    supported_exts = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".tif", ".tiff", ".mp4", ".mov", ".m4a", ".mp3", ".wav", ".pdf"}
    if media_path.suffix.lower() not in supported_exts:
        return {
            "status": "unsupported_format",
            "installed": True,
            "manifest_present": None,
            "format": media_path.suffix.lower(),
            "c2pa_conformance_claimed": False,
        }

    try:
        import c2pa  # type: ignore[import-not-found]
        reader = c2pa.Reader.try_create(str(media_path)) if hasattr(c2pa.Reader, "try_create") else None
        if reader is None:
            return {
                "status": "manifest_absent",
                "installed": True,
                "manifest_present": False,
                "signature_verified": None,
                "trust_status": "no_manifest",
                "c2pa_conformance_claimed": False,
                "note": "Missing content credentials do NOT indicate manipulated media.",
            }
        raw_json = json.loads(reader.json())
        val_status = raw_json.get("validation_status") or []
        return {
            "status": "manifest_present",
            "installed": True,
            "manifest_present": True,
            "active_manifest": raw_json.get("active_manifest"),
            "signature_verified": len(val_status) == 0,
            "validation_status": val_status,
            "trust_status": "delegated_to_c2pa_rs_validator",
            "c2pa_conformance_claimed": False,
            "note": "A valid cryptographic signature indicates signing continuity only; it does NOT prove factual truth or licensing rights.",
        }
    except Exception as exc:
        return {
            "status": "validation_error",
            "installed": True,
            "manifest_present": None,
            "error": str(exc)[:240],
            "c2pa_conformance_claimed": False,
        }


def build_asset_inventory(project: FilmProject) -> dict[str, Any]:
    """Build a lightweight, database-free asset provenance & four-way license inventory from FilmProject."""
    entries: list[dict[str, Any]] = []
    review_required: list[str] = []

    for a in project.assets:
        extra = dict((a.untrusted_metadata or {}).get("inventory_meta") or {})
        four_way = classify_four_way_license(a.provenance)
        # Never automatically assume user-provided or unknown-license media is cleared for public redistribution
        declared_redist = str(extra.get("redistribution_status") or "")
        if declared_redist not in ("cleared", "restricted", "unknown", "needs_human_review"):
            if a.provenance.source_kind in ("original", "procedural") and not four_way["needs_human_review"]:
                declared_redist = "cleared"
            elif a.trust_level == "user_local" and a.provenance.source_kind == "recorded":
                declared_redist = "needs_human_review"
            else:
                declared_redist = "unknown"

        needs_review = four_way["needs_human_review"] or declared_redist in ("unknown", "needs_human_review", "restricted")
        if needs_review:
            review_required.append(a.asset_id)

        entries.append({
            "asset_id": a.asset_id,
            "sha256": a.sha256,
            "kind": a.kind,
            "relative_path": a.path,
            "source_kind": a.provenance.source_kind,
            "trust_level": a.trust_level,
            "source_url": extra.get("source_url"),
            "creator": extra.get("creator"),
            "acquisition_date": extra.get("acquisition_date"),
            "modification_history": list(extra.get("modification_history") or []),
            "attribution_required": a.provenance.attribution_required,
            "attribution_text": a.provenance.attribution_text,
            "redistribution_status": declared_redist,
            "known_restrictions": list(extra.get("known_restrictions") or []),
            "four_way_license": four_way,
            "c2pa_status": extra.get("c2pa_status") or {"status": "not_inspected", "c2pa_conformance_claimed": False},
        })

    return {
        "schema": "video_skills.asset_inventory.v1",
        "project_id": project.project_id,
        "asset_count": len(entries),
        "needs_human_review_asset_ids": review_required,
        "legal_clearance_claimed": False,
        "assets": entries,
    }
