#!/usr/bin/env python3
"""Run from the Linux checkout with python3 tests/ulan/native/run.py.

--cpu-only needs a C compiler and Linux headers. Full tests additionally need Clang,
Vulkan/SDL3 headers, pkg-config, and VK_DRIVER_FILES pointing at a Mali ICD.
--validate requires the Khronos validation layer. No window or game is used.
"""

import argparse
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NVN = ROOT / "runtime/nvn"


def extract(source, start, end):
    # Keep private static functions private. Fail loudly on changed source layout.
    if source.count(start) != 1:
        raise ValueError(f"Update cache test markers in run.py: {start!r}")
    begin = source.index(start)
    return source[begin : source.index(end, begin)]


def prepare_cache(work):
    source = (NVN / "vulkan/exec.c").read_text(encoding="utf-8")
    sections = [
        ("static unsigned mrt_split_threshold(", "#endif"),
        ("static bool can_split_mrt(uint64_t frame) {", "#endif"),
        (
            "static void submit_at_target_change(void) {",
            "static void exec_list(uint64_t handle, int depth) {",
        ),
        ("#define GCOPY_TAB 4096", "#ifdef __ANDROID__"),
        (
            "static uint64_t hmix(uint64_t h, const void *p, size_t n) {",
            "static VkPrimitiveTopology topo_class_base",
        ),
    ]
    code = "\n".join(extract(source, *markers) for markers in sections)
    shader = extract(source, "if (fs != last_fs) {", "static uint64_t skip[128]")
    (work / "cache.inc").write_text(code, encoding="utf-8")
    (work / "hash.inc").write_text(shader, encoding="utf-8")


def run(work, args):
    flags_c = ["-std=gnu11", "-O2", "-Wall", "-UNDEBUG"]
    cc = shlex.split(os.environ.get("CC", "cc")) + flags_c
    prepare_cache(work)
    extra = ["-fsanitize=undefined,object-size", "-fno-sanitize-recover=all"] if args.sanitize else []
    subprocess.run([*cc, *extra, "-I", work, HERE / "cache.c", "-o", "cache"], cwd=work, check=True)
    subprocess.run([work / "cache"], cwd=work, check=True, timeout=60)
    if args.cpu_only:
        return
    flags = shlex.split(subprocess.check_output(["pkg-config", "--cflags", "sdl3", "vulkan"], text=True))
    # Link only the exercised functions from textures.c, without game/renderer objects.
    # runtime/cpu.h uses Clang's __builtin_bitreverse32 and __builtin_bitreverse64.
    clang = shlex.split(os.environ.get("CLANG", "clang"))
    subprocess.run(
        [
            *clang,
            *flags_c,
            *flags,
            "-ffunction-sections",
            "-fdata-sections",
            "-Wl,--gc-sections",
            "-I",
            ROOT / "runtime",
            "-I",
            NVN,
            HERE / "block.c",
            NVN / "formats.c",
            "-lvulkan",
            "-lm",
            "-o",
            "block",
        ],
        cwd=work,
        check=True,
    )
    env = os.environ.copy()
    env.pop("ULAN_VALIDATE", None)
    if args.validate:
        env["ULAN_VALIDATE"] = "1"
    result = subprocess.run(
        [work / "block"],
        cwd=work,
        env=env,
        timeout=60,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    print(result.stdout, end="")
    result.check_returncode()
    if "Validation Error" in result.stdout or "VUID-" in result.stdout:
        raise SystemExit("Vulkan validation failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cpu-only", action="store_true", help="skip Vulkan offscreen tests")
    mode.add_argument("--validate", action="store_true", help="enable Khronos Vulkan validation")
    parser.add_argument("--sanitize", action="store_true", help="run cache tests with UBSan")
    args = parser.parse_args()
    if not args.cpu_only and not os.getenv("VK_DRIVER_FILES"):
        parser.error("set VK_DRIVER_FILES to the absolute path of the PanVK ICD or use --cpu-only")
    with tempfile.TemporaryDirectory(prefix="ulan-native-") as name:
        run(Path(name), args)


if __name__ == "__main__":
    main()
