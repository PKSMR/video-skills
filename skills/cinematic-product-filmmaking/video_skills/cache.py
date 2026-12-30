"""Minimal dependency-aware, trust-monotonic local artifact cache (stdlib only, no DB/Redis).

Guarantees:
  - Cache key incorporates ALL correctness and trust inputs: source asset hashes, scene config,
    transitive code hashes, font hashes, renderer settings, tool versions, schema version,
    permission scope, and trust context.
  - Incomplete dependency inputs invalidate conservatively (refuse reuse rather than risking stale output).
  - Trust monotonicity: artifacts stored under a lower trust_context (e.g. untrusted_external)
    are NEVER reused for higher-trust contexts (e.g. user_local or vetted_internal).
  - Integrity check on every read: verifies artifact existence, non-empty size, and SHA-256 match,
    quarantining corrupted or incomplete entries cleanly.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from typing import Any, Iterator

from . import ConcurrentModificationError, SecurityBoundaryError, ValidationError
from .security import TRUST_ORDER, atomic_write_bytes, ensure_within_root, load_json_bounded
from .state import compute_file_sha256

if os.name == "nt":
    import msvcrt
else:
    import fcntl

REQUIRED_KEY_SECTIONS = (
    "node_kind",
    "schema_version",
    "source_asset_hashes",
    "scene_config",
    "code_hashes",
    "font_hashes",
    "renderer_settings",
    "tool_versions",
    "permission_scope",
    "trust_context",
)


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_cache_key(descriptor: dict[str, Any]) -> tuple[str | None, str | None]:
    """Build deterministic cache key or return (None, reason) conservatively when dependencies are incomplete."""
    if not isinstance(descriptor, dict):
        return None, "descriptor_not_dict"
    for field_name in REQUIRED_KEY_SECTIONS:
        if field_name not in descriptor or descriptor[field_name] is None:
            return None, f"incomplete_dependency:{field_name}"
    trust = descriptor["trust_context"]
    if trust not in TRUST_ORDER:
        raise ValidationError("INVALID_TRUST_CONTEXT", f"Unknown trust_context: {trust!r}")
    # Ensure dicts of hashes contain no None/empty placeholders
    for hash_map_name in ("source_asset_hashes", "code_hashes", "font_hashes"):
        hm = descriptor[hash_map_name]
        if not isinstance(hm, dict):
            return None, f"invalid_hash_map:{hash_map_name}"
        for k, v in hm.items():
            if not isinstance(v, str) or len(v) != 64:
                return None, f"incomplete_hash:{hash_map_name}.{k}"
    key = hashlib.sha256(_canonical(descriptor).encode("utf-8")).hexdigest()
    return key, None


@dataclass(frozen=True)
class CacheLookup:
    hit: bool
    key: str | None
    artifact_path: Path | None
    artifact_sha256: str | None
    reason: str


class LocalArtifactCache:
    """File-backed content-addressed cache scoped strictly within workspace_root."""

    def __init__(self, cache_dir: Path, workspace_root: Path) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.cache_dir = ensure_within_root(self.workspace_root, cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def _entry_dir(self, key: str) -> Path:
        return ensure_within_root(self.workspace_root, self.cache_dir / key[:2] / key)

    @contextmanager
    def _entry_lock(self, key: str, timeout_s: float = 10.0) -> Iterator[None]:
        lock_file = ensure_within_root(self.workspace_root, self.cache_dir / key[:2] / f".{key}.lock")
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout_s
        fh = open(lock_file, "a+b")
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
                            raise ConcurrentModificationError("CACHE_LOCK_TIMEOUT", f"Timed out locking cache key {key[:12]}")
                        time.sleep(0.01)
            else:
                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise ConcurrentModificationError("CACHE_LOCK_TIMEOUT", f"Timed out locking cache key {key[:12]}")
                        time.sleep(0.01)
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

    def put(self, descriptor: dict[str, Any], source_artifact: Path) -> tuple[str, Path, str]:
        key, incomplete = build_cache_key(descriptor)
        if key is None:
            raise ValidationError("INCOMPLETE_CACHE_KEY", f"Cannot store cache entry with incomplete dependencies: {incomplete}")
        resolved_src = ensure_within_root(self.workspace_root, source_artifact)
        if not resolved_src.exists() or resolved_src.stat().st_size == 0:
            raise ValidationError("INVALID_ARTIFACT", f"Cannot cache missing or empty artifact: {resolved_src}")

        with self._entry_lock(key):
            entry_dir = self._entry_dir(key)
            entry_dir.mkdir(parents=True, exist_ok=True)
            art_name = f"artifact{resolved_src.suffix or '.bin'}"
            dst_art = entry_dir / art_name
            # IR-06: Streaming copy + incremental SHA-256 in 1 MiB chunks (zero whole-file read_bytes buffering!)
            import tempfile as _tf
            fd_tmp, tmp_name = _tf.mkstemp(prefix=".cache_put_", suffix=resolved_src.suffix or ".bin", dir=str(entry_dir))
            tmp_path = Path(tmp_name)
            h = hashlib.sha256()
            total_bytes = 0
            try:
                with resolved_src.open("rb") as src_fh, os.fdopen(fd_tmp, "wb") as dst_fh:
                    while True:
                        chunk = src_fh.read(1024 * 1024)
                        if not chunk:
                            break
                        h.update(chunk)
                        dst_fh.write(chunk)
                        total_bytes += len(chunk)
                    dst_fh.flush()
                    os.fsync(dst_fh.fileno())
                os.replace(tmp_path, dst_art)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            art_sha = h.hexdigest()

            meta = {
                "key": key,
                "trust_context": descriptor["trust_context"],
                "schema_version": descriptor["schema_version"],
                "permission_scope": descriptor["permission_scope"],
                "artifact_name": art_name,
                "artifact_sha256": art_sha,
                "artifact_bytes": total_bytes,
                "stored_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            atomic_write_bytes(entry_dir / "meta.json", (json.dumps(meta, indent=2) + "\n").encode("utf-8"))
            return key, dst_art, art_sha

    def get(self, descriptor: dict[str, Any], *, required_trust: str | None = None) -> CacheLookup:
        key, incomplete = build_cache_key(descriptor)
        if key is None:
            self.misses += 1
            return CacheLookup(False, None, None, None, f"conservative_miss:{incomplete}")

        req_trust = required_trust or descriptor["trust_context"]
        if req_trust not in TRUST_ORDER:
            raise SecurityBoundaryError("INVALID_TRUST_CONTEXT", f"Invalid required_trust: {req_trust!r}")

        with self._entry_lock(key):
            entry_dir = self._entry_dir(key)
            meta_path = entry_dir / "meta.json"
            if not meta_path.exists():
                self.misses += 1
                return CacheLookup(False, key, None, None, "miss_not_found")

            try:
                meta = load_json_bounded(meta_path)
                if meta.get("key") != key:
                    raise ValidationError("CACHE_CORRUPT", "Metadata key mismatch")
                stored_trust = meta.get("trust_context")
                if stored_trust not in TRUST_ORDER:
                    raise SecurityBoundaryError("CACHE_CORRUPT", f"Unknown stored trust_context: {stored_trust!r}")
                # Trust monotonicity: never reuse lower-trust cached artifact in a higher-trust context
                if TRUST_ORDER[stored_trust] < TRUST_ORDER[req_trust]:
                    self.misses += 1
                    return CacheLookup(False, key, None, None, f"rejected_trust_escalation:{stored_trust}->{req_trust}")
                if meta.get("schema_version") != descriptor["schema_version"]:
                    self.misses += 1
                    return CacheLookup(False, key, None, None, "rejected_schema_mismatch")
                if meta.get("permission_scope") != descriptor["permission_scope"]:
                    self.misses += 1
                    return CacheLookup(False, key, None, None, "rejected_permission_scope_mismatch")

                art_path = ensure_within_root(self.workspace_root, entry_dir / str(meta["artifact_name"]))
                if not art_path.exists() or art_path.stat().st_size == 0:
                    raise ValidationError("CACHE_CORRUPT", "Cached artifact missing or empty")
                live_sha = compute_file_sha256(art_path)
                if live_sha != meta.get("artifact_sha256"):
                    raise ValidationError("CACHE_CORRUPT", "Cached artifact SHA-256 verification failed")
            except Exception as exc:
                # Quarantine corrupted entry cleanly
                self.misses += 1
                quarantine = entry_dir.with_name(entry_dir.name + ".corrupt")
                try:
                    if quarantine.exists():
                        shutil.rmtree(quarantine, ignore_errors=True)
                    entry_dir.rename(quarantine)
                except OSError:
                    pass
                return CacheLookup(False, key, None, None, f"rejected_corrupt:{exc}")

            self.hits += 1
            return CacheLookup(True, key, art_path, live_sha, "hit_verified")
