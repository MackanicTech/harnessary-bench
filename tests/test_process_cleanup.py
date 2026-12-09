"""Regression: an exited cell leader must not leave checkpoint writers alive."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runner"))
from benchmark_suite import terminate_tree


@unittest.skipUnless(os.name == "posix", "POSIX process-group behavior")
class ProcessCleanupTests(unittest.TestCase):
    def test_terminated_leader_does_not_leave_sigterm_ignoring_grandchild(self):
        self._scenario(exit_leader=False)

    def test_already_exited_leader_does_not_skip_remaining_group(self):
        self._scenario(exit_leader=True)

    def _scenario(self, exit_leader):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "writes"
            child = "import os,signal,sys,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);signal.signal(signal.SIGINT,signal.SIG_IGN);p=sys.argv[1]\nwhile True:\n with open(p,'ab',buffering=0) as f:f.write(b'x')\n time.sleep(.01)\n"
            parent = "import subprocess,sys,time\np=subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]])\n" + ("time.sleep(.15)\n" if exit_leader else "time.sleep(60)\n")
            process = subprocess.Popen([sys.executable, "-c", parent, child, str(path)], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 3
                while (not path.exists() or path.stat().st_size < 3) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(path.exists(), "Fixture worker never started")
                if exit_leader:
                    process.wait(timeout=3)
                terminate_tree(process)
                self.assertIsNotNone(process.returncode)
                # Bytes would keep arriving if only the leader was terminated.
                time.sleep(.06)
                size = path.stat().st_size
                time.sleep(.1)
                self.assertEqual(path.stat().st_size, size, "A descendant kept writing after pause/stop cleanup")
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=3)

    def test_python_finally_runs_before_forceful_group_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready"
            done = Path(directory) / "cleanup"
            program = "import pathlib,sys,time\np=pathlib.Path(sys.argv[1]);p.write_text('ready')\ntry:\n time.sleep(60)\nfinally:\n pathlib.Path(sys.argv[2]).write_text('cleaned')\n"
            process = subprocess.Popen([sys.executable, "-c", program, str(ready), str(done)], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 3
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(ready.exists())
                terminate_tree(process)
                self.assertEqual(done.read_text(), "cleaned")
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=3)


if __name__ == "__main__":
    unittest.main()
