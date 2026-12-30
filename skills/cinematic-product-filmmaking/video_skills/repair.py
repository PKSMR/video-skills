"""WP06/WP06.5 Bounded Targeted Repair Planning, Authority Classification, Locked Execution & Evidence Package.

Design rules:
  - Default mode is PLAN ONLY (inspect & propose; never silently modify media or creative intent).
  - Strict authority categories bound to each operation_id (`OPERATION_CATEGORY_MAP`):
      * category_a: narrow deterministic rebuild of corrupted/missing derived artifact
      * category_b: measurable technical adjustment (loudness remaster, proven-BT.709 retag)
      * category_c: creative/semantic revision (requires explicit human authorization)
      * category_d: PROHIBITED (fabricated approval, disabled safety, untrusted shell, raw overwrite)
  - Never blindly proposes `retag_bt709_container` for HDR, wide-gamut, BT.601, full-range mismatch,
    or unknown colorimetry without explicit trustworthy evidence that encoded pixels are SDR BT.709.
  - Exclusive cross-process lock file prevents concurrent repairs on the same target artifact.
  - Preserves original container extension, validates symlink-safe temp paths, uses atomic `os.replace()`
    for publication & rollback, keeps backup on rollback failure, counts only executed attempts against
    `max_iterations`, tracks accurate `modified_artifacts`, and emits explicit approval/cache invalidation flags.
  - NOTE: Local JSON approval/plan files are NOT cryptographically authenticated against a local caller
    with filesystem write access.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any, Callable, Iterator

from . import ConcurrentModificationError, ValidationError
from .privacy import audit_payload_for_leaks, redact_workspace_paths
from .quality import UnifiedQualityReport
from .security import atomic_write_bytes, ensure_within_root
from .state import compute_file_sha256

if os.name == "nt":
    import msvcrt
else:
    import fcntl

OPERATION_CATEGORY_MAP: dict[str, str] = {
    "retag_bt709_container": "category_b",
    "renormalize_audio_master": "category_b",
    "rebuild_corrupted_derived_artifact": "category_a",
    "noop_human_review_required": "category_c",
}

ALLOWLISTED_REPAIR_OPS = frozenset(OPERATION_CATEGORY_MAP.keys())


@contextmanager
def _artifact_lock(lock_path: Path, timeout_s: float = 10.0) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout_s
    fh = open(lock_path, "a+b")
    locked = False
    try:
        if os.name == "nt":
            # Guard byte-0 initialization with unbuffered os.write (matches cache.py/state.py).
            try:
                if os.fstat(fh.fileno()).st_size == 0:
                    os.write(fh.fileno(), b"0")
            except OSError:
                pass
            while True:
                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise ConcurrentModificationError("REPAIR_LOCK_TIMEOUT", f"Timed out acquiring repair lock {lock_path}")
                    time.sleep(0.015)
        else:
            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ConcurrentModificationError("REPAIR_LOCK_TIMEOUT", f"Timed out acquiring repair lock {lock_path}")
                    time.sleep(0.015)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def classify_color_retag_eligibility(
    observed_msg: str,
    *,
    color_info: dict[str, Any] | None = None,
    confirmed_source_bt709: bool = False,
) -> tuple[bool, str]:
    """Decide strictly whether `retag_bt709_container` is safe (NEVER blindly retag HDR/BT.601/unknown)."""
    low = observed_msg.lower()
    if any(tok in low for tok in ("bt2020", "smpte2084", "arib-std-b67", "pq", "hlg", "smpte431", "smpte432")):
        return False, "hdr_or_wide_gamut_requires_tone_mapping_or_conversion_not_retag"
    if color_info:
        if color_info.get("hdr_or_wide_gamut_detected"):
            return False, "hdr_or_wide_gamut_requires_tone_mapping_or_conversion_not_retag"
        cr = str(color_info.get("color_range") or "unspecified").lower()
        if cr in ("pc", "jpeg", "full"):
            return False, "full_range_content_requires_explicit_range_conversion_not_blind_retag"
    if not confirmed_source_bt709:
        return False, "missing_trustworthy_evidence_that_encoded_pixels_are_sdr_bt709"
    return True, "eligible_with_explicit_source_bt709_evidence"


@dataclass(frozen=True)
class RepairProposal:
    proposal_id: str
    target_finding_code: str
    category: str  # category_a | category_b | category_c | category_d
    operation_id: str
    evidence: dict[str, Any]
    affected_dependencies: tuple[str, ...]
    expected_improvement: str
    possible_side_effects: str
    required_permissions: tuple[str, ...]
    estimated_cost: str
    expected_cache_reuse: str
    approval_requirements: str
    verification_method: str
    rollback_strategy: str

    def fingerprint(self) -> str:
        raw = json.dumps(
            {
                "target_finding_code": self.target_finding_code,
                "operation_id": self.operation_id,
                "affected_dependencies": list(self.affected_dependencies),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "fingerprint": self.fingerprint(),
            "target_finding_code": self.target_finding_code,
            "category": self.category,
            "operation_id": self.operation_id,
            "evidence": self.evidence,
            "affected_dependencies": list(self.affected_dependencies),
            "expected_improvement": self.expected_improvement,
            "possible_side_effects": self.possible_side_effects,
            "required_permissions": list(self.required_permissions),
            "estimated_cost": self.estimated_cost,
            "expected_cache_reuse": self.expected_cache_reuse,
            "approval_requirements": self.approval_requirements,
            "verification_method": self.verification_method,
            "rollback_strategy": self.rollback_strategy,
        }


def build_repair_plan(
    report: UnifiedQualityReport,
    *,
    confirmed_source_bt709: bool = False,
    color_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate structured, safe allowlisted repair proposals from a UnifiedQualityReport (plan-only)."""
    proposals: list[RepairProposal] = []
    for idx, f in enumerate(report.findings, 1):
        if f.status not in ("FAIL", "WARNING"):
            continue
        code = f.finding_code
        obs_str = str(f.observed_value)
        if code in ("TEMPORAL_POTENTIAL_GENERAL_FLASH_HAZARD", "TEMPORAL_POTENTIAL_RED_FLASH_HAZARD"):
            proposals.append(RepairProposal(
                proposal_id=f"rep_{idx:03d}", target_finding_code=code, category="category_c",
                operation_id="noop_human_review_required", evidence={"observed": f.observed_value, "target": f.target},
                affected_dependencies=("visual_composition",), expected_improvement="Mitigate potential photosensitivity flash risk.",
                possible_side_effects="Changes visual pacing/contrast of flagged interval.", required_permissions=("human_creative_authorization",),
                estimated_cost="human_review + targeted segment rerender", expected_cache_reuse="Preserve all unaffected segments.",
                approval_requirements="Mandatory human review; automated dismissal prohibited.",
                verification_method="Re-run streaming flash/red pre-screen + specialized PSE review.",
                rollback_strategy="Restore prior project revision & artifact snapshot.",
            ))
        elif code in ("AUDIO_PROFILE_LOUDNESS_DEVIATION", "AUDIO_PROFILE_TRUE_PEAK_EXCEEDED") or (
            code == "MEDIA_TECHNICAL_FAILURE" and any(k in obs_str.lower() for k in ("lufs", "loudness", "true peak", "clipp"))
        ):
            proposals.append(RepairProposal(
                proposal_id=f"rep_{idx:03d}", target_finding_code=code, category="category_b",
                operation_id="renormalize_audio_master",
                evidence={"observed": f.observed_value, "target": f.target, "threshold": f.threshold_or_profile},
                affected_dependencies=("audio_master", "master_container"),
                expected_improvement="Align integrated loudness / true peak to target mastering profile while preserving all streams.",
                possible_side_effects="Dynamic limiting may engage if peak headroom is insufficient; changes artifact SHA-256 and invalidates prior approvals.",
                required_permissions=("allow_category_b",),
                estimated_cost="low (audio-only two-pass loudnorm + -map 0 -c copy video remux, 0 video renders)",
                expected_cache_reuse="100% of video segments reused; prior master approvals invalidated.",
                approval_requirements="Explicit technical repair authorization + full secondary-property verification.",
                verification_method="Re-run verify_render with profile LUFS/TP bounds, clipping check, stream count, duration, and color tags.",
                rollback_strategy="Restore prior artifact via atomic os.replace() if verification fails or regresses.",
            ))
        elif code == "MEDIA_TECHNICAL_FAILURE" and any(k in obs_str.lower() for k in ("color_space", "color space", "color_primaries", "color_transfer", "bt709")):
            eligible, reason = classify_color_retag_eligibility(
                obs_str, color_info=color_info, confirmed_source_bt709=confirmed_source_bt709
            )
            if eligible:
                proposals.append(RepairProposal(
                    proposal_id=f"rep_{idx:03d}", target_finding_code=code, category="category_b",
                    operation_id="retag_bt709_container",
                    evidence={"observed": f.observed_value, "retag_eligibility": reason, "source_bt709_confirmed": True},
                    affected_dependencies=("master_container", "codec_vui_sps"),
                    expected_improvement="Set BT.709 metadata on both container AND H.264/HEVC bitstream VUI (no pixel re-encode).",
                    possible_side_effects="Valid ONLY because source encoding was explicitly confirmed as SDR BT.709; invalidates prior approvals.",
                    required_permissions=("allow_category_b", "confirm_source_bt709"),
                    estimated_cost="very low (-map 0 -c copy + bitstream metadata BSF)",
                    expected_cache_reuse="All streams preserved untouched; prior master approvals invalidated.",
                    approval_requirements="Explicit Category B authorization + confirmed SDR BT.709 pixel provenance.",
                    verification_method="Verify container AND codec color_space/primaries/transfer == bt709 plus stream count & duration.",
                    rollback_strategy="Restore prior artifact via atomic os.replace().",
                ))
            else:
                proposals.append(RepairProposal(
                    proposal_id=f"rep_{idx:03d}", target_finding_code=code, category="category_c",
                    operation_id="noop_human_review_required",
                    evidence={"observed": f.observed_value, "retag_blocked_reason": reason},
                    affected_dependencies=("color_pipeline",),
                    expected_improvement="Verify actual pixel encoding before retagging or run real color conversion / HDR tone-mapping.",
                    possible_side_effects="Blind retagging risks shifting colors or mis-labeling HDR/BT.601 footage.",
                    required_permissions=("explicit_human_approval",),
                    estimated_cost="human verification or color-managed transcode",
                    expected_cache_reuse="Preserve unaffected scenes until encoding verified.",
                    approval_requirements="Human confirmation of original pixel encoding (or explicit transcode brief).",
                    verification_method="Inspect codec SPS/VUI, range, and reference frame visually.",
                    rollback_strategy="Keep original file untouched.",
                ))
        else:
            proposals.append(RepairProposal(
                proposal_id=f"rep_{idx:03d}", target_finding_code=code, category="category_c",
                operation_id="noop_human_review_required", evidence={"observed": f.observed_value, "target": f.target},
                affected_dependencies=(f.layer,), expected_improvement=f.suggested_action,
                possible_side_effects="Subjective or structural revision; may alter creative intent.",
                required_permissions=("explicit_human_approval",),
                estimated_cost="depends on scope", expected_cache_reuse="Preserve all unaffected segments.",
                approval_requirements="Human confirmation before editing.",
                verification_method="Re-run unified QA on affected layer and inspect evidence frames.",
                rollback_strategy="Restore prior project revision & artifact snapshot.",
            ))

    return {
        "schema_version": "1.0.0",
        "mode": "plan_only",
        "artifact_sha256": report.artifact_sha256,
        "project_revision": report.project_revision,
        "proposal_count": len(proposals),
        "proposals": [p.to_dict() for p in proposals],
    }


