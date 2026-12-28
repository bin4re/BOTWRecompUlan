#!/usr/bin/env python3
"""Developer tools for G610 PanVK traces. Use COMMAND -h for arguments."""

import argparse
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "capture", "analyze", "selftest"))
    parser.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    script = Path(__file__).resolve().with_name(args.command + ".py")
    return subprocess.call([sys.executable, "-B", script, *args.args])


if __name__ == "__main__":
    sys.exit(main())
