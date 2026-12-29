import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "ulan"))
import results


class TestResults(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def sample(self, name, periods=(50, 100), meta=True, status="ok", count=None, **extra):
        d = self.root / name
        out = d / "test.scene.out"
        out.mkdir(parents=True)
        if meta:
            conf = dict.fromkeys(results.REQUIRED, "abc")
            conf.update(scene="heavy", yaw=105, pitch=-9)
            conf.update(extra)
            (d / "run.json").write_text(json.dumps(conf))
        (out / "report.json").write_text('{"status":"done"}')
        (out / "report.csv").write_text(
            "scene,repeat,status,frames,skipped_draws,shader_compiles\n"
            f"plateau,0,{status},{count or len(periods)},2,1\n"
        )
        (out / "frames.csv").write_text(
            "scene,repeat,frame,window,period_ms,gpu_ms,gpu_wait_ns\n"
            "plateau,0,0,0,1000,1,1\n"
            + "".join(f"plateau,0,{i},1,{ms},-1,12000000\n" for i, ms in enumerate(periods, 1))
        )
        return d

    def cli(self, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = results.main(list(map(str, args)))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_weighted_windows_and_scene_groups(self):
        self.sample("a", (100,))
        self.sample("b", (50, 50, 200))
        self.sample("c", scene="low", yaw=155)
        stats, _ = results.collect([self.root])
        self.assertEqual(set(stats), {"heavy", "low"})
        heavy = stats["heavy"]
        self.assertEqual(heavy["fps"], 10)
        self.assertEqual(heavy["over_100ms_pct"], 25)
        self.assertEqual(heavy["skipped_draws"], 4)
        self.assertIsNone(heavy["skipped_building"])
        self.assertEqual(heavy["gpu_wait_ms"], 12)
        self.assertIsNone(heavy["gpu_ms"])

    def test_compile_skips_are_separate_from_total_skips(self):
        for name, skips in (("shadow", 0), ("building", 1)):
            path = self.sample(name) / "test.scene.out" / "report.csv"
            path.write_text(
                "scene,repeat,status,frames,skipped_draws,skipped_building,shader_compiles\n"
                f"plateau,0,ok,2,2,{skips},3\n"
            )
        heavy = results.collect([self.root])[0]["heavy"]
        self.assertEqual(heavy["skipped_draws"], 4)
        self.assertEqual(heavy["skipped_building"], 1)
        self.assertEqual(heavy["shader_compiles"], 6)
        self.sample("historical")
        self.assertIsNone(results.collect([self.root])[0]["heavy"]["skipped_building"])

    def test_nearest_rank_and_low(self):
        d = self.sample("a", range(1, 202))
        stats = results.collect([d / "test.scene.out"])[0]["heavy"]
        self.assertEqual(stats["p95_ms"], 191)
        self.assertEqual(stats["p99_ms"], 199)
        self.assertEqual(stats["low_1pct_fps"], 5)
        self.assertAlmostEqual(stats["low_01pct_fps"], 1000 / 201)

    def test_compare(self):
        a = self.sample("a", (100,), binary="A")
        b = self.sample("b", (50,), binary="B")
        code, stdout, stderr = self.cli("compare", a, b)
        self.assertEqual(code, 0)
        self.assertIn("fps_change=+100.00%", stdout)
        self.assertIn("skipped draws", stderr)
        for field in results.REQUIRED:
            other = self.sample(field, **{field: "different"})
            self.assertEqual(self.cli("compare", a, other)[0], 2, field)

    def test_keep_experiments_separate(self):
        a = self.sample("a", overrides={})
        b = self.sample("b", overrides={"LARECOMP_ULAN_TILE": "off"})
        self.assertEqual(self.cli("compare", a, b)[0], 0)
        self.assertEqual(self.cli("stats", a, b)[0], 2)
        self.assertEqual(self.cli("stats", self.sample("c", workers=4))[0], 0)
        (b / "run.json").write_text('{"status":"failed"}')
        self.assertEqual(self.cli("stats", b)[0], 2)

    def test_report_percentile(self):
        d = self.sample("a", range(1, 215))
        stats = results.collect([d])[0]["heavy"]
        self.assertEqual(stats["p99_ms"], 211)
        self.assertEqual(stats["p99_nearest_rank_ms"], 212)

    def test_historical_stats_only(self):
        d = self.sample("a", meta=False)
        code, stdout, stderr = self.cli("stats", d)
        self.assertEqual(code, 0)
        self.assertIn("plateau", stdout)
        self.assertIn("missing metadata", stderr)
        self.assertEqual(self.cli("compare", d, d)[0], 2)

    def test_bad_windows(self):
        for args in (
            {"count": 8},
            {"status": "failed"},
            {"periods": (float("nan"),)},
            {"periods": (0,)},
            {"periods": (-1,)},
        ):
            d = self.sample(str(len(list(self.root.iterdir()))), **args)
            self.assertEqual(self.cli("stats", d)[0], 2, args)
        d = self.sample("good")
        self.assertEqual(self.cli("stats", d, d)[0], 2)
        (d / "test.scene.out" / "report.json").write_text('{"status":"running"}')
        self.assertEqual(self.cli("stats", d)[0], 2)
