#!/usr/bin/env python3
"""VERNIER (WP01.5) — End-to-End Canonical FilmProject Pipeline, Selective Revision Experiment & Recovery Proof.

Exercises every WP01 foundation primitive without shortcuts:
  - video_skills.timing: exact rational arithmetic (30/1 fps, 15f overlaps, 48 kHz audio sample alignment)
  - video_skills.schema: canonical FilmProject v2, provenance (c2pa_conformance=False), claims, artifacts, approvals
  - video_skills.state: cross-process locked ProjectStore, atomic writes, approval staleness, crash recovery
  - video_skills.security: path containment, safe subprocess execution with deadlines, untrusted metadata allowlist
  - video_skills.cache: dependency-aware, trust-monotonic local artifact cache with SHA-256 verification

Usage:
  python produce_vernier.py --mode draft
  python produce_vernier.py --mode all [--remotion-node-modules PATH] [--ffmpeg-bin DIR] [--qa-dir DIR]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tracemalloc
from typing import Any

# Locate repository root and import WP01 video_skills package + synth module
THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
sys.path.insert(0, str(SKILL_ROOT))
sys.path.insert(0, str(THIS_DIR))

from synth_vernier_audio import synthesize_vernier_score  # noqa: E402
from video_skills.cache import LocalArtifactCache  # noqa: E402
from video_skills.schema import (  # noqa: E402
    AssetProvenance,
    AssetRecord,
    ClaimRecord,
    CoordinateSpace,
    DeliverySpec,
    FilmProject,
    RenderArtifact,
    SceneSpec,
)
from video_skills.security import (  # noqa: E402
    PermissionPolicy,
    ResourceLimits,
    atomic_write_bytes,
    ensure_within_root,
    run_subprocess_safe,
)
from video_skills.state import (  # noqa: E402
    ProjectStore,
    compute_file_sha256,
    compute_scene_fingerprint,
    evaluate_approval_status,
)
from video_skills.timing import FrameRate, RationalTime, TimeInterval  # noqa: E402


FPS = FrameRate(30, 1)
TOTAL_FRAMES = 720
AUDIO_SR = 48000
EXPECTED_AUDIO_SAMPLES = 1_152_000  # exact 24.000 s * 48,000 Hz


@dataclass(frozen=True)
class RenderSegment:
    """Contiguous half-open frame range mapped to the exact set of scenes influencing its pixels."""

    segment_id: str
    frame_start: int
    frame_end: int  # exclusive
    dependent_scene_ids: tuple[str, ...]
    label: str

    @property
    def frame_count(self) -> int:
        return self.frame_end - self.frame_start

    @property
    def remotion_frames_arg(self) -> str:
        # Remotion --frames takes inclusive start-end
        return f"{self.frame_start}-{self.frame_end - 1}"


# Exact transition-aware segment partition for VERNIER's 4 scenes with 15f overlaps:
#   scene_01_drift:     [0, 195)   transition_out=15 -> overlaps [180, 195)
#   scene_02_rational:  [180, 435) transition_out=15 -> overlaps [420, 435)
#   scene_03_selective: [420, 600) transition_out=15 -> overlaps [585, 600)
#   scene_04_lock:      [585, 720) transition_out=0
SEGMENTS: tuple[RenderSegment, ...] = (
    RenderSegment(
        segment_id="seg_01_clean",
        frame_start=0,
        frame_end=180,
        dependent_scene_ids=("scene_01_drift",),
        label="Act I interior (pure Scene 01)",
    ),
    RenderSegment(
        segment_id="seg_02_with_transitions",
        frame_start=180,
        frame_end=435,
        dependent_scene_ids=("scene_01_drift", "scene_02_rational", "scene_03_selective"),
        label="Transition 1->2 + Scene 02 + Transition 2->3",
    ),
    RenderSegment(
        segment_id="seg_03_04_clean",
        frame_start=435,
        frame_end=720,
        dependent_scene_ids=("scene_03_selective", "scene_04_lock"),
        label="Act III interior + Transition 3->4 + Act IV lock",
    ),
)


def _resolve_tool(name: str, bin_dir: Path | None) -> str:
    if bin_dir is not None:
        for ext in (".exe", ".cmd", ""):
            cand = bin_dir / f"{name}{ext}"
            if cand.exists():
                return str(cand)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Required tool '{name}' not found on PATH or in --ffmpeg-bin.")
    return found


def _resolve_remotion_cli(node_modules_dir: Path | None) -> tuple[Path, Path]:
    if node_modules_dir is None:
        env_nm = os.environ.get("REMOTION_EXTERNAL_NODE_MODULES")
        node_modules_dir = Path(env_nm) if env_nm else (THIS_DIR / "node_modules")
    node_modules_dir = node_modules_dir.resolve()
    cli_js = node_modules_dir / "@remotion" / "cli" / "remotion-cli.js"
    if not cli_js.exists():
        raise RuntimeError(
            f"Remotion CLI not found at {cli_js}. Run 'npm install' in {THIS_DIR} or pass --remotion-node-modules."
        )
    return cli_js, node_modules_dir


def _get_tool_versions(ffmpeg: str, ffprobe: str, node_modules_dir: Path) -> dict[str, str]:
    ff_res = run_subprocess_safe([ffmpeg, "-version"], timeout_s=15)
    ff_line = ff_res.stdout.splitlines()[0].strip() if ff_res.stdout else "unknown"
    pkg_json = node_modules_dir / "remotion" / "package.json"
    remotion_ver = "unknown"
    if pkg_json.exists():
        remotion_ver = json.loads(pkg_json.read_text(encoding="utf-8")).get("version", "unknown")
    node_res = run_subprocess_safe(["node", "-v"], timeout_s=15)
    node_ver = node_res.stdout.strip() if node_res.stdout else "unknown"
    return {
        "ffmpeg": ff_line,
        "ffprobe": Path(ffprobe).name,
        "remotion": str(remotion_ver),
        "node": node_ver,
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }


def _master_audio_two_pass(raw_wav: Path, master_wav: Path, ffmpeg: str) -> dict[str, Any]:
    """Two-pass EBU R128 loudnorm (-15.5 LUFS / -1.5 dBTP) preserving exact 48 kHz 1,152,000 samples."""
    pass1 = run_subprocess_safe(
        [
            ffmpeg, "-y", "-hide_banner", "-i", str(raw_wav),
            "-af", "loudnorm=I=-15.5:TP=-1.5:LRA=7:print_format=json",
            "-f", "null", "NUL" if os.name == "nt" else "/dev/null",
        ],
        timeout_s=60,
    )
    if pass1.returncode != 0:
        raise RuntimeError(f"Audio loudnorm pass 1 failed: {pass1.stderr}")
    # Extract JSON block from ffmpeg stderr
    txt = pass1.stderr
    start = txt.rfind("{")
    end = txt.rfind("}")
    if start < 0 or end <= start:
        raise RuntimeError(f"Failed to parse loudnorm pass 1 JSON from stderr:\n{txt}")
    m = json.loads(txt[start : end + 1])

    filt = (
        f"loudnorm=I=-15.5:TP=-1.5:LRA=7:linear=true:"
        f"measured_I={m['input_i']}:measured_LRA={m['input_lra']}:"
        f"measured_TP={m['input_tp']}:measured_thresh={m['input_thresh']}:"
        f"offset={m['target_offset']},"
        f"aresample={AUDIO_SR},atrim=start_sample=0:end_sample={EXPECTED_AUDIO_SAMPLES},asetpts=PTS-STARTPTS"
    )
    pass2 = run_subprocess_safe(
        [
            ffmpeg, "-y", "-hide_banner", "-i", str(raw_wav),
            "-af", filt,
            "-ar", str(AUDIO_SR), "-ac", "2", "-c:a", "pcm_s16le",
            str(master_wav),
        ],
        timeout_s=60,
        cleanup_paths=[master_wav],
    )
    if pass2.returncode != 0:
        raise RuntimeError(f"Audio loudnorm pass 2 failed: {pass2.stderr}")
    return {
        "input_i": float(m["input_i"]),
        "input_tp": float(m["input_tp"]),
        "input_lra": float(m["input_lra"]),
        "master_wav": str(master_wav),
        "sha256": compute_file_sha256(master_wav),
    }


def _build_canonical_project(
    workspace_root: Path,
    audio_master: Path,
    tool_versions: dict[str, str],
    scene02_variant: str = "draft_v1",
) -> FilmProject:
    """Construct the canonical FilmProject v2 object with exact RationalTime and provenance."""
    rel = lambda p: p.resolve().relative_to(workspace_root.resolve()).as_posix()

    src_dir = THIS_DIR / "src"
    common_code = [rel(src_dir / "tokens.ts"), rel(src_dir / "VernierFilm.tsx")]

    assets = [
        AssetRecord(
            asset_id="audio_score_master",
            path=rel(audio_master),
            sha256=compute_file_sha256(audio_master),
            kind="audio",
            trust_level="user_local",
            timing_mode="cfr",
            provenance=AssetProvenance(
                source_kind="procedural",
                asset_license="MIT",
                data_status="not_applicable",
                software_license="MIT",
                output_rights_note="100% original procedural PCM synthesis generated locally by synth_vernier_audio.py.",
                c2pa_conformance=False,
            ),
            untrusted_metadata={"sample_rate": AUDIO_SR, "channels": 2, "exact_samples": EXPECTED_AUDIO_SAMPLES},
        ),
        AssetRecord(
            asset_id="code_tokens",
            path=rel(src_dir / "tokens.ts"),
            sha256=compute_file_sha256(src_dir / "tokens.ts"),
            kind="code",
            trust_level="vetted_internal",
            timing_mode="not_applicable",
            provenance=AssetProvenance(
                source_kind="original",
                asset_license="MIT",
                software_license="MIT",
                c2pa_conformance=False,
            ),
        ),
    ]

    claims = [
        ClaimRecord(
            claim_id="claim_ntsc_zero_drift",
            statement="30000/1001 exact rational timing over 10 hours (1,080,000 frames) equals 1,729,728,000 exact 48 kHz audio samples with zero cumulative rounding drift.",
            status="approved",
            evidence_refs=("skills/cinematic-product-filmmaking/video_skills/timing.py", "tests/test_v2_wp01.py"),
        ),
        ClaimRecord(
            claim_id="claim_selective_preservation",
            statement="Modifying scene_02_rational invalidates only scene_02_rational approvals and its transition-bounded render segment while preserving unaffected segments via SHA-256 verified cache hits.",
            status="approved",
            evidence_refs=("skills/cinematic-product-filmmaking/video_skills/state.py", "skills/cinematic-product-filmmaking/video_skills/cache.py"),
        ),
    ]

    canvas = CoordinateSpace(width=1920, height=1080, rotation_deg=0, fit_mode="contain")
    scenes = [
        SceneSpec(
            scene_id="scene_01_drift",
            title="Act I — Float Drifts. Frames Slip.",
            duration=RationalTime.from_frames(195, FPS),
            transition_out_overlap=RationalTime.from_frames(15, FPS),
            transition_kind="optical_shutter_wipe_horizontal",
            asset_ids=("code_tokens",),
            audio_asset_ids=("audio_score_master",),
            code_paths=tuple(common_code + [rel(src_dir / "Scene01Drift.tsx")]),
            claim_ids=(),
            source_coordinates=canvas,
            output_coordinates=canvas,
            scene_config={"act": 1, "palette": "obsidian_vermilion", "drift_demo_ms": 36.04},
        ),
        SceneSpec(
            scene_id="scene_02_rational",
            title="Act II — Exact Rational Time.",
            duration=RationalTime.from_frames(255, FPS),
            transition_out_overlap=RationalTime.from_frames(15, FPS),
            transition_kind="precision_curtain_vertical",
            asset_ids=("code_tokens",),
            audio_asset_ids=("audio_score_master",),
            code_paths=tuple(common_code + [rel(src_dir / "Scene02Rational.tsx")]),
            claim_ids=("claim_ntsc_zero_drift",),
            source_coordinates=canvas,
            output_coordinates=canvas,
            scene_config={"act": 2, "palette": "ivory_brass", "variant": scene02_variant},
        ),
        SceneSpec(
            scene_id="scene_03_selective",
            title="Act III — Change One Scene. Preserve The Rest.",
            duration=RationalTime.from_frames(180, FPS),
            transition_out_overlap=RationalTime.from_frames(15, FPS),
            transition_kind="optical_iris_symmetrical",
            asset_ids=("code_tokens",),
            audio_asset_ids=("audio_score_master",),
            code_paths=tuple(common_code + [rel(src_dir / "Scene03Selective.tsx")]),
            claim_ids=("claim_selective_preservation",),
            source_coordinates=canvas,
            output_coordinates=canvas,
            scene_config={"act": 3, "palette": "slate_emerald"},
        ),
        SceneSpec(
            scene_id="scene_04_lock",
            title="Act IV — VERNIER Closing Lock.",
            duration=RationalTime.from_frames(135, FPS),
            transition_out_overlap=RationalTime(Fraction(0, 1)),
            transition_kind="cut",
            asset_ids=("code_tokens",),
            audio_asset_ids=("audio_score_master",),
            code_paths=tuple(common_code + [rel(src_dir / "Scene04Lock.tsx")]),
            claim_ids=(),
            source_coordinates=canvas,
            output_coordinates=canvas,
            scene_config={"act": 4, "palette": "obsidian_brass"},
        ),
    ]

    proj = FilmProject(
        project_id="vernier_wp015_vertical_slice",
        title="VERNIER — Exact Rational Time & Selective Revision Film",
        revision=1,
        brief={
            "audience": "Technical filmmakers, motion designers, and creative engineers",
            "genre": "Precision Motion Design / Technical Product Launch",
            "thesis": "Treat film timing as an optical watchmaker instrument: exact rational arithmetic, half-open intervals, and fingerprint-locked selective revision.",
            "target_duration_s": 24,
            "audio_strategy": "Music-and-foley led (non-narration) proving v2 does not force VO-first workflows.",
        },
        delivery=DeliverySpec(
            width=1920,
            height=1080,
            fps=FPS,
            audio_sample_rate=AUDIO_SR,
            color_space="bt709",
            max_duration=RationalTime(Fraction(30, 1)),
        ),
        creative_direction={
            "visual_system": "Swiss Watchmaker Optical Reticle",
            "polarity_rhythm": ["dark_obsidian", "light_ivory", "dark_slate", "dark_obsidian"],
            "typography": {"display": "Bold geometric sans", "telemetry": "Tabular monospace"},
            "motion_language": "Detent spring locks + motivated optical-shutter clipPath transitions",
        },
        assets=assets,
        scenes=scenes,
        claims=claims,
        permissions=PermissionPolicy(
            allow_network=False,
            allow_paid_services=False,
            allow_model_downloads=False,
            allow_no_timeout=False,
        ),
        limits=ResourceLimits(default_timeout_s=300.0, render_timeout_s=1800.0, max_concurrency=2),
        extensions={"renderer": "remotion", "tool_versions_snapshot": tool_versions},
    )
    summary = proj.validate()
    if summary["total_frames"] != TOTAL_FRAMES:
        raise RuntimeError(f"Expected {TOTAL_FRAMES} total frames, got {summary['total_frames']}")
    return proj


def _build_segment_cache_descriptor(
    project: FilmProject,
    seg: RenderSegment,
    scene_fingerprints: dict[str, tuple[str, dict[str, Any]]],
    bundle_sha: str,
    renderer_settings: dict[str, Any],
    tool_versions: dict[str, str],
) -> dict[str, Any]:
    """Assemble full transitive cache descriptor for a transition-bounded render segment."""
    asset_hashes: dict[str, str] = {}
    code_hashes: dict[str, str] = {"__remotion_bundle__": bundle_sha}
    font_hashes: dict[str, str] = {}
    scene_cfgs: dict[str, Any] = {}

    for sid in seg.dependent_scene_ids:
        fp, dep_inputs = scene_fingerprints[sid]
        scene_cfgs[sid] = {"fingerprint": fp, "config": dep_inputs["scene_config"], "timing": dep_inputs["timing"]}
        asset_hashes.update(dep_inputs["asset_hashes"])
        code_hashes.update(dep_inputs["code_hashes"])
        font_hashes.update(dep_inputs["font_hashes"])

    return {
        "node_kind": f"remotion_video_segment:{seg.segment_id}",
        "schema_version": project.schema_version,
        "source_asset_hashes": asset_hashes,
        "scene_config": {
            "frame_range": [seg.frame_start, seg.frame_end],
            "scenes": scene_cfgs,
            "global_creative_direction": project.creative_direction,
        },
        "code_hashes": code_hashes,
        "font_hashes": font_hashes,
        "renderer_settings": renderer_settings,
        "tool_versions": tool_versions,
        "permission_scope": project.permissions.to_dict(),
        "trust_context": "user_local",
    }


def _compute_dir_tree_sha256(directory: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            rel = p.relative_to(directory).as_posix()
            h.update(rel.encode("utf-8"))
            h.update(b"\x00")
            h.update(compute_file_sha256(p).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


def _remotion_env(node_modules_dir: Path, ffmpeg_bin: Path | None) -> dict[str, str]:
    env = os.environ.copy()
    env["REMOTION_EXTERNAL_NODE_MODULES"] = str(node_modules_dir)
    env["NODE_PATH"] = str(node_modules_dir)
    if ffmpeg_bin is not None:
        env["PATH"] = f"{ffmpeg_bin}{os.pathsep}{env.get('PATH', '')}"
    return env


def _bundle_remotion(cli_js: Path, node_modules_dir: Path, bundle_dir: Path, ffmpeg_bin: Path | None) -> tuple[float, str]:
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    t0 = time.perf_counter()
    res = run_subprocess_safe(
        [
            "node", str(cli_js), "bundle",
            str(THIS_DIR / "src" / "index.ts"),
            "--out-dir", str(bundle_dir),
            "--config", str(THIS_DIR / "remotion.config.ts"),
            "--log", "warn",
        ],
        cwd=THIS_DIR,
        env=_remotion_env(node_modules_dir, ffmpeg_bin),
        timeout_s=240,
    )
    elapsed = time.perf_counter() - t0
    if res.returncode != 0:
        raise RuntimeError(f"Remotion bundle failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    bundle_sha = _compute_dir_tree_sha256(bundle_dir)
    return elapsed, bundle_sha


def _render_remotion_range(
    cli_js: Path,
    node_modules_dir: Path,
    bundle_dir: Path,
    out_mp4: Path,
    frames_arg: str,
    scene02_variant: str,
    concurrency: int,
    ffmpeg_bin: Path | None,
) -> float:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    part_mp4 = out_mp4.with_suffix(".part.mp4")
    props_json = json.dumps({"scene02Variant": scene02_variant})
    t0 = time.perf_counter()
    res = run_subprocess_safe(
        [
            "node", str(cli_js), "render",
            str(bundle_dir), "VernierFilm", str(part_mp4),
            "--frames", frames_arg,
            "--props", props_json,
            "--codec", "h264",
            "--crf", "16",
            "--pixel-format", "yuv420p",
            "--color-space", "bt709",
            "--concurrency", str(concurrency),
            "--muted",
            "--overwrite",
            "--log", "warn",
        ],
        cwd=THIS_DIR,
        env=_remotion_env(node_modules_dir, ffmpeg_bin),
        timeout_s=600,
        cleanup_paths=[part_mp4],
    )
    elapsed = time.perf_counter() - t0
    if res.returncode != 0:
        raise RuntimeError(f"Remotion render ({frames_arg}) failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    os.replace(part_mp4, out_mp4)
    return elapsed


def _assemble_segments_with_audio(
    segment_paths: list[Path],
    audio_master: Path,
    out_mp4: Path,
    ffmpeg: str,
) -> float:
    """Losslessly concatenate H.264 video segments (-c:v copy) and mux continuous 48 kHz AAC stereo audio."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    concat_list = out_mp4.with_suffix(".concat.txt")
    lines = []
    for sp in segment_paths:
        escaped = sp.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    atomic_write_bytes(concat_list, ("\n".join(lines) + "\n").encode("utf-8"))

    part_mp4 = out_mp4.with_suffix(".part.mp4")
    t0 = time.perf_counter()
    cmd = [
        ffmpeg, "-y", "-hide_banner",
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-i", str(audio_master),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "320k", "-ar", str(AUDIO_SR), "-ac", "2",
        "-t", "24.000", "-shortest",
        "-movflags", "+faststart",
        str(part_mp4),
    ]
    res = run_subprocess_safe(cmd, timeout_s=120, cleanup_paths=[part_mp4])
    elapsed = time.perf_counter() - t0
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg assembly failed:\n{res.stderr}")
    os.replace(part_mp4, out_mp4)
    return elapsed


