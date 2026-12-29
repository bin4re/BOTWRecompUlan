#!/usr/bin/env python3
"""Linux development tools. Run from a source checkout, without root."""

import argparse
import csv
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCENES = {"plateau-heavy": (105, -9), "plateau-light": (155, -7), "plateau-view": (0, 0)}
WALK = "village-walk-v1"


def load_scene(path):
    profile = json.loads(path.read_text(encoding="utf-8"))
    fields = {"scene", "pos", "time", "weather", "yaw", "pitch"}
    if not isinstance(profile, dict) or set(profile) != fields:
        raise ValueError(f"expected these scene keys: {sorted(fields)}")
    name = profile["scene"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,31}", name):
        raise ValueError("invalid scene name")
    pos = profile["pos"]
    if not isinstance(pos, list) or len(pos) != 3:
        raise ValueError("expected three coordinates")
    numbers = [*pos, profile["yaw"], profile["pitch"], profile["time"]]
    if any(type(n) not in (int, float) or not -1e6 <= n <= 1e6 or not math.isfinite(n) for n in numbers):
        raise ValueError("invalid scene coordinate, time or angle")
    if not 0 <= profile["time"] < 360 or abs(profile["yaw"]) > 360 or abs(profile["pitch"]) > 90:
        raise ValueError("invalid time or camera angle")
    if type(profile["weather"]) is not int or profile["weather"] not in range(9):
        raise ValueError("expected integer weather 0..8")
    return profile


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def tree_hash(folder):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError(f"expected real directory: {folder}")
    h = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"unsafe entry: {path}")
        if path.is_file():
            h.update(os.fsencode(path.relative_to(folder)) + b"\0" + digest(path).encode())
    return h.hexdigest()


def inputs(data, cold):
    settings = data / "botwrecompandroid.ini"
    if settings.is_symlink() or not settings.is_file():
        raise ValueError(f"expected settings file: {settings}")
    return dict(
        settings_sha256=digest(settings),
        save_sha256=tree_hash(data / "save"),
        cache_sha256="cold" if cold else tree_hash(data / "cache"),
    )


def scene_text(meta):
    pos = " ".join(map(str, meta["pos"]))
    return (
        f"format = 1\nrepeats = 1\nwarmup_s = {meta['warmup_s']}\ncalm_s = 3\n"
        f"warmup_max_s = 15\nwindow_s = {meta['window_s']}\n[scene]\n"
        f"name = {meta['scene']}\npos = {pos}\ntime = {meta['time']}\nweather = {meta['weather']}\n"
        f"yaw = {meta['yaw']}\npitch = {meta['pitch']}\n"
    )


def git(*args):
    if shutil.which("git"):
        p = sp.run(["git", "-C", ROOT, *args], capture_output=True, text=True)
        if not p.returncode:
            return p.stdout.strip()
    return "unknown"


def driver_path(icd):
    lib = Path(json.loads(icd.read_text())["ICD"]["library_path"])
    return (icd.parent / lib).resolve(strict=True)


def doctor(a):
    checks = {
        "Linux aarch64": platform.system() == "Linux" and platform.machine() == "aarch64",
        "runtime": a.binary.is_file() and os.access(a.binary, os.X_OK),
        "udmabuf": os.access("/dev/udmabuf", os.R_OK | os.W_OK),
        "DRM render node": any(os.access(p, os.R_OK | os.W_OK) for p in Path("/dev/dri").glob("renderD*")),
    }
    print(platform.platform())
    limit = Path("/sys/module/udmabuf/parameters/size_limit_mb")
    if limit.is_file():
        print("udmabuf limit (MiB):", limit.read_text().strip())
        checks["udmabuf >= 3120 MiB"] = int(limit.read_text()) >= 3120
    try:
        print("ICD:", a.icd, "->", driver_path(a.icd))
        checks["ICD"] = True
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print(exc)
        checks["ICD"] = False
    if a.data:
        print("Input fingerprints:", inputs(a.data.resolve(), a.cold))
        checks["prebuilt game library"] = ((a.extracted or a.data / "extracted") / "botwgame.so").is_file()
    for name, ok in checks.items():
        print("[OK]" if ok else "[FAIL]", name)
    return int(not all(checks.values()))


