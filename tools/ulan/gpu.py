"""Join delayed GPU timestamp pairs to the single-scene Linux benchmark trace.

Intervals cover main command buffers. They may overlap or contain stalls and
exclude the separate upload buffer. Never substitute them for whole-frame GPU
busy time, or for the host's measured wait time.
"""

import csv
import math
import os
import re
import statistics
import subprocess
import sys


def calibrate(root, icd):
    tool = root / "tests/ulan/native/clock.py"
    output = subprocess.check_output(
        [sys.executable, "-B", tool], env=dict(os.environ, VK_DRIVER_FILES=str(icd)), text=True
    )
    match = re.search(r"^query_period_estimate_ns=([0-9.]+)$", output, re.M)
    if not match or " valid_bits=64 " not in output:
        raise ValueError("GPU trace needs a calibrated 64-bit graphics clock\n" + output)
    period = float(match[1])
    if not math.isfinite(period) or period <= 0:
        raise ValueError("invalid measured timestamp period")
    print(f"GPU clock estimate {period:.6f} ns/tick", flush=True)
    return period


def intervals(frame, marks, ticks, scale):
    if not 0 < frame < len(marks):
        raise ValueError(f"missing frame boundary {frame}")
    lo, hi = marks[frame - 1][0], marks[frame][0]
    if not 0 < hi - lo <= len(ticks):
        raise ValueError(f"invalid submission count at frame {frame}")
    spans = []
    for seq in range(lo + 1, hi + 1):
        if seq not in ticks:
            raise ValueError(f"missing GPU timestamps for submission {seq}")
        start, end = ticks[seq]
        if not 0 < start <= end or end >= 2**64:
            raise ValueError(f"invalid GPU timestamps for submission {seq}")
        spans.append((start, end))
    # A queue can begin a later command buffer before the previous one ends.
    spans.sort()
    last = spans[0][0]
    covered = 0
    for start, end in spans:
        covered += max(0, end - max(last, start))
        last = max(end, last)
    if not covered:
        raise ValueError(f"GPU clock did not advance at frame {frame}")
    return len(spans), (last - spans[0][0]) * scale, covered * scale


def analyze(run, period_ns, *, mrt=False):
    if not math.isfinite(period_ns) or period_ns <= 0:
        raise ValueError("invalid measured timestamp period")
    ticks, marks = {}, []
    passes = {}
    with (run / "v190/botwrecomp.log").open(errors="replace") as log:
        for line in log:
            if line.startswith("[gpu-frame] "):
                seq, ns = map(int, line.split()[1:])
                marks.append((seq, ns))
            elif line.startswith("[gpu-ticks] "):
                seq, start, end = map(int, line.split()[1:])
                if seq in ticks:
                    raise ValueError(f"duplicate GPU submission {seq}")
                ticks[seq] = start, end
            elif mrt and line.startswith("[gpu-mrt] "):
                seq, draws, host_ns, before, after, end = map(int, line.split()[1:])
                if seq in passes:
                    raise ValueError(f"duplicate MRT sample for submission {seq}")
                passes[seq] = draws, host_ns, before, after, end
    rows = []
    samples = []
    with (run / "test.scene.out/frames.csv").open(newline="") as data:
        for expected, row in enumerate(csv.DictReader(data)):
            frame = int(row["frame"])
            if frame != expected:
                raise ValueError(f"expected frame {expected}, got {frame}")
            if row["window"] != "1":
                continue
            count, span, union = intervals(frame, marks, ticks, period_ns / 1e6)
            ns = float(row["period_ms"]) * 1e6
            if not math.isfinite(ns) or ns <= 0 or abs(ns - marks[frame][1]) > 1:
                raise ValueError(f"GPU trace frame mismatch at {frame}")
            rows.append((frame, count, span, union, span - union))
            if mrt:
                for seq in range(marks[frame - 1][0] + 1, marks[frame][0] + 1):
                    if seq not in passes:
                        continue
                    draws, host_ns, before, after, end = passes[seq]
                    if draws < 0 or host_ns < 0 or not ticks[seq][0] <= before <= after <= end <= ticks[seq][1]:
                        raise ValueError(f"invalid MRT sample for submission {seq}")
                    # The leading marker can serialize the queue. Never interpret
                    # this interval as recoverable barrier wait in a normal run.
                    scale = period_ns / 1e6
                    samples.append((frame, seq, draws, host_ns / 1e6, (after - before) * scale, (end - after) * scale))
    if not rows:
        raise ValueError("no measured GPU frames")
    names = ["frame", "submissions", "main_span_ms", "main_union_ms", "main_gap_ms"]
    with (run / "gpu.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(names)
        writer.writerows(rows)
    result = {
        "frames": len(rows),
        **{k: round(statistics.fmean(v), 4) for k, v in zip(names, zip(*rows)) if k != "frame"},
    }
    if mrt:
        if not samples:
            raise ValueError("no measured six-color depth pass samples")
        fields = ["frame", "submission", "draws", "record_ms", "entry_marker_ms", "pass_ms"]
        with (run / "mrt.csv").open("w", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(fields)
            writer.writerows(samples)
        result["mrt_samples"] = len(samples)
        for field, column in list(zip(fields, zip(*samples)))[2:]:
            result[f"mrt_{field}"] = round(statistics.fmean(column), 4)
    return result
