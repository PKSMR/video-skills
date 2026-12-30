"""Shared, zero-dependency media utilities (FFmpeg discovery, allowlisted probe, native SSIM/PSNR, PCM parity, memory telemetry)."""

from __future__ import annotations

import ctypes
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import struct
import subprocess
import sys
import zlib
from typing import Any, Iterator

from .security import (
    PermissionPolicy,
    SubprocessCancelledError,
    open_streaming_subprocess,
    run_subprocess_safe,
    sanitize_untrusted_metadata,
)


def find_media_bins(ffmpeg_dir: str | Path | None = None, search_root: Path | None = None) -> tuple[str | None, str | None]:
    """Locate ffmpeg and ffprobe across explicit dir, FFMPEG_DIR, PATH, and Remotion compositor packages."""
    exe = ".exe" if os.name == "nt" else ""
    candidates: list[Path] = []
    if ffmpeg_dir:
        candidates.append(Path(ffmpeg_dir))
    env_dir = os.environ.get("FFMPEG_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    if search_root:
        comp_root = search_root / "node_modules" / "@remotion"
        if comp_root.is_dir():
            for sub in sorted(comp_root.glob("compositor-*")):
                candidates.append(sub)

    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    for d in candidates:
        f1 = d / f"ffmpeg{exe}"
        f2 = d / f"ffprobe{exe}"
        if not ffmpeg_path and f1.is_file():
            ffmpeg_path = str(f1)
        if not ffprobe_path and f2.is_file():
            ffprobe_path = str(f2)
    if not ffmpeg_path:
        ffmpeg_path = shutil.which("ffmpeg")
    if not ffprobe_path:
        ffprobe_path = shutil.which("ffprobe")
    return ffmpeg_path, ffprobe_path


def probe_media_allowlisted(
    media_path: Path,
    *,
    ffprobe: str,
    timeout_s: float = 30.0,
    policy: PermissionPolicy | None = None,
) -> dict[str, Any]:
    """Run ffprobe safely and project output through strict structural allowlist."""
    res = run_subprocess_safe(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(media_path)],
        timeout_s=timeout_s,
        policy=policy,
    )
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed ({res.returncode}): {res.stderr.strip()}")
    raw = json.loads(res.stdout)
    return sanitize_untrusted_metadata(raw)


