import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/ulan"))
import gpu


class TestGpu(unittest.TestCase):
    def test_mrt_markers(self):
        with tempfile.TemporaryDirectory() as name:
            run = Path(name)
            (run / "v190").mkdir()
            (run / "test.scene.out").mkdir()
            (run / "test.scene.out/frames.csv").write_text("frame,window,period_ms\n0,0,10\n1,1,20\n2,1,20\n")
            log = run / "v190/botwrecomp.log"
            main = "[gpu-frame] 5 10000000\n[gpu-frame] 6 20000000\n[gpu-frame] 7 20000000\n[gpu-ticks] 6 8 100008\n[gpu-ticks] 7 100009 100020\n"
            sample = "[gpu-mrt] 6 3609 2000000 10 1010 51010\n"
            log.write_text(main + sample)
            result = gpu.analyze(run, 40, mrt=True)
            self.assertEqual(result["mrt_samples"], 1)
            self.assertEqual(result["mrt_entry_marker_ms"], 0.04)
            self.assertEqual(result["mrt_pass_ms"], 2)
            self.assertEqual(result["mrt_record_ms"], 2)
            self.assertIn("1,6,3609,", (run / "mrt.csv").read_text())
            for bad in (
                "",
                sample * 2,
                sample.replace(" 10 ", " 7 "),
                sample.replace("51010", "11"),
                sample.replace("51010", "100009"),
            ):
                log.write_text(main + bad)
                with self.assertRaises(ValueError):
                    gpu.analyze(run, 40, mrt=True)

    def test_overlap_and_gap(self):
        marks = [(4, 0), (7, 0)]
        ticks = {5: (1, 6), 6: (3, 5), 7: (9, 12)}
        self.assertEqual(gpu.intervals(1, marks, ticks, 0.5), (3, 5.5, 4))
        for bad in (None, (10, 9), (0, 0)):
            broken = ticks.copy()
            if bad is None:
                del broken[6]
            else:
                broken[6] = bad
            with self.assertRaises(ValueError):
                gpu.intervals(1, marks, broken, 1)

    def test_delayed_trace(self):
        with tempfile.TemporaryDirectory() as name:
            run = Path(name)
            (run / "v190").mkdir()
            (run / "test.scene.out").mkdir()
            data = run / "test.scene.out/frames.csv"
            data.write_text("frame,window,period_ms\n0,0,10\n1,1,20\n")
            log = run / "v190/botwrecomp.log"
            text = "[gpu-frame] 5 10000000\n[gpu-frame] 6 20000000\n[gpu-ticks] 6 8 100008\n"
            log.write_text(text)
            self.assertEqual(gpu.analyze(run, 40)["main_span_ms"], 4)
            for period in (0, -1, float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    gpu.analyze(run, period)
            for bad in (text.replace("20000000", "21000000"), text + "[gpu-ticks] 6 8 19\n", ""):
                log.write_text(bad)
                with self.assertRaises(ValueError):
                    gpu.analyze(run, 40)
            log.write_text(text)
            for rows in ("1,1,nan\n", "1,1,20\n1,1,20\n", "2,1,20\n"):
                data.write_text("frame,window,period_ms\n0,0,10\n" + rows)
                with self.assertRaises(ValueError):
                    gpu.analyze(run, 40)