def _mux_single_video_with_audio(video_mp4: Path, audio_master: Path, out_mp4: Path, ffmpeg: str) -> float:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    part_mp4 = out_mp4.with_suffix(".part.mp4")
    t0 = time.perf_counter()
    res = run_subprocess_safe(
        [
            ffmpeg, "-y", "-hide_banner",
            "-i", str(video_mp4), "-i", str(audio_master),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "320k", "-ar", str(AUDIO_SR), "-ac", "2",
            "-t", "24.000", "-shortest",
            "-movflags", "+faststart",
            str(part_mp4),
        ],
        timeout_s=120,
        cleanup_paths=[part_mp4],
    )
    elapsed = time.perf_counter() - t0
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg clean full mux failed:\n{res.stderr}")
    os.replace(part_mp4, out_mp4)
    return elapsed


def _run_verify_render(mp4_path: Path, ffmpeg_bin: Path | None) -> dict[str, Any]:
    env = os.environ.copy()
    if ffmpeg_bin is not None:
        env["PATH"] = f"{ffmpeg_bin}{os.pathsep}{env.get('PATH', '')}"
    script = SKILL_ROOT / "scripts" / "verify_render.py"
    cmd = [
        sys.executable, str(script), str(mp4_path),
        "--expected-width", "1920",
        "--expected-height", "1080",
        "--expected-fps", "30",
        "--expected-frames", str(TOTAL_FRAMES),
        "--expected-duration", "24.0",
        "--expected-color-space", "bt709",
        "--measure-loudness",
        "--lufs-min", "-18.0",
        "--lufs-max", "-13.0",
        "--max-tp", "-1.0",
        "--no-clipping",
        "--check-black-frames",
        "--check-flashes",
        "--check-pacing",
    ]
    if ffmpeg_bin is not None:
        cmd.extend(["--ffmpeg-dir", str(ffmpeg_bin)])
    res = run_subprocess_safe(cmd, env=env, timeout_s=180)
    payload = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"raw_stdout": res.stdout, "raw_stderr": res.stderr}
    payload["exit_code"] = res.returncode
    return payload