def compare_videos_native_ssim_psnr(
    video_a: Path,
    video_b: Path,
    *,
    ffmpeg: str,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    """Run native-resolution FFmpeg SSIM + PSNR comparison between two same-resolution MP4s."""
    res = run_subprocess_safe(
        [
            ffmpeg, "-hide_banner", "-i", str(video_a), "-i", str(video_b),
            "-lavfi", "[0:v][1:v]ssim;[0:v][1:v]psnr",
            "-f", "null", "NUL" if os.name == "nt" else "/dev/null",
        ],
        timeout_s=timeout_s,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Native SSIM/PSNR comparison failed: {res.stderr.strip()}")
    ssim_m = re.search(r"SSIM\s+Y:([0-9.]+).*?All:([0-9.]+)", res.stderr)
    psnr_m = re.search(r"PSNR\s+y:([0-9.inf]+).*?average:([0-9.inf]+)", res.stderr, re.I)
    return {
        "native_resolution": True,
        "ssim_all": float(ssim_m.group(2)) if ssim_m else None,
        "ssim_y": float(ssim_m.group(1)) if ssim_m else None,
        "psnr_average_db": None if not psnr_m else ("inf" if psnr_m.group(2).lower() == "inf" else float(psnr_m.group(2))),
        "psnr_y_db": None if not psnr_m else ("inf" if psnr_m.group(1).lower() == "inf" else float(psnr_m.group(1))),
    }


def _iter_wav_pcm_chunks(raw_chunks: Iterator[bytes]) -> Iterator[bytes]:
    """Yield raw PCM payload bytes from a streaming RIFF/WAVE byte iterator (strips RIFF headers/subchunks)."""
    buf = bytearray()
    header_done = False
    remaining_data: int | None = None
    for chunk in raw_chunks:
        if not chunk:
            continue
        if header_done:
            if remaining_data is not None:
                if remaining_data <= 0:
                    continue
                take = chunk[:remaining_data]
                remaining_data -= len(take)
                if take:
                    yield take
            else:
                yield chunk
            continue
        buf.extend(chunk)
        # Need at least 12-byte RIFF/WAVE header + first 8-byte chunk header
        while not header_done and len(buf) >= 12:
            if buf[:4] != b"RIFF" or buf[8:12] != b"WAVE":
                raise RuntimeError(f"Invalid WAV RIFF stream header: {bytes(buf[:12])!r}")
            pos = 12
            found = False
            while pos + 8 <= len(buf):
                cid = bytes(buf[pos : pos + 4])
                csz = struct.unpack("<I", buf[pos + 4 : pos + 8])[0]
                pos += 8
                if cid == b"data":
                    header_done = True
                    # Streaming WAV from FFmpeg sets 0xFFFFFFFF (unknown size) when piping to stdout
                    remaining_data = None if csz >= 0x7FFFFFF0 else csz
                    payload = bytes(buf[pos:])
                    buf.clear()
                    if payload:
                        if remaining_data is not None:
                            take = payload[:remaining_data]
                            remaining_data -= len(take)
                            if take:
                                yield take
                        else:
                            yield payload
                    found = True
                    break
                pad = csz & 1
                if pos + csz + pad > len(buf):
                    break
                pos += csz + pad
            if not found:
                break


def compare_audio_pcm_equivalence(
    media_a: Path,
    media_b: Path,
    *,
    ffmpeg: str,
    sample_rate: int = 48000,
    channels: int = 2,
    timeout_s: float = 120.0,
    max_pcm_bytes: int = 256 * 1024 * 1024,
) -> dict[str, Any]:
    """Stream-decode both audio tracks to PCM (via stripped-FFmpeg-compatible WAV pipe) and compare exact sample count & SHA-256 in O(1) memory."""
    def _stream_hash(p: Path) -> tuple[int, str]:
        h = hashlib.sha256()
        total_bytes = 0
        cmd = [
            ffmpeg, "-hide_banner", "-v", "error", "-i", str(p),
            "-vn", "-c:a", "pcm_s16le", "-ar", str(sample_rate), "-ac", str(channels),
            "-f", "wav", "pipe:1",
        ]
        with open_streaming_subprocess(
            cmd,
            timeout_s=timeout_s,
            max_stdout_bytes=max_pcm_bytes,
            chunk_size=65536,
        ) as stream:
            for pcm_chunk in _iter_wav_pcm_chunks(stream.iter_chunks()):
                h.update(pcm_chunk)
                total_bytes += len(pcm_chunk)
        res = stream.result
        if res is None or res.status != "completed" or res.returncode != 0:
            detail = "" if res is None else f"status={res.status} rc={res.returncode} reason={res.incomplete_reason} stderr={res.stderr_excerpt[:200]}"
            raise RuntimeError(f"Audio PCM decode failed for {p.name}: {detail}")
        return total_bytes, h.hexdigest()

    bytes_a, sha_a = _stream_hash(media_a)
    bytes_b, sha_b = _stream_hash(media_b)
    bytes_per_frame = 2 * channels
    return {
        "sample_rate": sample_rate,
        "channels": channels,
        "bytes_a": bytes_a,
        "bytes_b": bytes_b,
        "samples_per_channel_a": bytes_a // bytes_per_frame,
        "samples_per_channel_b": bytes_b // bytes_per_frame,
        "sha256_a": sha_a,
        "sha256_b": sha_b,
        "exact_pcm_match": (bytes_a == bytes_b) and (sha_a == sha_b),
    }


def get_current_process_working_set_mb() -> dict[str, float | None]:
    """Return current process OS working-set / peak RSS in MB (separate from Python tracemalloc heap)."""
    if os.name == "nt":
        class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        try:
            pmc = PROCESS_MEMORY_COUNTERS()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi = ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            hproc = k32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(hproc, ctypes.byref(pmc), pmc.cb):
                return {
                    "working_set_mb": round(pmc.WorkingSetSize / (1024 * 1024), 2),
                    "peak_working_set_mb": round(pmc.PeakWorkingSetSize / (1024 * 1024), 2),
                }
        except Exception:
            pass
        return {"working_set_mb": None, "peak_working_set_mb": None}
    else:
        try:
            import resource
            ru = resource.getrusage(resource.RUSAGE_SELF)
            # macOS returns bytes; Linux returns KiB
            divisor = (1024 * 1024) if sys.platform == "darwin" else 1024
            return {"working_set_mb": None, "peak_working_set_mb": round(ru.ru_maxrss / divisor, 2)}
        except Exception:
            return {"working_set_mb": None, "peak_working_set_mb": None}


# ---------------------------------------------------------------------------
# F-010: Robust FFmpeg silencedetect parser (ints, decimals, sci-notation, neg, EOS)
# ---------------------------------------------------------------------------

_NUM_RE = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_SILENCE_START_RE = re.compile(rf"silence_start:\s*([^\s|]+)")
_SILENCE_END_RE = re.compile(rf"silence_end:\s*([^\s|]+)(?:\s*\|\s*silence_duration:\s*([^\s|]+))?")
_STRICT_NUM_RE = re.compile(rf"^{_NUM_RE}$")


def _parse_strict_float(raw: str) -> float | None:
    s = raw.strip()
    if not _STRICT_NUM_RE.match(s):
        return None
    val = float(s)
    return val if math.isfinite(val) else None


def parse_silencedetect_stderr(
    stderr_text: str,
    *,
    media_duration_s: float | None = None,
) -> dict[str, Any]:
    """Parse FFmpeg silencedetect output cleanly, rejecting malformed tokens without silent reinterpretation."""
    events: list[dict[str, Any]] = []
    malformed_lines: list[str] = []
    incomplete_events: list[dict[str, Any]] = []

    for line in stderr_text.splitlines():
        if "silence_start:" in line:
            m = _SILENCE_START_RE.search(line)
            if not m:
                malformed_lines.append(line.strip())
                continue
            val = _parse_strict_float(m.group(1))
            if val is None:
                malformed_lines.append(line.strip())
                continue
            events.append({"silence_start": val})
        elif "silence_end:" in line:
            m = _SILENCE_END_RE.search(line)
            if not m:
                malformed_lines.append(line.strip())
                continue
            end_v = _parse_strict_float(m.group(1))
            dur_v = _parse_strict_float(m.group(2)) if m.group(2) is not None else None
            if end_v is None or (m.group(2) is not None and dur_v is None):
                malformed_lines.append(line.strip())
                continue
            if not events or "silence_end" in events[-1]:
                incomplete_events.append({"kind": "orphan_silence_end", "silence_end": end_v, "silence_duration": dur_v})
                continue
            events[-1]["silence_end"] = end_v
            if dur_v is not None:
                events[-1]["silence_duration"] = dur_v
            else:
                events[-1]["silence_duration"] = round(max(0.0, end_v - events[-1]["silence_start"]), 6)

    # Handle open silence extending to end-of-stream
    for ev in events:
        if "silence_end" not in ev:
            ev["end_of_stream"] = True
            if media_duration_s is not None and math.isfinite(media_duration_s):
                ev["silence_end"] = round(media_duration_s, 6)
                ev["silence_duration"] = round(max(0.0, media_duration_s - ev["silence_start"]), 6)
            else:
                incomplete_events.append({"kind": "open_silence_start", "silence_start": ev["silence_start"]})

    return {
        "events": events,
        "incomplete_events": incomplete_events,
        "malformed_lines": malformed_lines,
    }


# ---------------------------------------------------------------------------
# F-008 & Section 11: VFR/PTS/WebM Timing + Color & Geometry Inspection
# ---------------------------------------------------------------------------

def _parse_ratio_exact(raw: str | None) -> tuple[int, int] | None:
    if not raw or raw in ("0/0", "N/A"):
        return None
    if "/" in raw:
        a, b = raw.split("/", 1)
        try:
            ni, di = int(a), int(b)
            if ni > 0 and di > 0:
                f = Fraction(ni, di)
                return f.numerator, f.denominator
        except ValueError:
            return None
    try:
        v = float(raw)
        if math.isfinite(v) and v > 0:
            f = Fraction(v).limit_denominator(10000)
            return f.numerator, f.denominator
    except ValueError:
        return None
    return None


def count_video_packets_fallback(ffprobe: str, video_path: Path, *, timeout_s: float = 60.0) -> int | None:
    """Count video packets (fast metadata fallback when headers omit nb_frames, e.g. WebM/MKV).

    NOTE: Packet count is NOT universally equal to decoded frame count (e.g. skipped/corrupt frames
    or B-frame reorder mismatches); use count_decoded_video_frames_fallback() for exact decode count.
    """
    res = run_subprocess_safe(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets", "-of", "json", str(video_path)],
        timeout_s=timeout_s,
    )
    if res.returncode != 0:
        return None
    try:
        streams = json.loads(res.stdout).get("streams") or []
        if streams and streams[0].get("nb_read_packets"):
            return int(streams[0]["nb_read_packets"])
    except Exception:
        pass
    return None


def count_decoded_video_frames_fallback(ffprobe: str, video_path: Path, *, timeout_s: float = 120.0) -> int | None:
    """Count actually decoded video frames (-count_frames / nb_read_frames). Slower than packet count."""
    res = run_subprocess_safe(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "json", str(video_path)],
        timeout_s=timeout_s,
    )
    if res.returncode != 0:
        return None
    try:
        streams = json.loads(res.stdout).get("streams") or []
        if streams and streams[0].get("nb_read_frames"):
            return int(streams[0]["nb_read_frames"])
    except Exception:
        pass
    return None


def inspect_video_timing_vfr(
    media_path: Path,
    *,
    ffprobe: str,
    timeout_s: float = 60.0,
    metadata_timeout_s: float | None = None,
    max_packets: int = 5000,
    count_decoded_frames: bool = False,
    max_stdout_bytes: int = 16 * 1024 * 1024,
    max_stderr_bytes: int = 256 * 1024,
    cancel_token: Any | None = None,
) -> dict[str, Any]:
    """Inspect real presentation/decode timestamps to distinguish CFR vs VFR and handle WebM/nonzero PTS.

    Propagates TimeoutError and SubprocessCancelledError honestly if the initial metadata probe
    times out or is cancelled (use `metadata_timeout_s` to size metadata probing separately from streaming).
    """
    meta_timeout = timeout_s if metadata_timeout_s is None else metadata_timeout_s
    meta_r = run_subprocess_safe(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(media_path)],
        timeout_s=meta_timeout,
        cancel_token=cancel_token,
    )
    if meta_r.returncode != 0:
        raise RuntimeError(f"ffprobe metadata failed: {meta_r.stderr.strip()}")
    raw = json.loads(meta_r.stdout)
    v_stream = next((s for s in (raw.get("streams") or []) if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise RuntimeError(f"No video stream found in {media_path}")
    fmt = raw.get("format") or {}

    # F-030 / IR-05: Bounded streaming packet timestamp probe with wall-clock deadline,
    # concurrent stderr draining, cancellation, process-tree cleanup, and explicit truncation semantics.
    pts_list: list[float] = []
    dts_list: list[float] = []
    packets_seen = 0
    packets_truncated = False
    pkt_cmd = [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "packet=pts_time,dts_time",
        "-of", "csv=p=0", str(media_path),
    ]
    with open_streaming_subprocess(
        pkt_cmd,
        timeout_s=timeout_s,
        max_stdout_bytes=max_stdout_bytes,
        max_stderr_bytes=max_stderr_bytes,
        cancel_token=cancel_token,
    ) as sess:
        for line in sess.iter_lines(max_line_bytes=4096):
            s = line.strip()
            if not s:
                continue
            packets_seen += 1
            if packets_seen > max_packets:
                packets_truncated = True
                break
            cols = s.split(",")
            pt = cols[0].strip() if len(cols) >= 1 else ""
            dt = cols[1].strip() if len(cols) >= 2 else ""
            if pt and pt != "N/A":
                try:
                    pts_list.append(float(pt))
                except ValueError:
                    pass
            if dt and dt != "N/A":
                try:
                    dts_list.append(float(dt))
                except ValueError:
                    pass
        pkt_res = sess.finish(
            truncated=packets_truncated,
            incomplete_reason="max_packets_limit_reached" if packets_truncated else None,
        )

    pkt_aborted = pkt_res.status in ("timed_out", "cancelled", "output_limit_exceeded")
    packets_truncated = packets_truncated or pkt_res.truncated

    pts_sorted = sorted(pts_list)
    deltas = [round(b - a, 6) for a, b in zip(pts_sorted, pts_sorted[1:]) if b > a]
    min_dt = min(deltas) if deltas else None
    max_dt = max(deltas) if deltas else None
    med_dt = statistics.median(deltas) if deltas else None
    delta_spread = (max_dt - min_dt) if (min_dt is not None and max_dt is not None) else 0.0

    r_pair = _parse_ratio_exact(v_stream.get("r_frame_rate"))
    avg_pair = _parse_ratio_exact(v_stream.get("avg_frame_rate"))
    r_fps = (r_pair[0] / r_pair[1]) if r_pair else None
    avg_fps = (avg_pair[0] / avg_pair[1]) if avg_pair else None
    fps_header_mismatch = (
        r_fps is not None and avg_fps is not None and abs(r_fps - avg_fps) > max(0.05, 0.01 * max(r_fps, avg_fps))
    )
    # VFR detected from ACTUAL decoded packet PTS spread (> 2 ms jitter beyond timebase rounding) OR header mismatch
    is_vfr = (delta_spread > 0.0025) or (fps_header_mismatch and delta_spread > 0.0005)

    header_nb = v_stream.get("nb_frames")
    header_nb_int = int(header_nb) if (header_nb is not None and str(header_nb).isdigit()) else None
    # F-030 / IR-05: Never report truncated/aborted packet inspection as a complete packet count!
    if packets_truncated or pkt_aborted:
        complete_pkt_count: int | None = None
    elif pkt_res.status == "completed" and pts_sorted:
        complete_pkt_count = packets_seen
    else:
        complete_pkt_count = count_video_packets_fallback(ffprobe, media_path, timeout_s=timeout_s)
    dec_frames = (
        count_decoded_video_frames_fallback(ffprobe, media_path, timeout_s=timeout_s)
        if (count_decoded_frames and not pkt_aborted)
        else None
    )
    start_pts = pts_sorted[0] if pts_sorted else (float(v_stream["start_time"]) if v_stream.get("start_time") not in (None, "N/A") else 0.0)

    if packets_truncated:
        count_note = "packet_inspection truncated at max_packets_limit; packet_count is None to prevent misrepresenting sample as full count."
    elif pkt_aborted or pkt_res.status == "failed":
        count_note = f"packet_inspection incomplete ({pkt_res.status}: {pkt_res.incomplete_reason}); results are partial/inconclusive."
    elif dec_frames is not None:
        count_note = "decoded_frame_count verified via -count_frames"
    else:
        count_note = "packet_count is a fast stream packet count (NOT guaranteed equal to decoded frame count; pass count_decoded_frames=True for exact decode)."

    return {
        "path": str(media_path),
        "container_format": fmt.get("format_name"),
        "nominal_r_frame_rate": v_stream.get("r_frame_rate"),
        "nominal_fps_exact": list(r_pair) if r_pair else None,
        "avg_frame_rate": v_stream.get("avg_frame_rate"),
        "avg_fps_exact": list(avg_pair) if avg_pair else None,
        "time_base": v_stream.get("time_base"),
        "start_pts_s": round(start_pts, 6),
        "nonzero_start_pts": abs(start_pts) > 0.001,
        "container_duration_s": float(fmt["duration"]) if fmt.get("duration") not in (None, "N/A") else None,
        "stream_duration_s": float(v_stream["duration"]) if v_stream.get("duration") not in (None, "N/A") else None,
        "header_nb_frames": header_nb_int,
        "packet_count": complete_pkt_count,
        "decoded_packet_count": complete_pkt_count,  # backward-compat alias; None when truncated/aborted!
        "sampled_packet_count": len(pts_sorted),
        "max_packets_limit": max_packets,
        "packets_truncated": packets_truncated,
        "packet_inspection_complete": (pkt_res.status == "completed"),
        "packet_probe_status": pkt_res.status,
        "incomplete_reason": pkt_res.incomplete_reason,
        "stderr_excerpt": pkt_res.stderr_excerpt[:512] if pkt_res.stderr_excerpt else "",
        "stderr_truncated": pkt_res.stderr_truncated,
        "decoded_frame_count": dec_frames,
        "frame_count_note": count_note,
        "pts_sample_count": len(pts_sorted),
        "dts_sample_count": len(dts_list),
        "pts_delta_min_s": min_dt,
        "pts_delta_median_s": round(med_dt, 6) if med_dt is not None else None,
        "pts_delta_max_s": max_dt,
        "pts_delta_spread_s": round(delta_spread, 6),
        "is_vfr": is_vfr,
        "timing_classification": "vfr" if is_vfr else "cfr",
        "vfr_to_cfr_policy": {
            "required": is_vfr,
            "ffmpeg_filter": "fps=<target_num>/<target_den>",
            "ffmpeg_fps_mode": "cfr",
            "frame_selection": "nearest_pts_drop_or_duplicate_preserving_duration",
            "audio_sync_note": "Keep audio stream PTS aligned with container timeline; do not scale audio tempo when converting VFR video to CFR.",
        },
    }


def inspect_color_and_geometry(probe_data: dict[str, Any]) -> dict[str, Any]:
    """Extract honest colorimetry, range, pixel format, bit depth, alpha, SAR/DAR, and rotation."""
    v = next((s for s in (probe_data.get("streams") or []) if s.get("codec_type") == "video"), None)
    if not v:
        return {"has_video": False}

    pix_fmt = str(v.get("pix_fmt") or "unknown")
    primaries = str(v.get("color_primaries") or "unspecified")
    transfer = str(v.get("color_transfer") or "unspecified")
    matrix = str(v.get("color_space") or "unspecified")
    color_range = str(v.get("color_range") or "unspecified")

    bit_depth = 8
    if any(tok in pix_fmt for tok in ("f32", "32f", "64f")):
        bit_depth = 32
    elif any(tok in pix_fmt for tok in ("rgb48", "bgr48", "rgba64", "bgra64", "ya16", "gray16", "16le", "16be")):
        bit_depth = 16
    else:
        m_bits = re.search(r"p(\d{2})(?:le|be)?$", pix_fmt)
        if m_bits and int(m_bits.group(1)) in (10, 12, 16):
            bit_depth = int(m_bits.group(1))
    has_alpha = any(tok in pix_fmt for tok in ("rgba", "bgra", "argb", "abgr", "yuva", "gbra", "ya8", "ya16"))

    rot = 0
    for sd in v.get("side_data_list") or []:
        if isinstance(sd, dict) and "rotation" in sd:
            try:
                rot = abs(int(round(float(sd["rotation"])))) % 360
            except (ValueError, TypeError):
                pass
    tags = v.get("tags") or {}
    if rot == 0 and isinstance(tags, dict) and "rotate" in tags:
        try:
            rot = abs(int(round(float(tags["rotate"])))) % 360
        except (ValueError, TypeError):
            pass

    # F-024: Distinguish 10-bit SDR (e.g. yuv420p10le BT.709), BT.601, unspecified, and true HDR/wide-gamut signals.
    is_high_bit_depth = bit_depth >= 10
    hdr_signals = (
        primaries in ("bt2020", "smpte432", "smpte431")
        or transfer in ("smpte2084", "arib-std-b67", "bt2020-10", "bt2020-12")
        or matrix in ("bt2020nc", "bt2020c")
    )
    is_bt601 = (
        matrix in ("smpte170m", "bt470bg", "smpte240m")
        or primaries in ("smpte170m", "bt470bg", "smpte240m")
        or transfer in ("smpte170m", "gamma22", "gamma28")
    )
    is_unspecified = primaries in ("unspecified", "unknown") and transfer in ("unspecified", "unknown") and matrix in ("unspecified", "unknown")
    if hdr_signals:
        color_classification = "hdr_or_wide_gamut"
        lim_note = (
            "HDR / wide-gamut primaries/transfer/matrix detected; SDR BT.709 pipeline does not perform "
            "automatic tone-mapping — report limitation rather than mis-tagging."
        )
    elif is_high_bit_depth:
        color_classification = "sdr_high_bit_depth"
        lim_note = (
            f"{bit_depth}-bit SDR input detected (no HDR/wide-gamut transfer or primaries); compatible with "
            "SDR BT.709 pipeline, though 8-bit yuv420p delivery conversion will reduce bit precision."
        )
    elif is_bt601:
        color_classification = "sdr_bt601"
        lim_note = (
            "BT.601 / SD colorimetry detected; do NOT blindly retag as BT.709 without actual matrix conversion "
            "(unless trustworthy source evidence proves pixels were encoded as BT.709)."
        )
    elif is_unspecified:
        color_classification = "sdr_unspecified"
        lim_note = (
            "Colorimetry metadata is unspecified/unknown; automatic BT.709 retagging requires explicit "
            "evidence of original encoding."
        )
    else:
        color_classification = "sdr_bt709" if (matrix == "bt709" and primaries == "bt709" and transfer == "bt709") else "sdr_other"
        lim_note = "Compatible with SDR BT.709 / RGB workflows."

    return {
        "has_video": True,
        "width": v.get("width"),
        "height": v.get("height"),
        "pix_fmt": pix_fmt,
        "bit_depth": bit_depth,
        "is_high_bit_depth": is_high_bit_depth,
        "has_alpha": has_alpha,
        "color_primaries": primaries,
        "color_transfer": transfer,
        "color_matrix": matrix,
        "color_range": color_range,
        "color_classification": color_classification,
        "sample_aspect_ratio": str(v.get("sample_aspect_ratio") or "1:1"),
        "display_aspect_ratio": str(v.get("display_aspect_ratio") or "unspecified"),
        "rotation_deg": rot,
        "hdr_or_wide_gamut_detected": hdr_signals,
        "supported_for_sdr_bt709_pipeline": not hdr_signals,
        "limitation_note": lim_note,
    }


# ---------------------------------------------------------------------------
# F-009: Fast Stripped-FFmpeg -pred none Grayscale PNG Reader (with full fallback)
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png_bytes_to_gray(
    png_bytes: bytes,
    *,
    max_compressed_bytes: int = 32 * 1024 * 1024,
    max_dimension: int = 8192,
    max_pixels: int = 16 * 1024 * 1024,
) -> tuple[int, int, bytes]:
    """Decode an 8-bit PNG (color types 0, 2, 4, 6) into raw W*H grayscale bytes with strict bounds (IR-04).

    Validates compressed size, chunk lengths, dimensions, pixel count, and bounded zlib decompression
    before reconstructing scanlines (rejecting zip-bombs, truncated data, and malformed headers).
    """
    if len(png_bytes) > max_compressed_bytes:
        raise ValueError(f"PNG compressed payload ({len(png_bytes)} B) exceeds limit ({max_compressed_bytes} B)")
    if len(png_bytes) < 33 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    w = h = bit_depth = color_type = 0
    saw_ihdr = False
    idat_parts: list[bytes] = []
    total_idat = 0
    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data_end = pos + 8 + length
        chunk_end = data_end + 4
        if chunk_end > len(png_bytes):
            raise ValueError("Truncated PNG chunk payload")
        data = png_bytes[pos + 8 : data_end]
        pos = chunk_end
        if ctype == b"IHDR":
            if length != 13:
                raise ValueError(f"Invalid IHDR length: {length}")
            w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", data)
            if w <= 0 or h <= 0 or w > max_dimension or h > max_dimension or (w * h) > max_pixels:
                raise ValueError(f"PNG dimensions out of bounds: {w}x{h}")
            if bit_depth != 8 or comp != 0 or filt != 0 or interlace != 0:
                raise ValueError(f"Unsupported PNG variant: bit_depth={bit_depth}, interlace={interlace}")
            if color_type not in (0, 2, 4, 6):
                raise ValueError(f"Unsupported PNG color_type={color_type}")
            saw_ihdr = True
        elif ctype == b"IDAT":
            total_idat += length
            if total_idat > max_compressed_bytes:
                raise ValueError("PNG IDAT bytes exceed max_compressed_bytes")
            idat_parts.append(data)
        elif ctype == b"IEND":
            break

    if not saw_ihdr or w <= 0 or h <= 0 or not idat_parts:
        raise ValueError("Incomplete PNG image data")

    bpp_map = {0: 1, 2: 3, 4: 2, 6: 4}
    bpp = bpp_map[color_type]
    stride = w * bpp
    row_step = stride + 1
    expected_raw = h * row_step
    dobj = zlib.decompressobj()
    raw = dobj.decompress(b"".join(idat_parts), expected_raw + 1)
    if dobj.unconsumed_tail:
        raise ValueError(f"PNG decompressed payload exceeds expected size ({expected_raw} B)")
    if not dobj.eof:
        tail = dobj.flush()
        if len(raw) + len(tail) > expected_raw:
            raise ValueError(f"PNG decompressed payload exceeds expected size ({expected_raw} B)")
        raw += tail
    if len(raw) != expected_raw:
        raise ValueError(f"PNG decompressed size mismatch: got {len(raw)} B, expected {expected_raw} B")

    # Fast path: grayscale (color_type=0) with filter=0 on every row (-pred none)
    if color_type == 0 and len(raw) >= h * row_step and all(raw[y * row_step] == 0 for y in range(h)):
        out = bytearray(w * h)
        for y in range(h):
            s0 = y * row_step + 1
            out[y * w : (y + 1) * w] = raw[s0 : s0 + w]
        return w, h, bytes(out)

    # Full PNG unfiltering fallback (Sub/Up/Average/Paeth)
    recon = bytearray(h * stride)
    prev_row = bytes(stride)
    for y in range(h):
        base = y * row_step
        ftype = raw[base]
        cur = bytearray(raw[base + 1 : base + 1 + stride])
        if ftype == 1:
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev_row[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth(left, up, up_left)) & 0xFF
        elif ftype != 0:
            raise ValueError(f"Unknown PNG filter type {ftype}")
        recon[y * stride : (y + 1) * stride] = cur
        prev_row = bytes(cur)

    if color_type == 0:
        return w, h, bytes(recon)
    if color_type == 4:
        return w, h, bytes(recon[0::2])
    # BT.709 integer luma for RGB/RGBA
    out = bytearray(w * h)
    idx_out = 0
    for i in range(0, len(recon), bpp):
        out[idx_out] = (54 * recon[i] + 183 * recon[i + 1] + 18 * recon[i + 2]) >> 8
        idx_out += 1
    return w, h, bytes(out)


def iter_gray_frames_from_ffmpeg(
    video_path: Path,
    ffmpeg: str,
    *,
    width: int = 64,
    height: int = 36,
    sample_fps: float | None = None,
    timeout_s: float = 180.0,
    max_stdout_bytes: int = 256 * 1024 * 1024,
    max_stderr_bytes: int = 256 * 1024,
    max_frame_buffer_bytes: int = 16 * 1024 * 1024,
    cancel_token: Any | None = None,
) -> Iterator[tuple[int, int, bytes]]:
    """Stream downsampled grayscale frames via stripped-FFmpeg-safe `-pred none` PNG pipe (F-030 bounded)."""
    vf = f"scale={width}:{height},format=gray"
    if sample_fps is not None and sample_fps > 0:
        vf = f"fps={sample_fps:.6f},{vf}"
    cmd = [
        ffmpeg, "-v", "error", "-i", str(video_path),
        "-vf", vf, "-f", "image2pipe", "-c:v", "png", "-pred", "none", "-compression_level", "0", "-",
    ]
    sig = b"\x89PNG\r\n\x1a\n"
    iend = b"IEND\xaeB`\x82"
    buf = bytearray()
    with open_streaming_subprocess(
        cmd,
        timeout_s=timeout_s,
        max_stdout_bytes=max_stdout_bytes,
        max_stderr_bytes=max_stderr_bytes,
        cancel_token=cancel_token,
    ) as sess:
        for chunk in sess.iter_chunks():
            buf.extend(chunk)
            while True:
                s_idx = buf.find(sig)
                if s_idx == -1:
                    if len(buf) > 8:
                        del buf[:-8]
                    break
                if s_idx > 0:
                    del buf[:s_idx]
                e_idx = buf.find(iend)
                if e_idx == -1:
                    if len(buf) > max_frame_buffer_bytes:
                        raise RuntimeError(f"PNG stream frame buffer exceeded {max_frame_buffer_bytes} bytes")
                    break
                end_pos = e_idx + len(iend)
                frame_png = bytes(buf[:end_pos])
                del buf[:end_pos]
                yield decode_png_bytes_to_gray(frame_png)
        res = sess.finish()
    if res.timed_out:
        raise TimeoutError(f"FFmpeg gray PNG stream timed out after {timeout_s}s: {res.incomplete_reason}")
    if res.cancelled:
        raise SubprocessCancelledError(f"FFmpeg gray PNG stream cancelled: {res.incomplete_reason}")
    if res.status != "completed":
        raise RuntimeError(f"FFmpeg gray PNG stream failed ({res.status}, rc={res.returncode}): {res.stderr_excerpt}")


# ---------------------------------------------------------------------------
# F-020: Bounded-Memory Adaptive Rolling-Window Scene & Localized Change Detector
# ---------------------------------------------------------------------------

def detect_adaptive_scene_changes(
    frames: list[bytes],
    *,
    width: int,
    height: int,
    sample_fps: float,
    window_radius: int = 4,
    adaptive_ratio: float = 2.6,
    min_global_delta: float = 4.0,
    localized_quadrant_delta: float = 12.0,
) -> dict[str, Any]:
    """Detect scene changes using adaptive rolling-window ratio + 4-quadrant localized delta.

    Distinguishes hard cuts from smooth camera pans (which have elevated local baseline deltas,
    keeping ratio ~1.0) and spots localized UI interactions in a single quadrant without turning
    a motion heuristic into a creative quality score.
    """
    n = len(frames)
    if n < 2:
        return {"events": [], "frames_analyzed": n, "heuristic_note": "Insufficient frames (<2)."}

    half_w, half_h = max(1, width // 2), max(1, height // 2)
    global_deltas: list[float] = []
    quad_max_deltas: list[float] = []

    for i in range(1, n):
        f0, f1 = frames[i - 1], frames[i]
        total = 0
        q_sums = [0, 0, 0, 0]
        q_cnts = [0, 0, 0, 0]
        for y in range(height):
            row_off = y * width
            qy = 2 if y >= half_h else 0
            for x in range(width):
                idx = row_off + x
                d = abs(f1[idx] - f0[idx])
                total += d
                qi = qy + (1 if x >= half_w else 0)
                q_sums[qi] += d
                q_cnts[qi] += 1
        global_deltas.append(total / max(1, width * height))
        quad_max_deltas.append(max(q_sums[q] / max(1, q_cnts[q]) for q in range(4)))

    events: list[dict[str, Any]] = []
    for i, gd in enumerate(global_deltas):
        lo = max(0, i - window_radius)
        hi = min(len(global_deltas), i + window_radius + 1)
        neighbors = [global_deltas[j] for j in range(lo, hi) if j != i]
        baseline = max(0.5, sum(neighbors) / max(1, len(neighbors)))
        ratio = gd / baseline
        qmd = quad_max_deltas[i]
        t_s = round((i + 1) / max(0.001, sample_fps), 3)

        if gd >= min_global_delta and ratio >= adaptive_ratio:
            events.append({
                "frame_index": i + 1,
                "timestamp_s": t_s,
                "classification": "hard_cut_candidate",
                "global_delta": round(gd, 3),
                "local_baseline": round(baseline, 3),
                "adaptive_ratio": round(ratio, 3),
                "max_quadrant_delta": round(qmd, 3),
            })
        elif qmd >= localized_quadrant_delta and gd < min_global_delta and (qmd / max(0.5, gd)) >= 2.2:
            events.append({
                "frame_index": i + 1,
                "timestamp_s": t_s,
                "classification": "localized_ui_change_candidate",
                "global_delta": round(gd, 3),
                "local_baseline": round(baseline, 3),
                "adaptive_ratio": round(ratio, 3),
                "max_quadrant_delta": round(qmd, 3),
            })

    # Detect gradual dissolves (sustained medium-motion ramp >= 3 consecutive samples without hard spike)
    dissolve_runs: list[dict[str, Any]] = []
    run_start: int | None = None
    for i, gd in enumerate(global_deltas):
        if 2.0 <= gd < 18.0 and (not any(e["frame_index"] == i + 1 for e in events)):
            if run_start is None:
                run_start = i
        else:
            if run_start is not None and (i - run_start) >= 3:
                dissolve_runs.append({
                    "start_s": round((run_start + 1) / sample_fps, 3),
                    "end_s": round(i / sample_fps, 3),
                    "classification": "sustained_motion_or_dissolve_candidate",
                })
            run_start = None
    if run_start is not None and (len(global_deltas) - run_start) >= 3:
        dissolve_runs.append({
            "start_s": round((run_start + 1) / sample_fps, 3),
            "end_s": round(len(global_deltas) / sample_fps, 3),
            "classification": "sustained_motion_or_dissolve_candidate",
        })

    return {
        "frames_analyzed": n,
        "sample_fps": sample_fps,
        "events": events,
        "sustained_motion_or_dissolves": dissolve_runs,
        "mean_global_delta": round(sum(global_deltas) / max(1, len(global_deltas)), 3),
        "heuristic_limitations": (
            "Adaptive rolling-window statistics are heuristic diagnostics only; a detected boundary is not "
            "automatically an editorially meaningful cut, rapid lighting strobes can mimic cuts, and very "
            "slow dissolves can blend into background noise."
        ),
    }