def validate_repair_proposal_safety(proposal_dict: dict[str, Any]) -> None:
    """Reject untrusted shell fields, Category D, unknown ops, AND category-tier spoofing."""
    forbidden_keys = {"shell_command", "cmd", "command", "exec", "script", "eval"}
    found = set(proposal_dict.keys()) & forbidden_keys
    if found:
        raise ValidationError("UNTRUSTED_REPAIR_COMMAND_BLOCKED", f"Arbitrary execution field(s) rejected in repair proposal: {sorted(found)}")
    cat = str(proposal_dict.get("category") or "")
    if cat == "category_d":
        raise ValidationError("PROHIBITED_REPAIR_CATEGORY", "Category D operations (forged approval, disabling safety, raw overwrite) are strictly prohibited.")
    op = str(proposal_dict.get("operation_id") or "")
    if op not in ALLOWLISTED_REPAIR_OPS:
        raise ValidationError("UNSUPPORTED_REPAIR_OP", f"Repair operation '{op}' is not in allowlist {sorted(ALLOWLISTED_REPAIR_OPS)}.")
    required_cat = OPERATION_CATEGORY_MAP[op]
    # Prevent spoofing e.g. category_a on a category_b operation to bypass allow_category_b=False!
    if cat != required_cat:
        raise ValidationError(
            "REPAIR_CATEGORY_MISMATCH",
            f"Operation '{op}' requires category '{required_cat}', got '{cat}' (authority downgrade blocked).",
        )


