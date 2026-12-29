"""Exercise the Linux runner's isolation boundary without a GPU or game."""

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "ulan"))
import ulan


class TestRunner(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "v190"
        self.out = self.root / "runs"
        self.out.mkdir()
        for name in ("save", "cache", "extracted"):
            (self.data / name).mkdir(parents=True)
            (self.data / name / "sample").write_bytes(b"original")
        (self.data / "botwrecompandroid.ini").write_text("volume = 0.1\n")
        self.opts = argparse.Namespace(
            data=self.data,
            extracted=self.data / "extracted",
            binary="fake",
            cold=False,
            workers=4,
            icd="fake.json",
            window=17,
            systemd=False,
        )

    def test_isolation(self):
        try:
            (self.root / "probe").symlink_to(self.data, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows account cannot create directory symlinks")
            raise

        def fake_game(cmd, **kwargs):
            env = json.loads(cmd[-1])
            private = Path(env["LARECOMP_DATA_ROOT"])
            self.assertEqual(private.parent, kwargs["cwd"])
            self.assertEqual(private.parent.parent, self.out)
            self.assertEqual((private / "extracted").resolve(), self.opts.extracted)
            self.assertEqual(env["LARECOMP_NO_USER_INPUT"], "1")
            self.assertEqual(Path(env["LARECOMP_SAVE_DIR"]), private / "save")
            self.assertEqual(Path(env["LARECOMP_SETTINGS"]).parent, private)
            (private / "save/sample").write_bytes(b"changed")
            (private / "cache/sample").write_bytes(b"changed")
            Path(env["LARECOMP_SETTINGS"]).write_text("new")
            scene = Path(env["LARECOMP_BENCHMARK"])
            self.assertIn("yaw = 105\npitch = -9", scene.read_text())
            out = Path(str(scene) + ".out")
            out.mkdir()
            result = dict(status="ok", scene="plateau-heavy", frames=2, fps=10)
            (out / "report.json").write_text(json.dumps(dict(status="done", results=[result])))
            (out / "frames.csv").write_text(
                "scene,window,period_ms\nplateau-heavy,1,80\nplateau-heavy,1,120\n"
            )

        original = ulan.inputs(self.data, False)
        base = dict(original, pos=[0, 0, 0], time=165, weather=0, warmup_s=5, window_s=17, overrides={})
        with patch.object(ulan.sp, "run", side_effect=fake_game):
            for _ in range(2):
                ulan.run_one(self.opts, base, self.out, "plateau-heavy")
        self.assertEqual(len(list(self.out.iterdir())), 2)
        self.assertEqual(ulan.inputs(self.data, False), original)

    def test_daily_meta_requires_sync(self):
        args = ["bench", "--village-walk", "--data", str(self.data), "--out", str(self.out), "--daily-meta"]
        with self.assertRaisesRegex(ValueError, "requires --sync-shaders"):
            ulan.main(args)
        with patch("sys.stderr"), self.assertRaises(SystemExit) as error:
            ulan.main(args + ["--sync-shaders", "--shader-meta"])
        self.assertEqual(error.exception.code, 2)

    def test_scene_failure_reports_reason(self):
        out = self.out / "test.scene.out"
        out.mkdir()
        result = dict(status="harness_error", scene="center", step="position")
        for field in ("reason", "error"):
            failed = {**result, field: "outside requested site"}
            (out / "report.json").write_text(json.dumps(dict(status="done", results=[failed])))
            with self.assertRaisesRegex(ValueError, "position outside requested site"):
                ulan.validate(self.out, "center")
        result.update(status="ok", scene="plateau")
        (out / "report.json").write_text(json.dumps(dict(status="done", results=[result])))
        with self.assertRaisesRegex(ValueError, "expected scene center, got plateau"):
            ulan.validate(self.out, "center")

    def test_walk_requires_evidence(self):
        out = self.out / "test.scene.out"
        out.mkdir()
        result = dict(status="ok", scene=ulan.WALK, frames=1, fps=18)
        (out / "frames.csv").write_text(f"scene,window,period_ms\n{ulan.WALK},1,55.5\n")
        for fields in ({}, dict(route=ulan.WALK, moved=0), dict(route=ulan.WALK, moved=100)):
            (out / "report.json").write_text(json.dumps(dict(status="done", results=[{**result, **fields}])))
            with self.assertRaisesRegex(ValueError, "route evidence"):
                ulan.validate(self.out, ulan.WALK, ulan.WALK)
        result.update(route=ulan.WALK, moved=20)
        (out / "report.json").write_text(json.dumps(dict(status="done", results=[result])))
        ulan.validate(self.out, ulan.WALK, ulan.WALK)
        with self.assertRaisesRegex(ValueError, "route evidence"):
            ulan.validate(self.out, ulan.WALK)

    def test_symlink_refused(self):
        try:
            (self.data / "save/link").symlink_to(self.data / "cache/sample")
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(ValueError):
            ulan.inputs(self.data, False)

    def test_cold_ignores_cache_changes(self):
        cold = ulan.inputs(self.data, True)
        warm = ulan.inputs(self.data, False)
        (self.data / "cache/sample").write_bytes(b"changed")
        self.assertEqual(ulan.inputs(self.data, True), cold)
        self.assertNotEqual(ulan.inputs(self.data, False), warm)

    def test_custom_scene(self):
        path = self.root / "scene.json"
        profile = dict(scene="cliff", pos=[-1038, 251, 1815], time=165, weather=0, yaw=105, pitch=-9)
        path.write_text(json.dumps(profile))
        self.assertEqual(ulan.load_scene(path), profile)
        for edit in (
            dict(scene="../unsafe"),
            dict(pos=[1, 2]),
            dict(time=float("nan")),
            dict(weather=9),
            dict(pitch=91),
            dict(extra=True),
        ):
            path.write_text(json.dumps(dict(profile, **edit)))
            with self.assertRaises(ValueError):
                ulan.load_scene(path)
