"""Exact rational time, half-open intervals, fractional FPS, audio sample timing, and explicit VFR PTS mapping.

All arithmetic uses fractions.Fraction to eliminate floating-point drift across fractional
frame rates (e.g. 24000/1001, 30000/1001) and long-duration timelines.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
import math
from typing import Any

from . import ValidationError

MAX_REASONABLE_FPS = Fraction(1000, 1)
MAX_REASONABLE_DURATION_S = Fraction(86400, 1)  # 24 hours
MAX_REASONABLE_PLAYBACK_RATE = Fraction(64, 1)
MIN_REASONABLE_PLAYBACK_RATE = Fraction(1, 64)


class RoundingPolicy(str, Enum):
    """Explicit frame/sample quantization policies."""

    HALF_EVEN = "half_even"
    FLOOR = "floor"
    CEIL = "ceil"
    TRUNC = "trunc"


def _validate_int_positive(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        raise ValidationError("INVALID_TIMING", f"{name} must be a positive integer, got {val!r}")
    return val


def _validate_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValidationError("INVALID_TIMING", f"{name} must be an integer, got {val!r}")
    return val


def to_fraction(val: Fraction | int | str | dict[str, int], name: str = "value") -> Fraction:
    """Parse exact rational values from Fraction, int, exact ratio string ('30000/1001'), or canonical dict."""
    if isinstance(val, bool):
        raise ValidationError("INVALID_TIMING", f"{name} cannot be a boolean")
    if isinstance(val, Fraction):
        return val
    if isinstance(val, int):
        return Fraction(val, 1)
    if isinstance(val, str):
        s = val.strip()
        if not s:
            raise ValidationError("INVALID_TIMING", f"{name} cannot be empty string")
        try:
            return Fraction(s)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValidationError("INVALID_TIMING", f"Invalid rational string for {name}: {val!r}") from exc
    if isinstance(val, dict):
        if set(val.keys()) != {"num", "den"}:
            raise ValidationError("INVALID_TIMING", f"Canonical rational dict for {name} must have exact keys {{'num','den'}}")
        num = _validate_int(val["num"], f"{name}.num")
        den = _validate_int_positive(val["den"], f"{name}.den")
        return Fraction(num, den)
    raise ValidationError(
        "INVALID_TIMING",
        f"{name} must be Fraction, int, exact string, or {{'num','den'}} dict (floats rejected for exact timing), got {type(val).__name__}",
    )


def rational_to_dict(f: Fraction) -> dict[str, int]:
    """Canonical reduced rational JSON representation."""
    return {"num": f.numerator, "den": f.denominator}


def quantize_fraction(value: Fraction, policy: RoundingPolicy = RoundingPolicy.HALF_EVEN) -> int:
    """Convert an exact Fraction to an integer under an explicit rounding policy."""
    if policy == RoundingPolicy.HALF_EVEN:
        return round(value)
    if policy == RoundingPolicy.FLOOR:
        return math.floor(value)
    if policy == RoundingPolicy.CEIL:
        return math.ceil(value)
    if policy == RoundingPolicy.TRUNC:
        return math.trunc(value)
    raise ValidationError("INVALID_TIMING", f"Unsupported rounding policy: {policy!r}")


@dataclass(frozen=True)
class RationalTime:
    """Exact time value in seconds stored as a reduced Fraction."""

    seconds: Fraction

    def __post_init__(self) -> None:
        if not isinstance(self.seconds, Fraction):
            raise ValidationError("INVALID_TIMING", "RationalTime.seconds must be a Fraction")
        if self.seconds < 0:
            raise ValidationError("INVALID_TIMING", f"RationalTime cannot be negative: {self.seconds}")
        if self.seconds > MAX_REASONABLE_DURATION_S:
            raise ValidationError("INVALID_TIMING", f"RationalTime exceeds max reasonable duration ({MAX_REASONABLE_DURATION_S}s): {self.seconds}")

    @classmethod
    def from_frames(cls, frames: int, fps: FrameRate) -> RationalTime:
        f_int = _validate_int(frames, "frames")
        if f_int < 0:
            raise ValidationError("INVALID_TIMING", f"frames must be >= 0, got {f_int}")
        return cls(Fraction(f_int, 1) / fps.rate)

    @classmethod
    def from_samples(cls, samples: int, sample_rate: int) -> RationalTime:
        s_int = _validate_int(samples, "samples")
        sr = _validate_int_positive(sample_rate, "sample_rate")
        if s_int < 0:
            raise ValidationError("INVALID_TIMING", f"samples must be >= 0, got {s_int}")
        return cls(Fraction(s_int, sr))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RationalTime:
        return cls(to_fraction(data, "RationalTime"))

    def to_dict(self) -> dict[str, int]:
        return rational_to_dict(self.seconds)

    def to_float_seconds(self) -> float:
        return float(self.seconds)

    def to_frames(self, fps: FrameRate, policy: RoundingPolicy = RoundingPolicy.HALF_EVEN) -> int:
        return quantize_fraction(self.seconds * fps.rate, policy)

    def to_audio_samples(self, sample_rate: int, policy: RoundingPolicy = RoundingPolicy.HALF_EVEN) -> int:
        sr = _validate_int_positive(sample_rate, "sample_rate")
        return quantize_fraction(self.seconds * sr, policy)

    def __add__(self, other: RationalTime) -> RationalTime:
        return RationalTime(self.seconds + other.seconds)

    def __sub__(self, other: RationalTime) -> RationalTime:
        diff = self.seconds - other.seconds
        if diff < 0:
            raise ValidationError("INVALID_TIMING", f"Time subtraction produced negative result: {self.seconds} - {other.seconds}")
        return RationalTime(diff)


@dataclass(frozen=True)
class FrameRate:
    """Exact rational frame rate (e.g., 24000/1001, 30000/1001, 24/1, 30/1, 60/1)."""

    num: int
    den: int = 1

    def __post_init__(self) -> None:
        n = _validate_int_positive(self.num, "fps.num")
        d = _validate_int_positive(self.den, "fps.den")
        rate = Fraction(n, d)
        if rate > MAX_REASONABLE_FPS:
            raise ValidationError("INVALID_TIMING", f"Frame rate {rate} exceeds max reasonable ceiling {MAX_REASONABLE_FPS}")
        # Store canonical reduced num/den
        object.__setattr__(self, "num", rate.numerator)
        object.__setattr__(self, "den", rate.denominator)

    @property
    def rate(self) -> Fraction:
        return Fraction(self.num, self.den)

    @property
    def frame_duration(self) -> RationalTime:
        return RationalTime(Fraction(self.den, self.num))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FrameRate:
        f = to_fraction(data, "fps")
        if f <= 0:
            raise ValidationError("INVALID_TIMING", f"FrameRate must be > 0, got {f}")
        return cls(f.numerator, f.denominator)

    def to_dict(self) -> dict[str, int]:
        return {"num": self.num, "den": self.den}

    def to_float(self) -> float:
        return float(self.rate)


# Standard broadcast & web exact rational frame rates
FPS_23_976 = FrameRate(24000, 1001)
FPS_24 = FrameRate(24, 1)
FPS_25 = FrameRate(25, 1)
FPS_29_97 = FrameRate(30000, 1001)
FPS_30 = FrameRate(30, 1)
FPS_59_94 = FrameRate(60000, 1001)
FPS_60 = FrameRate(60, 1)


@dataclass(frozen=True)
class TimeInterval:
    """Half-open interval [start, end) in exact rational seconds (end > start)."""

    start: RationalTime
    end: RationalTime

    def __post_init__(self) -> None:
        if self.end.seconds <= self.start.seconds:
            raise ValidationError(
                "INVALID_TIMING",
                f"Half-open TimeInterval requires end > start, got [{self.start.seconds}, {self.end.seconds})",
            )

    @property
    def duration(self) -> RationalTime:
        return RationalTime(self.end.seconds - self.start.seconds)

    def contains(self, t: RationalTime) -> bool:
        """Half-open membership: start <= t < end."""
        return self.start.seconds <= t.seconds < self.end.seconds

    def overlaps(self, other: TimeInterval) -> bool:
        """Two half-open intervals [a, b) and [c, d) overlap iff a < d and c < b (touching endpoints do NOT overlap)."""
        return self.start.seconds < other.end.seconds and other.start.seconds < self.end.seconds

    def to_frame_bounds(
        self,
        fps: FrameRate,
        policy: RoundingPolicy = RoundingPolicy.HALF_EVEN,
    ) -> tuple[int, int]:
        sf = self.start.to_frames(fps, policy)
        ef = self.end.to_frames(fps, policy)
        if ef <= sf:
            ef = sf + 1
        return sf, ef

    def to_audio_sample_bounds(
        self,
        sample_rate: int,
        policy: RoundingPolicy = RoundingPolicy.HALF_EVEN,
    ) -> tuple[int, int]:
        s0 = self.start.to_audio_samples(sample_rate, policy)
        s1 = self.end.to_audio_samples(sample_rate, policy)
        if s1 <= s0:
            s1 = s0 + 1
        return s0, s1

    def to_dict(self) -> dict[str, dict[str, int]]:
        return {"start": self.start.to_dict(), "end": self.end.to_dict()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimeInterval:
        if not isinstance(data, dict) or "start" not in data or "end" not in data:
            raise ValidationError("INVALID_TIMING", "TimeInterval requires 'start' and 'end'")
        return cls(RationalTime.from_dict(data["start"]), RationalTime.from_dict(data["end"]))


@dataclass(frozen=True)
class VFRPTSMap:
    """Explicit Variable Frame Rate presentation timestamp table (never approximated by a single average FPS)."""

    pts_seconds: tuple[Fraction, ...]
    duration: RationalTime

    def __post_init__(self) -> None:
        if not self.pts_seconds:
            raise ValidationError("INVALID_VFR", "VFRPTSMap requires at least one packet PTS")
        prev = Fraction(-1, 1)
        for idx, pt in enumerate(self.pts_seconds):
            if not isinstance(pt, Fraction) or pt < 0:
                raise ValidationError("INVALID_VFR", f"PTS at index {idx} must be non-negative Fraction, got {pt!r}")
            if pt < prev:
                raise ValidationError("INVALID_VFR", f"VFR PTS must be monotonically non-decreasing at index {idx}: {pt} < {prev}")
            if pt > self.duration.seconds:
                raise ValidationError("INVALID_VFR", f"VFR PTS {pt} exceeds duration {self.duration.seconds}")
            prev = pt

    def frame_index_at(self, source_time: RationalTime) -> int:
        """Return latest decoded source frame index whose PTS <= source_time (exact VFR lookup)."""
        t = source_time.seconds
        if t < self.pts_seconds[0]:
            return 0
        lo, hi = 0, len(self.pts_seconds) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.pts_seconds[mid] <= t:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def sample_output_frames(self, output_fps: FrameRate, output_interval: TimeInterval, trim_before: RationalTime, playback_rate: Fraction) -> list[int]:
        """Map each output frame in [start_f, end_f) to its exact VFR source frame index."""
        sf, ef = output_interval.to_frame_bounds(output_fps)
        out: list[int] = []
        for out_f in range(sf, ef):
            rel_out = RationalTime.from_frames(out_f - sf, output_fps)
            src_s = trim_before.seconds + rel_out.seconds * playback_rate
            clamped_s = min(self.duration.seconds, max(Fraction(0, 1), src_s))
            out.append(self.frame_index_at(RationalTime(clamped_s)))
        return out


@dataclass(frozen=True)
class SourceClipMapping:
    """Explicit separation between source-media timeline and composition output timeline."""

    source_timing_mode: str  # "cfr" | "vfr"
    source_fps: FrameRate | None
    vfr_pts: VFRPTSMap | None
    trim_before: RationalTime
    playback_rate: Fraction
    output_interval: TimeInterval

    def __post_init__(self) -> None:
        if self.source_timing_mode not in ("cfr", "vfr"):
            raise ValidationError("INVALID_TIMING", f"source_timing_mode must be 'cfr' or 'vfr', got {self.source_timing_mode!r}")
        if self.source_timing_mode == "cfr" and self.source_fps is None:
            raise ValidationError("INVALID_TIMING", "CFR SourceClipMapping requires source_fps")
        if self.source_timing_mode == "vfr" and self.vfr_pts is None:
            raise ValidationError("INVALID_TIMING", "VFR SourceClipMapping requires explicit VFRPTSMap (never approximate VFR with average FPS)")
        if not isinstance(self.playback_rate, Fraction) or self.playback_rate < MIN_REASONABLE_PLAYBACK_RATE or self.playback_rate > MAX_REASONABLE_PLAYBACK_RATE:
            raise ValidationError("INVALID_TIMING", f"playback_rate out of valid range [{MIN_REASONABLE_PLAYBACK_RATE}, {MAX_REASONABLE_PLAYBACK_RATE}]: {self.playback_rate}")

    def output_to_source_time(self, output_time: RationalTime) -> RationalTime:
        if not self.output_interval.contains(output_time):
            raise ValidationError("INVALID_TIMING", f"output_time {output_time.seconds} outside half-open interval [{self.output_interval.start.seconds}, {self.output_interval.end.seconds})")
        rel = output_time.seconds - self.output_interval.start.seconds
        return RationalTime(self.trim_before.seconds + rel * self.playback_rate)

    def source_to_output_time(self, source_time: RationalTime) -> RationalTime:
        if source_time.seconds < self.trim_before.seconds:
            raise ValidationError("INVALID_TIMING", f"source_time {source_time.seconds} precedes trim_before {self.trim_before.seconds}")
        rel_out = (source_time.seconds - self.trim_before.seconds) / self.playback_rate
        out_t = RationalTime(self.output_interval.start.seconds + rel_out)
        if out_t.seconds > self.output_interval.end.seconds:
            raise ValidationError("INVALID_TIMING", f"Mapped output_time {out_t.seconds} exceeds clip output end {self.output_interval.end.seconds}")
        return out_t

    def source_frame_at_output_time(self, output_time: RationalTime, policy: RoundingPolicy = RoundingPolicy.FLOOR) -> int:
        src_t = self.output_to_source_time(output_time)
        if self.source_timing_mode == "vfr":
            assert self.vfr_pts is not None
            return self.vfr_pts.frame_index_at(src_t)
        assert self.source_fps is not None
        return src_t.to_frames(self.source_fps, policy)


def compute_scene_timeline_layout(
    scene_durations: list[tuple[str, RationalTime, RationalTime]],
    fps: FrameRate,
) -> tuple[list[dict[str, Any]], RationalTime, int]:
    """Compute exact global half-open intervals for sequential scenes with transition overlaps.

    Each input tuple is (scene_id, scene_duration, transition_out_overlap).
    Last scene must have transition_out_overlap == 0.
    Transition overlap cannot exceed either adjacent scene's duration.
    """
    if not scene_durations:
        raise ValidationError("INVALID_TIMING", "Timeline requires at least one scene")

    cursor = Fraction(0, 1)
    layout: list[dict[str, Any]] = []
    for idx, (sid, dur, overlap) in enumerate(scene_durations):
        if dur.seconds <= 0:
            raise ValidationError("INVALID_TIMING", f"Scene '{sid}' duration must be > 0")
        if overlap.seconds < 0:
            raise ValidationError("INVALID_TIMING", f"Scene '{sid}' transition overlap cannot be negative")
        if idx == len(scene_durations) - 1 and overlap.seconds != 0:
            raise ValidationError("INVALID_TIMING", f"Final scene '{sid}' cannot have non-zero transition_out overlap")
        if overlap.seconds >= dur.seconds:
            raise ValidationError("INVALID_TIMING", f"Scene '{sid}' overlap ({overlap.seconds}s) must be strictly less than its duration ({dur.seconds}s)")
        if idx < len(scene_durations) - 1:
            next_dur = scene_durations[idx + 1][1]
            if overlap.seconds >= next_dur.seconds:
                raise ValidationError("INVALID_TIMING", f"Scene '{sid}' overlap ({overlap.seconds}s) must be strictly less than next scene duration ({next_dur.seconds}s)")

        start_t = RationalTime(cursor)
        end_t = RationalTime(cursor + dur.seconds)
        interval = TimeInterval(start_t, end_t)
        raw_sf = start_t.to_frames(fps, RoundingPolicy.HALF_EVEN)
        raw_ef = end_t.to_frames(fps, RoundingPolicy.HALF_EVEN)
        if raw_ef <= raw_sf:
            raise ValidationError(
                "SUBFRAME_SCENE_DURATION",
                f"Scene '{sid}' duration ({dur.seconds}s) rounds to 0 output frames at {fps.num}/{fps.den} fps.",
            )
        sf, ef = interval.to_frame_bounds(fps, RoundingPolicy.HALF_EVEN)
        layout.append({
            "scene_id": sid,
            "interval": interval,
            "start_frame": sf,
            "end_frame": ef,
            "duration_frames": ef - sf,
            "transition_out_overlap": overlap,
            "overlap_frames": overlap.to_frames(fps, RoundingPolicy.HALF_EVEN),
        })
        cursor = end_t.seconds - overlap.seconds

    total_dur = RationalTime(cursor)
    total_frames = total_dur.to_frames(fps, RoundingPolicy.HALF_EVEN)
    return layout, total_dur, total_frames
