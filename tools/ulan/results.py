"""Summarize measured frame windows or compare two matched Ulan runs."""

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean

REQUIRED = ("scene", "yaw", "pitch", "settings_sha256", "driver_sha256", "save_sha256", "cache_sha256")
OPTIONAL = (
    "route",
    "pos",
    "time",
    "weather",
    "window_s",
    "warmup_s",
    "calm_s",
    "warmup_max_s",
    "fps",
    "game_version",
    "resolution",
    "cache_mode",
    "gamelib_sha256",
    "kernel",
)


def outputs(path):
    # Stop at each run root. Do not recurse into its game data or cache.
    if path.name.endswith(".out") or (path / "frames.csv").is_file():
        yield path
    elif (path / "run.json").is_file() or (path / "test.scene.out").exists():
        yield path / "test.scene.out"
    else:
        for child in sorted(path.iterdir()):
            if child.is_dir() and not child.is_symlink():
                yield from outputs(child)


def number(row, field):
    value = float(row[field])
    if not math.isfinite(value):
        raise ValueError(f"non-finite {field}")
    return value


def read_windows(out):
    meta = out.parent / "run.json"
    config = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("invalid run.json")
    if config.get("status", "ok") != "ok":
        raise ValueError("failed or incomplete run.json")
    report = out / "report.json"
    if meta.exists() and not report.is_file():
        raise ValueError("missing report.json")
    if report.exists():
        obj = json.loads(report.read_text(encoding="utf-8"))
        if not isinstance(obj, dict) or obj.get("status") not in ("done", "ok"):
            raise ValueError("incomplete report.json")

    reports = {}
    with (out / "report.csv").open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            key = row["scene"], int(row["repeat"])
            if not key[0] or key in reports or row["status"] != "ok" or int(row["frames"]) < 1:
                raise ValueError(f"invalid or duplicate report {key}: {row['status']} {row.get('step', '')}")
            reports[key] = row
    if not reports:
        raise ValueError("empty report.csv")
    if config.get("scene") and len({key[0] for key in reports}) > 1:
        raise ValueError("one run.json scene cannot label multiple distinct scenes")

    windows = defaultdict(list)
    with (out / "frames.csv").open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            if row["window"] == "0":
                continue
            key = row["scene"], int(row["repeat"])
            if row["window"] != "1" or key not in reports:
                raise ValueError(f"unexpected window {key}")
            if number(row, "period_ms") <= 0:
                raise ValueError("non-positive frame period")
            windows[key].append(row)

    for key, report in reports.items():
        frames = windows[key]
        if len(frames) != int(report["frames"]):
            raise ValueError(f"{key}: expected {report['frames']} frames, found {len(frames)}")
        if "frame" in frames[0]:
            ids = [int(r["frame"]) for r in frames]
            if any(b != a + 1 for a, b in zip(ids, ids[1:])):
                raise ValueError(f"{key}: duplicate or missing frame")
        yield config.get("scene") or key[0], config, report, frames


def summarize(windows):
    frames = [row for _, rows in windows for row in rows]
    periods = sorted(number(row, "period_ms") for row in frames)
    n = len(periods)

    def percentile(p):
        # Match runtime/hle/benchmark.c and the historical RC1 tables.
        return periods[(n - 1) * p // 100]

    def low(denominator):
        slow = (n + denominator - 1) // denominator
        return 1000 / fmean(periods[-slow:])

    def mean(field):
        # A partial set of GPU timestamps does not describe the whole window.
        if any(row.get(field) in ("", None) for row in frames):
            return None
        values = [number(row, field) for row in frames]
        return fmean(values) if min(values) >= 0 else None

    def total(field):
        if any(row.get(field) in ("", None) for row, _ in windows):
            return None
        counts = [int(row[field]) for row, _ in windows]
        if min(counts) < 0:
            raise ValueError(f"negative {field}")
        return sum(counts)

    wait = mean("gpu_wait_ns")
    return dict(
        windows=len(windows),
        frames=n,
        fps=1000 / fmean(periods),
        mean_ms=fmean(periods),
        p50_ms=percentile(50),
        p95_ms=percentile(95),
        p99_ms=percentile(99),
        p99_nearest_rank_ms=periods[(n * 99 + 99) // 100 - 1],
        max_ms=periods[-1],
        low_1pct_fps=low(100),
        low_01pct_fps=low(1000),
        cpu_ms=mean("cpu_ms"),
        gpu_ms=mean("gpu_ms"),
        gpu_wait_ms=None if wait is None else wait / 1e6,
        over_15fps_budget_pct=100 * sum(t > 1000 / 15 for t in periods) / n,
        over_100ms_pct=100 * sum(t > 100 for t in periods) / n,
        over_200ms_pct=100 * sum(t > 200 for t in periods) / n,
        skipped_draws=total("skipped_draws"),
        skipped_building=total("skipped_building"),
        shader_compiles=total("shader_compiles"),
    )


def check_match(scene, a, b, same_group=False):
    keys = REQUIRED + OPTIONAL
    if same_group:
        keys += ("binary_sha256", "overrides", "workers")
    differences = [k for k in keys if a.get(k) != b.get(k)]
    if differences:
        raise ValueError(f"{scene}: incompatible runs ({', '.join(differences)})")


def collect(paths, compare=False):
    groups = defaultdict(list)
    configs = {}
    seen = set()
    for path in paths:
        found = False
        for out in outputs(Path(path).resolve()):
            found = True
            if out in seen:
                raise ValueError(f"duplicate input {out}")
            seen.add(out)
            try:
                for scene, config, report, frames in read_windows(out):
                    missing = [k for k in REQUIRED if config.get(k) in (None, "")]
                    if missing:
                        message = f"missing metadata ({', '.join(missing)})"
                        if compare:
                            raise ValueError(message)
                        print(f"warning: {out}: {message}, verify scene identity manually", file=sys.stderr)
                    check_match(scene, configs.setdefault(scene, config), config, same_group=True)
                    groups[scene].append((report, frames))
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"{out}: {exc}") from exc
        if not found:
            raise ValueError(f"no benchmark output under {path}")
    return {scene: summarize(rows) for scene, rows in groups.items()}, configs


def display(scene, result):
    def fmt(x):
        if x is None:
            return "N/A"
        return f"{x:.3f}" if isinstance(x, float) else str(x)

    print(scene, *(f"{k}={fmt(v)}" for k, v in result.items()))
    if result["skipped_draws"]:
        print(f"warning: {scene}: skipped draws may bias FPS", file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("stats").add_argument("dirs", nargs="+")
    sub.add_parser("compare").add_argument("dirs", nargs=2, metavar="DIR", help="baseline then candidate")
    args = parser.parse_args(argv)
    try:
        if args.command == "stats":
            results, _ = collect(args.dirs)
            for scene, result in results.items():
                display(scene, result)
        else:
            (a, ac), (b, bc) = [collect([path], compare=True) for path in args.dirs]
            if a.keys() != b.keys():
                raise ValueError("scene sets differ")
            for scene in a:
                check_match(scene, ac[scene], bc[scene])
            for scene in a:
                for key in ("binary_sha256", "overrides", "workers"):
                    if ac[scene].get(key) != bc[scene].get(key):
                        print(scene, key, ac[scene].get(key), "->", bc[scene].get(key))
                display(f"A {scene}", a[scene])
                display(f"B {scene}", b[scene])
                print(
                    scene,
                    *(
                        f"{k}_change={100 * (b[scene][k] / a[scene][k] - 1):+.2f}%"
                        for k in ("fps", "mean_ms", "p99_ms", "low_1pct_fps")
                    ),
                )
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