def validate(run, name, route=None):
    out = run / "test.scene.out"
    report = json.loads((out / "report.json").read_text())
    if report["status"] != "done" or len(report["results"]) != 1:
        raise ValueError(f"incomplete run: {out}")
    r = report["results"][0]
    if r["status"] != "ok":
        reason = r.get("reason") or r.get("error") or r["status"]
        raise ValueError(f"scene failed: {r.get('step', 'unknown')} {reason} ({out})")
    if r["scene"] != name:
        raise ValueError(f"expected scene {name}, got {r['scene']} ({out})")
    if r.get("route") != route or (route and not 5 <= r.get("moved", 0) <= 58):
        raise ValueError(f"missing or invalid route evidence; check runtime version ({out})")
    with (out / "frames.csv").open(newline="") as f:
        frames = [row for row in csv.DictReader(f) if row["window"] == "1"]
    if not frames or len(frames) != r["frames"] or any(row["scene"] != name for row in frames):
        raise ValueError(f"inconsistent measured frames: {out}")
    print(
        f"{name}: {len(frames)} frames, {r['fps']} FPS, skipped draws {r.get('skipped_draws', '?')}",
        flush=True,
    )


def run_one(a, base, parent, name, profile=None):
    run = Path(tempfile.mkdtemp(prefix=name + "-", dir=parent))
    v = run / "v190"
    v.mkdir()
    scene = run / "test.scene"
    if len(os.fsencode(scene)) > 880:
        raise ValueError("output path too long for benchmark")
    print("Run:", run, flush=True)
    shutil.copytree(a.data / "save", v / "save", symlinks=True)
    shutil.copyfile(a.data / "botwrecompandroid.ini", v / "botwrecompandroid.ini")
    if a.cold:
        (v / "cache").mkdir()
    else:
        shutil.copytree(a.data / "cache", v / "cache", symlinks=True)
    copied = inputs(v, a.cold)
    if any(base[k] != value for k, value in copied.items()):
        raise ValueError("input changed while copying")
    (v / "extracted").symlink_to(a.extracted, target_is_directory=True)
    if profile is None:
        yaw, pitch = SCENES[name]
        profile = dict(scene=name, yaw=yaw, pitch=pitch)
    meta = dict(base, **profile, start_unix=time.time(), status="running")
    scene.write_text(scene_text(meta))
    record = run / "run.json"
    record.write_text(json.dumps(meta, indent=2) + "\n")
    env = dict(
        VK_DRIVER_FILES=a.icd,
        LARECOMP_VK_MEMFD="1",
        LARECOMP_SHADER_WORKERS=str(a.workers),
        LARECOMP_DATA_ROOT=v,
        LARECOMP_SAVE_DIR=v / "save",
        LARECOMP_SETTINGS=v / "botwrecompandroid.ini",
        LARECOMP_BENCHMARK=scene,
        LARECOMP_NO_USER_INPUT="1",
        LARECOMP_FPS="30",
        XDG_CACHE_HOME=run / "xdg-cache",
        **base["overrides"],
    )
    # Use the desktop session over SSH. Explicitly drop unrelated debug overrides.
    cmd = [sys.executable, "-B", str(HERE / "launch.py"), str(a.binary), json.dumps(env, default=str)]
    timeout = a.window + 330
    if a.systemd:
        cmd = [
            "systemd-run",
            "--user",
            "--wait",
            "--collect",
            "--working-directory=" + str(run),
            "--property=RuntimeMaxSec=" + str(timeout),
            "--service-type=exec",
            *cmd,
        ]
    try:
        with (run / "start.log").open("w") as log:
            sp.run(cmd, check=True, cwd=run, stdout=log, stderr=sp.STDOUT, timeout=timeout + 20)
        validate(run, name, base.get("route"))
        if {"LARECOMP_ULAN_BENCH_META", "LARECOMP_ULAN_META"}.intersection(base["overrides"]):
            with (v / "botwrecomp.log").open(errors="replace") as log:
                if not any(line.startswith("[vk] shader-meta (") for line in log):
                    raise ValueError("no shader metadata statistics; check runtime version")
        if "gpu_period_ns" in meta:
            from gpu import analyze

            meta["gpu_trace"] = analyze(run, meta["gpu_period_ns"], mrt=a.mrt_trace)
            print("GPU diagnostic (estimated, main command buffers):", meta["gpu_trace"], flush=True)
        meta["status"] = "ok"
    finally:
        if meta["status"] == "running":
            meta["status"] = "failed"
        meta["end_unix"] = time.time()
        record.write_text(json.dumps(meta, indent=2) + "\n")


