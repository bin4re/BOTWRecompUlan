"""Standalone device test: python3 -B tools/test_ulan_merge.py PRIVATE_CACHE.

Use only a known-good cache created locally by this driver and game build.
No player files are modified. All negative cases are private copies.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def fingerprint(directory):
    return {p.relative_to(directory): hashlib.sha256(p.read_bytes()).digest()
            for p in directory.rglob('*') if p.is_file()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('cache', type=Path)
    src = ap.parse_args().cache.resolve(strict=True)
    if not (src / 'vk_pipelines.bin').is_file() or not (src / 'spirv').is_dir():
        ap.error('expected a private Linux cache directory')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = dict(os.environ, XDG_CACHE_HOME=str(root / 'xdg'))
        exe = root / 'merge'
        subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                        '-I', ROOT / 'runtime/nvn/vulkan', ROOT / 'tools/ulan/merge_cache.c',
                        '-pthread', '-lvulkan', '-o', exe], check=True)
        one = root / 'one'
        (one / 'spirv').mkdir(parents=True)
        snapshot = 'vk_pipelines.bin'
        shutil.copyfile(src / snapshot, one / snapshot)
        modules = sorted((src / 'spirv').glob('????????????????.spv'))
        if len(modules) < 2:
            ap.error('need two different SPIR-V modules')
        first, second = modules[0], next(p for p in modules if p.read_bytes() != modules[0].read_bytes())
        shutil.copyfile(first, one / 'spirv' / first.name)
        original = fingerprint(one)

        def run(out, other, expected=None):
            ret = subprocess.run([exe, out, 'one', other], cwd=root, env=env,
                                 text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if expected is None:
                if ret.returncode or 'merged for' not in ret.stdout:
                    raise AssertionError((ret.stdout, ret.stderr))
            elif ret.returncode != 1 or expected not in ret.stderr:
                raise AssertionError((ret.returncode, ret.stderr))
            print('PASS', out, expected or 'merge')

        run('two', 'one')
        two = root / 'two/cache'
        assert (two / 'spirv' / first.name).read_bytes() == first.read_bytes()
        shutil.copyfile(second, two / 'spirv' / second.name)
        run('reopen', 'two/cache')
        assert (root / 'reopen/cache/spirv' / second.name).read_bytes() == second.read_bytes()
        run('one', 'one', 'new private directory')
        key = two / 'spirv' / first.name
        key.write_bytes(second.read_bytes())
        run('collision', 'two/cache', 'conflicting SPIR-V')
        key.write_bytes(b'bad')
        run('short', 'two/cache', first.name)
        key.unlink()
        key.symlink_to(one / 'spirv' / first.name)
        run('link', 'two/cache', first.name)
        data = bytearray((two / snapshot).read_bytes())
        data[16] ^= 1
        (two / snapshot).write_bytes(data)
        run('uuid', 'two/cache', 'incompatible pipeline cache')
        assert fingerprint(one) == original
        for case in ('collision', 'short', 'link', 'uuid'):
            assert not (root / case / 'cache' / snapshot).exists()


if __name__ == '__main__':
    main()