def _compare_videos_every_frame(selective_mp4: Path, full_mp4: Path, ffmpeg: str) -> dict[str, Any]:
    """Decode all 720 frames of both MP4s at 480x270 RGB24 and compute exact regional pixel MAD statistics."""
    w, h = 480, 270
    frame_bytes = w * h * 3

    def _open_pipe(p: Path) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(p),
                "-vf", f"scale={w}:{h}:flags=area",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    p_sel = _open_pipe(selective_mp4)
    p_full = _open_pipe(full_mp4)

    regions = {
        "seg_01_preserved_0_180": TimeInterval(RationalTime(Fraction(0)), RationalTime(Fraction(180))),
        "trans_1_2_180_195": TimeInterval(RationalTime(Fraction(180)), RationalTime(Fraction(195))),
        "scene_02_revised_195_420": TimeInterval(RationalTime(Fraction(195)), RationalTime(Fraction(420))),
        "trans_2_3_420_435": TimeInterval(RationalTime(Fraction(420)), RationalTime(Fraction(435))),
        "seg_03_04_preserved_435_720": TimeInterval(RationalTime(Fraction(435)), RationalTime(Fraction(720))),
    }
    region_mads: dict[str, list[float]] = {k: [] for k in regions}
    region_max_ch: dict[str, int] = {k: 0 for k in regions}
    frame_idx = 0
    worst_frame = {"frame": -1, "mad": -1.0}

    try:
        assert p_sel.stdout is not None and p_full.stdout is not None
        while True:
            b1 = p_sel.stdout.read(frame_bytes)
            b2 = p_full.stdout.read(frame_bytes)
            if not b1 and not b2:
                break
            if len(b1) != frame_bytes or len(b2) != frame_bytes:
                raise RuntimeError(f"Frame count/size mismatch at frame {frame_idx}: {len(b1)} vs {len(b2)}")
            if b1 == b2:
                mad = 0.0
                max_diff = 0
            else:
                # Fast pure-Python difference over bytes
                total_diff = 0
                max_diff = 0
                for a, b in zip(b1, b2):
                    d = a - b if a >= b else b - a
                    total_diff += d
                    if d > max_diff:
                        max_diff = d
                mad = total_diff / frame_bytes
            if mad > worst_frame["mad"]:
                worst_frame = {"frame": frame_idx, "mad": round(mad, 6), "max_channel_diff": max_diff}

            t_f = RationalTime(Fraction(frame_idx, 1))
            for rname, interval in regions.items():
                if interval.contains(t_f):
                    region_mads[rname].append(mad)
                    if max_diff > region_max_ch[rname]:
                        region_max_ch[rname] = max_diff
                    break
            frame_idx += 1
    finally:
        p_sel.wait(timeout=30)
        p_full.wait(timeout=30)

    summary_regions = {}
    for rname, vals in region_mads.items():
        summary_regions[rname] = {
            "frames": len(vals),
            "mean_mad_0_255": round(sum(vals) / len(vals), 6) if vals else None,
            "max_mad_0_255": round(max(vals), 6) if vals else None,
            "max_channel_diff_0_255": region_max_ch[rname],
            "exact_zero_diff_frames": sum(1 for v in vals if v == 0.0),
        }

    return {
        "frames_compared": frame_idx,
        "comparison_resolution": f"{w}x{h} rgb24 (area downscale)",
        "worst_frame": worst_frame,
        "regions": summary_regions,
        "within_h264_gop_tolerance_mad_lt_1_0": worst_frame["mad"] < 1.0,
    }


