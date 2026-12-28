#!/usr/bin/env python3
"""Rebuild only diagnostic G610 objects. No ninja build rules are executed."""

import argparse
import difflib
import json
import os
import shlex
import subprocess as sp
from pathlib import Path

D = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
for name in ("mesa-src", "mesa-build", "out"):
    parser.add_argument("--" + name, required=True, type=Path)
args = parser.parse_args()
S, B, OUTPUT = (p.resolve() for p in (args.mesa_src, args.mesa_build, args.out))
if any(p == OUTPUT or p in OUTPUT.parents for p in [S, B]):
    parser.error("Choose an output directory outside both Mesa trees")
if any(ch.isspace() or ch == ":" for ch in str(OUTPUT)):
    parser.error("LD_PRELOAD requires an output path without spaces or colons")
if not __debug__:
    parser.error("Do not disable assertions when validating Mesa build commands")
os.chdir(B)


def output(*args):
    return sp.check_output(args, text=True).strip()


def run(*args):
    sp.run(args, check=True)


if output("git", "-C", S, "rev-parse", "HEAD") != "31ffcd5c6056fe6c07d7fca86ecef1ba7fc49183" or output(
    "git", "-C", S, "status", "--porcelain", "--untracked-files=no"
):
    raise SystemExit("Mesa revision/working tree changed. Review hooks first.")
if Path(output("git", "-C", S, "rev-parse", "--show-toplevel")).resolve() != S:
    parser.error("Expected the root of a Mesa checkout")
if OUTPUT.exists():
    parser.error("--out must be a fresh directory")
OUTPUT.mkdir(mode=0o700, parents=True)
lib = OUTPUT / "libtile.so"
run(
    "cc",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-shared",
    "-fPIC",
    "-O2",
    D / "recorder.c",
    "-o",
    lib,
    "-pthread",
    "-ldl",
)
cmds = json.loads(Path("compile_commands.json").read_text())
va = "src/panfrost/vulkan/libpanvk_v10.a"
objs = output("ar", "t", va).splitlines()
changes = []


def before(key, code):
    global text
    if text.count(key) != 1:
        raise ValueError((key, text.count(key)))
    text = text.replace(key, code + "\n" + key)


def insert(name, code):
    start = text.index("\npanvk_per_arch(" + name + ")(")
    idx = text.index("VK_FROM_HANDLE(panvk_cmd_buffer, cmdbuf, commandBuffer);", start)
    if idx > text.index("\n}", start):
        raise ValueError(name)
    pos = text.index("\n", idx) + 1
    return text[:pos] + code + "\n" + text[pos:]


def compile_copy():
    target = OUTPUT / Path(obj).name
    src = target.with_suffix("")
    src.write_text('#include "diag.h"\n' + text)
    changes.extend(
        difflib.unified_diff(
            original.splitlines(True), text.splitlines(True), fromfile=str(path), tofile=str(src)
        )
    )
    (entry,) = [e for e in cmds if e.get("output") == obj or (" -o " + obj + " ") in e["command"]]
    if (Path(entry["directory"]) / entry["file"]).resolve() != path.resolve():
        raise SystemExit("Mesa build does not match --mesa-src: " + str(path))
    args = shlex.split(entry["command"])
    args = args[: args.index("-MD")]
    assert "-DPAN_ARCH=10" in args
    run(*args, "-I" + str(D), "-iquote", path.parent, "-Werror=format", "-c", src, "-o", target)
    objs[objs.index(obj)] = str(target)


