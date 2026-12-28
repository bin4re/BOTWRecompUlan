"""Internal desktop-session launcher for ulan.py bench."""

import json
import os
import sys

if __name__ == "__main__":
    _, binary, options = sys.argv
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("LARECOMP_", "LASRECOMP_", "VK_", "PANVK_", "MESA_", "LD_PRELOAD"))
    }
    env.update(json.loads(options))
    os.execve(binary, [binary, "--play"], env)
