"""Delivery & artifact privacy auditor and cross-platform host-path redactor (WP04–WP06.5, IR-08/IR-09).

NOTE: Regex scanning is defense-in-depth only and CANNOT guarantee absence of all private information.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from typing import Any

# Cross-platform patterns matching arbitrary Windows drive paths, UNC paths, POSIX paths, secrets, and non-example emails.
_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_unc_path", re.compile(r"\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9.$_-]+(?:\\[^\s\"',;]+)*")),
    ("windows_abs_path", re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:\\[^\s\"',;]+")),
    ("windows_abs_posix_path", re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:/[^\s\"',;]+")),
    ("posix_abs_path", re.compile(r"(?<![A-Za-z0-9_./:-])/(?:Users|home|root|tmp|var|opt|mnt|Volumes|private)/[A-Za-z0-9._-]+(?:/[^\s\"',;]+)*")),
    ("api_key_or_token", re.compile(
        r"(?:(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"glpat-[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|"
        r"xox[baprs]-[A-Za-z0-9-]{10,})(?![A-Za-z0-9])|-----BEGIN (?:RSA|OPENSSH|EC|DSA)? ?PRIVATE KEY-----)"
    )),
    ("bearer_header", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{20,}", re.I)),
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net)\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def audit_text_for_leaks(text: str, *, source_label: str = "inline") -> list[dict[str, str]]:
    """Scan text for potential host paths, credentials, tokens, or non-example emails without echoing sensitive matches."""
    findings: list[dict[str, str]] = []
    for code, pat in _PRIVACY_PATTERNS:
        for _m in pat.finditer(text):
            # IR-09: Never echo sensitive matched substrings (tokens, emails, full private paths) into audit reports.
            findings.append({
                "code": f"PRIVACY_{code.upper()}",
                "source": source_label,
                "match_preview": f"[redacted:{code}]",
            })
            if len(findings) >= 50:
                return findings
    return findings


def audit_payload_for_leaks(payload: Any, *, source_label: str = "payload") -> list[dict[str, str]]:
    """Recursively scan BOTH dictionary keys and values for potential private paths or credentials (IR-08)."""
    findings: list[dict[str, str]] = []

    def _walk(obj: Any, loc: str) -> None:
        if len(findings) >= 50:
            return
        if isinstance(obj, str):
            findings.extend(audit_text_for_leaks(obj, source_label=f"{source_label}:{loc}"))
        elif isinstance(obj, dict):
            for idx, (k, v) in enumerate(obj.items()):
                k_str = str(k)
                key_leaks = audit_text_for_leaks(k_str, source_label=f"{source_label}:{loc}.<key_{idx}>")
                findings.extend(key_leaks)
                safe_k = f"<redacted_key_{idx}>" if key_leaks else k_str
                _walk(v, f"{loc}.{safe_k}" if loc else safe_k)
        elif isinstance(obj, (list, tuple)):
            for i, v in enumerate(obj):
                _walk(v, f"{loc}[{i}]")

    _walk(payload, "")
    return findings[:50]


def _portable_basename(path_str: str) -> str:
    if "\\" in path_str or re.match(r"^[A-Za-z]:", path_str):
        return PureWindowsPath(path_str).name or "[redacted_path]"
    return PurePosixPath(path_str).name or "[redacted_path]"


def redact_workspace_paths(payload: Any, workspace_root: Path | None = None) -> Any:
    """Return a copy of nested JSON data with Windows/POSIX/UNC host paths converted to portable basenames.

    Preserves clean relative asset references (e.g. `assets/clip.mp4`).
    """
    ws_posix = workspace_root.resolve().as_posix().rstrip("/") if workspace_root else None
    ws_win = str(workspace_root.resolve()).rstrip("\\") if workspace_root else None

    def _clean_str(s: str) -> str:
        out = s
        if ws_posix and ws_posix in out:
            out = out.replace(ws_posix + "/", "").replace(ws_posix, ".")
        if ws_win and ws_win in out:
            out = out.replace(ws_win + "\\", "").replace(ws_win, ".")
        out = re.sub(
            r"\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9.$_-]+(?:\\[^\s\"',;]+)*",
            lambda m: _portable_basename(m.group(0)),
            out,
        )
        out = re.sub(
            r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/][^\s\"',;]+",
            lambda m: _portable_basename(m.group(0)),
            out,
        )
        out = re.sub(
            r"(?<![A-Za-z0-9_./:-])/(?:Users|home|root|tmp|var|opt|mnt|Volumes|private)/[A-Za-z0-9._-]+(?:/[^\s\"',;]+)*",
            lambda m: _portable_basename(m.group(0)),
            out,
        )
        return out

    def _walk(obj: Any) -> Any:
        if isinstance(obj, str):
            return _clean_str(obj)
        if isinstance(obj, dict):
            return {_clean_str(str(k)) if isinstance(k, str) else k: _walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_walk(v) for v in obj]
        return obj

    return _walk(payload)
