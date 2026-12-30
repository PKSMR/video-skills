"""Bounded, observable, crash-recoverable task execution engine with cross-process run locking."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import tracemalloc
from typing import Any, Callable, Iterator

from . import ConcurrentModificationError, RecoveryError, SecurityBoundaryError, ValidationError
from .dag import ProductionTask, TaskGraph, VALID_FAILURE_CLASSES
from .media_utils import get_current_process_working_set_mb
from .security import PermissionPolicy, SubprocessCancelledError, atomic_write_bytes, ensure_within_root, load_json_bounded
from .state import ProjectStore, compute_file_sha256

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class CancellationToken:
    """Thread-safe cooperative cancellation token checked before and after each task."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self.reason: str = ""

    def cancel(self, reason: str = "cancelled_by_caller") -> None:
        self.reason = reason
        self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()


class TaskExecutionError(Exception):
    """Structured task failure carrying retry classification."""

    def __init__(self, failure_class: str, message: str) -> None:
        super().__init__(message)
        if failure_class not in VALID_FAILURE_CLASSES:
            raise ValueError(f"Unknown failure_class: {failure_class}")
        self.failure_class = failure_class
        self.message = message


def recommend_local_concurrency(requested: int | None = None, max_limit: int = 2) -> int:
    """Conservative local CPU concurrency cap preventing OOM/thrashing on consumer laptops."""
    cpus = os.cpu_count() or 2
    hw_safe = max(1, min(4, cpus // 2))
    cap = min(max(1, max_limit), hw_safe)
    if requested is None:
        return cap
    return max(1, min(requested, cap))


class ExecutionEngine:
    """Executes a validated TaskGraph with atomic journal persistence, retries, cancellation, and recovery.

    CRASH RECOVERY & DURABILITY LIMITS:
      - Run journal (run.state.json) is atomically replaced via os.replace() after each state transition.
      - Cross-process lock (run.state.json.lock) prevents concurrent execution races.
      - Handles crashes between (1) task start & process launch, (2) process exit & output verification,
        (3) artifact creation & journal update, and (4) cache publication & project-state publication.
      - Power-loss durability across abrupt hardware cuts remains subject to OS/filesystem metadata flush semantics.
    """

    def __init__(
        self,
        run_state_path: Path,
        workspace_root: Path,
        *,
        max_transient_retries: int = 1,
        lock_timeout_s: float = 0.25,
    ) -> None:
        self.workspace_root = Path(os.path.realpath(str(workspace_root)))
        self.run_state_path = ensure_within_root(self.workspace_root, run_state_path)
        self.lock_path = self.run_state_path.with_suffix(self.run_state_path.suffix + ".lock")
        self.max_transient_retries = max(0, max_transient_retries)
        self.lock_timeout_s = lock_timeout_s

    @contextmanager
    def _run_lock(self) -> Iterator[None]:
        self.run_state_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.lock_timeout_s
        fh = open(self.lock_path, "a+b")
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
                            raise ConcurrentModificationError(
                                "CONCURRENT_EXECUTION_BLOCKED",
                                f"Another execution already holds lock on {self.run_state_path}",
                            )
                        time.sleep(0.01)
            else:
                while True:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise ConcurrentModificationError(
                                "CONCURRENT_EXECUTION_BLOCKED",
                                f"Another execution already holds lock on {self.run_state_path}",
                            )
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

    @staticmethod
    def task_identity_digest(task_dict: dict[str, Any]) -> str:
        """Compute deterministic identity binding task_id, task_type, inputs, and declared outputs."""
        core = {
            "task_id": task_dict.get("task_id"),
            "task_type": task_dict.get("task_type"),
            "inputs": task_dict.get("inputs") or {},
            "outputs": task_dict.get("outputs") or [],
        }
        return hashlib.sha256(json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()

    @staticmethod
    def _artifact_sidecar_path(output_path: Path) -> Path:
        return output_path.with_suffix(output_path.suffix + ".vs_meta.json")

    def _persist_journal(self, graph: TaskGraph, run_meta: dict[str, Any]) -> None:
        task_dicts = []
        for d in graph.to_dict():
            d["task_identity_digest"] = self.task_identity_digest(d)
            task_dicts.append(d)
        payload = {
            **run_meta,
            "updated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "tasks": task_dicts,
        }
        atomic_write_bytes(self.run_state_path, (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    def _verify_outputs(
        self,
        task: ProductionTask,
        output_verifier: Callable[[ProductionTask, Path], dict[str, Any]] | None = None,
    ) -> dict[str, str]:
        """Verify every declared output exists, is non-empty, passes optional media/format verification,
        and atomically writes its identity-bound .vs_meta.json sidecar."""
        fps: dict[str, str] = {}
        ident = self.task_identity_digest(task.to_dict())
        for rel_out in task.outputs:
            resolved = ensure_within_root(self.workspace_root, rel_out)
            if not resolved.exists() or not resolved.is_file() or resolved.stat().st_size == 0:
                raise TaskExecutionError(
                    "deterministic_permanent",
                    f"Declared output missing or empty after task '{task.task_id}': {rel_out}",
                )
            media_summary: dict[str, Any] = {}
            if output_verifier is not None:
                media_summary = output_verifier(task, resolved) or {}
            sha = compute_file_sha256(resolved)
            fps[rel_out] = sha
            sidecar = {
                "task_id": task.task_id,
                "task_identity_digest": ident,
                "output_rel": rel_out,
                "sha256": sha,
                "bytes": resolved.stat().st_size,
                "media_summary": media_summary,
                "verified_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            atomic_write_bytes(self._artifact_sidecar_path(resolved), (json.dumps(sidecar, indent=2) + "\n").encode("utf-8"))
        return fps

    def _cleanup_partials(self, task: ProductionTask) -> None:
        for rel_out in task.outputs:
            resolved = ensure_within_root(self.workspace_root, rel_out)
            for cand in (resolved.with_suffix(resolved.suffix + ".part"), resolved.with_suffix(".part" + resolved.suffix)):
                try:
                    cand.unlink(missing_ok=True)
                except OSError:
                    pass

    def execute(
        self,
        graph: TaskGraph,
        runners: dict[str, Callable[[ProductionTask, CancellationToken], None]],
        *,
        effective_policy: PermissionPolicy | None = None,
        cancel_token: CancellationToken | None = None,
        run_id: str | None = None,
        crash_hook: Callable[[str, ProductionTask], None] | None = None,
        output_verifier: Callable[[ProductionTask, Path], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Execute all tasks in topological order with bounded retries, verification, and atomic journaling."""
        pol = effective_policy or PermissionPolicy()
        token = cancel_token or CancellationToken()
        rid = run_id or f"run_{int(time.time())}"
        t_start = time.perf_counter()
        with self._run_lock():
            tracemalloc.start()
            run_meta: dict[str, Any] = {
                "run_id": rid,
                "status": "running",
                "pid": os.getpid(),
                "started_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            self._persist_journal(graph, run_meta)

            try:
                for tid in graph.topological_order:
                    task = graph.tasks[tid]
                    if task.state in ("succeeded", "skipped"):
                        continue

                    if token.is_cancelled:
                        if task.state == "pending":
                            task.transition("cancelled", failure_class="cancelled")
                        elif task.state == "ready":
                            task.transition("cancelled", failure_class="cancelled")
                        self._persist_journal(graph, run_meta)
                        continue

                    # Permission enforcement per task
                    for perm_k, needed in task.permission_requirements.items():
                        if needed and not getattr(pol, perm_k, False):
                            if task.state == "pending":
                                task.transition("ready")
                            task.transition("running")
                            task.attempt_history.append({
                                "attempt": len(task.attempt_history) + 1,
                                "status": "failed",
                                "failure_class": "permission_denied",
                                "error": f"Permission '{perm_k}' denied by effective policy.",
                            })
                            task.transition("failed", failure_class="permission_denied")
                            run_meta["status"] = "failed"
                            self._persist_journal(graph, run_meta)
                            raise SecurityBoundaryError("PERMISSION_DENIED", f"Task '{tid}' requires '{perm_k}' which is denied.")

                    # Ensure all dependencies succeeded or skipped
                    for dep in task.dependencies:
                        if graph.tasks[dep].state not in ("succeeded", "skipped"):
                            raise ValidationError("UNMET_DEPENDENCY", f"Dependency '{dep}' of '{tid}' is '{graph.tasks[dep].state}'")

                    if task.state == "pending":
                        task.transition("ready")

                    runner = runners.get(task.task_type) or runners.get(task.task_id)
                    if runner is None:
                        raise ValidationError("NO_TASK_RUNNER", f"No runner registered for task '{tid}' ({task.task_type})")

                    max_attempts = 1 + self.max_transient_retries
                    for attempt in range(1, max_attempts + 1):
                        if token.is_cancelled:
                            task.transition("cancelled", failure_class="cancelled")
                            self._persist_journal(graph, run_meta)
                            break

                        task.transition("running")
                        self._persist_journal(graph, run_meta)
                        if crash_hook:
                            crash_hook("after_task_start", task)

                        t_task0 = time.perf_counter()
                        try:
                            runner(task, token)
                            if token.is_cancelled:
                                self._cleanup_partials(task)
                                task.attempt_history.append({
                                    "attempt": attempt,
                                    "status": "cancelled",
                                    "wall_s": round(time.perf_counter() - t_task0, 4),
                                })
                                task.transition("cancelled", failure_class="cancelled")
                                self._persist_journal(graph, run_meta)
                                break
                            if crash_hook:
                                crash_hook("after_process_complete", task)
                            fps = self._verify_outputs(task, output_verifier=output_verifier)
                            task.artifact_fingerprints.update(fps)
                            if crash_hook:
                                crash_hook("after_artifact_verified", task)
                            task.attempt_history.append({
                                "attempt": attempt,
                                "status": "succeeded",
                                "wall_s": round(time.perf_counter() - t_task0, 4),
                                "outputs_sha256": fps,
                            })
                            task.transition("succeeded", failure_class="none")
                            self._persist_journal(graph, run_meta)
                            break
                        except SubprocessCancelledError as cex:
                            self._cleanup_partials(task)
                            task.attempt_history.append({
                                "attempt": attempt,
                                "status": "cancelled",
                                "error": str(cex),
                                "wall_s": round(time.perf_counter() - t_task0, 4),
                            })
                            task.transition("cancelled", failure_class="cancelled")
                            self._persist_journal(graph, run_meta)
                            break
                        except TaskExecutionError as tex:
                            self._cleanup_partials(task)
                            task.attempt_history.append({
                                "attempt": attempt,
                                "status": "failed",
                                "failure_class": tex.failure_class,
                                "error": tex.message,
                                "wall_s": round(time.perf_counter() - t_task0, 4),
                            })
                            task.transition("failed", failure_class=tex.failure_class)
                            self._persist_journal(graph, run_meta)
                            if tex.failure_class == "transient_recoverable" and attempt < max_attempts:
                                task.transition("ready")
                                continue
                            run_meta["status"] = "failed"
                            self._persist_journal(graph, run_meta)
                            raise
                        except Exception as exc:
                            self._cleanup_partials(task)
                            task.attempt_history.append({
                                "attempt": attempt,
                                "status": "failed",
                                "failure_class": "deterministic_permanent",
                                "error": str(exc),
                                "wall_s": round(time.perf_counter() - t_task0, 4),
                            })
                            task.transition("failed", failure_class="deterministic_permanent")
                            self._persist_journal(graph, run_meta)
                            run_meta["status"] = "failed"
                            self._persist_journal(graph, run_meta)
                            raise

                run_meta["status"] = "cancelled" if token.is_cancelled else "succeeded"
                self._persist_journal(graph, run_meta)
            finally:
                _, peak_heap = tracemalloc.get_traced_memory()
                tracemalloc.stop()

            os_mem = get_current_process_working_set_mb()
            return {
                "run_id": rid,
                "status": run_meta["status"],
                "elapsed_s": round(time.perf_counter() - t_start, 3),
                "python_heap_peak_mb": round(peak_heap / (1024 * 1024), 2),
                "process_memory_mb": os_mem,
                "tasks": graph.to_dict(),
            }

    def recover(
        self,
        project_store: ProjectStore | None = None,
        *,
        media_validator: Callable[[dict[str, Any], Path], bool] | None = None,
    ) -> dict[str, Any]:
        """Recover stale/crashed execution state, clean partial files, and reconcile ONLY strictly verified artifacts.

        Never reconciles an output to 'succeeded' merely because a nonempty file exists on disk:
        reconciliation requires a matching .vs_meta.json sidecar (same task_id + task_identity_digest),
        exact live SHA-256 match, and passing optional media_validator (frame count/duration/decode).
        Unverified or stale outputs are quarantined and the task is reset to 'ready'.
        """
        with self._run_lock():
            proj_recovery = project_store.recover_state() if project_store is not None else None

            if not self.run_state_path.exists():
                return {
                    "run_recovered": False,
                    "status": "no_run_journal",
                    "project_recovery": proj_recovery,
                    "cleaned_partials": [],
                }

            try:
                journal = load_json_bounded(self.run_state_path)
            except Exception as exc:
                raise RecoveryError("CORRUPT_RUN_JOURNAL", f"Run journal unreadable: {exc}") from exc

            # IR-03: Ownership-based partial cleanup ONLY (NEVER recursive `rglob("*.part*")`!).
            # Only remove exact runtime-owned partial/temp siblings of declared outputs belonging to
            # tasks in THIS journal (or explicitly registered owned_temp_files), refusing symlinks.
            owned_candidates: set[Path] = set()
            for rel_tmp in journal.get("owned_temp_files") or []:
                try:
                    owned_candidates.add(ensure_within_root(self.workspace_root, rel_tmp))
                except Exception:
                    pass
            for t_entry in journal.get("tasks", []):
                if t_entry.get("state") in ("running", "failed", "cancelled", "pending", "ready"):
                    for rel_out in t_entry.get("outputs") or []:
                        try:
                            rp = ensure_within_root(self.workspace_root, rel_out)
                            for suf in (".part", ".part.mp4", ".part.wav", ".part.mkv", ".concat.txt"):
                                owned_candidates.add(rp.with_suffix(suf))
                        except Exception:
                            pass
            cleaned_partials: list[str] = []
            for cp in sorted(owned_candidates):
                if cp.exists() and not cp.is_symlink() and cp.is_file():
                    try:
                        cp.unlink(missing_ok=True)
                        cleaned_partials.append(cp.name)
                    except OSError:
                        pass

            reconciled_succeeded: list[str] = []
            reset_to_ready: list[str] = []
            quarantined_stale: list[str] = []

            for t in journal.get("tasks", []):
                if t.get("state") == "running":
                    outputs = t.get("outputs") or []
                    expected_ident = t.get("task_identity_digest") or self.task_identity_digest(t)
                    all_valid = bool(outputs)
                    fps: dict[str, str] = {}
                    for rel_out in outputs:
                        try:
                            rp = ensure_within_root(self.workspace_root, rel_out)
                            sc_path = self._artifact_sidecar_path(rp)
                            if not (rp.exists() and rp.is_file() and rp.stat().st_size > 0 and sc_path.is_file()):
                                all_valid = False
                                continue
                            sc = load_json_bounded(sc_path)
                            live_sha = compute_file_sha256(rp)
                            if (
                                sc.get("task_id") != t.get("task_id")
                                or sc.get("task_identity_digest") != expected_ident
                                or sc.get("sha256") != live_sha
                            ):
                                all_valid = False
                                continue
                            if media_validator is not None and not media_validator(t, rp):
                                all_valid = False
                                continue
                            fps[rel_out] = live_sha
                        except Exception:
                            all_valid = False
                    if all_valid:
                        t["state"] = "succeeded"
                        t["artifact_fingerprints"] = fps
                        t["failure_class"] = "none"
                        reconciled_succeeded.append(t["task_id"])
                    else:
                        # Quarantine stale/unverified outputs so downstream steps never trust them
                        for rel_out in outputs:
                            try:
                                rp = ensure_within_root(self.workspace_root, rel_out)
                                if rp.exists() and rp.is_file():
                                    q = rp.with_suffix(rp.suffix + ".stale")
                                    if q.exists():
                                        q.unlink(missing_ok=True)
                                    rp.rename(q)
                                    quarantined_stale.append(rel_out)
                                self._artifact_sidecar_path(rp).unlink(missing_ok=True)
                            except OSError:
                                pass
                        t["state"] = "ready"
                        reset_to_ready.append(t["task_id"])

            journal["status"] = "recovered_ready"
            journal["recovered_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            atomic_write_bytes(self.run_state_path, (json.dumps(journal, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
            return {
                "run_recovered": True,
                "status": "recovered_ready",
                "reconciled_succeeded": reconciled_succeeded,
                "reset_to_ready": reset_to_ready,
                "quarantined_stale_outputs": quarantined_stale,
                "cleaned_partials": cleaned_partials,
                "project_recovery": proj_recovery,
            }
