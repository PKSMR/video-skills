"""Read-only, bounded capability discovery (doctor) with explicit status classification.

Guarantees:
  - Never installs packages, downloads models, contacts external services, or mutates system config.
  - Classifies every capability explicitly as:
      available | unavailable | unsupported | misconfigured | not_verified
  - Never infers working GPU acceleration merely from a detected GPU name or encoder listing.
"""

from __future__ import annotations

import ctypes
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import sys
from typing import Any

from .media_utils import find_media_bins
from .security import run_subprocess_safe


def _probe_memory_gb() -> dict[str, Any]:
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        try:
            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return {
                    "status": "available",
                    "total_gb": round(ms.ullTotalPhys / (1024 ** 3), 2),
                    "available_gb": round(ms.ullAvailPhys / (1024 ** 3), 2),
                }
        except Exception as exc:
            return {"status": "not_verified", "detail": str(exc)}
    else:
        try:
            if sys.platform == "darwin":
                sr = run_subprocess_safe(["sysctl", "-n", "hw.memsize"], timeout_s=5.0)
                if sr.returncode == 0 and sr.stdout.strip().isdigit():
                    return {
                        "status": "available",
                        "total_gb": round(int(sr.stdout.strip()) / (1024 ** 3), 2),
                        "available_gb": None,
                    }
            meminfo = Path("/proc/meminfo")
            if meminfo.exists():
                vals: dict[str, int] = {}
                for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                    parts = line.split()
                    if len(parts) >= 2 and parts[0].rstrip(":") in ("MemTotal", "MemAvailable"):
                        vals[parts[0].rstrip(":")] = int(parts[1])
                if "MemTotal" in vals:
                    return {
                        "status": "available",
                        "total_gb": round(vals["MemTotal"] / (1024 ** 2), 2),
                        "available_gb": round(vals.get("MemAvailable", 0) / (1024 ** 2), 2),
                    }
        except Exception as exc:
            return {"status": "not_verified", "detail": str(exc)}
    return {"status": "not_verified", "detail": "OS memory API unavailable"}


def _probe_ffmpeg_capabilities(ffmpeg: str | None, ffprobe: str | None) -> dict[str, Any]:
    if not ffmpeg:
        return {"status": "unavailable", "ffmpeg": None, "ffprobe": ffprobe, "encoders": {}, "filters": {}, "gpu_acceleration": {"status": "unavailable"}}
    try:
        ver_r = run_subprocess_safe([ffmpeg, "-version"], timeout_s=10)
        if ver_r.returncode != 0:
            return {"status": "misconfigured", "ffmpeg": ffmpeg, "error": ver_r.stderr.strip()[:200]}
        ver_line = ver_r.stdout.splitlines()[0].strip() if ver_r.stdout else "unknown"

        enc_r = run_subprocess_safe([ffmpeg, "-hide_banner", "-encoders"], timeout_s=10)
        flt_r = run_subprocess_safe([ffmpeg, "-hide_banner", "-filters"], timeout_s=10)
        enc_txt = enc_r.stdout if enc_r.returncode == 0 else ""
        flt_txt = flt_r.stdout if flt_r.returncode == 0 else ""

        encoders = {
            name: ("available" if f" {name} " in enc_txt else "unavailable")
            for name in ("libx264", "aac", "pcm_s16le", "png", "libvpx", "ffv1")
        }
        filters = {
            name: ("available" if f" {name} " in flt_txt else "unavailable")
            for name in ("loudnorm", "ebur128", "rubberband", "blackdetect", "silencedetect", "ssim", "psnr", "xfade", "subtitles", "sidechaincompress", "equalizer")
        }
        hw_listed = [name for name in ("h264_nvenc", "h264_qsv", "h264_amf", "h264_videotoolbox") if f" {name} " in enc_txt]
        # Never infer working GPU acceleration merely from encoder listing or GPU name
        gpu_cap = {
            "status": "not_verified" if hw_listed else "unavailable",
            "listed_hw_encoders": hw_listed,
            "note": "Hardware encoders listed in FFmpeg are NOT verified working until a bounded test encode succeeds on real hardware.",
        }
        is_stripped = filters["blackdetect"] == "unavailable" or filters["loudnorm"] == "unavailable"
        return {
            "status": "available",
            "ffmpeg": ffmpeg,
            "ffprobe": ffprobe if ffprobe else None,
            "ffprobe_status": "available" if ffprobe else "unavailable",
            "version": ver_line,
            "build_profile": "stripped_remotion_like" if is_stripped else "full",
            "encoders": encoders,
            "filters": filters,
            "gpu_acceleration": gpu_cap,
        }
    except Exception as exc:
        return {"status": "misconfigured", "ffmpeg": ffmpeg, "error": str(exc)}