class BoundedRepairOrchestrator:
    """Locked, bounded, oscillation-aware transactional repair executor with atomic `os.replace()` rollback."""

    def __init__(
        self,
        *,
        max_iterations: int = 2,
        max_elapsed_s: float = 180.0,
        max_modified_artifacts: int = 2,
        allow_category_b: bool = False,
        allow_category_c: bool = False,
    ) -> None:
        self.max_iterations = max(1, min(5, int(max_iterations)))
        self.max_elapsed_s = float(max_elapsed_s)
        self.max_modified_artifacts = max(1, int(max_modified_artifacts))
        self.allow_category_b = allow_category_b
        self.allow_category_c = allow_category_c

    def execute_repair(
        self,
        plan: dict[str, Any],
        target_artifact: Path,
        workspace_root: Path,
        *,
        expected_artifact_sha256: str,
        handlers: dict[str, Callable[[Path, Path, dict[str, Any]], None]],
        verifier: Callable[[Path], tuple[int, list[str]]],
        secondary_verifier: Callable[[Path, Path], tuple[bool, list[str]]] | None = None,
    ) -> dict[str, Any]:
        """Execute authorized allowlisted repairs under an exclusive artifact lock.

        - Preserves `target_artifact.suffix` for staged candidates in `target_artifact.parent`.
        - Uses atomic `os.replace()` for both publication AND rollback.
        - Retains backup on rollback failure (never silently deletes unrecovered backup!).
        - `secondary_verifier(original_backup, candidate)` checks stream count, duration, A/V sync, etc.
        """
        artifact = ensure_within_root(workspace_root, target_artifact)
        if not artifact.is_file():
            raise ValidationError("MISSING_TARGET_ARTIFACT", f"Repair target missing: {artifact}")

        lock_path = ensure_within_root(workspace_root, artifact.with_name(artifact.name + ".repair.lock"))
        with _artifact_lock(lock_path):
            live_sha = compute_file_sha256(artifact)
            if live_sha != expected_artifact_sha256 or (plan.get("artifact_sha256") and plan["artifact_sha256"] != live_sha):
                raise ValidationError("STALE_REPAIR_PLAN", "Target artifact SHA-256 changed since repair plan was generated.")

            # Create symlink-safe unique backup file inside target directory preserving suffix
            fd_bkp, bkp_name = tempfile.mkstemp(prefix=".repair_bkp_", suffix=artifact.suffix, dir=str(artifact.parent))
            os.close(fd_bkp)
            backup = ensure_within_root(workspace_root, Path(bkp_name))
            shutil.copy2(artifact, backup)

            t_start = time.monotonic()
            init_count, init_codes = verifier(artifact)
            seen_fps: set[str] = set()
            seen_code_history: list[set[str]] = [set(init_codes)]
            history: list[dict[str, Any]] = []
            stop_reason = "completed_proposals"
            executed_attempts = 0
            cur_count = init_count
            cur_codes = set(init_codes)
            final_restored = False
            retain_backup = False
            backup_path_returned: str | None = None

            try:
                for prop in plan.get("proposals") or []:
                    validate_repair_proposal_safety(prop)
                    if executed_attempts >= self.max_iterations:
                        stop_reason = "max_iterations_reached"
                        break
                    if (time.monotonic() - t_start) >= self.max_elapsed_s:
                        stop_reason = "max_elapsed_time_exhausted"
                        break
                    if executed_attempts >= self.max_modified_artifacts:
                        stop_reason = "max_modified_artifacts_reached"
                        break

                    cat = prop["category"]
                    op = prop["operation_id"]
                    if op == "noop_human_review_required":
                        history.append({"proposal_id": prop["proposal_id"], "status": "skipped_human_review_required", "operation_id": op})
                        if stop_reason == "completed_proposals":
                            stop_reason = "human_judgment_required"
                        continue
                    if cat == "category_b" and not self.allow_category_b:
                        history.append({"proposal_id": prop["proposal_id"], "status": "skipped_unauthorized", "operation_id": op})
                        if stop_reason == "completed_proposals":
                            stop_reason = "insufficient_authorization_category_b"
                        continue
                    if cat == "category_c" and not self.allow_category_c:
                        history.append({"proposal_id": prop["proposal_id"], "status": "skipped_unauthorized", "operation_id": op})
                        if stop_reason == "completed_proposals":
                            stop_reason = "insufficient_authorization_category_c"
                        continue

                    fp = str(prop.get("fingerprint") or hashlib.sha256(json.dumps(prop, sort_keys=True).encode("utf-8")).hexdigest()[:16])
                    if fp in seen_fps:
                        history.append({"proposal_id": prop["proposal_id"], "status": "stopped_oscillation_repeated_fingerprint", "operation_id": op})
                        stop_reason = "oscillation_repeated_repair_fingerprint"
                        break
                    seen_fps.add(fp)

                    handler = handlers.get(op)
                    if handler is None:
                        history.append({"proposal_id": prop["proposal_id"], "status": "unsupported_no_handler", "operation_id": op})
                        continue

                    executed_attempts += 1
                    fd_c, cand_name = tempfile.mkstemp(prefix=".repair_cand_", suffix=artifact.suffix, dir=str(artifact.parent))
                    os.close(fd_c)
                    cand = ensure_within_root(workspace_root, Path(cand_name))
                    cand.unlink(missing_ok=True)
                    try:
                        handler(artifact, cand, prop)
                        if not cand.is_file() or cand.stat().st_size == 0:
                            raise RuntimeError("Repair handler produced missing or empty output.")
                        new_count, new_codes_list = verifier(cand)
                        new_codes = set(new_codes_list)
                        if secondary_verifier is not None:
                            sec_ok, sec_errs = secondary_verifier(backup, cand)
                            if not sec_ok:
                                raise RuntimeError(f"Secondary verification failed: {'; '.join(sec_errs[:3])}")
                    except Exception as exc:
                        cand.unlink(missing_ok=True)
                        history.append({"proposal_id": prop["proposal_id"], "status": "failed_rolled_back", "error": str(exc)[:240]})
                        final_restored = True
                        stop_reason = "repair_execution_failed_rolled_back"
                        break

                    if new_count > cur_count:
                        cand.unlink(missing_ok=True)
                        history.append({"proposal_id": prop["proposal_id"], "status": "rejected_regression_rolled_back", "before": cur_count, "after": new_count})
                        final_restored = True
                        stop_reason = "regression_detected_rolled_back"
                        break
                    if new_count == cur_count and new_codes == cur_codes:
                        cand.unlink(missing_ok=True)
                        history.append({"proposal_id": prop["proposal_id"], "status": "stopped_no_measurable_improvement", "before": cur_count, "after": new_count})
                        stop_reason = "no_measurable_improvement"
                        break
                    if new_codes in seen_code_history and len(seen_code_history) >= 2:
                        cand.unlink(missing_ok=True)
                        history.append({"proposal_id": prop["proposal_id"], "status": "stopped_oscillation_previous_defect_returned"})
                        stop_reason = "oscillation_previous_defect_returned"
                        break

                    os.replace(cand, artifact)
                    cur_count = new_count
                    cur_codes = new_codes
                    seen_code_history.append(new_codes)
                    history.append({"proposal_id": prop["proposal_id"], "status": "applied_verified", "operation_id": op, "defects_after": new_count})
                    if cur_count == 0:
                        stop_reason = "all_targeted_defects_resolved"
                        break

                if final_restored:
                    # Atomic rollback via temp copy + os.replace() (never in-place truncate!)
                    try:
                        fd_r, rb_name = tempfile.mkstemp(prefix=".repair_rb_", suffix=artifact.suffix, dir=str(artifact.parent))
                        os.close(fd_r)
                        rb_tmp = Path(rb_name)
                        shutil.copy2(backup, rb_tmp)
                        os.replace(rb_tmp, artifact)
                    except Exception:
                        retain_backup = True
                        backup_path_returned = str(backup)
                        raise
            finally:
                if not retain_backup:
                    backup.unlink(missing_ok=True)

            final_sha = compute_file_sha256(artifact)
            bytes_changed = final_sha != live_sha
            return {
                "ok": not final_restored and cur_count <= init_count,
                "stop_reason": stop_reason,
                "rolled_back_to_prior_valid": final_restored,
                "retained_backup_path": backup_path_returned,
                "initial_defects": init_count,
                "final_defects": cur_count,
                "initial_artifact_sha256": live_sha,
                "final_artifact_sha256": final_sha,
                "artifact_bytes_changed": bytes_changed,
                "modified_artifacts": 1 if bytes_changed else 0,
                "invalidates_prior_approvals": bytes_changed,
                "invalidates_cached_artifact": bytes_changed,
                "iterations": history,
                "elapsed_s": round(time.monotonic() - t_start, 3),
            }


