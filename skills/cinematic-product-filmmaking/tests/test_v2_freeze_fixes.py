"""Final technical freeze regression suite: F-030 streaming subprocess, F-031 CI safety, F-032 VO guards."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills.media_utils import inspect_video_timing_vfr
from video_skills.security import SubprocessCancelledError, open_streaming_subprocess
from video_skills.temporal_qa import analyze_video_flashes_streaming


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=10,
        )
        return str(pid) in (r.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class _CancelFlag:
    def __init__(self) -> None:
        self.is_cancelled = False


class TestF030StreamingSubprocess(unittest.TestCase):
    def test_stall_zero_bytes_hits_wall_clock_deadline(self) -> None:
        t0 = time.monotonic()
        with open_streaming_subprocess(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            timeout_s=0.6,
        ) as sess:
            chunks = list(sess.iter_chunks())
            res = sess.finish()
        elapsed = time.monotonic() - t0
        self.assertEqual(chunks, [])
        self.assertEqual(res.status, "timed_out")
        self.assertTrue(res.timed_out)
        self.assertIn("deadline", res.incomplete_reason or "")
        self.assertLess(elapsed, 6.0)

    def test_close_stdout_then_hang_still_hits_deadline(self) -> None:
        code = "import sys, time; sys.stdout.close(); time.sleep(30)"
        t0 = time.monotonic()
        with open_streaming_subprocess([sys.executable, "-c", code], timeout_s=0.7) as sess:
            list(sess.iter_chunks())
            res = sess.finish()
        self.assertEqual(res.status, "timed_out")
        self.assertLess(time.monotonic() - t0, 6.0)

    def test_stderr_saturation_drains_concurrently_without_deadlock(self) -> None:
        code = (
            "import sys\n"
            "payload = b'E' * 65536\n"
            "for _ in range(20):\n"
            "    sys.stderr.buffer.write(payload)\n"
            "sys.stderr.buffer.flush()\n"
            "sys.stdout.buffer.write(b'ok-line\\n')\n"
            "sys.stdout.buffer.flush()\n"
        )
        with open_streaming_subprocess(
            [sys.executable, "-c", code],
            timeout_s=10.0,
            max_stderr_bytes=32768,
        ) as sess:
            lines = list(sess.iter_lines())
            res = sess.finish()
        self.assertEqual(res.status, "completed")
        self.assertEqual(lines, ["ok-line"])
        self.assertTrue(res.stderr_truncated)
        self.assertGreaterEqual(res.stderr_bytes_seen, 20 * 65536)
        self.assertLessEqual(len(res.stderr_excerpt.encode("utf-8")), 32768)

    def test_stdout_output_limit_exceeded_terminates_cleanly(self) -> None:
        code = (
            "import sys\n"
            "chunk = b'X' * 65536\n"
            "while True:\n"
            "    sys.stdout.buffer.write(chunk)\n"
            "    sys.stdout.buffer.flush()\n"
        )
        with open_streaming_subprocess(
            [sys.executable, "-c", code],
            timeout_s=10.0,
            max_stdout_bytes=128 * 1024,
        ) as sess:
            for _ in sess.iter_chunks():
                pass
            res = sess.finish()
        self.assertEqual(res.status, "output_limit_exceeded")
        self.assertTrue(res.output_limit_exceeded)

    def test_unexpected_nonzero_exit_reports_failed(self) -> None:
        code = "import sys; sys.stderr.write('boom-detail\\n'); sys.exit(7)"
        with open_streaming_subprocess([sys.executable, "-c", code], timeout_s=5.0) as sess:
            list(sess.iter_chunks())
            res = sess.finish()
        self.assertEqual(res.status, "failed")
        self.assertEqual(res.returncode, 7)
        self.assertIn("boom-detail", res.stderr_excerpt)

    def test_descendant_process_tree_terminated_on_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "child.pid"
            code = (
                "import pathlib, subprocess, sys, time\n"
                f"pf = pathlib.Path({str(pid_file)!r})\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "pf.write_text(str(child.pid), encoding='utf-8')\n"
                "time.sleep(60)\n"
            )
            with open_streaming_subprocess([sys.executable, "-c", code], timeout_s=1.0) as sess:
                list(sess.iter_chunks())
                res = sess.finish()
            self.assertEqual(res.status, "timed_out")
            # Wait briefly for OS process-table reaping after taskkill / killpg
            child_pid = int(pid_file.read_text(encoding="utf-8").strip())
            deadline = time.monotonic() + 4.0
            alive = True
            while time.monotonic() < deadline:
                alive = _pid_alive(child_pid)
                if not alive:
                    break
                time.sleep(0.1)
            self.assertFalse(alive, f"Descendant PID {child_pid} survived process-tree termination")

    def test_cancellation_stops_active_stream(self) -> None:
        flag = _CancelFlag()

        def _cancel_soon() -> None:
            time.sleep(0.35)
            flag.is_cancelled = True

        t = threading.Thread(target=_cancel_soon, daemon=True)
        t.start()
        with open_streaming_subprocess(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            timeout_s=15.0,
            cancel_token=flag,
        ) as sess:
            list(sess.iter_chunks())
            res = sess.finish()
        t.join(timeout=2.0)
        self.assertEqual(res.status, "cancelled")
        self.assertTrue(res.cancelled)

    def test_inspect_video_timing_vfr_and_flash_decoder_handle_stalled_tools(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            fake_vid = td / "dummy.mp4"
            fake_vid.write_bytes(b"0" * 64)

            # Fake ffprobe wrapper script (valid JSON for metadata/frames, hangs for packet=pts_time!)
            probe_py = td / "fake_probe.py"
            probe_py.write_text(
                "import json, sys, time\n"
                "args = ' '.join(sys.argv[1:])\n"
                "if 'packet=pts_time' in args:\n"
                "    time.sleep(30)\n"
                "elif 'best_effort_timestamp_time' in args:\n"
                "    print(json.dumps({'frames': [{'best_effort_timestamp_time': str(i/30.0)} for i in range(6)]}))\n"
                "elif 'color_primaries' in args:\n"
                "    print(json.dumps({'streams': [{'color_primaries': 'bt709', 'color_transfer': 'bt709', 'color_space': 'bt709', 'pix_fmt': 'yuv420p'}]}))\n"
                "else:\n"
                "    print(json.dumps({'streams': [{'codec_type': 'video', 'r_frame_rate': '30/1', 'avg_frame_rate': '30/1', 'time_base': '1/30', 'duration': '0.2'}], 'format': {'format_name': 'mp4', 'duration': '0.2'}}))\n",
                encoding="utf-8",
            )
            ff_stall_py = td / "fake_ffmpeg_stall.py"
            ff_stall_py.write_text("import time; time.sleep(30)\n", encoding="utf-8")

            if os.name == "nt":
                probe_cmd = td / "fake_probe.cmd"
                probe_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{probe_py}" %*\r\n', encoding="utf-8")
                ff_cmd = td / "fake_ffmpeg.cmd"
                ff_cmd.write_text(f'@echo off\r\n"{sys.executable}" "{ff_stall_py}" %*\r\n', encoding="utf-8")
            else:
                probe_cmd = td / "fake_probe.sh"
                probe_cmd.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{probe_py}" "$@"\n', encoding="utf-8")
                probe_cmd.chmod(0o755)
                ff_cmd = td / "fake_ffmpeg.sh"
                ff_cmd.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ff_stall_py}" "$@"\n', encoding="utf-8")
                ff_cmd.chmod(0o755)

            # Decouple fast metadata/frame-PTS probe timeout (5.0s for container spawn jitter on Linux)
            # from the stalled packet/decode stream timeout (0.8s) under test.
            info = inspect_video_timing_vfr(fake_vid, ffprobe=str(probe_cmd), metadata_timeout_s=5.0, timeout_s=0.8)
            self.assertFalse(info["packet_inspection_complete"])
            self.assertEqual(info["packet_probe_status"], "timed_out")
            self.assertIsNone(info["packet_count"])
            self.assertIn("timed_out", info["frame_count_note"])

            flash = analyze_video_flashes_streaming(
                fake_vid, ffmpeg=str(ff_cmd), ffprobe=str(probe_cmd), probe_timeout_s=5.0, timeout_s=0.8
            )
            self.assertEqual(flash["status"], "INCONCLUSIVE")
            self.assertEqual(flash["reason"], "ffmpeg_decode_timeout")

            # Verify initial metadata probe timeout and cancellation propagate honestly (never masked!)
            with self.assertRaises(TimeoutError):
                inspect_video_timing_vfr(fake_vid, ffprobe=str(ff_cmd), metadata_timeout_s=0.5, timeout_s=5.0)

            pre_cancelled = _CancelFlag()
            pre_cancelled.is_cancelled = True
            with self.assertRaises(SubprocessCancelledError):
                inspect_video_timing_vfr(
                    fake_vid, ffprobe=str(probe_cmd), metadata_timeout_s=5.0, timeout_s=5.0, cancel_token=pre_cancelled
                )


class TestF031AndF032FreezeGuards(unittest.TestCase):
    def test_ci_workflow_has_no_shell_interpolation_and_validates_refs(self) -> None:
        wf = (REPO_ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        self.assertIn("contents: read", wf)
        self.assertIn("feat/v2-foundation", wf)
        self.assertIn("release/**", wf)
        self.assertRegex(wf, r"timeout-minutes:\s*(1[5-9]|2[0-9]|30)\b")
        self.assertIn("timeout-minutes: 10", wf)
        # Ensure zero `${{ github.event.inputs.* }}` inside any `run:` script block
        in_run = False
        run_indent = 0
        for ln in wf.splitlines():
            m = re.match(r"^(\s*)run:\s*\|", ln)
            if m:
                in_run = True
                run_indent = len(m.group(1))
                continue
            if in_run:
                if ln.strip() and (len(ln) - len(ln.lstrip())) <= run_indent:
                    in_run = False
                elif "${{" in ln:
                    self.fail(f"Unsafe direct expression interpolation inside shell run block: {ln}")
        self.assertIn("INPUT_TARGET_REF: ${{ github.event.inputs.target_ref }}", wf)
        self.assertIn("ACTUAL_SHA", wf)

    def test_normalize_vo_decouples_rubberband_and_has_test_deadlines(self) -> None:
        vo_src = (SKILL_ROOT / "scripts" / "normalize_vo.py").read_text(encoding="utf-8")
        self.assertIn("pre_stretched.wav", vo_src)
        self.assertIn('"-filter_threads", "1"', vo_src)
        reg_src = (SKILL_ROOT / "tests" / "test_scripts_regression.py").read_text(encoding="utf-8")
        self.assertIn('"--timeout", "30"', reg_src)
        self.assertIn("timeout=45", reg_src)


if __name__ == "__main__":
    unittest.main()