for name in [
    "csf/panvk_vX_cmd_buffer",
    "panvk_vX_cmd_draw",
    "csf/panvk_vX_cmd_draw",
    "panvk_vX_cmd_meta",
    "csf/panvk_vX_cmd_dispatch",
    "csf/panvk_vX_gpu_queue",
]:
    path = S / "src/panfrost/vulkan" / (name + ".c")
    obj = va + ".p/" + name.replace("/", "_") + ".c.o"
    original = text = path.read_text()
    if name.endswith("_cmd_buffer"):
        before(
            "   vk_command_buffer_begin(&cmdbuf->vk, pBeginInfo);", "   td_begin(cmdbuf,cmdbuf->vk.level);"
        )
        before(
            "   flush_sync_points(cmdbuf);",
            "   td_end(cmdbuf,cmdbuf->state.cs[PANVK_SUBQUEUE_FRAGMENT].relative_sync_point,1);",
        )
        before("   flush_sync_points(primary);", '   td_log(primary,"SECONDARY"); td_end(primary,0,0);')
    elif name == "panvk_vX_cmd_draw":
        before('#include "pan_desc.h"', '#include "pan_afbc.h"')
        before(
            "   const struct pan_fb_bbox ra_px =",
            r"""   const VkRect2D td_ra=pRenderingInfo->renderArea;
   td_log(cmdbuf,"RENDER ra=%d,%d,%u,%u layers=%u mask=%x flags=%x",td_ra.offset.x,td_ra.offset.y,td_ra.extent.width,td_ra.extent.height,pRenderingInfo->layerCount,pRenderingInfo->viewMask,pRenderingInfo->flags);
   for(unsigned k=0;k<pRenderingInfo->colorAttachmentCount+2;k++) {
      const VkRenderingAttachmentInfo *a=k==0?pRenderingInfo->pDepthAttachment:k==1?pRenderingInfo->pStencilAttachment:&pRenderingInfo->pColorAttachments[k-2];
      if(!a || !a->imageView) continue;
      for(unsigned j=0;j<2;j++) {
         if(j && (!a->resolveMode || !a->resolveImageView)) continue;
         VK_FROM_HANDLE(panvk_image_view, tv, j?a->resolveImageView:a->imageView);
         const struct vk_image_view *v=&tv->vk;
         const struct vk_image *im=v->image;
         td_log(cmdbuf,"ATT slot=%d resolve=%u img=%lx size=%u,%u mip=%u layer=%u,%u fmt=%u samples=%u mod=%lx afbc=%d ops=%u,%u",(int)k-2,j,(unsigned long)im,v->extent.width,v->extent.height,v->base_mip_level,v->base_array_layer,v->layer_count,v->format,im->samples,(unsigned long)im->drm_format_mod,(int)drm_is_afbc(im->drm_format_mod),a->loadOp,a->storeOp);
      }
   }""",
        )
    elif name.endswith("_cmd_draw"):
        before(
            "   if (dyn_gfx_state_dirty(cmdbuf, VP_VIEWPORTS) ||\n       dyn_gfx_state_dirty(cmdbuf, VP_SCISSORS)) {",
            r"""   if(dyn_gfx_state_dirty(cmdbuf, VP_VIEWPORTS) || dyn_gfx_state_dirty(cmdbuf, VP_SCISSORS))
      td_log(cmdbuf,"VP vp=%.8g,%.8g,%.8g,%.8g sc=%d,%d,%u,%u",(double)viewport->x,(double)viewport->y,(double)viewport->width,(double)viewport->height,scissor->offset.x,scissor->offset.y,scissor->extent.width,scissor->extent.height);""",
        )
        before(
            "      cs_move32_to(b, cs_sr_reg32(b, FRAGMENT, BBOX_MIN),\n                   pack_32_2x16(fb->tiling_area_px.min_x,",
            r"""      const struct pan_fb_bbox t=fb->tiling_area_px, r=fb->render_area_px;
      struct pan_fb_bbox f={0};
      if(fb->width_px && fb->height_px && pan_fb_bbox_is_valid(t))
         f=pan_fb_bbox_clamp(t,pan_fb_bbox_from_xywh(0,0,fb->width_px,fb->height_px));
      td_log(cmdbuf,"FRAG rel=%u fb=%u,%u ra=%u,%u,%u,%u fbd=%u,%u,%u,%u box=%u,%u,%u,%u tilepx=%u layers=%u",cmdbuf->state.cs[PANVK_SUBQUEUE_FRAGMENT].relative_sync_point,fb->width_px,fb->height_px,r.min_x,r.min_y,r.max_x,r.max_y,f.min_x,f.min_y,f.max_x,f.max_y,t.min_x,t.min_y,t.max_x,t.max_y,fb->tile_size_px,cmdbuf->state.gfx.render.layer_count);""",
        )
    elif name.endswith("_cmd_meta"):
        before(
            "static bool\ncopy_to_image_use_gfx_pipeline",
            r"""static void td_meta_exit(struct panvk_cmd_buffer **p){td_log(*p,"META_END");}
""",
        )
        for op in ("Blit", "Copy", "Resolve"):
            info = "p" + op + "ImageInfo"
            code = (
                '   struct panvk_cmd_buffer *tm __attribute__((cleanup(td_meta_exit)))=cmdbuf;\n   td_log(cmdbuf,"META_BEGIN op='
                + op
                + '");\n   for(unsigned ti=0;ti<'
                + info
                + "->regionCount;ti++){\n      const __typeof__(*"
                + info
                + "->pRegions) *tr=&"
                + info
                + "->pRegions[ti];\n"
            )
            for side in ["src", "dst"]:
                sub = "tr->" + side + "Subresource"
                off = "tr->" + side + "Offset"
                fields = [f"{sub}.{x}" for x in ("mipLevel", "baseArrayLayer", "layerCount")]
                if op == "Blit":
                    fields += [f"{off}s[{i}].{x}" for i in [0, 1] for x in "xyz"]
                else:
                    fields += [off + "." + x for x in "xyz"] + [
                        "tr->extent." + x for x in ["width", "height", "depth"]
                    ]
                dims = "end=%d,%d,%d" if op == "Blit" else "size=%u,%u,%u"
                code += f"""      VK_FROM_HANDLE(panvk_image, t{side}, {info}->{side}Image);
      if({sub}.mipLevel<t{side}->vk.mip_levels) {{
         const VkExtent3D e=vk_image_mip_level_extent(&t{side}->vk,{sub}.mipLevel);
         td_log(cmdbuf,"LIMIT side={side} extent=%u,%u,%u layers=%u fmt=%u",e.width,e.height,e.depth,t{side}->vk.array_layers,t{side}->vk.format);
      }} else td_log(cmdbuf,"BAD_MIP side={side} levels=%u",t{side}->vk.mip_levels);
"""
                code += (
                    f'      td_log(cmdbuf,"META op={op} side={side} img=%lx mip=%u layer=%u,%u start=%d,%d,%d {dims}",(unsigned long){info}->{side}Image,'
                    + ",".join(fields)
                    + ");\n"
                )
            text = insert("Cmd" + op + "Image2", code + "   }")
        text = insert(
            "CmdClearAttachments",
            '   for(unsigned i=0;i<rectCount;i++) td_log(cmdbuf,"CLEAR ra=%d,%d,%u,%u layer=%u,%u",pRects[i].rect.offset.x,pRects[i].rect.offset.y,pRects[i].rect.extent.width,pRects[i].rect.extent.height,pRects[i].baseArrayLayer,pRects[i].layerCount);',
        )
        for op in ("ClearDepthStencilImage", "ClearColorImage"):
            text = insert(
                "Cmd" + op,
                '   struct panvk_cmd_buffer *tm __attribute__((cleanup(td_meta_exit)))=cmdbuf;\n   td_log(cmdbuf,"META_BEGIN op='
                + op
                + '");\n   for(unsigned i=0;i<rangeCount;i++) td_log(cmdbuf,"META op='
                + op
                + ' img=%lx mip=%u layer=%u,%u",(unsigned long)image,pRanges[i].baseMipLevel,pRanges[i].baseArrayLayer,pRanges[i].layerCount);',
            )
        before(
            "   vk_meta_resolve_rendering(&cmdbuf->vk,", '   td_log(cmdbuf,"META_BEGIN op=ResolveRendering");'
        )
        text = text.replace(
            "   vk_meta_resolve_rendering(&cmdbuf->vk, &dev->meta, &render_info);",
            '   vk_meta_resolve_rendering(&cmdbuf->vk, &dev->meta, &render_info);\n   td_log(cmdbuf,"META_END");',
        )
    elif name.endswith("_cmd_dispatch"):
        text = insert(
            "CmdDispatchBase", '   td_log(cmdbuf,"CS groups=%u,%u,%u",groupCountX,groupCountY,groupCountZ);'
        )
        text = insert("CmdDispatchIndirect", '   td_log(cmdbuf,"CS indirect=1");')
    else:
        before(
            "      uint32_t flush_id = panthor_kmod_get_flush_id(dev->kmod.dev);",
            "      td_submit(submit->queue,cmdbuf);",
        )
        before(
            "VkResult\npanvk_per_arch(gpu_queue_submit)",
            r"""static void td_sample(void *p,const char *reason)
{
   struct panvk_gpu_queue *q=p;
   panvk_priv_mem_readback_array(q->syncobjs,0,struct panvk_cs_sync64,PANVK_SUBQUEUE_COUNT,s) {
      td_log(q,"%s reason=%s vt=%lu frag=%lu cs=%lu err=%x,%x,%x",reason[0]=='p'?"PROGRESS":"GPU",reason,(unsigned long)s[0].seqno,(unsigned long)s[1].seqno,(unsigned long)s[2].seqno,s[0].error,s[1].error,s[2].error);
   }
}
""",
        )
        before(
            "   panvk_queue_submit_init(&submit, vk_queue);",
            '   static _Thread_local unsigned td_steps;\n   if(!(td_steps++ & 15)) td_sample(container_of(vk_queue, struct panvk_gpu_queue, vk),"pre");',
        )
        before(
            "   queue->vk.driver_submit = panvk_per_arch(gpu_queue_submit);", "   td_queue(queue,td_sample);"
        )
        before("   cleanup_queue(queue);\n   destroy_group(queue);", "   td_untrack(queue);")
        before(
            '            return vk_queue_set_lost(&queue->vk, "CS_FAULT");',
            '            td_sample(queue,"cs_fault");',
        )
        before(
            '   vk_queue_set_lost(&queue->vk,\n                     "group state:',
            '   td_sample(queue,"group_fault");',
        )
        before(
            "   result = panvk_queue_submit_ioctl(&submit);",
            '   td_log(submit.queue,"IOCTL n=%u",vk_submit->command_buffer_count);',
        )
        before(
            "   panvk_queue_submit_cleanup_storage(&submit, &stack_storage);",
            '   if(result!=VK_SUCCESS) td_log(submit.queue,"FAILED r=%d",result);',
        )
    compile_copy()
(OUTPUT / "hooks.diff").write_text("".join(changes))
so = "src/panfrost/vulkan/libvulkan_panfrost.so"
link = shlex.split(output("ninja", "-t", "commands", so).splitlines()[-1])
assert link[1:3] == ["-o", so] and link.count(va) == 1
out = OUTPUT / "libvulkan_tile_diag.so"
link[2] = str(out)
i = link.index(va)
link[i : i + 1] = objs
link[link.index("-Wl,-soname,libvulkan_panfrost.so")] = "-Wl,-soname," + out.name
run(*link, lib, "-Wl,-z,defs")
icd = {"file_format_version": "1.0.0", "ICD": {"api_version": "1.4.0", "library_path": str(out)}}
(OUTPUT / "diag.json").write_text(json.dumps(icd, indent=2) + "\n")
print(out)
