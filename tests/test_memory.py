"""Offline checks for memory-only failure handling and device selection."""
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runner"))
import bench_memory as memory


class SamplingTests(unittest.TestCase):
    def test_nvidia_only_accepts_one_numeric_process_observation(self):
        for rows in ["", "1234, N/A", "1234, 1024\n1234, 512", "123, 800"]:
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, rows)):
                with self.assertRaises(ValueError):
                    memory.gpu_bytes(1234)
        result = subprocess.CompletedProcess([], 0, "99, 4096\n1234, 512\n")
        with patch.object(subprocess, "run", return_value=result):
            self.assertEqual(memory.gpu_bytes(1234), 512 * 1048576)

    def test_boundaries_round_up_and_nonzero_exit_cannot_publish(self):
        values = iter([1048577, 1024])
        self.assertEqual(memory.observe(lambda: next(values, 1024), lambda: 0)["peakMiB"], 2)
        with self.assertRaises(ValueError):
            memory.observe(lambda: 0, lambda: 0)
        with self.assertRaises(ValueError):
            memory.observe(lambda: 1048576, lambda: 1)

    def test_missing_process_before_finish_fails_closed(self):
        def gone():
            if gone.read:
                raise ProcessLookupError()
            gone.read = True
            return 10
        gone.read = False
        with self.assertRaises((ProcessLookupError, ValueError)):
            memory.observe(gone, lambda: 0)


if __name__ == "__main__":
    unittest.main()
