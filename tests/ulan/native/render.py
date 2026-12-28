"""Linux mock render and GPU failure tests. No real Vulkan calls or GPU hangs."""
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def build(tmp):
    # Android uses Volk. Declare the same mock pointers against Linux SDK types.
    src = (ROOT / 'tools/test_rt_load_upload.c').read_text()
    declarations = re.findall(r'PFN_vk\w+ vk\w+ =', src)
    header = tmp / 'mock.h'
    header.write_text('#include <vulkan/vulkan.h>\ntypedef int VkTimingCounter;\n'
                      'typedef struct {int x;} WdMark;\n' +
                      ''.join(f'extern {decl[:-2]};\n' for decl in declarations) +
                      ''.join(f'PFN_{f} {f};\n' for f in (
                          'vkCmdPipelineBarrier', 'vkDeviceWaitIdle', 'vkGetPhysicalDeviceProperties2',
                          'vkGetPhysicalDeviceFeatures', 'vkGetBufferMemoryRequirements', 'vkGetMemoryFdKHR',
                          'vkMapMemory2KHR', 'vkCreateComputePipelines')))
    exe = tmp / 'render'
    flags = shlex.split(sp.check_output(['pkg-config', '--cflags', 'sdl3', 'vulkan'], text=True))
    sp.run([*shlex.split(os.environ.get('CLANG', 'clang')), '-O1', '-ffunction-sections', '-fdata-sections',
            '-Wl,--gc-sections', '-D_GNU_SOURCE', '-DULAN_RENDER_TEST', '-DVK_NO_PROTOTYPES',
            '-include', header, '-iquote', 'tools', '-Iruntime', '-Iruntime/nvn', *flags, '-Wno-format',
            HERE / 'render.c', '-pthread', '-lm', '-o', exe], cwd=ROOT, check=True)
    return exe


def run(tmp):
    exe = build(tmp)
    env = {k: v for k, v in os.environ.items() if not k.startswith('LARECOMP_')}
    sp.run([exe], cwd=tmp, env=env, check=True, timeout=30)
    sp.run([exe, '0', '0x13b5'], cwd=tmp, env=env, check=True, timeout=5)
    for code, vendor, override, trace in [(2, '0x13b5', None, True), (-4, '0x1010', None, True),
                                          (-1, '0', None, False), (2, '0', '1', True), (2, '0', '2', True),
                                          (2, '0x13b5', '0', False)]:
        opts = env if override is None else dict(env, LARECOMP_VK_DEVLOST_TRACE=override)
        p = sp.run([exe, str(code), vendor], env=opts, cwd=tmp, capture_output=True, text=True, timeout=5)
        log = p.stderr
        assert p.returncode == -signal.SIGABRT and 'FATAL:' in log, log[-500:]
        assert ('mock fault report' in log) == ('device lost' in log) == (code == -4)
        assert ('timed out after 10 s: target=8 submitted=8 completed>=7' in log) == (code == 2)
        assert ('VkResult=-1' in log) == (code == -1)
        events = re.findall(r'\[vk\] seq=(.*)', log)
        assert events == ([f'8 event {i}' for i in range(400)] if trace else [])
        assert ('overwritten=405, omitted=5' in log) == trace
    print('PASS GPU wait, timeout, device loss, other error, trace defaults, overrides and wrap')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as name:
        run(Path(name))
