#!/usr/bin/env python3
import argparse
import collections
import struct
from pathlib import Path

ROW = struct.Struct("<QQ232sQ")


def load(path):
    data = path.read_bytes()
    rows = []
    torn = 0
    for pos in range(0, len(data) - ROW.size + 1, ROW.size):
        n, ns, b, end = ROW.unpack_from(data, pos)
        if not n and not end:
            continue
        if n != end or not n or (n - 1) % 32768 != pos // ROW.size:
            torn += 1
            continue
        s = b.split(b"\0")[0].decode("ascii", "replace")
        a = s.split()
        if len(a) < 2 or any("=" not in part for part in a[2:]):
            torn += 1
            continue
        rows.append((n, ns, a[0], a[1], dict(part.split("=", 1) for part in a[2:]), s))
    rows.sort()
    return rows, torn + int(len(data) != 8388608)


def nums(s):
    return tuple(map(int, s.split(",")))


def classify(f):
    w, h = nums(f["fb"])
    x, y, X, Y = nums(f["ra"])
    b = nums(f["box"])
    d = nums(f["fbd"])
    if not (0 <= x <= X < w and 0 <= y <= Y < h):
        return "渲染区域超界或为空"
    if b[0] > b[2] or b[1] > b[3]:
        return "片元边界倒置"
    if b == d:
        return "一致"
    if tuple(i // 16 for i in b) == tuple(i // 16 for i in d):
        return "像素边界不同，但在同一16×16网格内"
    return "跨16×16网格，需核对硬件粒度"


def analysis(rows, torn=0, tail=8):
    if not rows:
        print("无有效记录")
        return
    cnt = collections.Counter(r[3] for r in rows)
    gaps = rows[-1][0] - rows[0][0] + 1 - len(rows)
    print(
        f"记录 {len(rows)} 条，编号 {rows[0][0]}–{rows[-1][0]}，残缺 {torn}，缺口 {gaps}，截断 {cnt['TRUNCATED']}"
    )
    print("事件", dict(cnt))
    if rows[0][0] > 1:
        print("环形记录已回卷，仅分析保留部分")
    if not cnt["SEND"] or not cnt["FRAG"]:
        print("缺少驱动提交或片元记录，不足以定位")
    if not cnt["API"]:
        print("缺少应用提交标记，不能关联游戏帧号")
    ctx = {}
    jobs = []
    samples = {}
    warns = []
    timeline = {}
    fences = {}
    done = 0
    invalid = set()
    limits = {}
    for n, ns, p, k, f, s in rows:
        if k == "BEGIN":
            ctx[p] = {"meta": [], "jobs": [], "notes": [], "area": None, "api": {}, "vp": None}
            continue
        c = ctx.get(p)
        if k == "QUEUE":
            samples.pop(p, None)
        if k == "GPU":
            samples.setdefault(p, []).append((n, f))
        if k == "FAILED":
            invalid.add(p)
        if k == "API":
            if c:
                c["api"] = f
            if int(f["val"]) and int(f["val"]) == int(f["seq"]):
                timeline[f["sem"]] = int(f["seq"])
            if f["fence"] != "0":
                fences[f["fence"]] = int(f["seq"])
        if k in ("WAIT", "COUNT") and f["r"] == "0" and p in timeline and int(f["val"]) <= timeline[p]:
            done = max(done, int(f["val"]))
        if k == "FENCE" and f["r"] == "0" and p in fences:
            done = max(done, fences[p])
        if not c:
            continue
        if k == "META_BEGIN":
            c["meta"].append(f["op"])
            c["notes"].append(s)
        if k == "META_END" and c["meta"]:
            c["meta"].pop()
        if k == "BAD_MIP":
            warns.append((n, s))
        if k == "LIMIT":
            limits[p] = f
        if k == "META" and "start" in f:
            a = nums(f["start"])
            b = nums(f["end"]) if "end" in f else tuple(x + y for x, y in zip(a, nums(f["size"])))
            lim = limits.pop(p, None)
            if lim and (min(*a, *b) < 0 or any(max(x, y) > z for x, y, z in zip(a, b, nums(lim["extent"])))):
                warns.append((n, "传输矩形需复核（含格式块换算） " + s + " " + str(lim)))
        if k in ("META", "CLEAR", "LIMIT", "CS", "BAD_MIP"):
            c["notes"].append(s)
        if k == "RENDER":
            x, y, w, h = nums(f["ra"])
            c["area"] = (x, y, w, h)
            c["att"] = []
            c["origin"] = "/".join(c["meta"]) or "graphics"
            c["render"] = s
            if min(x, y) < 0 or min(w, h) <= 0:
                warns.append((n, "无效原始区域 " + s))
        if k == "ATT" and c["area"]:
            x, y, w, h = c["area"]
            W, H = nums(f["size"])
            c["att"].append(s)
            if x + w > W or y + h > H:
                warns.append((n, "原始区域超出视图 " + str(c["area"]) + " " + s))
        if k == "VP":
            c["vp"] = s
        if k == "FRAG":
            tag = classify(f)
            if tag not in ("一致", "像素边界不同，但在同一16×16网格内"):
                warns.append((n, tag + " " + s))
            details = c["notes"][-10:] + [c.get("render"), *c.get("att", []), c["vp"]]
            c["jobs"].append((n, ns, f, s, c.get("origin", "?"), tag, details))
            c["notes"] = []
        if k == "SEND":
            for j in c["jobs"]:
                rel = int(j[2]["rel"])
                point = int(f["base"]) + rel
                valid = f["valid"] == "1" and rel < int(f["n"])
                jobs.append((f["q"], point, valid, c["api"], j, n))
    print("已观察到成功等待或计数器确认的提交下界", done or "未知")
    print("待复核区域", len(warns), "条。16×16 仅作几何对照，fbd 是依据驱动逻辑推算的边界。")
    for n, msg in warns[-10:]:
        print(" ", n, msg)

    def show(item, full=False):
        q, pt, valid, api, j, _ = item
        n, ns, f, s, op, tag, details = j
        print(
            f" #{n} t={ns / 1e9:.6f} q={q} 前置计数={pt if valid else '?'} seq={api.get('seq', '?')} frame={api.get('frame', '?')} {op} {tag} {s}"
        )
        if full:
            for d in filter(None, details):
                print("    ", d)

    suspect = [j for j in jobs if j[4][5] not in ("一致", "像素边界不同，但在同一16×16网格内")]
    print("已关联提交的异常或跨网格片元任务组", len(suspect))
    for j in suspect[-8:]:
        show(j, True)
    print("按驱动提交顺序，最近片元任务组")
    for j in jobs[-tail:]:
        show(j)
    if not samples:
        print("无 GPU 故障快照，最后提交不能当作出错任务。")
    for q, ss in samples.items():
        n, f = ss[0]
        v = int(f["frag"])
        print("队列", q, "首个 GPU 快照", n, f)
        refs = [r for r in rows if r[2] == q and r[3] == "PROGRESS" and r[0] < n and r[4]["err"] == "0,0,0"]
        if refs:
            low = int(refs[-1][4]["frag"])
            print("先前无报错采样", refs[-1][0], "片元计数", low)
            if low > v:
                print("计数回退，跳过计数定位。")
                continue
        if any(int(e, 16) for e in f["err"].split(",")) or len({a["frag"] for _, a in ss}) != 1:
            print("同步对象报错或计数仍在变化，可能已传播失败，以下只作邻域参考。")
        if torn or gaps or cnt["TRUNCATED"] or q in invalid or any(not j[2] for j in jobs if j[0] == q):
            print("提交链不完整或含次级命令，跳过计数定位。")
            continue
        js = [j for j in jobs if j[0] == q and j[-1] <= n]
        if not js:
            print("快照缺少可关联的片元任务")
            continue
        near = min(range(len(js)), key=lambda i: abs(js[i][1] - v))
        if js[near][1] != v:
            print("计数未精确对应片元任务，可能落在屏障、队尾或记录之外。")
        print("片元计数邻域（仅候选，时间为 CPU 记录时刻）")
        for j in js[max(0, near - 2) : near + 3]:
            show(j, True)
    print("最近等待、返回与故障事件")
    for n, ns, p, k, f, s in [
        r for r in rows if r[3] in ("RETURN", "COUNT", "WAIT", "FENCE", "GPU", "FAILED", "LOST")
    ][-12:]:
        print(f" {n} {ns / 1e9:.6f} {s}")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("path", type=Path)
    a.add_argument("--raw", action="store_true")
    a.add_argument("--tail", type=int, default=8)
    args = a.parse_args()
    d = args.path
    path = d / "events.bin" if d.is_dir() else d
    if not path.is_file() or path.stat().st_size > 8388608:
        a.error("expected a PanVK ring file up to 8 MiB")
    rows, torn = load(path)
    if not rows:
        a.error("no complete events in the ring")
    if args.raw:
        for n, ns, _, _, _, s in rows:
            print(n, ns, s)
        return
    analysis(rows, torn, max(1, args.tail))
    k = path.parent / "kernel.log"
    if k.exists():
        lines = k.read_text(errors="replace").splitlines()
        hits = [i for i, line in enumerate(lines) if "TILE_RANGE_FAULT" in line]
        print("内核 TILE_RANGE_FAULT 条数", len(hits))
        for i in hits[:2]:
            print("\n".join(lines[max(0, i - 2) : i + 4]))


if __name__ == "__main__":
    main()