def bench(a):
    if sum(map(bool, (a.scene, a.all, a.scene_file, a.village_walk))) != 1:
        raise ValueError("select a scene, --scene-file, --village-walk or --all")
    if a.daily_meta and not a.sync_shaders:
        raise ValueError("--daily-meta requires --sync-shaders")
    profile = load_scene(a.scene_file) if a.scene_file else None
    if a.village_walk:
        if a.window not in (None, 38):
            raise ValueError("--village-walk requires a 38-second window")
        profile = dict(scene=WALK, pos=[1824, 220, 1002], time=165, weather=0, yaw=180, pitch=-10)
        a.window = 38
    elif a.window is None:
        a.window = 17
    if os.geteuid() == 0:
        raise ValueError("run as the desktop user, not root")
    if not (1 <= a.repeat <= 30 and 5 <= a.window <= 600 and 1 <= a.workers <= 32):
        raise ValueError("repeat 1..30, window 5..600, workers 1..32")
    a.data = a.data.resolve(strict=True)
    a.extracted = (a.extracted or a.data / "extracted").resolve(strict=True)
    a.binary = a.binary.resolve(strict=True)
    a.icd = a.icd.resolve(strict=True)
    out = a.out.resolve()
    if any(out.is_relative_to(p) for p in (a.data, a.extracted)):
        raise ValueError("output must be outside source data and extracted files")
    if not os.access(a.binary, os.X_OK) or not (a.extracted / "botwgame.so").is_file():
        raise ValueError("need an executable runtime and existing 1.9.0 game library")
    if not os.access("/dev/udmabuf", os.R_OK | os.W_OK):
        raise ValueError("udmabuf unavailable")
    original = inputs(a.data, a.cold)
    overrides = {}
    if a.village_walk:
        overrides["LARECOMP_ULAN_BENCH_ROUTE"] = WALK
    if a.mrt_trace:
        a.gpu_trace = True
        overrides["LARECOMP_ULAN_MRT_TRACE"] = "1"
    if a.direct_cs or a.fast_cs:
        overrides["LARECOMP_ULAN_DIRECT_CS"] = "1"
    if a.fast_cs:
        overrides["LARECOMP_ULAN_FAST_CS"] = "1"
    if a.staged_cs:
        overrides["LARECOMP_ULAN_DIRECT_CS"] = "0"
    if a.sync_shaders:
        overrides["LARECOMP_SYNC_SHADERS"] = "1"
    if a.gpu_trace:
        overrides["LARECOMP_ULAN_GPU_TRACE"] = "1"
    if a.tile:
        overrides["LARECOMP_ULAN_TILE"] = a.tile
    if a.mrt_split is not None:
        if a.mrt_split and (a.mrt_trace or a.tile == "off" or a.split_us == 0):
            raise ValueError("mrt-split needs tile reads and early submissions, without mrt-trace")
        overrides["LARECOMP_ULAN_MRT_SPLIT"] = str(a.mrt_split)
    if a.split_us is not None:
        if not 0 <= a.split_us <= 100000:
            raise ValueError("split-us out of range")
        overrides["LARECOMP_ULAN3_SPLIT_US"] = str(a.split_us)
    if a.first_us is not None:
        default_us = 9000 if a.tile == "off" or a.mrt_trace else 7000
        if not 0 <= a.first_us <= (default_us if a.split_us is None else a.split_us):
            raise ValueError("first-us must be between zero and split-us")
        overrides["LARECOMP_ULAN_FIRST_US"] = str(a.first_us)
    base = dict(
        original,
        driver_sha256=digest(driver_path(a.icd)),
        binary_sha256=digest(a.binary),
        gamelib_sha256=digest(a.extracted / "botwgame.so"),
        commit=git("rev-parse", "HEAD"),
        changes=git("status", "--short", "--untracked-files=no"),
        kernel=platform.release(),
        time=165,
        weather=0,
        pos=[-1038, 251, 1815],
        fps=30,
        workers=a.workers,
        warmup_s=5,
        window_s=a.window,
        overrides=overrides,
    )
    if a.shader_meta:
        overrides["LARECOMP_ULAN_BENCH_META"] = base["binary_sha256"]
    if a.daily_meta:
        overrides["LARECOMP_ULAN_META"] = "1"
    names = list(SCENES) if a.all else [profile["scene"] if profile else a.scene]
    if a.village_walk:
        base["route"] = WALK
    if not a.run:
        print(
            json.dumps(dict(base, **(profile or {})), indent=2), names, "preflight only. Add --run to launch."
        )
        return 0
    os.umask(0o077)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    import fcntl

    lock_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".cache")
    lock_dir.mkdir(exist_ok=True)
    with (lock_dir / "ulan-benchmark.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            for _ in range(a.repeat):
                for name in names:
                    if sp.run(["pgrep", "-x", "botwrecomp"], stdout=sp.DEVNULL).returncode != 1:
                        raise ValueError("close the active game before benchmarking")
                    if a.gpu_trace:
                        from gpu import calibrate

                        base["gpu_period_ns"] = calibrate(ROOT, a.icd)
                    run_one(a, base, out, name, profile)
        finally:
            if inputs(a.data, a.cold) != original:
                raise ValueError("source inputs changed during benchmark")
    return 0


def main(argv):
    if argv and argv[0] in ("stats", "compare"):
        import results

        return results.main(argv)
    if argv and argv[0] == "panvk":
        return sp.call([sys.executable, "-B", HERE / "panvk/cli.py", *argv[1:]])
    p = argparse.ArgumentParser(description=__doc__, epilog="Also: stats DIR..., compare A B, panvk --help")
    sub = p.add_subparsers(required=True)
    for action in (doctor, bench):
        q = sub.add_parser(action.__name__)
        q.set_defaults(action=action)
        q.add_argument("--binary", type=Path, default=ROOT / "build/botwrecomp")
        q.add_argument("--data", type=Path, required=action == bench, help="1.9.0 data directory")
        q.add_argument("--extracted", type=Path)
        q.add_argument("--icd", type=Path, default=ROOT / "deps/mesa-icd/panfrost_devel.json")
        q.add_argument("--cold", action="store_true", help="start with empty app and Mesa caches")
    q.add_argument("scene", nargs="?", choices=SCENES)
    q.add_argument("--scene-file", type=Path, help="JSON with scene, pos, time, weather, yaw and pitch")
    q.add_argument("--all", action="store_true")
    q.add_argument("--systemd", action="store_true", help="use the systemd user desktop session over SSH")
    q.add_argument("--out", type=Path, required=True)
    q.add_argument("--run", action="store_true", help="launch after preflight")
    q.add_argument("--village-walk", action="store_true", help="38-second moving route from Kakariko, not a fixed view")
    reuse = q.add_mutually_exclusive_group()
    reuse.add_argument("--shader-meta", action="store_true", help="reuse metadata for this exact Linux benchmark binary")
    reuse.add_argument("--daily-meta", action="store_true", help="test the opt-in Linux desktop translation cache (requires --sync-shaders)")
    q.add_argument("--window", type=int, help="seconds (default 17, village walk 38)")
    q.add_argument("--repeat", type=int, default=1)
    q.add_argument("--workers", type=int, default=8)
    q.add_argument("--tile", choices=["off", "direct"])
    q.add_argument("--split-us", type=int)
    q.add_argument(
        "--mrt-split", type=int, choices=[0, 1280, 1536],
        help="G-buffer draws before first submission on PanVK G610 (default 1536, 0 disables the in-pass split)",
    )
    cs = q.add_mutually_exclusive_group()
    cs.add_argument("--direct-cs", action="store_true", help="use direct compute without specialization")
    cs.add_argument("--fast-cs", action="store_true", help="specialize direct compute on PanVK G610 (auto on 1.9.0)")
    cs.add_argument("--staged-cs", action="store_true", help="restore staging copies (use --split-us 9000 for round 10)")
    q.add_argument("--sync-shaders", action="store_true", help="block on shader builds for no-skip comparisons")
    q.add_argument(
        "--gpu-trace", action="store_true", help="calibrate and log main command timestamps (diagnostic runs only)"
    )
    q.add_argument(
        "--mrt-trace",
        action="store_true",
        help="include first six-color depth pass and entry barrier markers (implies --gpu-trace, perturbs scheduling)",
    )
    q.add_argument("--first-us", type=int, help="first submission threshold in microseconds (0 follows --split-us)")
    args = p.parse_args(argv)
    return args.action(args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, TypeError, KeyError, sp.SubprocessError) as e:
        sys.exit(f"ulan: {e}")