def _extract_qa_stills_and_contact_sheet(
    mp4_path: Path,
    out_dir: Path,
    ffmpeg: str,
    prefix: str,
) -> dict[str, Any]:
    """Extract 6 full-res representative PNG frames + 12-tile 4x3 labeled contact sheet."""
    from PIL import Image, ImageDraw  # Pillow used strictly for QA inspection visual assembly

    out_dir.mkdir(parents=True, exist_ok=True)
    rep_specs = [
        (120, f"{prefix}_s01_drift_f120.png"),
        (187, f"{prefix}_t12_shutter_f187.png"),
        (300, f"{prefix}_s02_rational_f300.png"),
        (427, f"{prefix}_t23_curtain_f427.png"),
        (525, f"{prefix}_s03_selective_f525.png"),
        (675, f"{prefix}_s04_lock_f675.png"),
    ]
    extracted_reps: list[str] = []
    for fnum, fname in rep_specs:
        t_s = fnum / 30.0
        dst = out_dir / fname
        res = run_subprocess_safe(
            [ffmpeg, "-y", "-hide_banner", "-ss", f"{t_s:.6f}", "-i", str(mp4_path), "-frames:v", "1", str(dst)],
            timeout_s=30,
        )
        if res.returncode != 0 or not dst.exists():
            raise RuntimeError(f"Failed to extract frame {fnum}: {res.stderr}")
        extracted_reps.append(str(dst))

    # 12-tile contact sheet spanning all 4 scenes & all 3 transitions
    sheet_frames = [
        (24, "f024 · S01 Open"),
        (105, "f105 · S01 Drift"),
        (170, "f170 · S01 Peak"),
        (187, "f187 · T1->2 Wipe"),
        (235, "f235 · S02 Lock"),
        (315, "f315 · S02 Proof"),
        (405, "f405 · S02 Hold"),
        (427, "f427 · T2->3 Curtain"),
        (475, "f475 · S03 Cards"),
        (545, "f545 · S03 Sealed"),
        (592, "f592 · T3->4 Iris"),
        (675, "f675 · S04 VERNIER"),
    ]
    tile_w, tile_h = 480, 270
    cols, rows = 4, 3
    sheet = Image.new("RGB", (tile_w * cols, tile_h * rows), (12, 16, 22))
    draw = ImageDraw.Draw(sheet)

    tmp_tile = out_dir / f"_{prefix}_tile_tmp.png"
    for idx, (fnum, label) in enumerate(sheet_frames):
        t_s = fnum / 30.0
        run_subprocess_safe(
            [
                ffmpeg, "-y", "-hide_banner", "-ss", f"{t_s:.6f}", "-i", str(mp4_path),
                "-frames:v", "1", "-vf", f"scale={tile_w}:{tile_h}", str(tmp_tile),
            ],
            timeout_s=30,
        )
        with Image.open(tmp_tile) as im:
            r, c = divmod(idx, cols)
            x0, y0 = c * tile_w, r * tile_h
            sheet.paste(im.convert("RGB"), (x0, y0))
            draw.rectangle([x0, y0, x0 + 205, y0 + 24], fill=(12, 16, 22))
            draw.text((x0 + 8, y0 + 6), label, fill=(240, 185, 75))
    tmp_tile.unlink(missing_ok=True)
    sheet_path = out_dir / f"{prefix}_contact_sheet_4x3.png"
    sheet.save(sheet_path)
    return {"contact_sheet": str(sheet_path), "representative_frames": extracted_reps}


