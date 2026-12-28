#!/usr/bin/env python3
"""Preflight or launch a local --play session with a private save and diagnostic ICD."""

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

D = Path(__file__).resolve().parent


def sha(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check_driver(folder):
    icd = folder / "diag.json"
    driver = folder / "libvulkan_tile_diag.so"
    recorder = folder / "libtile.so"
    if json.loads(icd.read_text())["ICD"]["library_path"] != str(driver):
        raise SystemExit("ICD path mismatch. Rebuild in its final location.")
    deps = sp.check_output(["ldd", "-r", driver], text=True, stderr=sp.STDOUT)
    if str(recorder) not in deps or "undefined symbol" in deps or "not found" in deps:
        raise SystemExit(deps)
    lib = ctypes.CDLL(str(driver))
    version = ctypes.c_uint32(7)
    if lib.vk_icdNegotiateLoaderICDInterfaceVersion(ctypes.byref(version)) != 0:
        raise SystemExit("ICD loader negotiation failed")
    print("ICD interface", version.value)
    return icd, driver, recorder


def kernel(stream, log):
    keep = 0
    for line in stream:
        if re.search(rb"panthor|mali|gpu fault|CS_FAULT|TILE_RANGE_FAULT|drm.*fault|dmesg:", line, re.I):
            keep = 5
        if keep:
            if log.tell() < 32 * 1024**2 or b"TILE_RANGE_FAULT" in line:
                log.write(line)
            keep -= 1


@contextmanager
def follow_kernel(run, disabled):
    if disabled:
        yield
        return
    with (run / "kernel.log").open("wb", buffering=0) as log:
        watcher = sp.Popen(
            ["stdbuf", "-oL", "dmesg", "--follow-new", "--time-format", "raw"],
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
            start_new_session=True,
        )
        worker = threading.Thread(target=kernel, args=(watcher.stdout, log), daemon=True)
        worker.start()
        try:
            time.sleep(0.15)
            if watcher.poll() is not None:
                raise SystemExit("Kernel capture failed; use --no-kernel without kernel log access")
            yield
            time.sleep(0.4)
        finally:
            if watcher.poll() is None:
                watcher.terminate()
            watcher.wait()
            worker.join()


def preflight(args):
    if os.geteuid() == 0:
        raise SystemExit("Run from your desktop as a non-root user")
    if os.environ.get("LD_PRELOAD"):
        raise SystemExit("Unset LD_PRELOAD before capturing")
    if not os.access(args.binary, os.X_OK) or not args.binary.is_file():
        raise SystemExit("Expected an executable --binary")
    if not args.data.is_dir() or not (args.extracted / "botwgame.so").is_file():
        raise SystemExit("Expected --data and a prebuilt game library under --extracted")
    if args.stop_frame is not None and args.stop_frame < 1:
        raise SystemExit("--stop-frame must be positive")
    if args.out.exists() and not args.out.is_dir():
        raise SystemExit("--out must be a directory")
    for src in (args.data, args.extracted, args.driver_dir):
        if src == args.out or src in args.out.parents:
            raise SystemExit("Keep --out outside data, extracted files and driver directories")
    if len(os.fsencode(args.out)) > 700:
        raise SystemExit("Choose a shorter path for --out")
    if not os.access("/dev/udmabuf", os.R_OK | os.W_OK):
        raise SystemExit("This capture profile needs read/write access to /dev/udmabuf")
    if not args.no_kernel:
        sp.run(["dmesg", "--time-format", "raw"], stdout=sp.DEVNULL, check=True)
    if shutil.disk_usage(next(p for p in (args.out, *args.out.parents) if p.exists())).free < 512 * 1024**2:
        raise SystemExit("Provide at least 512 MiB of free space")
    icd, driver, recorder = check_driver(args.driver_dir)
    if re.search(r"[\s:]", str(recorder)):
        raise SystemExit("LD_PRELOAD cannot use spaces or colons in the driver path")
    paths = (icd, driver, recorder, args.binary, D / "analyze.py")
    meta = dict(
        kernel=os.uname().release,
        kernel_capture=not args.no_kernel,
        hashes={p.name: sha(p) for p in paths},
        stop_frame=args.stop_frame,
    )
    print(json.dumps(meta, indent=2), flush=True)
    return meta, icd, recorder


def prepare(args, root):
    version = args.data.name if args.data.name in ("v160", "v182", "v190") else "data"
    data = root / version
    data.mkdir()
    (data / "build").mkdir()
    for name in ("save", "cache"):
        source = args.data / name
        if source.is_dir():
            if source.is_symlink() or any(p.is_symlink() for p in source.rglob("*")):
                raise SystemExit("Supply a plain, symlink-free save/cache copy")
            shutil.copytree(source, data / name)
        else:
            (data / name).mkdir()
    settings = "botwrecompandroid.ini"
    if (args.data / settings).is_file():
        shutil.copyfile(args.data / settings, data / settings)
    # Only game inputs are shared. Do not expose the original version root as cwd.
    (data / "extracted").symlink_to(args.extracted, target_is_directory=True)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "driver-dir", "data", "out"):
        parser.add_argument("--" + name, type=lambda s: Path(s).resolve(), required=True)
    parser.add_argument("--extracted", type=Path, help="Default: DATA/extracted")
    parser.add_argument("--no-kernel", action="store_true", help="Skip dmesg collection")
    parser.add_argument("--stop-frame", type=int, help="Take one screenshot and exit at this frame")
    parser.add_argument("--run", action="store_true", help="Start game after preflight")
    args = parser.parse_args()
    args.extracted = (args.extracted or args.data / "extracted").resolve()
    meta, icd, recorder = preflight(args)
    if not args.run:
        print("Preflight OK. No game launched. Add --run for an isolated capture.")
        return 0
    if sp.run(["pgrep", "-x", "botwrecomp"], stdout=sp.DEVNULL).returncode != 1:
        raise SystemExit("Close the running game before starting a capture")
    os.umask(0o077)
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=args.out))
    print("Capture directory:", root, flush=True)
    data = prepare(args, root)
    ring = root / "events.bin"
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("LARECOMP_", "LASRECOMP_", "ULAN_", "PANVK_", "VK_"))
    }
    env.update(
        LARECOMP_DATA_ROOT=str(data),
        LARECOMP_SAVE_DIR=str(data / "save"),
        LARECOMP_SETTINGS=str(data / "botwrecompandroid.ini"),
        VK_DRIVER_FILES=str(icd),
        LD_PRELOAD=str(recorder),
        ULAN_RING=str(ring),
        XDG_CACHE_HOME=str(root / "xdg-cache"),
        LARECOMP_VK_MEMFD="1",
    )
    if args.stop_frame:
        env.update(
            LARECOMP_SCREENSHOT_EVERY=str(args.stop_frame),
            LARECOMP_EXIT_AFTER_SHOT="1",
            LARECOMP_NO_USER_INPUT="1",
        )
    session = root / "session.json"
    meta.update(clock=time.monotonic())
    session.write_text(json.dumps(meta, indent=2))
    with follow_kernel(root, args.no_kernel), (root / "game.log").open("wb") as log:
        proc = sp.Popen([args.binary, "--play"], cwd=data, env=env, stdout=log, stderr=sp.STDOUT)
        try:
            rc = proc.wait()
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            meta.update(exit=proc.returncode, end=time.monotonic())
            session.write_text(json.dumps(meta, indent=2))
    if not ring.is_file() or ring.stat().st_size != 8388608:
        raise SystemExit("No event ring. Inspect game.log and the private botwrecomp.log.")
    result = sp.call([sys.executable, "-B", D / "analyze.py", root])
    if args.stop_frame and not any((data / "build").glob("frame_*.png")):
        raise SystemExit("Requested screenshot not reached. Inspect the private log.")
    return rc or result


if __name__ == "__main__":
    sys.exit(main())
