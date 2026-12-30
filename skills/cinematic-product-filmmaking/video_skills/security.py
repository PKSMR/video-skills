"""Explicit filesystem, subprocess, resource, permission, and untrusted-metadata security boundaries.

HONEST SECURITY SCOPE:
  - Enforces path containment, symlink/junction escape checks, bounded JSON loading, subprocess
    deadlines with process-tree termination, and strict allowlisted metadata projection.
  - Metadata sanitization is DEFENSE-IN-DEPTH ONLY and does NOT constitute complete prompt-injection
    prevention; all externally supplied text, metadata, visual frames, and audio remain untrusted data.
  - This module does NOT implement or claim an OS-level security sandbox.
"""

from __future__ import annotations

from dataclasses import dataclass
import codecs
import ctypes
import json
import math
import os
from pathlib import Path
import queue
import signal
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Iterator

from . import SecurityBoundaryError, ValidationError


TRUST_ORDER = {
    "untrusted_external": 0,
    "user_local": 1,
    "vetted_internal": 2,
}


@dataclass(frozen=True)
class PermissionPolicy:
    """Explicit opt-in permissions (offline, non-paid, no-download by default)."""

    allow_network: bool = False
    allow_paid_services: bool = False
    allow_model_downloads: bool = False
    allow_no_timeout: bool = False

    def to_dict(self) -> dict[str, bool]:
        return {
            "allow_network": self.allow_network,
            "allow_paid_services": self.allow_paid_services,
            "allow_model_downloads": self.allow_model_downloads,
            "allow_no_timeout": self.allow_no_timeout,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PermissionPolicy:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_POLICY", "PermissionPolicy must be a JSON object")
        for key in ("allow_network", "allow_paid_services", "allow_model_downloads", "allow_no_timeout"):
            if key in data and not isinstance(data[key], bool):
                raise ValidationError("INVALID_POLICY", f"PermissionPolicy.{key} must be boolean")
        return cls(
            allow_network=data.get("allow_network", False),
            allow_paid_services=data.get("allow_paid_services", False),
            allow_model_downloads=data.get("allow_model_downloads", False),
            allow_no_timeout=data.get("allow_no_timeout", False),
        )


@dataclass(frozen=True)
class ResourceLimits:
    """Explicit bounded resource limits for project files and subprocesses."""

    max_json_bytes: int = 5 * 1024 * 1024  # 5 MB
    max_json_depth: int = 32
    max_stdout_bytes: int = 16 * 1024 * 1024  # 16 MB
    default_timeout_s: float = 300.0
    render_timeout_s: float = 1800.0
    max_concurrency: int = 2

    def __post_init__(self) -> None:
        if self.max_json_bytes <= 0 or self.max_json_depth <= 0 or self.max_stdout_bytes <= 0:
            raise ValidationError("INVALID_LIMITS", "Resource byte/depth limits must be > 0")
        if not (math.isfinite(self.default_timeout_s) and self.default_timeout_s > 0):
            raise ValidationError("INVALID_LIMITS", "default_timeout_s must be finite and > 0")
        if not (math.isfinite(self.render_timeout_s) and self.render_timeout_s > 0):
            raise ValidationError("INVALID_LIMITS", "render_timeout_s must be finite and > 0")
        if self.max_concurrency <= 0 or self.max_concurrency > 64:
            raise ValidationError("INVALID_LIMITS", f"max_concurrency out of range [1, 64]: {self.max_concurrency}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_json_bytes": self.max_json_bytes,
            "max_json_depth": self.max_json_depth,
            "max_stdout_bytes": self.max_stdout_bytes,
            "default_timeout_s": self.default_timeout_s,
            "render_timeout_s": self.render_timeout_s,
            "max_concurrency": self.max_concurrency,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResourceLimits:
        if not isinstance(data, dict):
            raise ValidationError("INVALID_LIMITS", "ResourceLimits must be a JSON object")
        return cls(
            max_json_bytes=int(data.get("max_json_bytes", 5 * 1024 * 1024)),
            max_json_depth=int(data.get("max_json_depth", 32)),
            max_stdout_bytes=int(data.get("max_stdout_bytes", 16 * 1024 * 1024)),
            default_timeout_s=float(data.get("default_timeout_s", 300.0)),
            render_timeout_s=float(data.get("render_timeout_s", 1800.0)),
            max_concurrency=int(data.get("max_concurrency", 2)),
        )


def _is_reparse_or_symlink(p: Path) -> bool:
    """Detect symlinks and Windows NTFS junctions/reparse points, including dangling ones."""
    try:
        if p.is_symlink():
            return True
        if hasattr(os.path, "isjunction") and os.path.isjunction(p):
            return True
        if os.name == "nt":
            try:
                st = os.lstat(p)
            except FileNotFoundError:
                return False
            # FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
            if getattr(st, "st_file_attributes", 0) & 0x0400:
                return True
    except OSError:
        return True
    return False


def _strip_win_extended_prefix(p: str) -> str:
    """Normalize Windows extended-length prefixes (\\\\?\\C:\\... or \\\\?\\UNC\\...) returned by Python 3.14+ realpath()."""
    if os.name != "nt":
        return p
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def _expand_win_short_path(path_str: str) -> str:
    """Expand Windows 8.3 short aliases (e.g. RUNNER~1 -> runneradmin) on existing prefixes without following symlinks."""
    if os.name != "nt" or not path_str:
        return path_str
    p = Path(path_str)
    tail: list[str] = []
    cur = p
    # Walk up until we hit an existing path (or root) so non-existent targets like .../new.json still expand their parent
    while not cur.exists():
        parent = cur.parent
        if parent == cur:
            return path_str
        tail.append(cur.name)
        cur = parent
    try:
        k32 = ctypes.windll.kernel32
        get_long = k32.GetLongPathNameW
        get_long.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        get_long.restype = ctypes.c_uint32
        cur_s = str(cur)
        needed = get_long(cur_s, None, 0)
        if needed > 0:
            buf = ctypes.create_unicode_buffer(needed + 1)
            written = get_long(cur_s, buf, needed + 1)
            if 0 < written <= needed:
                expanded = Path(buf.value)
                for part in reversed(tail):
                    expanded = expanded / part
                return str(expanded)
    except Exception:
        pass
    return path_str


def _normalize_root_alias_prefix(root_real: Path, root_orig_norm: Path, norm: Path) -> Path:
    """Map an ancestor alias prefix of *norm* that resolves to *root_real* (e.g. macOS
    /var -> /private/var or a symlinked parent mount above the workspace) onto *root_real*,
    preserving the entire remaining relative tail for strict per-component symlink checks.

    Walking top-down (shortest prefix first) guarantees internal symlinks inside *root_real*
    (including symlinks pointing back to *root_real*) are never skipped.
    """
    parts = norm.parts
    if not parts:
        return norm
    root_real_cmp = os.path.normcase(str(root_real))
    root_orig_cmp = os.path.normcase(str(root_orig_norm))
    cur = Path(parts[0])
    for idx in range(len(parts)):
        if idx > 0:
            cur = cur / parts[idx]
        cur_str = str(cur)
        try:
            cur_real = _strip_win_extended_prefix(os.path.realpath(cur_str))
        except OSError:
            continue
        if os.path.normcase(cur_real) == root_real_cmp:
            # Reject direct external symlink pointing at root_real unless it is the caller's own root path
            if _is_reparse_or_symlink(cur) and os.path.normcase(cur_str) != root_orig_cmp:
                continue
            mapped = root_real
            for tail_part in parts[idx + 1 :]:
                mapped = mapped / tail_part
            return mapped
    return norm


def ensure_within_root(
    root: Path,
    candidate: str | Path,
    *,
    allow_symlinks_inside_root: bool = False,
) -> Path:
    """Resolve candidate safely within root, blocking traversal, NUL bytes, symlinks, and NTFS junctions."""
    raw_str = str(candidate)
    if not raw_str or "\x00" in raw_str:
        raise SecurityBoundaryError("INVALID_PATH", f"Malformed or NUL-containing path rejected: {candidate!r}")

    root_orig_norm = Path(os.path.normpath(_strip_win_extended_prefix(str(root))))
    root_real = Path(_strip_win_extended_prefix(os.path.realpath(str(root))))
    cand_clean = _strip_win_extended_prefix(raw_str)
    cand_path = Path(cand_clean)
    joined = cand_path if cand_path.is_absolute() else (root_real / cand_path)

    # Check lexical normalization before following symlinks/junctions (expanding Windows 8.3 short aliases only)
    norm_str = os.path.normpath(str(joined))
    if os.name == "nt":
        norm_str = _expand_win_short_path(norm_str)
    norm = Path(norm_str)
    try:
        norm.relative_to(root_real)
    except ValueError:
        norm = _normalize_root_alias_prefix(root_real, root_orig_norm, norm)
        try:
            norm.relative_to(root_real)
        except ValueError as exc:
            raise SecurityBoundaryError("PATH_TRAVERSAL", f"Path escapes workspace root: {candidate!r}") from exc

    # Walk components under root_real to catch symlinks or Windows junctions pointing outside root
    rel_parts = norm.relative_to(root_real).parts
    cur = root_real
    for part in rel_parts:
        cur = cur / part
        if _is_reparse_or_symlink(cur):
            target_real = Path(_strip_win_extended_prefix(os.path.realpath(str(cur))))
            if not allow_symlinks_inside_root:
                raise SecurityBoundaryError("SYMLINK_OR_JUNCTION_BLOCKED", f"Symlink or junction rejected: {cur}")
            try:
                target_real.relative_to(root_real)
            except ValueError as exc:
                raise SecurityBoundaryError("SYMLINK_ESCAPE", f"Symlink/junction target escapes workspace root: {cur} -> {target_real}") from exc

    final_real = Path(_strip_win_extended_prefix(os.path.realpath(str(norm))))
    try:
        final_real.relative_to(root_real)
    except ValueError as exc:
        raise SecurityBoundaryError("PATH_ESCAPE", f"Resolved path escapes workspace root: {final_real}") from exc

    return final_real


def _check_json_depth(obj: Any, max_depth: int, cur_depth: int = 0) -> None:
    if cur_depth > max_depth:
        raise SecurityBoundaryError("JSON_DEPTH_EXCEEDED", f"JSON nesting exceeds maximum allowed depth ({max_depth})")
    if isinstance(obj, dict):
        for v in obj.values():
            _check_json_depth(v, max_depth, cur_depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _check_json_depth(v, max_depth, cur_depth + 1)


def load_json_bounded(path: Path, limits: ResourceLimits | None = None) -> Any:
    """Read and parse JSON with explicit file-size and nesting-depth bounds."""
    lim = limits or ResourceLimits()
    if not path.exists() or not path.is_file():
        raise ValidationError("FILE_NOT_FOUND", f"JSON file not found: {path}")
    size = path.stat().st_size
    if size > lim.max_json_bytes:
        raise SecurityBoundaryError("JSON_TOO_LARGE", f"JSON file ({size} bytes) exceeds max_json_bytes ({lim.max_json_bytes})")
    raw = path.read_bytes()
    if len(raw) > lim.max_json_bytes:
        raise SecurityBoundaryError("JSON_TOO_LARGE", f"Read JSON bytes exceed max_json_bytes ({lim.max_json_bytes})")
    try:
        data = json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise SecurityBoundaryError("JSON_DEPTH_EXCEEDED", f"JSON nesting exceeded parser recursion limit in {path}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationError("MALFORMED_JSON", f"Failed to parse JSON {path}: {exc}") from exc
    _check_json_depth(data, lim.max_json_depth)
    return data


# Strict structural allowlist for media probe metadata (never relies on keyword-filtering untrusted prose)
ALLOWLISTED_STREAM_FIELDS = frozenset({
    "index",
    "codec_type",
    "codec_name",
    "pix_fmt",
    "color_space",
    "color_primaries",
    "color_transfer",
    "color_range",
    "sample_aspect_ratio",
    "display_aspect_ratio",
    "width",
    "height",
    "r_frame_rate",
    "avg_frame_rate",
    "nb_frames",
    "duration",
    "sample_rate",
    "channels",
    "bit_rate",
})

ALLOWLISTED_FORMAT_FIELDS = frozenset({
    "format_name",
    "duration",
    "size",
    "bit_rate",
})

ALLOWLISTED_SAFE_TAG_KEYS = frozenset({
    "rotate",
    "language",
    "creation_time",
    "major_brand",
    "compatible_brands",
})


def _clean_scalar(value: Any, max_len: int = 128) -> Any:
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    s = "".join(ch for ch in str(value) if ch >= " " and ch != "\x7f").strip()
    if len(s) > max_len:
        s = s[:max_len] + "...[truncated]"
    return s


def sanitize_untrusted_metadata(probe_data: dict[str, Any]) -> dict[str, Any]:
    """Project raw ffprobe output through a strict structural allowlist (defense-in-depth only).

    Drops arbitrary freeform stream/format tags (comment, title, artist, description, encoder notes)
    by default rather than trying to regex-filter malicious instructions. Retained metadata remains
    explicitly tagged untrusted_external.
    """
    raw_streams = probe_data.get("streams") or []
    raw_fmt = probe_data.get("format") or {}

    clean_streams: list[dict[str, Any]] = []
    dropped_tag_keys: set[str] = set()

    for s in raw_streams:
        if not isinstance(s, dict):
            continue
        cs: dict[str, Any] = {}
        for k in ALLOWLISTED_STREAM_FIELDS:
            if k in s:
                cs[k] = _clean_scalar(s[k], max_len=64)
        # Keep only narrow structural tag fields (e.g., rotation, ISO language code)
        raw_tags = s.get("tags") or {}
        if isinstance(raw_tags, dict):
            safe_tags: dict[str, Any] = {}
            for tk, tv in raw_tags.items():
                tl = str(tk).lower()
                if tl in ALLOWLISTED_SAFE_TAG_KEYS:
                    safe_tags[tl] = _clean_scalar(tv, max_len=64)
                else:
                    dropped_tag_keys.add(f"stream.tags.{tl}")
            if safe_tags:
                cs["tags"] = safe_tags
        # Preserve numeric side_data rotation only
        raw_sd = s.get("side_data_list") or []
        if isinstance(raw_sd, list):
            safe_sd = []
            for sd in raw_sd:
                if isinstance(sd, dict) and "rotation" in sd:
                    safe_sd.append({"rotation": _clean_scalar(sd["rotation"], max_len=16)})
            if safe_sd:
                cs["side_data_list"] = safe_sd
        clean_streams.append(cs)

    clean_fmt: dict[str, Any] = {}
    if isinstance(raw_fmt, dict):
        for k in ALLOWLISTED_FORMAT_FIELDS:
            if k in raw_fmt:
                clean_fmt[k] = _clean_scalar(raw_fmt[k], max_len=64)
        fmt_tags = raw_fmt.get("tags") or {}
        if isinstance(fmt_tags, dict):
            for tk in fmt_tags:
                dropped_tag_keys.add(f"format.tags.{str(tk).lower()}")

    return {
        "trust": "untrusted_external",
        "defense_in_depth_note": (
            "Projected via strict structural allowlist; raw freeform tags dropped. "
            "Treat all external media metadata, frames, and audio as untrusted data (not complete prompt-injection prevention)."
        ),
        "streams": clean_streams,
        "format": clean_fmt,
        "dropped_untrusted_tag_keys": sorted(dropped_tag_keys),
    }


def terminate_process_tree(proc: subprocess.Popen) -> None:
    """Best-effort process-tree cleanup on Windows and POSIX."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, text=True, timeout=10)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


class SubprocessCancelledError(Exception):
    """Raised when an active subprocess is terminated due to cooperative cancellation."""


@dataclass
class StreamingSubprocessResult:
    """Outcome summary for bounded streaming subprocess execution (F-030)."""

    status: str  # "completed" | "truncated" | "timed_out" | "cancelled" | "output_limit_exceeded" | "failed"
    returncode: int | None
    stdout_bytes_seen: int
    stderr_excerpt: str
    stderr_bytes_seen: int
    stderr_truncated: bool
    elapsed_s: float
    incomplete_reason: str | None = None

    @property
    def timed_out(self) -> bool:
        return self.status == "timed_out"

    @property
    def cancelled(self) -> bool:
        return self.status == "cancelled"

    @property
    def truncated(self) -> bool:
        return self.status == "truncated"

    @property
    def output_limit_exceeded(self) -> bool:
        return self.status == "output_limit_exceeded"


_STREAM_EOF = object()


class StreamingSubprocessSession:
    """Bounded streaming stdout consumer with wall-clock deadline, concurrent stderr draining,
    cancellation, and guaranteed process-tree termination & reaping (F-030).
    """

    def __init__(
        self,
        cmd: list[str],
        *,
        timeout_s: float | None = 180.0,
        policy: PermissionPolicy | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
        max_stdout_bytes: int = 64 * 1024 * 1024,
        max_stderr_bytes: int = 256 * 1024,
        chunk_size: int = 65536,
        cancel_token: Any | None = None,
        queue_depth: int = 16,
    ) -> None:
        if not cmd or not all(isinstance(a, str) for a in cmd):
            raise ValidationError("INVALID_COMMAND", "Subprocess command must be a non-empty list of strings")
        if max_stdout_bytes <= 0 or max_stderr_bytes < 0 or chunk_size <= 0:
            raise ValidationError("INVALID_LIMITS", "Streaming byte/chunk limits must be positive (stderr >= 0)")

        pol = policy or PermissionPolicy()
        if timeout_s is None:
            if not pol.allow_no_timeout:
                raise SecurityBoundaryError(
                    "UNAPPROVED_NO_TIMEOUT",
                    "Disabling subprocess timeout (timeout_s=None) requires PermissionPolicy(allow_no_timeout=True).",
                )
            effective_timeout: float | None = None
        else:
            if not math.isfinite(timeout_s) or timeout_s < 0:
                raise ValidationError("INVALID_TIMEOUT", f"timeout_s must be finite and >= 0, got {timeout_s}")
            if timeout_s == 0:
                if not pol.allow_no_timeout:
                    raise SecurityBoundaryError(
                        "UNAPPROVED_NO_TIMEOUT",
                        "Disabling subprocess timeout (timeout_s=0) requires PermissionPolicy(allow_no_timeout=True).",
                    )
                effective_timeout = None
            else:
                effective_timeout = float(timeout_s)

        self.cmd = cmd
        self.effective_timeout = effective_timeout
        self.cwd = cwd
        self.env = env
        self.max_stdout_bytes = max_stdout_bytes
        self.max_stderr_bytes = max_stderr_bytes
        self.chunk_size = chunk_size
        self.cancel_token = cancel_token
        self.queue_depth = max(1, queue_depth)

        self._proc: subprocess.Popen[bytes] | None = None
        self._stop = threading.Event()
        self._q: queue.Queue[Any] = queue.Queue(maxsize=self.queue_depth)
        self._t_out: threading.Thread | None = None
        self._t_err: threading.Thread | None = None
        self._err_buf = bytearray()
        self._err_bytes_seen = 0
        self._err_truncated = False
        self._stdout_bytes_seen = 0
        self._t0 = time.monotonic()
        self._deadline = (self._t0 + effective_timeout) if effective_timeout is not None else None
        self._finished = False
        self._abort_status: str | None = None
        self._abort_reason: str | None = None
        self.result: StreamingSubprocessResult | None = None

    def __enter__(self) -> StreamingSubprocessSession:
        self._t0 = time.monotonic()
        self._deadline = (self._t0 + self.effective_timeout) if self.effective_timeout is not None else None
        if self.cancel_token is not None and getattr(self.cancel_token, "is_cancelled", False):
            self._abort_status = "cancelled"
            self._abort_reason = "cancelled_before_launch"
            self._finished = True
            self.result = StreamingSubprocessResult(
                status="cancelled",
                returncode=None,
                stdout_bytes_seen=0,
                stderr_excerpt="",
                stderr_bytes_seen=0,
                stderr_truncated=False,
                elapsed_s=round(time.monotonic() - self._t0, 4),
                incomplete_reason="cancelled_before_launch",
            )
            return self

        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "cwd": str(self.cwd) if self.cwd else None,
            "env": self.env,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        self._proc = subprocess.Popen(self.cmd, **popen_kwargs)

        def _drain_stderr() -> None:
            proc = self._proc
            if proc is None or proc.stderr is None:
                return
            try:
                while True:
                    chunk = proc.stderr.read(65536)
                    if not chunk:
                        break
                    self._err_bytes_seen += len(chunk)
                    if len(self._err_buf) < self.max_stderr_bytes:
                        keep = self.max_stderr_bytes - len(self._err_buf)
                        self._err_buf.extend(chunk[:keep])
                        if len(chunk) > keep:
                            self._err_truncated = True
                    elif self.max_stderr_bytes == 0 or len(chunk) > 0:
                        self._err_truncated = True
            except Exception:
                pass

        def _read_stdout() -> None:
            proc = self._proc
            if proc is None or proc.stdout is None:
                self._put_stop_safe(_STREAM_EOF)
                return
            try:
                while not self._stop.is_set():
                    chunk = proc.stdout.read(self.chunk_size)
                    if not chunk:
                        break
                    if not self._put_stop_safe(chunk):
                        return
                self._put_stop_safe(_STREAM_EOF)
            except Exception as exc:
                self._put_stop_safe(exc)

        self._t_err = threading.Thread(target=_drain_stderr, daemon=True)
        self._t_out = threading.Thread(target=_read_stdout, daemon=True)
        self._t_err.start()
        self._t_out.start()
        return self

    def _put_stop_safe(self, item: Any) -> bool:
        while not self._stop.is_set():
            try:
                self._q.put(item, timeout=0.05)
                return True
            except queue.Full:
                continue
        return False

    def iter_chunks(self) -> Iterator[bytes]:
        """Yield raw stdout chunks while enforcing wall-clock deadline, cancel_token, and max_stdout_bytes."""
        if self._finished:
            return
        while not self._stop.is_set():
            if self.cancel_token is not None and getattr(self.cancel_token, "is_cancelled", False):
                self._abort_status = "cancelled"
                self._abort_reason = "cancelled_during_stream"
                self._stop.set()
                return
            if self._deadline is not None:
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    self._abort_status = "timed_out"
                    self._abort_reason = f"exceeded_wall_clock_deadline_{self.effective_timeout}s"
                    self._stop.set()
                    return
                poll_t = min(0.05, remaining)
            else:
                poll_t = 0.05

            try:
                item = self._q.get(timeout=poll_t)
            except queue.Empty:
                continue

            if item is _STREAM_EOF:
                return
            if isinstance(item, Exception):
                self._abort_status = "failed"
                self._abort_reason = f"stdout_read_error:{type(item).__name__}"
                self._stop.set()
                return
            chunk: bytes = item
            if self._stdout_bytes_seen + len(chunk) > self.max_stdout_bytes:
                self._abort_status = "output_limit_exceeded"
                self._abort_reason = f"stdout_exceeded_max_bytes_{self.max_stdout_bytes}"
                self._stop.set()
                return
            self._stdout_bytes_seen += len(chunk)
            yield chunk

    def iter_lines(
        self,
        *,
        encoding: str = "utf-8",
        errors: str = "replace",
        max_line_bytes: int = 65536,
    ) -> Iterator[str]:
        """Yield decoded text lines with bounded line length and incremental UTF-8 decoding."""
        if max_line_bytes <= 0:
            raise ValidationError("INVALID_LIMITS", "max_line_bytes must be > 0")
        decoder = codecs.getincrementaldecoder(encoding)(errors=errors)
        raw_buf = bytearray()
        for chunk in self.iter_chunks():
            raw_buf.extend(chunk)
            while True:
                nl = raw_buf.find(b"\n")
                if nl == -1:
                    if len(raw_buf) > max_line_bytes:
                        self._abort_status = "output_limit_exceeded"
                        self._abort_reason = f"stdout_line_exceeded_max_bytes_{max_line_bytes}"
                        self._stop.set()
                        return
                    break
                line_bytes = bytes(raw_buf[:nl]).rstrip(b"\r")
                del raw_buf[: nl + 1]
                if len(line_bytes) > max_line_bytes:
                    self._abort_status = "output_limit_exceeded"
                    self._abort_reason = f"stdout_line_exceeded_max_bytes_{max_line_bytes}"
                    self._stop.set()
                    return
                yield decoder.decode(line_bytes, final=False)
        if raw_buf and self._abort_status is None:
            yield decoder.decode(bytes(raw_buf).rstrip(b"\r"), final=True)
        else:
            tail = decoder.decode(b"", final=True)
            if tail and self._abort_status is None:
                yield tail

    def finish(self, *, truncated: bool = False, incomplete_reason: str | None = None) -> StreamingSubprocessResult:
        """Finalize session: terminate process tree if still active/aborted, reap, join readers, close pipes."""
        if self._finished and self.result is not None:
            return self.result
        self._stop.set()
        if truncated and self._abort_status is None:
            self._abort_status = "truncated"
            self._abort_reason = incomplete_reason or "consumer_truncated_early"

        proc = self._proc
        rc: int | None = None
        if proc is not None:
            if self._abort_status is not None or proc.poll() is None:
                if self._abort_status is not None:
                    terminate_process_tree(proc)
                    try:
                        rc = proc.wait(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                            rc = proc.wait(timeout=2.0)
                        except Exception:
                            rc = proc.poll()
                else:
                    # Stdout reached EOF; still enforce remaining wall-clock deadline before marking completed
                    wait_budget = 5.0
                    if self._deadline is not None:
                        rem = self._deadline - time.monotonic()
                        if rem <= 0:
                            self._abort_status = "timed_out"
                            self._abort_reason = f"exceeded_wall_clock_deadline_{self.effective_timeout}s_after_stdout_eof"
                            terminate_process_tree(proc)
                            try:
                                rc = proc.wait(timeout=5.0)
                            except Exception:
                                rc = proc.poll()
                        else:
                            wait_budget = min(5.0, max(0.1, rem))
                    if self._abort_status is None:
                        try:
                            rc = proc.wait(timeout=wait_budget)
                        except subprocess.TimeoutExpired:
                            self._abort_status = "timed_out"
                            self._abort_reason = f"process_failed_to_exit_after_stdout_eof_{self.effective_timeout}s"
                            terminate_process_tree(proc)
                            try:
                                rc = proc.wait(timeout=5.0)
                            except Exception:
                                rc = proc.poll()
            else:
                rc = proc.poll()

            # Drain queue so stdout reader thread unblocks promptly if it was waiting on queue.put
            while True:
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    break

            if self._t_out is not None:
                self._t_out.join(timeout=1.5)
            if self._t_err is not None:
                self._t_err.join(timeout=1.5)

            # Close pipes only once their reader thread has exited (avoids CRT close deadlock on Windows)
            if proc.stdout is not None and (self._t_out is None or not self._t_out.is_alive()):
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if proc.stderr is not None and (self._t_err is None or not self._t_err.is_alive()):
                try:
                    proc.stderr.close()
                except Exception:
                    pass

        if self._abort_status is not None:
            final_status = self._abort_status
            reason = self._abort_reason
        elif rc == 0:
            final_status = "completed"
            reason = None
        else:
            final_status = "failed"
            reason = f"nonzero_exit_{rc}"

        self._finished = True
        self.result = StreamingSubprocessResult(
            status=final_status,
            returncode=rc,
            stdout_bytes_seen=self._stdout_bytes_seen,
            stderr_excerpt=bytes(self._err_buf).decode("utf-8", errors="replace").strip(),
            stderr_bytes_seen=self._err_bytes_seen,
            stderr_truncated=self._err_truncated,
            elapsed_s=round(time.monotonic() - self._t0, 4),
            incomplete_reason=reason,
        )
        return self.result

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if not self._finished:
            if exc_type is not None and self._abort_status is None:
                self._abort_status = "truncated"
                self._abort_reason = f"consumer_exception:{exc_type.__name__}"
            self.finish()


def open_streaming_subprocess(
    cmd: list[str],
    *,
    timeout_s: float | None = 180.0,
    policy: PermissionPolicy | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    max_stdout_bytes: int = 64 * 1024 * 1024,
    max_stderr_bytes: int = 256 * 1024,
    chunk_size: int = 65536,
    cancel_token: Any | None = None,
) -> StreamingSubprocessSession:
    """Create a bounded streaming subprocess context manager (reused by media_utils & temporal_qa)."""
    return StreamingSubprocessSession(
        cmd,
        timeout_s=timeout_s,
        policy=policy,
        cwd=cwd,
        env=env,
        max_stdout_bytes=max_stdout_bytes,
        max_stderr_bytes=max_stderr_bytes,
        chunk_size=chunk_size,
        cancel_token=cancel_token,
    )


class _WindowsJobPeakTracker:
    """Best-effort Windows Job Object tracking process-tree peak memory (incl. child FFmpeg/Node/Chromium)."""

    def __init__(self) -> None:
        self._handle: int | None = None
        if os.name != "nt":
            return
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.restype = ctypes.c_void_p
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
            h = k32.CreateJobObjectW(None, None)
            if h:
                self._handle = int(h)
        except Exception:
            self._handle = None

    def assign(self, proc_handle: int) -> bool:
        if not self._handle or os.name != "nt":
            return False
        try:
            k32 = ctypes.windll.kernel32
            k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            k32.AssignProcessToJobObject.restype = ctypes.c_int
            return bool(k32.AssignProcessToJobObject(ctypes.c_void_p(self._handle), ctypes.c_void_p(proc_handle)))
        except Exception:
            return False

    def peak_memory_mb(self) -> float | None:
        if not self._handle or os.name != "nt":
            return None
        try:
            class _IO_COUNTERS(ctypes.Structure):
                _fields_ = [(f, ctypes.c_ulonglong) for f in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class _BASIC_LIMIT(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_longlong),
                    ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", ctypes.c_ulong),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", ctypes.c_ulong),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", ctypes.c_ulong),
                    ("SchedulingClass", ctypes.c_ulong),
                ]

            class _EXTENDED_LIMIT(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _BASIC_LIMIT),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            info = _EXTENDED_LIMIT()
            k32 = ctypes.windll.kernel32
            k32.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
            k32.QueryInformationJobObject.restype = ctypes.c_int
            # JobObjectExtendedLimitInformation = 9
            if k32.QueryInformationJobObject(ctypes.c_void_p(self._handle), 9, ctypes.byref(info), ctypes.sizeof(info), None):
                peak = max(info.PeakJobMemoryUsed, info.PeakProcessMemoryUsed)
                if peak > 0:
                    return round(peak / (1024 * 1024), 2)
        except Exception:
            pass
        return None

    def close(self) -> None:
        if self._handle and os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle(ctypes.c_void_p(self._handle))
            except Exception:
                pass
            self._handle = None


def run_subprocess_safe(
    cmd: list[str],
    *,
    timeout_s: float | None = 300.0,
    policy: PermissionPolicy | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    cleanup_paths: list[Path] | None = None,
    on_cleanup: Callable[[], None] | None = None,
    cancel_token: Any | None = None,
    telemetry_out: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute an argument-array subprocess (never shell=True) with deadlines, active cancellation,
    process-tree termination, partial cleanup, and best-effort process-tree peak memory telemetry.

    NOTE: Application-level PermissionPolicy does NOT constitute an OS-level security sandbox.
    """
    if not cmd or not all(isinstance(a, str) for a in cmd):
        raise ValidationError("INVALID_COMMAND", "Subprocess command must be a non-empty list of strings")

    pol = policy or PermissionPolicy()
    if timeout_s is None:
        if not pol.allow_no_timeout:
            raise SecurityBoundaryError(
                "UNAPPROVED_NO_TIMEOUT",
                "Disabling subprocess timeout (timeout_s=None) requires PermissionPolicy(allow_no_timeout=True).",
            )
    else:
        if not math.isfinite(timeout_s) or timeout_s < 0:
            raise ValidationError("INVALID_TIMEOUT", f"timeout_s must be finite and >= 0, got {timeout_s}")
        if timeout_s == 0 and not pol.allow_no_timeout:
            raise SecurityBoundaryError(
                "UNAPPROVED_NO_TIMEOUT",
                "Disabling subprocess timeout (timeout_s=0) requires PermissionPolicy(allow_no_timeout=True).",
            )
    effective_timeout = None if (timeout_s is None or timeout_s == 0) else float(timeout_s)

    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "cwd": str(cwd) if cwd else None,
        "env": env,
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True

    def _run_cleanups() -> None:
        for p in cleanup_paths or []:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        if on_cleanup:
            on_cleanup()

    if cancel_token is not None and getattr(cancel_token, "is_cancelled", False):
        _run_cleanups()
        raise SubprocessCancelledError(f"Cancelled before process launch: {cmd[0]}")

    proc = subprocess.Popen(cmd, **popen_kwargs)
    job = _WindowsJobPeakTracker() if telemetry_out is not None else None
    if job is not None and hasattr(proc, "_handle"):
        job.assign(int(proc._handle))

    # Drain stdout/stderr concurrently to avoid pipe-buffer deadlocks while polling cancellation/deadline
    out_chunks: list[str] = []
    err_chunks: list[str] = []

    def _drain(stream: Any, target: list[str]) -> None:
        try:
            data = stream.read()
            if data:
                target.append(data)
        except Exception:
            pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    deadline = (time.monotonic() + effective_timeout) if effective_timeout is not None else None
    try:
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            if cancel_token is not None and getattr(cancel_token, "is_cancelled", False):
                terminate_process_tree(proc)
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                _run_cleanups()
                raise SubprocessCancelledError(f"Active subprocess tree cancelled: {cmd[0]}")
            if deadline is not None and time.monotonic() >= deadline:
                terminate_process_tree(proc)
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                _run_cleanups()
                raise TimeoutError(f"Subprocess exceeded deadline ({effective_timeout}s): {cmd[0]}")
            time.sleep(0.04)

        t_out.join(timeout=5)
        t_err.join(timeout=5)
        if telemetry_out is not None:
            peak_mb = job.peak_memory_mb() if job is not None else None
            telemetry_out["peak_process_tree_mb"] = peak_mb
            telemetry_out["process_tree_peak_mb"] = peak_mb
            telemetry_out["process_tree_memory_source"] = (
                "windows_job_object_peak_job_memory" if (job is not None and peak_mb is not None) else "unavailable"
            )
            telemetry_out["telemetry_scope"] = telemetry_out["process_tree_memory_source"]
        return subprocess.CompletedProcess(cmd, proc.returncode, "".join(out_chunks), "".join(err_chunks))
    finally:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        if job is not None:
            job.close()


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Atomically stage bytes to a sibling temp file, fsync file contents, and os.replace().

    NOTE: Guarantees atomic filename replacement on POSIX and NTFS within the same volume,
    but full power-loss durability on Windows NTFS / some filesystems also depends on OS
    metadata flushing and storage write caches (not guaranteed universally across power loss).
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.tmp_", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
