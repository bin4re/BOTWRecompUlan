#!/usr/bin/env python3
"""CPU-only test. No physical device enumeration, command submission or game start."""

import argparse
import contextlib
import io
import os
import subprocess as sp
import tempfile
from pathlib import Path

from analyze import analysis, classify, load
from capture import D, check_driver, kernel

FAKE = r"""
#include <vulkan/vulkan.h>
VkResult vkQueueSubmit2(VkQueue q,uint32_t n,const VkSubmitInfo2 *s,VkFence f){return VK_SUCCESS;}
VkResult vkWaitSemaphores(VkDevice d,const VkSemaphoreWaitInfo *w,uint64_t t){return w->pValues[0]==102?VK_ERROR_DEVICE_LOST:VK_SUCCESS;}
"""
MAIN = r"""
#include "diag.h"
#include <vulkan/vulkan.h>
#include <unistd.h>
#include <assert.h>
static unsigned seq=101;
uint64_t renderer_present_count(void){return seq+500;}
uint64_t vk_pending_seq(void){return seq;}
static void snapshot(void *p,const char *reason){td_log(p,"GPU reason=%s vt=23 frag=8 cs=3 err=0,59,0",reason);}
int main(void){
    void *q=(void*)0x1234,*cb=(void*)0x5678;
    for(int i=0;i<33000;i++)td_log(q,"FILL i=%d",i);
    td_queue(q,snapshot);
    for(;seq<=102;seq++){
        td_begin(cb,0);
        if(seq==102){
            td_log(cb,"META_BEGIN op=Blit");
            td_log(cb,"LIMIT side=src extent=50,33,1 layers=1 fmt=37");
            td_log(cb,"META op=Blit side=src start=50,33,0 end=0,0,1");
        }
        td_log(cb,"RENDER ra=0,0,50,33 layers=1 mask=0 flags=0");
        td_log(cb,"ATT slot=0 size=50,33 afbc=1");
        td_log(cb,"FRAG rel=2 fb=50,33 ra=0,0,49,32 fbd=0,0,49,32 box=0,0,63,47 tilepx=256 layers=1");
        if(seq==102)td_log(cb,"META_END");
        td_end(cb,5,1);
        VkCommandBufferSubmitInfo ci={.commandBuffer=cb};
        VkSemaphoreSubmitInfo si={.semaphore=(VkSemaphore)0x777,.value=seq};
        VkSubmitInfo2 sub={.commandBufferInfoCount=1,.pCommandBufferInfos=&ci,.signalSemaphoreInfoCount=1,.pSignalSemaphoreInfos=&si};
        assert(!vkQueueSubmit2(q,1,&sub,0));td_submit(q,cb);
        VkSemaphoreWaitInfo w={.semaphoreCount=1,.pSemaphores=&si.semaphore,.pValues=&si.value};
        assert(vkWaitSemaphores(0,&w,0)==(seq==101?VK_SUCCESS:VK_ERROR_DEVICE_LOST));
    }
    td_begin(cb,0);td_end(cb,0,0);td_end(cb,1,1);td_submit(q,cb);
    td_untrack(q); _exit(0);
}
"""


def report(rows, torn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        analysis(rows, torn)
    return out.getvalue()


def test():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver-dir", type=Path, help="Additionally check the specified ICD loader ABI")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Do not disable assertions during selftest")
    if args.driver_dir:
        check_driver(args.driver_dir.resolve())
    env = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="panvk-selftest-") as tmp:
        LIB = Path(tmp) / "libtile.so"
        sp.run(
            [
                "cc",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-shared",
                "-fPIC",
                "-O2",
                D / "recorder.c",
                "-o",
                LIB,
                "-pthread",
                "-ldl",
            ],
            check=True,
        )
        env["LD_PRELOAD"] = str(LIB)
        d = Path(tmp)
        ring = d / "events.bin"
        env["ULAN_RING"] = str(ring)
        sp.run(
            ["cc", "-x", "c", "-", "-shared", "-fPIC", "-o", d / "fake.so"], input=FAKE, text=True, check=True
        )
        sp.run(
            ["cc", "-I", D, "-rdynamic", "-x", "c", "-", "-x", "none", d / "fake.so", LIB, "-o", d / "mock"],
            input=MAIN,
            text=True,
            check=True,
        )
        sp.run([d / "mock"], env=env, check=True)
        rows, bad = load(ring)
        assert len(rows) == 32768 and rows[0][0] > 1 and not bad
        sends = [r[4] for r in rows if r[3] == "SEND"]
        assert [s["base"] for s in sends] == ["1", "6", "11"] and sends[-1]["valid"] == "0"
        msg = report(rows, bad)
        print(msg[-1350:])
        assert (
            "前置计数=8 seq=102 frame=602 Blit" in msg
            and "提交下界 101" in msg
            and "待复核区域 0 条" in msg
            and "片元计数邻域" in msg
            and "同步对象报错" in msg
        )
        assert "无 GPU 故障快照" in report([r for r in rows if r[3] != "GPU"], 0)
        with ring.open("r+b") as f:
            f.seek((rows[-1][0] - 1) % 32768 * 256 + 248)
            f.write(bytes(8))
        rows, bad = load(ring)
        assert bad == 1 and "跳过计数定位" in report(rows, bad)
        f = dict(fb="50,33", ra="0,0,49,32", fbd="0,0,49,32", box="0,0,63,47")
        assert "同一" in classify(f)
        f.update(box="0,0,79,47")
        assert "跨" in classify(f)
        f.update(ra="0,0,65535,0")
        assert "超界" in classify(f)
        data = io.BytesIO()
        kernel([b"ignored\n", b"panthor: TILE_RANGE_FAULT\n", b"info=0x200000\n"], data)
        assert b"ignored" not in data.getvalue() and b"0x200000" in data.getvalue()
        print(
            "PASS: mock submit/wait/device loss, reuse, barriers, secondary, wrap, partial record, bounds, kernel filter"
        )


if __name__ == "__main__":
    test()