def _probe_node_and_remotion(workspace_root: Path, remotion_node_modules: Path | None = None) -> dict[str, Any]:
    node_bin = shutil.which("node")
    npm_bin = shutil.which("npm")
    node_info: dict[str, Any] = {"status": "unavailable", "version": None}
    if node_bin:
        try:
            r = run_subprocess_safe([node_bin, "-v"], timeout_s=10)
            node_info = {"status": "available" if r.returncode == 0 else "misconfigured", "version": r.stdout.strip()}
        except Exception as exc:
            node_info = {"status": "misconfigured", "error": str(exc)}

    npm_info: dict[str, Any] = {"status": "unavailable", "version": None}
    if npm_bin:
        try:
            r = run_subprocess_safe([npm_bin, "-v"], timeout_s=10)
            npm_info = {"status": "available" if r.returncode == 0 else "misconfigured", "version": r.stdout.strip()}
        except Exception as exc:
            npm_info = {"status": "misconfigured", "error": str(exc)}

    # Check Remotion CLI cleanly
    rem_nm = remotion_node_modules or (
        Path(os.environ["REMOTION_EXTERNAL_NODE_MODULES"])
        if os.environ.get("REMOTION_EXTERNAL_NODE_MODULES")
        else (workspace_root / "node_modules")
    )
    cli_js = rem_nm / "@remotion" / "cli" / "remotion-cli.js"
    pkg_json = rem_nm / "remotion" / "package.json"
    if cli_js.is_file() and pkg_json.is_file():
        try:
            ver = json.loads(pkg_json.read_text(encoding="utf-8")).get("version", "unknown")
            rem_info: dict[str, Any] = {"status": "available", "version": ver, "cli_path": str(cli_js)}
        except Exception as exc:
            rem_info = {"status": "misconfigured", "error": str(exc)}
    else:
        rem_info = {"status": "unavailable", "checked_node_modules": str(rem_nm)}

    return {"node": node_info, "npm": npm_info, "remotion": rem_info}