def create_quality_evidence_package(
    report: UnifiedQualityReport,
    evidence_dir: Path,
    workspace_root: Path,
    *,
    repair_plan: dict[str, Any] | None = None,
    still_paths: list[Path] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Assemble a bounded, privacy-audited, portable quality review evidence package."""
    out_dir = ensure_within_root(workspace_root, evidence_dir)
    if out_dir.exists() and any(out_dir.iterdir()) and not overwrite:
        raise ValidationError("EVIDENCE_DIR_EXISTS", f"Refusing to overwrite non-empty evidence dir {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    clean_report = redact_workspace_paths(report.to_dict(), workspace_root)
    privacy_findings = audit_payload_for_leaks(clean_report, source_label="unified_qa_report.json")
    files_manifest: dict[str, dict[str, Any]] = {}

    def _write_json(name: str, obj: Any) -> None:
        p = out_dir / name
        atomic_write_bytes(p, (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        files_manifest[name] = {"sha256": compute_file_sha256(p), "bytes": p.stat().st_size}

    _write_json("unified_qa_report.json", clean_report)
    if repair_plan is not None:
        clean_rp = redact_workspace_paths(repair_plan, workspace_root)
        privacy_findings.extend(audit_payload_for_leaks(clean_rp, source_label="repair_plan.json"))
        _write_json("repair_plan.json", clean_rp)

    if still_paths:
        st_dir = out_dir / "review_stills"
        st_dir.mkdir(parents=True, exist_ok=True)
        for sp in still_paths:
            sp_abs = ensure_within_root(workspace_root, sp)
            if sp_abs.is_file():
                dst = st_dir / sp_abs.name
                shutil.copy2(sp_abs, dst)
                files_manifest[f"review_stills/{sp_abs.name}"] = {"sha256": compute_file_sha256(dst), "bytes": dst.stat().st_size}

    manifest = {
        "schema_version": "1.0.0",
        "artifact_sha256": report.artifact_sha256,
        "human_approval_status": report.layers.get("layer_8_human_approval", "PENDING_USER_REVIEW"),
        "privacy_audit": {"clean": len(privacy_findings) == 0, "finding_count": len(privacy_findings), "findings": privacy_findings},
        "files": files_manifest,
    }
    atomic_write_bytes(out_dir / "evidence_manifest.json", (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return {"ok": len(privacy_findings) == 0, "evidence_dir": str(out_dir), "manifest": manifest}
