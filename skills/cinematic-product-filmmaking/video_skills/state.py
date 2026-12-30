"""Persistent atomic project state, cross-process locking, recovery, fingerprinting, and approval integrity.

OS & FILESYSTEM DURABILITY NOTES:
  - Cross-process serialization uses an advisory/mandatory lock file (msvcrt.locking on Windows,
    fcntl.flock on POSIX) held across the entire read -> revision-check -> atomic-write cycle.
  - Writes stage to a sibling temp file, fsync file contents, and atomically rename via os.replace().
  - Atomic rename prevents torn/half-written JSON files during process crashes, but full power-loss
    durability across sudden hardware power cuts depends on filesystem/OS directory metadata flushing
    (not universally guaranteed on Windows NTFS without write-through volume configuration).
  - A rolling backup (<project>.bak) is updated before each commit so recover_state() can clean
    orphaned .tmp files and restore the last verified revision if the primary file is corrupted.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Callable, Iterator

from . import ConcurrentModificationError, RecoveryError, ValidationError
from .schema import ApprovalRecord, FilmProject, RenderArtifact, SceneSpec
from .security import ResourceLimits, atomic_write_bytes, ensure_within_root, load_json_bounded

if os.name == "nt":
    import msvcrt
else:
    import fcntl


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_audio_dependency_inputs(
    project: FilmProject,
    workspace_root: Path,
    tool_versions: dict[str, str],
) -> dict[str, Any]:
    """Assemble all global and scene-local audio dependencies for muxing and audio-only revision checks."""
    asset_by_id = {a.asset_id: a for a in project.assets}
    global_tracks: list[dict[str, Any]] = []
    for tr in project.global_audio_tracks:
        rec = asset_by_id[tr.asset_id]
        resolved = ensure_within_root(workspace_root, rec.path)
        if not resolved.exists():
            raise ValidationError("MISSING_ASSET_FILE", f"Global audio asset '{tr.asset_id}' missing on disk: {rec.path}")
        global_tracks.append({
            "track_id": tr.track_id,
            "kind": tr.kind,
            "asset_id": tr.asset_id,
            "asset_sha256": compute_file_sha256(resolved),
            "sample_rate": tr.sample_rate,
            "start_time": tr.start_time.to_dict(),
            "crossfade_s": tr.crossfade_s,
            "tail_s": tr.tail_s,
            "ducking_profile": tr.ducking_profile,
            "gain_db": tr.gain_db,
            "source_trim_before": tr.source_trim_before.to_dict(),
            "duration": tr.duration.to_dict() if tr.duration is not None else None,
            "fade_in_s": tr.fade_in_s,
            "fade_out_s": tr.fade_out_s,
            "gain_automation": list(tr.gain_automation),
            "bus": tr.bus,
            "ducking_config": dict(tr.ducking_config),
            "drives_video_scenes": list(tr.drives_video_scenes),
            "metadata": tr.metadata,
        })

    scene_local_audio: dict[str, dict[str, str]] = {}
    for s in project.scenes:
        if s.audio_asset_ids:
            hashes: dict[str, str] = {}
            for aid in sorted(set(s.audio_asset_ids)):
                rec = asset_by_id[aid]
                resolved = ensure_within_root(workspace_root, rec.path)
                if not resolved.exists():
                    raise ValidationError("MISSING_ASSET_FILE", f"Scene audio asset '{aid}' missing on disk: {rec.path}")
                hashes[aid] = compute_file_sha256(resolved)
            scene_local_audio[s.scene_id] = hashes

    return {
        "schema_version": project.schema_version,
        "audio_sample_rate": project.delivery.audio_sample_rate,
        "global_audio_tracks": global_tracks,
        "scene_local_audio": scene_local_audio,
        "tool_versions": dict(sorted(tool_versions.items())),
    }


def compute_audio_fingerprint(
    project: FilmProject,
    workspace_root: Path,
    tool_versions: dict[str, str],
) -> tuple[str, dict[str, Any]]:
    inputs = compute_audio_dependency_inputs(project, workspace_root, tool_versions)
    return hashlib.sha256(_canonical_json(inputs).encode("utf-8")).hexdigest(), inputs


def compute_scene_dependency_inputs(
    project: FilmProject,
    scene_id: str,
    workspace_root: Path,
    tool_versions: dict[str, str],
) -> dict[str, Any]:
    """Assemble the complete transitive dependency dictionary affecting a scene's rendered video output.

    Global audio tracks are EXCLUDED unless the track explicitly drives video animation for this
    scene (via GlobalAudioTrack.drives_video_scenes or SceneSpec.audio_reactive_track_ids), so
    audio-only revisions never invalidate unaffected video artifacts.
    """
    scene = next((s for s in project.scenes if s.scene_id == scene_id), None)
    if scene is None:
        raise ValidationError("UNKNOWN_SCENE", f"Scene '{scene_id}' not found in project")

    asset_by_id = {a.asset_id: a for a in project.assets}
    referenced_ids = sorted(set((*scene.asset_ids, *scene.audio_asset_ids, *scene.caption_asset_ids, *scene.font_asset_ids)))

    asset_hashes: dict[str, str] = {}
    font_hashes: dict[str, str] = {}
    for aid in referenced_ids:
        rec = asset_by_id[aid]
        resolved = ensure_within_root(workspace_root, rec.path)
        if not resolved.exists():
            raise ValidationError("MISSING_ASSET_FILE", f"Referenced asset '{aid}' missing on disk: {rec.path}")
        live_hash = compute_file_sha256(resolved)
        if rec.kind == "font" or aid in scene.font_asset_ids:
            font_hashes[aid] = live_hash
        else:
            asset_hashes[aid] = live_hash

    # Include ONLY global audio tracks that drive video pixels for this scene (audio-reactive)
    audio_reactive_hashes: dict[str, Any] = {}
    for tr in project.global_audio_tracks:
        if scene_id in tr.drives_video_scenes or tr.track_id in scene.audio_reactive_track_ids:
            rec = asset_by_id[tr.asset_id]
            resolved = ensure_within_root(workspace_root, rec.path)
            if not resolved.exists():
                raise ValidationError("MISSING_ASSET_FILE", f"Audio-reactive asset '{tr.asset_id}' missing: {rec.path}")
            audio_reactive_hashes[tr.track_id] = {
                "asset_id": tr.asset_id,
                "sha256": compute_file_sha256(resolved),
                "start_time": tr.start_time.to_dict(),
                "sample_rate": tr.sample_rate,
            }

    code_hashes: dict[str, str] = {}
    for rel_code in sorted(set(scene.code_paths)):
        resolved_code = ensure_within_root(workspace_root, rel_code)
        if not resolved_code.exists():
            raise ValidationError("MISSING_CODE_FILE", f"Scene '{scene_id}' code dependency missing: {rel_code}")
        code_hashes[rel_code] = compute_file_sha256(resolved_code)

    # Include adjacent transition overlap impact (incoming overlap from previous scene + own outgoing overlap)
    idx = next(i for i, s in enumerate(project.scenes) if s.scene_id == scene_id)
    prev_overlap = project.scenes[idx - 1].transition_out_overlap.to_dict() if idx > 0 else {"num": 0, "den": 1}
    prev_trans_kind = project.scenes[idx - 1].transition_kind if idx > 0 else "cut"

    video_delivery = {
        "width": project.delivery.width,
        "height": project.delivery.height,
        "fps": project.delivery.fps.to_dict(),
        "color_space": project.delivery.color_space,
    }

    return {
        "schema_version": project.schema_version,
        "scene_id": scene.scene_id,
        "timing": {
            "duration": scene.duration.to_dict(),
            "transition_out_overlap": scene.transition_out_overlap.to_dict(),
            "transition_kind": scene.transition_kind,
            "incoming_overlap": prev_overlap,
            "incoming_transition_kind": prev_trans_kind,
            "source_trim_before": scene.source_trim_before.to_dict(),
            "playback_rate": f"{scene.playback_rate.numerator}/{scene.playback_rate.denominator}",
        },
        "video_delivery": video_delivery,
        "global_creative_direction": project.creative_direction,
        "global_visual_effects": project.global_visual_effects,
        "global_caption_style": (
            project.extensions.get("global_caption_style")
            if (scene.scene_config.get("burn_srt_asset_id") or scene.caption_asset_ids)
            else None
        ),
        "scene_config": scene.scene_config,
        "shared_elements": list(scene.shared_elements),
        "temporal_dependencies": list(scene.temporal_dependencies),
        "source_coordinates": scene.source_coordinates.to_dict() if scene.source_coordinates else None,
        "output_coordinates": scene.output_coordinates.to_dict() if scene.output_coordinates else None,
        "asset_hashes": asset_hashes,
        "audio_reactive_tracks": audio_reactive_hashes,
        "font_hashes": font_hashes,
        "code_hashes": code_hashes,
        "tool_versions": dict(sorted(tool_versions.items())),
        **({"energy_profile": scene.energy_profile} if scene.energy_profile is not None else {}),
        **({"beats": [dict(b) for b in scene.beats]} if scene.beats else {}),
    }


def compute_scene_fingerprint(
    project: FilmProject,
    scene_id: str,
    workspace_root: Path,
    tool_versions: dict[str, str],
) -> tuple[str, dict[str, Any]]:
    """Return (sha256_fingerprint, dependency_inputs) for a scene."""
    inputs = compute_scene_dependency_inputs(project, scene_id, workspace_root, tool_versions)
    digest = hashlib.sha256(_canonical_json(inputs).encode("utf-8")).hexdigest()
    return digest, inputs


def evaluate_approval_status(
    project: FilmProject,
    target_id: str,
    workspace_root: Path,
    tool_versions: dict[str, str],
) -> dict[str, Any]:
    """Determine whether target_id has a valid, stale, artifact-corrupted, or missing approval."""
    if target_id == "master":
        # Master fingerprint aggregates every scene video fingerprint + global/local audio + delivery
        scene_fps = {
            s.scene_id: compute_scene_fingerprint(project, s.scene_id, workspace_root, tool_versions)[0]
            for s in project.scenes
        }
        audio_fp, _ = compute_audio_fingerprint(project, workspace_root, tool_versions)
        cur_fp = hashlib.sha256(
            _canonical_json({"delivery": project.delivery.to_dict(), "scenes": scene_fps, "audio": audio_fp}).encode("utf-8")
        ).hexdigest()
    else:
        cur_fp, _ = compute_scene_fingerprint(project, target_id, workspace_root, tool_versions)

    matching = [ap for ap in project.approvals if ap.target_id == target_id]
    if not matching:
        return {"target_id": target_id, "status": "unapproved", "current_fingerprint": cur_fp, "approval_id": None}

    latest = matching[-1]
    art = next((a for a in project.render_artifacts if a.artifact_id == latest.reviewed_artifact_id), None)
    if art is None:
        return {"target_id": target_id, "status": "stale_artifact_missing", "current_fingerprint": cur_fp, "approval_id": latest.approval_id}

    resolved_art = ensure_within_root(workspace_root, art.path)
    if not resolved_art.exists():
        return {"target_id": target_id, "status": "stale_artifact_missing", "current_fingerprint": cur_fp, "approval_id": latest.approval_id}

    live_art_sha = compute_file_sha256(resolved_art)
    if live_art_sha != latest.reviewed_artifact_sha256:
        return {
            "target_id": target_id,
            "status": "stale_artifact_modified",
            "current_fingerprint": cur_fp,
            "approval_id": latest.approval_id,
            "expected_artifact_sha256": latest.reviewed_artifact_sha256,
            "actual_artifact_sha256": live_art_sha,
        }

    if latest.dependency_fingerprint != cur_fp:
        return {
            "target_id": target_id,
            "status": "stale_dependencies_changed",
            "current_fingerprint": cur_fp,
            "approved_fingerprint": latest.dependency_fingerprint,
            "approval_id": latest.approval_id,
        }

    origin = getattr(latest, "approval_origin", "unverified_imported_claim")
    if latest.reviewer_kind == "test_fixture_synthetic":
        return {
            "target_id": target_id,
            "status": "valid_synthetic",
            "current_fingerprint": cur_fp,
            "approval_id": latest.approval_id,
            "reviewer_kind": latest.reviewer_kind,
            "reviewer_id": latest.reviewer_id,
            "reviewed_artifact_id": latest.reviewed_artifact_id,
            "approval_origin": origin,
        }
    if origin == "local_unverified_acknowledgment":
        return {
            "target_id": target_id,
            "status": "local_unverified_acknowledgment",
            "current_fingerprint": cur_fp,
            "approval_id": latest.approval_id,
            "approval_origin": origin,
            "trust_note": "Caller-recorded local acknowledgment only; does NOT prove human identity without external verification.",
        }
    if origin != "independently_verified_external":
        return {
            "target_id": target_id,
            "status": "unverified_imported_claim",
            "current_fingerprint": cur_fp,
            "approval_id": latest.approval_id,
            "approval_origin": origin,
            "trust_note": "Imported/external JSON approval records cannot self-authenticate.",
        }
    return {
        "target_id": target_id,
        "status": "valid",
        "current_fingerprint": cur_fp,
        "approval_id": latest.approval_id,
        "reviewer_kind": latest.reviewer_kind,
        "reviewer_id": latest.reviewer_id,
        "reviewed_artifact_id": latest.reviewed_artifact_id,
        "approval_origin": origin,
    }


class ProjectStore:
    """Cross-process synchronized, atomic, recoverable persistence for FilmProject."""

    def __init__(self, project_path: Path, workspace_root: Path, lock_timeout_s: float = 10.0) -> None:
        self.workspace_root = Path(os.path.realpath(str(workspace_root)))
        self.project_path = ensure_within_root(self.workspace_root, project_path)
        self.lock_path = self.project_path.with_suffix(self.project_path.suffix + ".lock")
        self.backup_path = self.project_path.with_suffix(self.project_path.suffix + ".bak")
        self.lock_timeout_s = lock_timeout_s

    @contextmanager
    def _exclusive_lock(self) -> Iterator[None]:
        self.project_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.lock_timeout_s
        fh = open(self.lock_path, "a+b")
        locked = False
        try:
            if os.name == "nt":
                # Guard byte-0 initialization with unbuffered os.write so a competing mandatory
                # byte-range lock raises OSError cleanly without leaving a dirty stdio buffer.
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
                            raise ConcurrentModificationError("LOCK_TIMEOUT", f"Timed out acquiring lock on {self.project_path}")
                        time.sleep(0.015)
            else:
                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise ConcurrentModificationError("LOCK_TIMEOUT", f"Timed out acquiring lock on {self.project_path}")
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

    def create(self, project: FilmProject, *, overwrite: bool = False) -> FilmProject:
        project.validate()
        with self._exclusive_lock():
            if self.project_path.exists() and not overwrite:
                raise ValidationError("PROJECT_EXISTS", f"Project file already exists: {self.project_path}")
            payload = (json.dumps(project.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            atomic_write_bytes(self.project_path, payload)
            atomic_write_bytes(self.backup_path, payload)
            return project

    def load(self, limits: ResourceLimits | None = None) -> FilmProject:
        with self._exclusive_lock():
            raw = load_json_bounded(self.project_path, limits=limits)
            return FilmProject.from_dict(raw)

    def update(
        self,
        expected_revision: int,
        mutator: Callable[[FilmProject], None],
        *,
        summary: str = "",
        limits: ResourceLimits | None = None,
    ) -> FilmProject:
        """Atomically read, verify expected_revision under exclusive lock, apply mutator, validate, and commit."""
        with self._exclusive_lock():
            raw = load_json_bounded(self.project_path, limits=limits)
            proj = FilmProject.from_dict(raw)
            if proj.revision != expected_revision:
                raise ConcurrentModificationError(
                    "REVISION_CONFLICT",
                    f"Revision conflict: caller expected rev {expected_revision}, current on disk is rev {proj.revision}.",
                    {"expected_revision": expected_revision, "actual_revision": proj.revision},
                )
            mutator(proj)
            proj.revision += 1
            if summary:
                proj.revision_history.append({
                    "revision": proj.revision,
                    "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "summary": summary,
                })
            proj.validate()
            # Preserve prior valid state in backup before atomically replacing primary
            if self.project_path.exists():
                atomic_write_bytes(self.backup_path, self.project_path.read_bytes())
            payload = (json.dumps(proj.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            atomic_write_bytes(self.project_path, payload)
            return proj

    def record_approval(
        self,
        expected_revision: int,
        *,
        approval_id: str,
        target_id: str,
        reviewed_artifact_id: str,
        reviewer_kind: str,
        reviewer_id: str,
        tool_versions: dict[str, str],
        notes: str = "",
        explicit_human_confirmation: bool = False,
    ) -> FilmProject:
        """Record an artifact- and fingerprint-backed approval. Never manufactures human approvals automatically."""
        if reviewer_kind == "human" and not explicit_human_confirmation:
            raise ValidationError(
                "MANUFACTURED_HUMAN_APPROVAL_BLOCKED",
                "Human approvals require explicit_human_confirmation=True from an actual human review action.",
            )

        def _mutate(proj: FilmProject) -> None:
            art = next((a for a in proj.render_artifacts if a.artifact_id == reviewed_artifact_id), None)
            if art is None or art.target_id != target_id:
                raise ValidationError("INVALID_APPROVAL", f"Artifact '{reviewed_artifact_id}' not found for target '{target_id}'")
            resolved_art = ensure_within_root(self.workspace_root, art.path)
            if not resolved_art.exists():
                raise ValidationError("MISSING_ARTIFACT", f"Cannot approve missing artifact: {art.path}")
            live_sha = compute_file_sha256(resolved_art)
            if live_sha != art.sha256:
                raise ValidationError("ARTIFACT_HASH_MISMATCH", f"Artifact '{reviewed_artifact_id}' changed on disk since recording")
            if target_id == "master":
                scene_fps = {
                    s.scene_id: compute_scene_fingerprint(proj, s.scene_id, self.workspace_root, tool_versions)[0]
                    for s in proj.scenes
                }
                audio_fp, _ = compute_audio_fingerprint(proj, self.workspace_root, tool_versions)
                cur_fp = hashlib.sha256(
                    _canonical_json({"delivery": proj.delivery.to_dict(), "scenes": scene_fps, "audio": audio_fp}).encode("utf-8")
                ).hexdigest()
            else:
                cur_fp, _ = compute_scene_fingerprint(proj, target_id, self.workspace_root, tool_versions)
            if cur_fp != art.dependency_fingerprint:
                raise ValidationError(
                    "STALE_ARTIFACT_APPROVAL",
                    f"Artifact '{reviewed_artifact_id}' is already stale relative to current dependencies.",
                )
            proj.approvals.append(ApprovalRecord(
                approval_id=approval_id,
                target_id=target_id,
                reviewed_artifact_id=reviewed_artifact_id,
                reviewed_artifact_sha256=live_sha,
                dependency_fingerprint=cur_fp,
                reviewer_kind=reviewer_kind,
                reviewer_id=reviewer_id,
                approved_at_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                approval_origin="local_unverified_acknowledgment" if reviewer_kind == "human" else "test_fixture_synthetic",
                notes=notes,
            ))

        return self.update(expected_revision, _mutate, summary=f"Recorded {reviewer_kind} approval {approval_id} for {target_id}")

    def recover_state(self, limits: ResourceLimits | None = None) -> dict[str, Any]:
        """Clean orphaned .tmp files and restore last valid backup if primary project JSON was corrupted."""
        with self._exclusive_lock():
            cleaned_temps: list[str] = []
            prefix = f".{self.project_path.name}.tmp_"
            for p in self.project_path.parent.glob(f"{prefix}*"):
                try:
                    p.unlink(missing_ok=True)
                    cleaned_temps.append(p.name)
                except OSError:
                    pass

            try:
                proj = FilmProject.from_dict(load_json_bounded(self.project_path, limits=limits))
                return {
                    "recovered": False,
                    "status": "primary_valid",
                    "revision": proj.revision,
                    "cleaned_temp_files": cleaned_temps,
                }
            except Exception as primary_exc:
                if not self.backup_path.exists():
                    raise RecoveryError(
                        "RECOVERY_FAILED",
                        f"Primary project JSON corrupted ({primary_exc}) and no backup exists at {self.backup_path}",
                    ) from primary_exc
                try:
                    backup_raw = load_json_bounded(self.backup_path, limits=limits)
                    proj = FilmProject.from_dict(backup_raw)
                except Exception as bak_exc:
                    raise RecoveryError(
                        "RECOVERY_FAILED",
                        f"Both primary ({primary_exc}) and backup ({bak_exc}) project files are unreadable.",
                    ) from bak_exc
                atomic_write_bytes(self.project_path, self.backup_path.read_bytes())
                return {
                    "recovered": True,
                    "status": "restored_from_backup",
                    "revision": proj.revision,
                    "cleaned_temp_files": cleaned_temps,
                    "primary_error": str(primary_exc),
                }
