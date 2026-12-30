"""Production-ready RemotionAdapter with bundle reuse, F-023 coalescing, and batch still rendering."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import time
from typing import Any

from .. import ValidationError
from ..executor import CancellationToken, TaskExecutionError
from ..schema import FilmProject
from ..security import PermissionPolicy, ensure_within_root, run_subprocess_safe
from ..state import compute_file_sha256
from .base import RenderAdapter, RenderUnit, half_open_to_remotion_inclusive, verify_rendered_video_artifact

SUPPORTED_REMOTION_CODECS = frozenset({"h264", "h265", "vp8", "vp9", "prores"})


def _compute_dir_sha256(directory: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(directory.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(directory).as_posix().encode("utf-8"))
            h.update(b"\x00")
            h.update(compute_file_sha256(p).encode("ascii"))
            h.update(b"\n")
    return h.hexdigest()


class RemotionAdapter(RenderAdapter):
    """Remotion rendering adapter supporting bundle reuse, exact half-open->inclusive frame mapping,
    active cancellation, Windows Job Object process-tree peak memory telemetry, and batch still rendering."""

    name = "remotion"

    def __init__(
        self,
        *,
        remotion_node_modules: Path,
        ffprobe: str,
        ffmpeg_dir: str | None = None,
        codec: str = "h264",
        pixel_format: str = "yuv420p",
    ) -> None:
        if codec not in SUPPORTED_REMOTION_CODECS:
            raise ValidationError("UNSUPPORTED_CODEC", f"Remotion codec '{codec}' not in {sorted(SUPPORTED_REMOTION_CODECS)}")
        self.node_modules = remotion_node_modules.resolve()
        self.cli_js = self.node_modules / "@remotion" / "cli" / "remotion-cli.js"
        self.ffprobe = ffprobe
        self.ffmpeg_dir = ffmpeg_dir
        self.codec = codec
        self.pixel_format = pixel_format
        self._bundle_dir: Path | None = None
        self._bundle_hash: str | None = None
        self.last_bundle_wall_s: float = 0.0

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["REMOTION_EXTERNAL_NODE_MODULES"] = str(self.node_modules)
        env["NODE_PATH"] = str(self.node_modules)
        if self.ffmpeg_dir:
            env["PATH"] = f"{self.ffmpeg_dir}{os.pathsep}{env.get('PATH', '')}"
        return env

    def discover_capabilities(self) -> dict[str, Any]:
        cli_ok = self.cli_js.is_file()
        renderer_ok = (self.node_modules / "@remotion" / "renderer" / "package.json").is_file()
        version = None
        pkg = self.node_modules / "remotion" / "package.json"
        if pkg.is_file():
            try:
                version = str(json.loads(pkg.read_text(encoding="utf-8")).get("version", "unknown"))
            except Exception:
                version = "unknown"
        return {
            "adapter": self.name,
            "available": cli_ok,
            "remotion_version": version,
            "cli_js": str(self.cli_js),
            "programmatic_renderer_available": renderer_ok,
            "supported_codecs": sorted(SUPPORTED_REMOTION_CODECS),
            "supports_coalesced_spans": True,
            "supports_batch_stills": renderer_ok or cli_ok,
        }

    def validate_inputs(self, project: FilmProject, workspace_root: Path) -> dict[str, Any]:
        if not self.cli_js.is_file():
            raise ValidationError("REMOTION_UNAVAILABLE", f"Remotion CLI not found at {self.cli_js}")
        rem_cwd = ensure_within_root(workspace_root, str(project.extensions.get("remotion_cwd") or "."))
        entry_rel = str(project.extensions.get("remotion_entry") or "src/index.ts")
        entry_path = ensure_within_root(workspace_root, str(Path(project.extensions.get("remotion_cwd") or ".") / entry_rel))
        if not entry_path.is_file():
            raise ValidationError("MISSING_REMOTION_ENTRY", f"Remotion entry file not found: {entry_path}")
        comp_id = str(project.extensions.get("remotion_composition_id") or "")
        if not comp_id:
            raise ValidationError("MISSING_COMPOSITION_ID", "Project extensions.remotion_composition_id is required.")
        return {
            "valid": True,
            "remotion_cwd": str(rem_cwd),
            "entry_path": str(entry_path),
            "composition_id": comp_id,
        }

    def ensure_bundle(
        self,
        project: FilmProject,
        workspace_root: Path,
        bundle_dir: Path,
        *,
        policy: PermissionPolicy,
        rebuild: bool = False,
        cancel_token: CancellationToken | None = None,
    ) -> tuple[Path, str, float]:
        """Build or reuse an existing Remotion webpack bundle and return (bundle_dir, sha256, wall_s)."""
        info = self.validate_inputs(project, workspace_root)
        rem_cwd = Path(info["remotion_cwd"])
        entry_path = Path(info["entry_path"])
        config_path = rem_cwd / "remotion.config.ts"
        b_dir = ensure_within_root(workspace_root, bundle_dir)

        wall_s = 0.0
        if rebuild or not (b_dir / "index.html").is_file():
            if b_dir.exists():
                shutil.rmtree(b_dir)
            t0 = time.perf_counter()
            cmd = ["node", str(self.cli_js), "bundle", str(entry_path), "--out-dir", str(b_dir), "--log", "warn"]
            if config_path.is_file():
                cmd.extend(["--config", str(config_path)])
            r = run_subprocess_safe(
                cmd,
                cwd=rem_cwd,
                env=self._build_env(),
                timeout_s=min(300.0, project.limits.render_timeout_s),
                policy=policy,
                cancel_token=cancel_token,
            )
            wall_s = time.perf_counter() - t0
            if r.returncode != 0:
                raise TaskExecutionError("deterministic_permanent", f"Remotion bundle failed: {r.stderr.strip()[-400:]}")
        b_hash = _compute_dir_sha256(b_dir)
        self._bundle_dir = b_dir
        self._bundle_hash = b_hash
        self.last_bundle_wall_s = wall_s
        return b_dir, b_hash, wall_s

    def discover_compositions(
        self,
        bundle_dir: Path,
        *,
        cwd: Path,
        policy: PermissionPolicy,
        timeout_s: float = 60.0,
    ) -> list[dict[str, Any]]:
        """Discover available compositions from a built Remotion bundle."""
        r = run_subprocess_safe(
            ["node", str(self.cli_js), "compositions", str(bundle_dir), "--quiet"],
            cwd=cwd,
            env=self._build_env(),
            timeout_s=timeout_s,
            policy=policy,
        )
        if r.returncode != 0:
            raise ValidationError("COMPOSITION_DISCOVERY_FAILED", f"Failed to discover compositions: {r.stderr.strip()[-300:]}")
        comps: list[dict[str, Any]] = []
        for line in r.stdout.splitlines():
            parts = line.strip().split()
            if len(parts) >= 4 and "x" in parts[2]:
                comps.append({"id": parts[0], "fps": parts[1], "dimensions": parts[2], "duration_frames": parts[3]})
        return comps

    def fingerprint_dependencies(self, project: FilmProject, workspace_root: Path, **kwargs: Any) -> dict[str, str]:
        bundle_dir = kwargs.get("bundle_dir") or self._bundle_dir
        if bundle_dir and (Path(bundle_dir) / "index.html").is_file():
            return {"__remotion_bundle__": _compute_dir_sha256(Path(bundle_dir))}
        return {}

    @staticmethod
    def _build_input_props(project: FilmProject) -> dict[str, Any]:
        props = dict(project.extensions.get("remotion_props") or {})
        scene_configs: dict[str, Any] = {}
        for s in project.scenes:
            if s.scene_config:
                scene_configs[s.scene_id] = dict(s.scene_config)
                # Backward-compatible VERNIER prop mapping
                if "variant" in s.scene_config and s.scene_id == "scene_02_rational":
                    props["scene02Variant"] = s.scene_config["variant"]
        if scene_configs and "sceneConfigs" not in props:
            props["sceneConfigs"] = scene_configs
        return props

    def render_frame_range(
        self,
        project: FilmProject,
        unit: RenderUnit,
        out_path: Path,
        *,
        workspace_root: Path,
        policy: PermissionPolicy,
        cancel_token: CancellationToken | None = None,
        crf: int = 16,
        concurrency: int = 2,
    ) -> dict[str, Any]:
        if self._bundle_dir is None or not (self._bundle_dir / "index.html").is_file():
            raise ValidationError("MISSING_REMOTION_BUNDLE", "Call ensure_bundle() before render_frame_range().")

        inc_start, inc_end = half_open_to_remotion_inclusive(unit.frame_start, unit.frame_end)
        comp_id = str(project.extensions.get("remotion_composition_id") or "VernierFilm")
        props = self._build_input_props(project)
        rem_cwd = ensure_within_root(workspace_root, str(project.extensions.get("remotion_cwd") or "."))
        out_p = ensure_within_root(workspace_root, out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        part_p = out_p.with_suffix(".part.mp4")

        cmd = [
            "node", str(self.cli_js), "render", str(self._bundle_dir), comp_id, str(part_p),
            "--frames", f"{inc_start}-{inc_end}",
            "--props", json.dumps(props),
            "--codec", self.codec,
            "--crf", str(crf),
            "--pixel-format", self.pixel_format,
            "--color-space", project.delivery.color_space,
            "--concurrency", str(concurrency),
            "--muted", "--overwrite", "--log", "warn",
        ]
        telemetry: dict[str, Any] = {}
        t0 = time.perf_counter()
        r = run_subprocess_safe(
            cmd,
            cwd=rem_cwd,
            env=self._build_env(),
            timeout_s=project.limits.render_timeout_s,
            policy=policy,
            cleanup_paths=[part_p],
            cancel_token=cancel_token,
            telemetry_out=telemetry,
        )
        wall_s = time.perf_counter() - t0
        if r.returncode != 0:
            raise TaskExecutionError(
                "deterministic_permanent",
                f"Remotion unit '{unit.unit_id}' [{inc_start}-{inc_end}] failed (rc={r.returncode}): {r.stderr.strip()[-400:]}",
            )
        os.replace(part_p, out_p)
        fps_f = project.delivery.fps.num / project.delivery.fps.den
        verified = self.verify_artifact(
            out_p,
            expected_frames=unit.frame_count,
            expected_width=project.delivery.width,
            expected_height=project.delivery.height,
            expected_duration_s=unit.frame_count / fps_f,
        )
        return {
            "adapter": self.name,
            "unit_id": unit.unit_id,
            "half_open_range": [unit.frame_start, unit.frame_end],
            "remotion_inclusive_range": [inc_start, inc_end],
            "is_coalesced": unit.is_coalesced,
            "wall_s": round(wall_s, 3),
            "telemetry": telemetry,
            "artifact": verified,
        }

    def render_batch_stills(
        self,
        project: FilmProject,
        frames: list[int],
        out_dir: Path,
        *,
        workspace_root: Path,
        policy: PermissionPolicy,
        image_format: str = "png",
        cancel_token: CancellationToken | None = None,
    ) -> dict[str, Any]:
        """Batch-render review frames in ONE browser/composition session via @remotion/renderer (Section 8).

        Avoids re-initializing Chromium and Webpack for each still frame.
        """
        if self._bundle_dir is None or not (self._bundle_dir / "index.html").is_file():
            raise ValidationError("MISSING_REMOTION_BUNDLE", "Call ensure_bundle() before render_batch_stills().")
        if not frames:
            raise ValidationError("EMPTY_FRAME_LIST", "render_batch_stills requires at least one frame index.")
        clean_frames = sorted(set(int(f) for f in frames))
        if any(f < 0 for f in clean_frames):
            raise ValidationError("INVALID_FRAME_INDEX", f"Negative frame index in {clean_frames}")

        out_root = ensure_within_root(workspace_root, out_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        comp_id = str(project.extensions.get("remotion_composition_id") or "VernierFilm")
        props = self._build_input_props(project)
        rem_cwd = ensure_within_root(workspace_root, str(project.extensions.get("remotion_cwd") or "."))
        renderer_pkg = self.node_modules / "@remotion" / "renderer"

        telemetry: dict[str, Any] = {}
        t0 = time.perf_counter()
        if renderer_pkg.is_dir():
            # Single-session Node driver using @remotion/renderer selectComposition + openBrowser + renderStill
            job_spec = {
                "serveUrl": str(self._bundle_dir),
                "compositionId": comp_id,
                "inputProps": props,
                "frames": clean_frames,
                "outDir": str(out_root),
                "imageFormat": image_format,
                "rendererPath": str(renderer_pkg),
            }
            driver_js = (
                "const spec = JSON.parse(process.argv[1]);\n"
                "const { selectComposition, renderStill, openBrowser } = require(spec.rendererPath);\n"
                "(async () => {\n"
                "  const browser = await openBrowser('chrome');\n"
                "  try {\n"
                "    const comp = await selectComposition({\n"
                "      serveUrl: spec.serveUrl, id: spec.compositionId, inputProps: spec.inputProps, puppeteerInstance: browser,\n"
                "    });\n"
                "    const outputs = [];\n"
                "    for (const f of spec.frames) {\n"
                "      const outPath = require('path').join(spec.outDir, `frame_${String(f).padStart(5, '0')}.${spec.imageFormat}`);\n"
                "      await renderStill({\n"
                "        composition: comp, serveUrl: spec.serveUrl, output: outPath, frame: f,\n"
                "        inputProps: spec.inputProps, imageFormat: spec.imageFormat, puppeteerInstance: browser,\n"
                "      });\n"
                "      outputs.push({ frame: f, path: outPath });\n"
                "    }\n"
                "    process.stdout.write(JSON.stringify({ ok: true, mode: 'single_browser_session', outputs }) + '\\n');\n"
                "  } finally {\n"
                "    await browser.close({ silent: true });\n"
                "  }\n"
                "})().catch((err) => { console.error(err); process.exit(1); });\n"
            )
            r = run_subprocess_safe(
                ["node", "-e", driver_js, json.dumps(job_spec)],
                cwd=rem_cwd,
                env=self._build_env(),
                timeout_s=min(300.0, project.limits.render_timeout_s),
                policy=policy,
                cancel_token=cancel_token,
                telemetry_out=telemetry,
            )
            wall_s = time.perf_counter() - t0
            if r.returncode != 0:
                raise TaskExecutionError("deterministic_permanent", f"Batch still render failed: {r.stderr.strip()[-400:]}")
            parsed = json.loads(r.stdout.strip().splitlines()[-1])
            return {
                "ok": True,
                "mode": parsed["mode"],
                "browser_sessions": 1,
                "frames_rendered": len(clean_frames),
                "wall_s": round(wall_s, 3),
                "telemetry": telemetry,
                "outputs": parsed["outputs"],
            }

        # Fallback: CLI per frame when @remotion/renderer is absent
        outputs: list[dict[str, Any]] = []
        for f in clean_frames:
            out_p = out_root / f"frame_{f:05d}.{image_format}"
            r = run_subprocess_safe(
                [
                    "node", str(self.cli_js), "still", str(self._bundle_dir), comp_id, str(out_p),
                    f"--frame={f}", "--props", json.dumps(props), "--image-format", image_format, "--quiet",
                ],
                cwd=rem_cwd,
                env=self._build_env(),
                timeout_s=min(120.0, project.limits.render_timeout_s),
                policy=policy,
                cancel_token=cancel_token,
                telemetry_out=telemetry,
            )
            if r.returncode != 0:
                raise TaskExecutionError("deterministic_permanent", f"Still render frame {f} failed: {r.stderr.strip()[-300:]}")
            outputs.append({"frame": f, "path": str(out_p)})
        return {
            "ok": True,
            "mode": "cli_fallback_per_frame",
            "browser_sessions": len(clean_frames),
            "frames_rendered": len(clean_frames),
            "wall_s": round(time.perf_counter() - t0, 3),
            "telemetry": telemetry,
            "outputs": outputs,
        }

    def verify_artifact(
        self,
        output_path: Path,
        *,
        expected_frames: int,
        expected_width: int,
        expected_height: int,
        expected_duration_s: float | None = None,
    ) -> dict[str, Any]:
        return verify_rendered_video_artifact(
            output_path,
            ffprobe=self.ffprobe,
            expected_frames=expected_frames,
            expected_width=expected_width,
            expected_height=expected_height,
            expected_duration_s=expected_duration_s,
        )
