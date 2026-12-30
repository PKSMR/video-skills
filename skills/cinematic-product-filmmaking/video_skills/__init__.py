"""Minimal dependency-free canonical foundation for Video Skills v2.

Python 3.10+ standard library only. Kept strictly independent of editorial interchange (OTIO)
and optional rendering backends so simple skill workflows remain lightweight and portable.
"""

from __future__ import annotations

__version__ = "2.0.0-rc.6"
SKILL_PACKAGE_VERSION = "2.0.0-rc.6"
SCHEMA_VERSION = "2.0"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_VALIDATION_ERROR = EXIT_USAGE
EXIT_CAPABILITY = 3
EXIT_DEPENDENCY_MISSING = EXIT_CAPABILITY
EXIT_QA_FAIL = 4
EXIT_QA_FAILED = EXIT_QA_FAIL
EXIT_CONFLICT_OR_LOCKED = 5
EXIT_CONFLICT = EXIT_CONFLICT_OR_LOCKED
EXIT_SECURITY = 6
EXIT_SECURITY_ERROR = EXIT_SECURITY


class VideoSkillsError(Exception):
    """Base structured error for video_skills core modules."""

    exit_code: int = EXIT_ERROR

    def __init__(self, code: str, message: str, detail: object = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail
        self.details = detail

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {"code": self.code, "message": self.message}
        if self.detail is not None:
            payload["detail"] = self.detail
        return payload


class ValidationError(VideoSkillsError):
    pass


class SecurityBoundaryError(VideoSkillsError):
    pass


class ConcurrentModificationError(VideoSkillsError):
    pass


class RecoveryError(VideoSkillsError):
    pass
