"""Probe Vulkan timestamp queries on the selected Linux GPU, without launching a game."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--period', action='store_true',
                        help='print only the measured query period in ns/tick, fail if unavailable')
    args = parser.parse_args()
    icd = Path(os.environ.get('VK_DRIVER_FILES', ''))
    if not icd.is_absolute() or not icd.is_file():
        parser.error('set VK_DRIVER_FILES to the absolute path of one Vulkan ICD')
    with tempfile.TemporaryDirectory(prefix='ulan-clock-') as name:
        path = Path(name)
        src = Path(__file__).resolve().with_suffix('.c')
        cc = shlex.split(os.environ.get('CC', 'cc'))
        subprocess.run([*cc, '-std=c11', '-O2', '-Wall', '-Wextra', src, '-lvulkan', '-o', 'clock'],
                       cwd=path, check=True)
        env = dict(os.environ, XDG_CACHE_HOME=str(path / 'xdg'), MESA_SHADER_CACHE_DISABLE='true')
        env.pop('MESA_SHADER_CACHE_DIR', None)
        log = subprocess.check_output([path / 'clock'], cwd=path, text=True, env=env, timeout=5)
    if args.period:
        estimates = [s.split('=', 1)[1] for s in log.splitlines() if s.startswith('query_period_estimate_ns=')]
        if len(estimates) != 1 or not float(estimates[0]) > 0:
            parser.error('no reliable timestamp interval. Run without --period for details')
        print(estimates[0])
    else:
        print(log, end='')


if __name__ == '__main__':
    main()