def _probe_gpu_vram_readonly() -> dict[str, Any]:
    """Read-only optional discrete GPU VRAM detection (never infers working FFmpeg/ML GPU acceleration)."""
    nvsmi = shutil.which("nvidia-smi")
    if not nvsmi:
        return {
            "status": "unavailable",
            "vram_gb": None,
            "note": "nvidia-smi not found on PATH; discrete CUDA VRAM unavailable or unverified.",
        }
    try:
        r = run_subprocess_safe(
            [nvsmi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            timeout_s=5.0,
        )
        if r.returncode != 0 or not r.stdout.strip():
            return {"status": "not_verified", "vram_gb": None, "detail": r.stderr.strip()[:160]}
        line = r.stdout.strip().splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[1].replace(".", "", 1).isdigit():
            vram_gb = round(float(parts[1]) / 1024.0, 2)
            return {
                "status": "available",
                "gpu_name": parts[0],
                "vram_gb": vram_gb,
                "note": "Read-only nvidia-smi memory query; does NOT verify working CUDA/NVENC runtime execution.",
            }
        return {"status": "not_verified", "vram_gb": None, "detail": line[:160]}
    except Exception as exc:
        return {"status": "not_verified", "vram_gb": None, "detail": str(exc)[:160]}


def _probe_local_audio_providers(ws: Path, optional_libs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Read-only discovery of optional local audio providers (never installs or downloads weights)."""
    # Kokoro ONNX (requires kokoro_onnx module + local model & voices files via env or workspace models/)
    kokoro_mod = optional_libs.get("kokoro_onnx", {}).get("status") == "available"
    kokoro_model = Path(os.environ["KOKORO_ONNX_PATH"]) if os.environ.get("KOKORO_ONNX_PATH") else (ws / "models" / "kokoro-v1.0.onnx")
    kokoro_voices = Path(os.environ["KOKORO_VOICES_PATH"]) if os.environ.get("KOKORO_VOICES_PATH") else (ws / "models" / "voices-v1.0.bin")
    kokoro_files_ok = kokoro_model.is_file() and kokoro_voices.is_file()
    if kokoro_mod and kokoro_files_ok:
        kokoro_status = "available"
    elif kokoro_mod or kokoro_files_ok:
        kokoro_status = "misconfigured"
    else:
        kokoro_status = "unavailable"

    # FluidSynth binary + SoundFont (.sf2)
    fs_bin = os.environ.get("FLUIDSYNTH_BIN") or shutil.which("fluidsynth")
    if not fs_bin:
        for cand in (ws / "tools" / "fluidsynth" / "bin" / ("fluidsynth.exe" if os.name == "nt" else "fluidsynth"),):
            if cand.is_file():
                fs_bin = str(cand)
                break
    sf2_env = os.environ.get("SOUNDFONT_PATH")
    sf2_path: Path | None = Path(sf2_env) if sf2_env else None
    if sf2_path is None or not sf2_path.is_file():
        sf2_path = None
        for d in (ws / "soundfonts", ws / "assets" / "soundfonts", ws / "models"):
            if d.is_dir():
                found = sorted(d.glob("*.sf2"))
                if found:
                    sf2_path = found[0]
                    break
    if fs_bin and Path(fs_bin).is_file() and sf2_path is not None and sf2_path.is_file():
        fs_status = "available"
    elif (fs_bin and Path(fs_bin).is_file()) or (sf2_path is not None and sf2_path.is_file()):
        fs_status = "misconfigured"
    else:
        fs_status = "unavailable"

    return {
        "kokoro_onnx": {
            "status": kokoro_status,
            "python_package": "available" if kokoro_mod else "unavailable",
            "model_files_present": kokoro_files_ok,
            "env_vars": ["KOKORO_ONNX_PATH", "KOKORO_VOICES_PATH"],
            "license_note": "MIT wrapper + Apache-2.0 weights; transitive espeakng-loader/phonemizer-fork include GPL-3.0-or-later eSpeak NG (verify runtime redistribution boundary).",
        },
        "fluidsynth_soundfont": {
            "status": fs_status,
            "binary_found": bool(fs_bin and Path(fs_bin).is_file()),
            "soundfont_found": bool(sf2_path is not None and sf2_path.is_file()),
            "env_vars": ["FLUIDSYNTH_BIN", "SOUNDFONT_PATH"],
            "license_note": "FluidSynth binary is LGPL-2.1+; verify each .sf2 SoundFont license separately (e.g. MIT MuseScore_General.sf2).",
        },
    }


def run_doctor(
    workspace_root: Path,
    *,
    ffmpeg_dir: str | Path | None = None,
    remotion_node_modules: Path | None = None,
) -> dict[str, Any]:
    """Run read-only capability discovery across Python, FFmpeg, Node/Remotion, optional libs, local audio, and hardware."""
    ws = workspace_root.resolve()
    ffmpeg, ffprobe = find_media_bins(ffmpeg_dir=ffmpeg_dir, search_root=ws)

    py_ver = sys.version_info
    py_status = "available" if (py_ver.major, py_ver.minor) >= (3, 10) else "unsupported"

    optional_libs = {}
    for mod_name, label in [
        ("PIL", "pillow"),
        ("playwright", "playwright"),
        ("faster_whisper", "faster_whisper"),
        ("opentimelineio", "opentimelineio"),
        ("c2pa", "c2pa_python"),
        ("cv2", "opencv"),
        ("tiktoken", "tiktoken"),
        ("kokoro_onnx", "kokoro_onnx"),
        ("mido", "mido"),
        ("soundfile", "soundfile"),
        ("scipy", "scipy"),
    ]:
        optional_libs[label] = {
            "status": "available" if importlib.util.find_spec(mod_name) is not None else "unavailable"
        }

    disk = shutil.disk_usage(str(ws if ws.exists() else Path.cwd()))
    disk_free_gb = round(disk.free / (1024 ** 3), 2)
    mem = _probe_memory_gb()
    gpu_vram = _probe_gpu_vram_readonly()
    local_audio = _probe_local_audio_providers(ws, optional_libs)
    cpus = os.cpu_count() or 1
    recommended_concurrency = max(1, min(2, cpus // 2)) if (mem.get("total_gb") or 16) <= 16 else max(1, min(4, cpus // 2))

    os_restrictions: list[str] = []
    if os.name == "nt":
        os_restrictions.append("Windows NTFS power-loss durability depends on OS/storage flush settings; symlink creation may require elevation.")
        os_restrictions.append("Use concurrency <= 2 on 16 GB Windows CPU laptops for Remotion stability.")

    ff_caps = _probe_ffmpeg_capabilities(ffmpeg, ffprobe)
    js_caps = _probe_node_and_remotion(ws, remotion_node_modules=remotion_node_modules)

    return {
        "ok": py_status == "available",
        "read_only_guarantee": "No packages installed, no models downloaded, no network calls, no system config modified.",
        "platform": {
            "os": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "restrictions": os_restrictions,
        },
        "python": {
            "status": py_status,
            "version": f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}",
            "minimum_required": "3.10",
            "executable": sys.executable,
        },
        "media": ff_caps,
        "javascript": js_caps,
        "optional_python_libraries": optional_libs,
        "local_audio_providers": local_audio,
        "resources": {
            "cpu_logical_cores": cpus,
            "recommended_local_concurrency": recommended_concurrency,
            "memory": mem,
            "gpu_vram": gpu_vram,
            "disk": {
                "status": "available" if disk_free_gb >= 1.0 else "misconfigured",
                "free_gb": disk_free_gb,
                "total_gb": round(disk.total / (1024 ** 3), 2),
            },
        },
        "supported_runtime_backends": {
            "remotion": js_caps["remotion"]["status"],
            "ffmpeg_assembly": "available" if (ff_caps["status"] == "available" and ff_caps.get("encoders", {}).get("libx264") == "available") else "unavailable",
            "opentimelineio_interchange": "official_available" if optional_libs["opentimelineio"]["status"] == "available" else "stdlib_subset_available",
            "c2pa_inspection": "available" if optional_libs["c2pa_python"]["status"] == "available" else "validation_unavailable",
        },
        "audio_mastering_profiles": ["general_web_video", "dialogue_explainer", "social_media", "broadcast_ebu_r128", "music_led", "custom"],
        "caption_readability_profiles": ["netflix_adult_en", "netflix_strict", "bbc_online", "cjk_compact", "social_fast"],
        "quality_profiles": ["quick_draft", "standard_review", "final_delivery", "product_demo", "dialogue_explainer", "music_led", "accessibility_review", "seamless_loop"],
    }
