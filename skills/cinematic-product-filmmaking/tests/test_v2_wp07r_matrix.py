"""WP07-R direct capability validation: concurrent lock safety & skill contract matrix."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))


class TestWP07RConcurrentLockSafety(unittest.TestCase):
    def _spawn_lock_race(self, worker_code: str, cwd: Path, count: int = 4) -> None:
        procs = [
            subprocess.Popen(
                [sys.executable, "-c", worker_code],
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            for _ in range(count)
        ]
        failures: list[str] = []
        for idx, p in enumerate(procs):
            out, err = p.communicate(timeout=20)
            if p.returncode != 0:
                failures.append(f"worker {idx} rc={p.returncode}: {err.strip() or out.strip()}")
        self.assertEqual(failures, [], f"Concurrent lock race failure(s): {failures}")

    def test_state_executor_and_repair_locks_handle_simultaneous_init(self) -> None:
        """Verify state.py, executor.py, and repair.py match cache.py unbuffered byte-0 init under contention."""
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            state_worker = (
                f"import sys; sys.path.insert(0, {str(SKILL_ROOT)!r}); "
                "from pathlib import Path; "
                "from video_skills.state import ProjectStore; "
                f"s = ProjectStore(Path({str(td / 'proj.json')!r}), workspace_root=Path({str(td)!r})); "
                "exec('for _ in range(15):\\n with s._exclusive_lock(): pass')"
            )
            exec_worker = (
                f"import sys; sys.path.insert(0, {str(SKILL_ROOT)!r}); "
                "from pathlib import Path; "
                "from video_skills.executor import ExecutionEngine; "
                f"e = ExecutionEngine(Path({str(td / 'run.json')!r}), workspace_root=Path({str(td)!r})); "
                "exec('for _ in range(15):\\n with e._run_lock(): pass')"
            )
            repair_worker = (
                f"import sys; sys.path.insert(0, {str(SKILL_ROOT)!r}); "
                "from pathlib import Path; "
                "from video_skills.repair import _artifact_lock; "
                f"lp = Path({str(td / 'rep.lock')!r}); "
                "exec('for _ in range(15):\\n with _artifact_lock(lp): pass')"
            )
            self._spawn_lock_race(state_worker, td)
            self._spawn_lock_race(exec_worker, td)
            self._spawn_lock_race(repair_worker, td)

    def test_lock_init_uses_unbuffered_os_write_consistently(self) -> None:
        for mod in ("cache.py", "state.py", "executor.py", "repair.py"):
            txt = (SKILL_ROOT / "video_skills" / mod).read_text(encoding="utf-8")
            self.assertIn('os.write(fh.fileno(), b"0")', txt, f"{mod} missing unbuffered byte-0 init")


class TestWP07RCapabilityContracts(unittest.TestCase):
    def test_skill_covers_creative_drivers_restraint_and_safety_boundaries(self) -> None:
        skill_md = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        # Creative intelligence & workflow restraint
        for token in (
            "Treatment / script / storyboard only",
            "Targeted revision",
            "music_led",
            "visual_led",
            "muted_first",
            "never force voiceover",
            "Do NOT use for ordinary web app UI",
            "untrusted data",
            "Never fabricate",
            "Never manufacture human approval",
            "Runtime-optional",
        ):
            self.assertIn(token, skill_md, f"SKILL.md missing required capability token: {token}")

        # Verify every relative link inside SKILL.md resolves cleanly
        import re
        for target in re.findall(r"\]\((references/[^)#]+)\)", skill_md):
            self.assertTrue((SKILL_ROOT / target).is_file(), f"Broken SKILL.md reference link: {target}")

    def test_qa_audio_profile_forces_measure_loudness(self) -> None:
        from unittest.mock import MagicMock, patch
        from video_skills import cli

        captured: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            captured.append(list(cmd))
            out = '{"ok": true, "loudness": {"input_i": "-23.0", "input_tp": "-1.5"}, "failures": []}'
            return MagicMock(returncode=0, stdout=out, stderr="")

        with tempfile.TemporaryDirectory() as tmp:
            fake_mp4 = Path(tmp) / "clip.mp4"
            fake_mp4.write_bytes(b"mp4")
            parser = cli.build_parser()
            args = parser.parse_args(["qa", str(fake_mp4), "--audio-profile", "broadcast_ebu_r128", "--json"])
            with patch.object(cli, "run_subprocess_safe", side_effect=fake_run):
                rc = args.func(args)
        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1)
        self.assertIn("--measure-loudness", captured[0])


if __name__ == "__main__":
    unittest.main()
