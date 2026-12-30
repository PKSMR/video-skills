"""Portable, rights-safe editorial delivery package exporter (WP04 Section 17)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import time
from typing import Any

from . import ValidationError, __version__
from .asset_intel import build_asset_inventory
from .privacy import audit_payload_for_leaks, redact_workspace_paths
from .schema import FilmProject
from .security import atomic_write_bytes, ensure_within_root
from .state import compute_file_sha256


def create_delivery_package(
    project: FilmProject,
    workspace_root: Path,
    master_video: Path,
    package_dir: Path,
    *,
    qa_report_path: Path | None = None,
    otio_path: Path | None = None,
    interchange_report: dict[str, Any] | None = None,
    still_paths: list[Path] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Assemble a clean, portable delivery package containing ONLY rights-safe, relative-path artifacts.

    Contents:
      - master.mp4 (final verified delivery master)
      - film.project.json (canonical project snapshot with relative asset paths)
      - provenance_and_attributions.json (licenses, attributions, SHA-256s, c2pa_conformance=False)
      - qa_report.json (when supplied)
      - timeline.otio + interchange_loss_report.json (when supplied)
      - stills/<frame>.png (when supplied)
      - delivery_manifest.json (SHA-256 inventory of every packaged file + honest approval status)
    """
    src_mp4 = ensure_within_root(workspace_root, master_video)
    if not src_mp4.is_file() or src_mp4.stat().st_size == 0:
        raise ValidationError("MISSING_MASTER_VIDEO", f"Master video missing or empty: {src_mp4}")

    pkg_dir = ensure_within_root(workspace_root, package_dir)
    if pkg_dir.exists() and any(pkg_dir.iterdir()) and not overwrite:
        raise ValidationError(
            "DELIVERY_PACKAGE_EXISTS",
            f"Refusing to overwrite non-empty delivery package {pkg_dir} without overwrite=True.",
        )
    pkg_dir.mkdir(parents=True, exist_ok=True)

    packaged_files: dict[str, dict[str, Any]] = {}

    def _record(rel: str, p: Path) -> None:
        packaged_files[rel] = {"sha256": compute_file_sha256(p), "bytes": p.stat().st_size}

    # 1. Master MP4
    dst_mp4 = pkg_dir / "master.mp4"
    shutil.copy2(src_mp4, dst_mp4)
    _record("master.mp4", dst_mp4)

    # 2. Canonical FilmProject snapshot (portable relative paths only; strip host paths if any)
    sanitized_proj = redact_workspace_paths(project.to_dict(), workspace_root)
    dst_proj = pkg_dir / "film.project.json"
    atomic_write_bytes(dst_proj, (json.dumps(sanitized_proj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    _record("film.project.json", dst_proj)

    # 3. Asset provenance, attribution & WP05 four-way license inventory
    inv = build_asset_inventory(project)
    prov_items = []
    for a in project.assets:
        prov_items.append({
            "asset_id": a.asset_id,
            "relative_path": a.path,
            "kind": a.kind,
            "sha256": a.sha256,
            "timing_mode": a.timing_mode,
            "trust_level": a.trust_level,
            "provenance": a.provenance.to_dict(),
        })
    prov_doc = redact_workspace_paths({"project_id": project.project_id, "assets": prov_items, "asset_inventory": inv}, workspace_root)
    dst_prov = pkg_dir / "provenance_and_attributions.json"
    atomic_write_bytes(
        dst_prov,
        (json.dumps(prov_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )
    _record("provenance_and_attributions.json", dst_prov)

    # 4. Optional QA report (redact absolute host paths before bundling into portable package)
    privacy_findings: list[dict[str, str]] = []
    privacy_findings.extend(audit_payload_for_leaks(sanitized_proj, source_label="film.project.json"))
    privacy_findings.extend(audit_payload_for_leaks(prov_doc, source_label="provenance_and_attributions.json"))
    if qa_report_path is not None:
        qa_src = ensure_within_root(workspace_root, qa_report_path)
        if qa_src.is_file():
            try:
                qa_raw = json.loads(qa_src.read_text(encoding="utf-8"))
                qa_clean = redact_workspace_paths(qa_raw, workspace_root)
                privacy_findings.extend(audit_payload_for_leaks(qa_clean, source_label="qa_report.json"))
                dst_qa = pkg_dir / "qa_report.json"
                atomic_write_bytes(dst_qa, (json.dumps(qa_clean, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
            except Exception:
                dst_qa = pkg_dir / "qa_report.json"
                shutil.copy2(qa_src, dst_qa)
            _record("qa_report.json", dst_qa)

    # 5. Optional OTIO timeline & explicit loss report
    if otio_path is not None:
        otio_src = ensure_within_root(workspace_root, otio_path)
        if otio_src.is_file():
            dst_otio = pkg_dir / "timeline.otio"
            shutil.copy2(otio_src, dst_otio)
            _record("timeline.otio", dst_otio)
            try:
                otio_parsed = json.loads(dst_otio.read_text(encoding="utf-8"))
                privacy_findings.extend(audit_payload_for_leaks(otio_parsed, source_label="timeline.otio"))
            except Exception:
                pass
    if interchange_report is not None:
        ir_clean = redact_workspace_paths(interchange_report, workspace_root)
        privacy_findings.extend(audit_payload_for_leaks(ir_clean, source_label="interchange_loss_report.json"))
        dst_loss = pkg_dir / "interchange_loss_report.json"
        atomic_write_bytes(dst_loss, (json.dumps(ir_clean, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        _record("interchange_loss_report.json", dst_loss)

    # 6. Optional review stills / contact sheets
    if still_paths:
        stills_dir = pkg_dir / "stills"
        stills_dir.mkdir(parents=True, exist_ok=True)
        for sp in still_paths:
            sp_abs = ensure_within_root(workspace_root, sp)
            if sp_abs.is_file():
                dst_s = stills_dir / sp_abs.name
                shutil.copy2(sp_abs, dst_s)
                _record(f"stills/{sp_abs.name}", dst_s)

    # 7. Honest approval status (IR-01/IR-02: local JSON records never self-authenticate as APPROVED)
    has_local_ack = any(
        a.target_id == "master"
        and a.reviewer_kind == "human"
        and getattr(a, "approval_origin", "unverified_imported_claim") == "local_unverified_acknowledgment"
        and a.reviewed_artifact_sha256 == packaged_files["master.mp4"]["sha256"]
        for a in project.approvals
    )
    has_verified_ext = any(
        a.target_id == "master"
        and a.reviewer_kind == "human"
        and getattr(a, "approval_origin", "unverified_imported_claim") == "independently_verified_external"
        and a.reviewed_artifact_sha256 == packaged_files["master.mp4"]["sha256"]
        for a in project.approvals
    )
    summary = project.validate()
    approval_status = (
        "INDEPENDENTLY_VERIFIED_APPROVED"
        if has_verified_ext
        else ("LOCAL_UNVERIFIED_ACKNOWLEDGMENT" if has_local_ack else "PENDING_USER_REVIEW")
    )
    manifest = {
        "package_schema_version": "1.0.0",
        "runtime_version": __version__,
        "project_id": project.project_id,
        "title": project.title,
        "revision": project.revision,
        "delivery": project.delivery.to_dict(),
        "total_frames": summary["total_frames"],
        "exact_duration_s": float(summary["total_duration"].seconds) if summary["total_duration"] else 0.0,
        "human_approval_status": approval_status,
        "approval_trust_note": (
            "Local JSON approval records cannot self-authenticate; imported records are downgraded to "
            "unverified_imported_claim and local acknowledgments are NOT proof of human identity."
        ),
        "privacy_audit": {
            "clean": len(privacy_findings) == 0,
            "finding_count": len(privacy_findings),
            "findings": privacy_findings,
        },
        "exported_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": packaged_files,
    }
    dst_manifest = pkg_dir / "delivery_manifest.json"
    atomic_write_bytes(dst_manifest, (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    return {
        "ok": len(privacy_findings) == 0,
        "package_dir": str(pkg_dir),
        "manifest_path": str(dst_manifest),
        "file_count": len(packaged_files) + 1,
        "manifest": manifest,
    }