def _run_interruption_recovery_test(
    project_path: Path,
    workspace_root: Path,
    cache: LocalArtifactCache,
    seg_descriptors: dict[str, dict[str, Any]],
    audio_master: Path,
    recovery_out_mp4: Path,
    expected_final_sha: str,
    ffmpeg: str,
) -> dict[str, Any]:
    """Simulate mid-write crash + partial output artifact, recover cleanly, and resume from cache."""
    # Clone project state + backup into an isolated recovery sandbox so active state stays inspectable
    rec_dir = project_path.parent / "recovery_drill"
    if rec_dir.exists():
        shutil.rmtree(rec_dir)
    rec_dir.mkdir(parents=True)
    rec_proj = rec_dir / "film.project.json"
    rec_bak = rec_dir / "film.project.json.bak"
    shutil.copy2(project_path, rec_proj)
    shutil.copy2(project_path, rec_bak)

    # Inject crash symptoms: orphaned temp write, truncated primary JSON, partial .part.mp4
    orphan_tmp = rec_dir / ".film.project.json.tmp_crashed_999"
    orphan_tmp.write_text('{"schema_version": "2.0", "truncated', encoding="utf-8")
    rec_proj.write_text('{"schema_version": "2.0", "revision": ', encoding="utf-8")
    partial_mp4 = rec_dir / "seg_02_with_transitions.part.mp4"
    partial_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42PARTIAL")

    store = ProjectStore(rec_proj, workspace_root)
    recovery_info = store.recover_state()
    recovered_proj = store.load()
    # Clean partial render output left by interrupted renderer
    cleaned_partials: list[str] = []
    for pp in rec_dir.glob("*.part.mp4"):
        pp.unlink(missing_ok=True)
        cleaned_partials.append(pp.name)

    # Resume selective assembly strictly from cache (must get 3/3 hits)
    hits_before = cache.hits
    misses_before = cache.misses
    resumed_segments: list[Path] = []
    for seg in SEGMENTS:
        lk = cache.get(seg_descriptors[seg.segment_id], required_trust="user_local")
        if not lk.hit or lk.artifact_path is None:
            raise RuntimeError(f"Recovery resume expected cache hit for {seg.segment_id}, got {lk.reason}")
        resumed_segments.append(lk.artifact_path)

    t_asm = _assemble_segments_with_audio(resumed_segments, audio_master, recovery_out_mp4, ffmpeg)
    rec_sha = compute_file_sha256(recovery_out_mp4)
    return {
        "recovery_state_result": recovery_info,
        "recovered_revision": recovered_proj.revision,
        "cleaned_partial_renders": cleaned_partials,
        "resumed_cache_hits": cache.hits - hits_before,
        "resumed_cache_misses": cache.misses - misses_before,
        "resumed_assembly_s": round(t_asm, 3),
        "resumed_mp4_sha256": rec_sha,
        "matches_expected_selective_sha256": rec_sha == expected_final_sha,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="VERNIER WP01.5 Vertical Slice Production & Experiment")
    parser.add_argument("--mode", choices=("draft", "all"), default="all")
    parser.add_argument("--remotion-node-modules", type=Path, default=None)
    parser.add_argument("--ffmpeg-bin", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "vertical-slice-vernier")
    parser.add_argument("--qa-dir", type=Path, default=None)
    parser.add_argument("--concurrency", type=int, default=2)
    args = parser.parse_args()

    tracemalloc.start()
    t_pipeline_start = time.perf_counter()

    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    qa_dir = args.qa_dir.resolve() if args.qa_dir else (out_dir / "qa")
    qa_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg = _resolve_tool("ffmpeg", args.ffmpeg_bin)
    ffprobe = _resolve_tool("ffprobe", args.ffmpeg_bin)
    cli_js, node_modules_dir = _resolve_remotion_cli(args.remotion_node_modules)
    tool_versions = _get_tool_versions(ffmpeg, ffprobe, node_modules_dir)

    report: dict[str, Any] = {
        "film": "VERNIER",
        "mode": args.mode,
        "platform": sys.platform,
        "tool_versions": tool_versions,
        "concurrency": args.concurrency,
    }

    # 1. Synthesize & master continuous 24.000 s stereo audio (reuse deterministic raw WAV if already synthesized)
    audio_raw = out_dir / "audio" / "vernier_score_raw.wav"
    audio_master = out_dir / "audio" / "vernier_score_master.wav"
    if audio_raw.exists() and audio_raw.stat().st_size == (44 + EXPECTED_AUDIO_SAMPLES * 4):
        synth_info = {
            "path": str(audio_raw),
            "sample_rate": AUDIO_SR,
            "channels": 2,
            "samples": EXPECTED_AUDIO_SAMPLES,
            "duration_s": 24.0,
            "reused_existing": True,
        }
    else:
        synth_info = synthesize_vernier_score(audio_raw, seed=2026)
    master_info = _master_audio_two_pass(audio_raw, audio_master, ffmpeg)
    report["audio"] = {"synth": synth_info, "master": master_info}

    # 2. Initialize canonical FilmProject v2 (draft_v1) via locked ProjectStore
    proj_path = out_dir / "film.project.json"
    store = ProjectStore(proj_path, REPO_ROOT)
    proj = _build_canonical_project(REPO_ROOT, audio_master, tool_versions, scene02_variant="draft_v1")
    store.create(proj, overwrite=True)

    # Export clean portable schema example (using relative path placeholder for audio) into examples/
    example_proj_dict = proj.to_dict()
    for a in example_proj_dict["assets"]:
        if a["asset_id"] == "audio_score_master":
            a["path"] = "out/vertical-slice-vernier/audio/vernier_score_master.wav"
    atomic_write_bytes(
        THIS_DIR / "film.project.example.json",
        (json.dumps(example_proj_dict, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )

    # 3. Bundle Remotion composition once
    bundle_dir = out_dir / "bundle"
    bundle_s, bundle_sha = _bundle_remotion(cli_js, node_modules_dir, bundle_dir, args.ffmpeg_bin)
    report["bundle"] = {"wall_s": round(bundle_s, 3), "sha256": bundle_sha}

    renderer_settings = {
        "codec": "h264",
        "crf": 16,
        "pixel_format": "yuv420p",
        "color_space": "bt709",
        "concurrency": args.concurrency,
        "width": 1920,
        "height": 1080,
        "fps": "30/1",
    }

    # 4. DRAFT 1 — Render all 3 segments (cold cache), store in LocalArtifactCache, record synthetic fixture approvals
    cache = LocalArtifactCache(out_dir / "cache", REPO_ROOT)
    # Clear cache on fresh 'all' run so cold/warm counts are strictly controlled
    if args.mode == "all" and (out_dir / "cache").exists():
        shutil.rmtree(out_dir / "cache")
        cache = LocalArtifactCache(out_dir / "cache", REPO_ROOT)

    def _compute_all_fps(p: FilmProject) -> dict[str, tuple[str, dict[str, Any]]]:
        return {s.scene_id: compute_scene_fingerprint(p, s.scene_id, REPO_ROOT, tool_versions) for s in p.scenes}

    draft_fps = _compute_all_fps(proj)
    draft_seg_paths: list[Path] = []
    draft_seg_timings: dict[str, Any] = {}
    t_draft_render_total = 0.0

    for seg in SEGMENTS:
        desc = _build_segment_cache_descriptor(proj, seg, draft_fps, bundle_sha, renderer_settings, tool_versions)
        lk = cache.get(desc, required_trust="user_local")
        seg_out = out_dir / "segments" / f"draft_v1_{seg.segment_id}.mp4"
        if lk.hit and lk.artifact_path is not None:
            shutil.copy2(lk.artifact_path, seg_out)
            seg_s = 0.0
            status = "cache_hit"
            key = lk.key
            sha = lk.artifact_sha256
        else:
            seg_s = _render_remotion_range(
                cli_js, node_modules_dir, bundle_dir, seg_out,
                seg.remotion_frames_arg, "draft_v1", args.concurrency, args.ffmpeg_bin,
            )
            key, _, sha = cache.put(desc, seg_out)
            status = "rendered_miss"
            t_draft_render_total += seg_s
        draft_seg_paths.append(seg_out)
        draft_seg_timings[seg.segment_id] = {
            "status": status,
            "frames": seg.frame_count,
            "wall_s": round(seg_s, 3),
            "cache_key": key,
            "sha256": sha,
        }

    draft_mp4 = out_dir / "draft_v1_vernier.mp4"
    draft_asm_s = _assemble_segments_with_audio(draft_seg_paths, audio_master, draft_mp4, ffmpeg)
    draft_qa = _run_verify_render(draft_mp4, args.ffmpeg_bin)
    draft_stills = _extract_qa_stills_and_contact_sheet(draft_mp4, qa_dir, ffmpeg, prefix="draft_v1")

    # Record Draft 1 render artifacts & clearly-labeled automated test-fixture approvals (NEVER 'human')
    def _record_draft_artifacts(p: FilmProject) -> None:
        now_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        scene_to_seg_path = {
            "scene_01_drift": (draft_seg_paths[0], (0, 180)),
            "scene_02_rational": (draft_seg_paths[1], (180, 435)),
            "scene_03_selective": (draft_seg_paths[2], (435, 720)),
            "scene_04_lock": (draft_seg_paths[2], (435, 720)),
        }
        for s in p.scenes:
            sp, fr = scene_to_seg_path[s.scene_id]
            p.render_artifacts.append(
                RenderArtifact(
                    artifact_id=f"art_draft_{s.scene_id}",
                    target_id=s.scene_id,
                    path=sp.resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
                    sha256=compute_file_sha256(sp),
                    dependency_fingerprint=draft_fps[s.scene_id][0],
                    created_at_utc=now_utc,
                    frame_range=fr,
                    renderer_version=f"remotion-{tool_versions['remotion']}",
                )
            )
        p.render_artifacts.append(
            RenderArtifact(
                artifact_id="art_draft_master",
                target_id="master",
                path=draft_mp4.resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
                sha256=compute_file_sha256(draft_mp4),
                dependency_fingerprint=hashlib.sha256(
                    json.dumps(
                        {"delivery": p.delivery.to_dict(), "scenes": {k: v[0] for k, v in draft_fps.items()}},
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest(),
                created_at_utc=now_utc,
                frame_range=(0, TOTAL_FRAMES),
                renderer_version=f"remotion-{tool_versions['remotion']}",
            )
        )

    proj = store.update(proj.revision, _record_draft_artifacts, summary="Recorded Draft 1 segment and master artifacts")
    for s in proj.scenes:
        proj = store.record_approval(
            proj.revision,
            approval_id=f"appr_fixture_draft_{s.scene_id}",
            target_id=s.scene_id,
            reviewed_artifact_id=f"art_draft_{s.scene_id}",
            reviewer_kind="test_fixture_synthetic",
            reviewer_id="wp015_automated_draft_gate",
            tool_versions=tool_versions,
            notes="Automated vertical-slice fixture approval for selective-revision staleness experiment (human review pending).",
        )

    report["draft_v1"] = {
        "mp4_path": str(draft_mp4),
        "sha256": compute_file_sha256(draft_mp4),
        "segments": draft_seg_timings,
        "render_wall_s": round(t_draft_render_total, 3),
        "assembly_wall_s": round(draft_asm_s, 3),
        "total_wall_s": round(t_draft_render_total + draft_asm_s, 3),
        "verify_render": draft_qa,
        "qa_stills": draft_stills,
        "scene_fingerprints": {k: v[0] for k, v in draft_fps.items()},
    }

    if args.mode == "draft":
        cur_mem, peak_mem = tracemalloc.get_traced_memory()
        report["python_orchestrator_peak_memory_mb"] = round(peak_mem / (1024 * 1024), 2)
        report["total_pipeline_wall_s"] = round(time.perf_counter() - t_pipeline_start, 3)
        atomic_write_bytes(out_dir / "draft_report.json", (json.dumps(report, indent=2) + "\n").encode("utf-8"))
        print(json.dumps(report, indent=2))
        return 0 if draft_qa.get("exit_code") == 0 else 1

    # 5. TARGETED REVISION — Modify ONLY scene_02_rational (draft_v1 -> revised_v2) and check approval staleness
    def _revise_scene_02(p: FilmProject) -> None:
        new_scenes: list[SceneSpec] = []
        for s in p.scenes:
            if s.scene_id == "scene_02_rational":
                cfg = dict(s.scene_config)
                cfg["variant"] = "revised_v2"
                new_scenes.append(
                    SceneSpec(
                        scene_id=s.scene_id,
                        title=s.title,
                        duration=s.duration,
                        transition_out_overlap=s.transition_out_overlap,
                        transition_kind=s.transition_kind,
                        asset_ids=s.asset_ids,
                        audio_asset_ids=s.audio_asset_ids,
                        caption_asset_ids=s.caption_asset_ids,
                        font_asset_ids=s.font_asset_ids,
                        code_paths=s.code_paths,
                        claim_ids=s.claim_ids,
                        source_coordinates=s.source_coordinates,
                        output_coordinates=s.output_coordinates,
                        scene_config=cfg,
                    )
                )
            else:
                new_scenes.append(s)
        p.scenes = new_scenes

    proj = store.update(proj.revision, _revise_scene_02, summary="Targeted revision of scene_02_rational to revised_v2")
    approval_after_edit = {
        s.scene_id: evaluate_approval_status(proj, s.scene_id, REPO_ROOT, tool_versions)
        for s in proj.scenes
    }
    rev_fps = _compute_all_fps(proj)

    # 6. SELECTIVE REVISION RENDER (expect 2 cache hits, 1 cache miss for seg_02_with_transitions)
    sel_hits_start, sel_misses_start = cache.hits, cache.misses
    t_sel_start = time.perf_counter()
    sel_seg_paths: list[Path] = []
    sel_seg_details: dict[str, Any] = {}
    sel_descriptors: dict[str, dict[str, Any]] = {}
    t_sel_render_only = 0.0

    for seg in SEGMENTS:
        desc = _build_segment_cache_descriptor(proj, seg, rev_fps, bundle_sha, renderer_settings, tool_versions)
        sel_descriptors[seg.segment_id] = desc
        lk = cache.get(desc, required_trust="user_local")
        seg_out = out_dir / "segments" / f"revised_v2_{seg.segment_id}.mp4"
        if lk.hit and lk.artifact_path is not None:
            shutil.copy2(lk.artifact_path, seg_out)
            seg_s = 0.0
            status = "cache_hit_preserved"
            key = lk.key
            sha = lk.artifact_sha256
        else:
            seg_s = _render_remotion_range(
                cli_js, node_modules_dir, bundle_dir, seg_out,
                seg.remotion_frames_arg, "revised_v2", args.concurrency, args.ffmpeg_bin,
            )
            key, _, sha = cache.put(desc, seg_out)
            status = "re_rendered_dirty"
            t_sel_render_only += seg_s
        sel_seg_paths.append(seg_out)
        sel_seg_details[seg.segment_id] = {
            "status": status,
            "frames": seg.frame_count,
            "wall_s": round(seg_s, 3),
            "cache_key": key,
            "sha256": sha,
            "preserved_sha_matches_draft": sha == draft_seg_timings[seg.segment_id]["sha256"],
        }

    final_selective_mp4 = out_dir / "final_vernier_selective.mp4"
    sel_asm_s = _assemble_segments_with_audio(sel_seg_paths, audio_master, final_selective_mp4, ffmpeg)
    t_sel_total = time.perf_counter() - t_sel_start
    sel_hits = cache.hits - sel_hits_start
    sel_misses = cache.misses - sel_misses_start

    # 7. CLEAN FULL RENDER COMPARISON (exact same bundle, concurrency, CRF, audio master, 0-719 in one pass)
    t_full_start = time.perf_counter()
    clean_full_video = out_dir / "segments" / "clean_full_revised_v2_video_only.mp4"
    full_render_s = _render_remotion_range(
        cli_js, node_modules_dir, bundle_dir, clean_full_video,
        f"0-{TOTAL_FRAMES - 1}", "revised_v2", args.concurrency, args.ffmpeg_bin,
    )
    final_full_mp4 = out_dir / "final_vernier_clean_full.mp4"
    full_asm_s = _mux_single_video_with_audio(clean_full_video, audio_master, final_full_mp4, ffmpeg)
    t_full_total = time.perf_counter() - t_full_start

    # 8. Record revised final artifacts in canonical project state (human approval explicitly PENDING)
    def _record_final_artifacts(p: FilmProject) -> None:
        now_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        p.render_artifacts.append(
            RenderArtifact(
                artifact_id="art_revised_scene_02",
                target_id="scene_02_rational",
                path=sel_seg_paths[1].resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
                sha256=compute_file_sha256(sel_seg_paths[1]),
                dependency_fingerprint=rev_fps["scene_02_rational"][0],
                created_at_utc=now_utc,
                frame_range=(180, 435),
                renderer_version=f"remotion-{tool_versions['remotion']}",
            )
        )
        p.render_artifacts.append(
            RenderArtifact(
                artifact_id="art_final_master_selective",
                target_id="master",
                path=final_selective_mp4.resolve().relative_to(REPO_ROOT.resolve()).as_posix(),
                sha256=compute_file_sha256(final_selective_mp4),
                dependency_fingerprint=hashlib.sha256(
                    json.dumps(
                        {"delivery": p.delivery.to_dict(), "scenes": {k: v[0] for k, v in rev_fps.items()}},
                        sort_keys=True,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ).hexdigest(),
                created_at_utc=now_utc,
                frame_range=(0, TOTAL_FRAMES),
                renderer_version=f"remotion-{tool_versions['remotion']}",
            )
        )

    proj = store.update(proj.revision, _record_final_artifacts, summary="Recorded revised_v2 selective final master (human approval pending)")

    # 9. Technical QA on both final videos + 720-frame pixel comparison + visual QA stills
    sel_qa = _run_verify_render(final_selective_mp4, args.ffmpeg_bin)
    full_qa = _run_verify_render(final_full_mp4, args.ffmpeg_bin)
    pixel_cmp = _compare_videos_every_frame(final_selective_mp4, final_full_mp4, ffmpeg)
    final_stills = _extract_qa_stills_and_contact_sheet(final_selective_mp4, qa_dir, ffmpeg, prefix="final_v2")

    # 10. Interrupted execution & crash recovery drill
    recovery_out = out_dir / "final_vernier_recovered.mp4"
    recovery_report = _run_interruption_recovery_test(
        proj_path, REPO_ROOT, cache, sel_descriptors, audio_master, recovery_out,
        compute_file_sha256(final_selective_mp4), ffmpeg,
    )

    cur_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report["revision_approval_staleness"] = approval_after_edit
    report["selective_revision"] = {
        "mp4_path": str(final_selective_mp4),
        "sha256": compute_file_sha256(final_selective_mp4),
        "cache_hits": sel_hits,
        "cache_misses": sel_misses,
        "affected_scenes": [sid for sid, st in approval_after_edit.items() if st["status"] != "valid"],
        "preserved_scenes": [sid for sid, st in approval_after_edit.items() if st["status"] == "valid"],
        "segments": sel_seg_details,
        "render_wall_s": round(t_sel_render_only, 3),
        "assembly_wall_s": round(sel_asm_s, 3),
        "total_wall_s": round(t_sel_total, 3),
        "verify_render": sel_qa,
    }
    report["clean_full_render"] = {
        "mp4_path": str(final_full_mp4),
        "sha256": compute_file_sha256(final_full_mp4),
        "render_wall_s": round(full_render_s, 3),
        "assembly_wall_s": round(full_asm_s, 3),
        "total_wall_s": round(t_full_total, 3),
        "verify_render": full_qa,
    }
    report["benchmark_comparison"] = {
        "clean_full_total_wall_s": round(t_full_total, 3),
        "selective_total_wall_s": round(t_sel_total, 3),
        "wall_time_saved_s": round(t_full_total - t_sel_total, 3),
        "speedup_ratio": round(t_full_total / t_sel_total, 3) if t_sel_total > 0 else None,
        "frames_re_rendered_selective": 255,
        "frames_rendered_clean_full": 720,
        "frame_work_reduction_pct": round((1 - 255 / 720) * 100.0, 2),
        "every_frame_pixel_diff": pixel_cmp,
    }
    report["interruption_recovery"] = recovery_report
    report["final_qa_stills"] = final_stills
    report["human_approval_status"] = "PENDING_USER_REVIEW"
    report["python_orchestrator_peak_memory_mb"] = round(peak_mem / (1024 * 1024), 2)
    report["total_pipeline_wall_s"] = round(time.perf_counter() - t_pipeline_start, 3)

    atomic_write_bytes(out_dir / "experiment_report.json", (json.dumps(report, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({
        "draft_v1_qa_exit": draft_qa.get("exit_code"),
        "selective_qa_exit": sel_qa.get("exit_code"),
        "clean_full_qa_exit": full_qa.get("exit_code"),
        "benchmark_comparison": report["benchmark_comparison"],
        "interruption_recovery": report["interruption_recovery"],
        "final_mp4": str(final_selective_mp4),
        "contact_sheet": final_stills["contact_sheet"],
    }, indent=2))

    ok = (
        draft_qa.get("exit_code") == 0
        and sel_qa.get("exit_code") == 0
        and full_qa.get("exit_code") == 0
        and sel_hits == 2
        and sel_misses == 1
        and recovery_report["matches_expected_selective_sha256"]
        and pixel_cmp["within_h264_gop_tolerance_mad_lt_1_0"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
