# 幽兰本真实场景测量方法

适用于 Linux 1.9.0 基准。固定机位检查要求运行时包含 `6219c26` 或后续版本。只有脚本更新而仍指定旧二进制，并不能加上运行时位置保护。环境安装与工具选项见[开发指南](ulan.md)，实例见[第十三轮实验](../records/2026-12-29-04-rk3588-scene.md)。

## 1. 先规定要回答的问题

| 问题 | 试验 | 可以比较 | 不能推断 |
|---|---|---|---|
| 渲染改动是否提速 | 同存档、同输入缓存、同机位正反序 | 全窗口 FPS、帧时分位数、跳绘 | 其他场景同样获益 |
| 走进新区域是否卡顿 | 同起点和输入脚本，多次独立进程 | 长帧数、最慢帧、路线、构建耗时 | 每一帧都绘制了相同内容 |
| 预热是否有效 | 同程序、同存档，单独改变一层缓存 | 首次接触成本与复跑差异 | 运行时代码变快了 |
| 能否持续运行 | 同一进程、同机位连续 600 秒 | 分段趋势、丢设备、重置 | 数小时移动和战斗稳定性 |

先决定输入、窗口和排除规则，再看成绩。不能因慢帧、编译或结果不符合预期而删除一次通过校验的窗口。单次窗口只能报告观察值，尤其不要用一次最大值替代多次对照。

## 2. 数据隔离和版本证据

1. 在干净工作树构建基准，不覆盖日常程序。测试前记录 `git rev-parse HEAD`、`git status --short`、二进制 SHA-256、驱动库而非仅 ICD 文件的 SHA-256、内核版本和设备名。脏工作树另存补丁指纹。保留 `run.json`，不要依赖运行时可能为 `standalone` 的提交字段。
2. 使用自己可正常到达目标地区的存档副本。初始台地进度可能触发强制返回。不要在日常存档上修改进度、位置或时间。测试机位是副本的输入，不是让玩家在日常游戏里传送的命令。
3. 工具每次复制设置、存档和应用缓存，运行时再生成场景用的临时存档。`extracted` 是共享链接，不是隔离副本。只运行可信程序，勿修改链接目标。测试完比对源目录文件清单和内容指纹。不要公开整个结果目录、存档、缓存、截图或游戏资源。
4. 终止其他游戏实例和构建任务，保持相同桌面、供电、温度范围和显示刷新率。没有温度读数时记为未知。SSH 使用同一用户已登录的图形会话，并给 `bench` 加 `--systemd`。实验不要多进程并跑。

在仓库根目录执行，替换 `data` 和 `icd` 为本机绝对路径。下例从同一输入副本独立启动，不把 A 产生的缓存传给 B。

```sh
set -eu
umask 077
make -j5 build/botwrecomp
work=$(mktemp -d "$HOME/ulan-scene.XXXXXXXX")
data=/absolute/path/to/private/v190
icd=/absolute/path/to/panfrost_devel.json
bin="$PWD/build/botwrecomp"
ulan() { python3 -B tools/ulan/ulan.py "$@"; }
bench() { ulan bench --binary "$bin" --data "$data" --icd "$icd" --systemd "$@"; }
git rev-parse HEAD; git status --short; uname -r; sha256sum "$bin"
ulan doctor --data "$data" --icd "$icd"
printf '%s\n' '{"scene":"center","pos":[1824,220,1002],"time":165,"weather":0,"yaw":180,"pitch":-10}' > "$work/center.json"
center() { bench --scene-file "$work/center.json" --sync-shaders --window 24 "$@"; }
center --out "$work/preflight"   # 预检；不执行游戏
```

## 3. 如何确认确实测到了目标地点

第十三轮曾在村内看到地名，实测却在台地。角色在到达检查后被事件移走，随后原地站定，因此窗口内位移是零。必须同时检查**绝对位置**和**相对窗口起点的位移**。

| 阶段 | 核对事项 | 失败处理 |
|---|---|---|
| 载入与到达 | 主地图，X 和 Z 各自与目标相差小于 1；15 秒到达上限 | 核对坐标、存档进度、地图和重生点 |
| 落地与相机 | 等待 3 秒；相机各轴误差小于 0.5°，正常相机上限 30 秒 | 相机没对准就作废，不能换用相邻视角 |
| 预热 | 默认至少 5 秒、平静期 3 秒、上限 15 秒；事件可能重新计时 | 达预热上限不等于无编译，检查窗口报告 |
| 固定机位全程、动态机位预热 | 自预热起每次基准输入回调检查主地图、玩家和世界指针，X/Z 到请求点的平面距离有限且不超过 3 | `position` 失败，记录实测和请求 X/Z，不使用其帧率 |
| 窗口起点 | 日志必须有 `[benchmark] measurement position`；Y 随落地变化，单独核对所在楼层、桥面或地面 | 缺少起点证据的历史跨区测量不作有效对照 |
| 测量期间 | 目标 30 FPS，处于可玩世界，无新事件 | 事件、中断、离开世界、目标变化均作废 |
| 固定机位终点 | 相对位移不超过 3、相机误差不超过 2°、锁时误差不超过 0.01、天气一致 | 原因写入 `report.json`，保留失败现场 |

示例：村中心请求 `[1824,220,1002]`，落地 `[1824,218.51,1002]` 合理；若看到 `[-1021.73,253.30,1792.60]`，即使没有移动也是错误地点。X/Z 校验不能区分同平面的上下楼层。先独立截帧核对地标、角色、遮挡、视角及天气；正式窗口关闭截帧、验证层和 GPU 时间戳。截图只能证明截帧时的位置。

## 4. 固定机位正反序和长测

```sh
old() { center --staged-cs --split-us 9000 --out "$work/A" --run; }
new() { center --out "$work/B" --run; }
old; new; new; old
ulan compare "$work/A" "$work/B"
bench --scene-file "$work/center.json" --window 600 --sync-shaders --out "$work/long" --run
ulan stats "$work/long"
```

A 用同一程序模拟旧策略，并非运行历史二进制。B 采用默认值。该例比较的是组合策略；如需归因，另做只改一个参数的对照。第十三轮反序用了长测后的另一份缓存，故与首轮分表解读。上例固定缓存，适合新实验。改动较小建议至少三组配对，报告每组差值和胜数，必要时交替起始顺序。先检查分组指纹，工具拒绝的混杂组不要强行合并。

长测按每帧开始时刻分成五个 120 秒段，跨界帧完整放在起始段。每段列帧数、总帧时、FPS、P99、最大值、超过 100 ms 帧数。检查完整窗口帧数等于各段之和。同步收集测试时段的内核 GPU 故障、重置和内存耗尽记录；无日志权限应明说，不得填写零。退出前后对比设备状态，区分编译突发、持续降频和进程异常。

## 5. 村内移动与战斗取证

**`--scene-file` 只定义一个机位。把场景命名为 `walk` 不会自动走路。** 第十四轮增加 `bench --village-walk`，单独选择，不能同时传机位、`--all` 或 `--scene-file`，只接受 38 秒窗口。第十三轮两项战斗仍是独立实验协议，不是内置命令。沿用第 2 节的 Bash 会话和变量：

```sh
bench --village-walk --sync-shaders --out "$work/walk"         # 先看输入与指纹
bench --village-walk --sync-shaders --out "$work/walk" --run
ulan stats "$work/walk"
grep -hE 'measurement position|^\[walk-v1\]' "$work"/walk/*/v190/botwrecomp.log
```

核对 `run.json` 和报告结果的 `route` 都是 `village-walk-v1`。新脚本拒绝没有路线证据的旧程序。预热按固定机位检查，窗口内才写入摇杆；测量和收尾时仍检查主地图及 X/Z 距请求点不超过 55。收尾停止输入约 1 秒，再检查相机可读、时间、天气、距实测起点净位移至少 5。因起点允许偏差 3，脚本判定净位移上限为 58。逐秒日志 `valid` 指相机可读性；另核对终点 `end` 和 `moved`。半径只用于排除明显错误，不证明轨迹完全相同。

| 路线 | 起点 XYZ，偏航/俯仰 | 窗口与输入协议 |
|---|---|---|
| 村中移动 | `1824 220 1002`，180°/−10° | 38 秒；仅在测量窗口写入左摇杆 Y=21000、右摇杆 X=12500 |
| 遭遇战一 | `-877 212 1809`，0°/−10° | 12 秒；持续 ZL，前 1.6 秒左摇杆 Y=19500，每 0.8 秒的前 0.2 秒按 Y |
| 遭遇战二 | `-805 186 1724`，0°/−10° | 同上，另核对敌人是否存活、装备、血量及武器破碎事件 |

时间 165、天气 0。第十三轮动态诊断程序单独将相机等待上限设为 100 秒，非正式默认。输入时间从窗口开始计，不包括预热。记录窗口开始、每秒和退出位置、偏航、俯仰与事件状态。动态路线不能沿用静止的终点约束，仍要检查正确起点、地图、合法轨迹、事件、锁时、天气和目标帧率。为新路线事先定义允许范围、最小移动量或目标地标。碰撞、卡墙、重生、转场、敌人未出现和攻击未生效应记录并分组或作废。战斗取证另跑，必须看见目标与交互，不能只凭按键断定发生战斗。

净位移用首尾 X/Z 距离，采样折线长度用相邻采样距离求和；后者会漏掉采样间的转弯，不是真实行走里程。按时间注入摇杆不会锁定轨迹。相同输入、不同帧率可能在不同时间进入同一场景，不能按帧号直接做逐像素或逐帧速度对照。报告起终点、持续时间、走过的区域和路径差异，必要时按地标分段。

## 6. 分清缓存、跳绘与长帧

- 应用缓存包括 SPIR-V 和 Vulkan 管线快照，驱动还可能使用 Mesa 磁盘缓存。默认每次复制同一份应用缓存，另设新的 `XDG_CACHE_HOME`。`--cold` 使用空应用缓存，不清操作系统页缓存。复用上次运行的应用缓存不等于复用 Mesa 缓存，也不等于零编译。
- 预热实验应保留不可变原始输入、每次输出及继承关系。只复用可信的私有缓存副本，不把整份测试存档拷回日常目录。驱动、游戏版本、翻译选项或硬件变化后重新验证兼容性。记录额外预热时长，不能只展示预热后的成绩。
- 同步对照使用 `--sync-shaders`，另测日常异步路径，不能混在一组。同步仍可有后台可选任务。查 `skipped_draws`、`skipped_building` 和 `shader_compiles`；有跳绘的窗口不能用于证明等画质提速。`shader_compiles` 包含创建管线等工作，不代表每次都把 GLSL 编译成 SPIR-V。
- 只汇总 `run.json` 成功、报告完成且目标结果 `status=ok` 的测量。`frames.csv` 仅取 `window=1`，检查帧号连续、数量和场景名与报告一致。FPS 为 `1000×帧数/总毫秒`，P99 取升序下标 `floor((n−1)×0.99)`，另列最慢 1% 换算的帧率。完整成绩保留所有长帧，列出超过 66.67、100、200 ms 的数量或比例。
- 分析时先按 `period_ms` 排序，核对 `builds`、`build_ns`、`build_wait_ns`、`gpu_wait_ns`、`texture_upload_ns`、文件读取、管线淘汰和重建。`*_ns` 除以一百万换算毫秒。构建累计可跨线程、可有嵌套，与等待时间不能直接相加。`gpu_wait_ns` 是主机等待，不是 GPU 总执行时间。若要区分源编译和驱动创建，另跑分阶段计时，再用去掉计时的程序确认。

## 7. 复查单次运行

下例选择一个实际子目录，打印位置证据和最慢的五帧。若一组包含多个子目录，逐个检查，不要只挑最快的一个。工具 `stats` 和 `compare` 仍是正式统计入口。

```sh
for run in "$work"/A/*; do
    [ -f "$run/run.json" ] || continue
    grep -F '[benchmark] measurement position' "$run/v190/botwrecomp.log"
    python3 - "$run" <<'PY'
import csv, json, pathlib, sys
p = pathlib.Path(sys.argv[1]); out = p / 'test.scene.out'
m = json.loads((p / 'run.json').read_text())
report = json.loads((out / 'report.json').read_text())
r, = report['results']
assert m['status'] == 'ok' and report['status'] == 'done' and r['status'] == 'ok'
with (out / 'frames.csv').open() as f:
    rows = [x for x in csv.DictReader(f) if x['window'] == '1']
assert rows and len(rows) == r['frames']
assert all(x['scene'] == r['scene'] == m['scene'] for x in rows)
assert all(int(x['frame']) == int(rows[0]['frame']) + i for i, x in enumerate(rows))
for x in sorted(rows, key=lambda x: float(x['period_ms']), reverse=True)[:5]:
    print(x['frame'], x['period_ms'], x['builds'], x['build_ns'], x['gpu_wait_ns'])
PY
done
```

交付时提供版本、设备、输入及缓存来源、测试顺序、有效和作废的窗口数、作废原因、均值与尾部帧时、跳绘、位置证据、额外启动成本和适用范围。仅分享必要的统计数据和脱敏日志。

## 8. 分开测量两种预热

### 8.1 合并多次路线覆盖的应用缓存

仅在本机使用自己生成、已退出、同游戏版本、同程序、同翻译选项和同驱动的可信缓存。不要接收来源不明的二进制缓存。先确认每次路线通过第 5、7 节检查。以下示例另跑两次，实际所需次数取决于路线覆盖；每次独立从 `data` 起步。`work` 必须是空白实验目录，输出不能位于任何输入目录内。

```sh
set -eu
umask 077
bench --village-walk --sync-shaders --repeat 2 --out "$work/collect" --run
ulan stats "$work/collect"
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unused-function -Iruntime/nvn/vulkan \
  tools/ulan/merge_cache.c -lvulkan -pthread -o "$work/merge"
mkdir "$work/merged"
merged="$work/merged/v190"
VK_DRIVER_FILES="$icd" XDG_CACHE_HOME="$work/xdg" "$work/merge" \
  "$merged" "$work"/collect/*/v190/cache
VK_DRIVER_FILES="$icd" python3 -B tools/test_ulan_merge.py "$merged/cache"
cp -a "$data/save" "$data/botwrecompandroid.ini" "$merged/"
ln -s "$(realpath "$data/extracted")" "$merged/extracted"
walk() { ulan bench --binary "$bin" --icd "$icd" --systemd --village-walk --sync-shaders --run "$@"; }
raw() { walk --data "$data" --out "$work/raw"; }
warm() { walk --data "$merged" --out "$work/warm"; }
raw; warm; warm; raw
ulan stats "$work/raw"
ulan stats "$work/warm"
```

`merge` 只创建新目录，要求至少两个缓存输入、单一 Vulkan 设备。它核对快照大小、头、厂商、设备和缓存 UUID，通过 `vkMergePipelineCaches` 合并，不拼接字节。只收集命名符合约定的 `.spv`，检查指令边界，同名内容不一致则失败；不合并 `.smeta`、Mesa 缓存、存档或设置。只在最后写入管线快照；失败可能留下不完整目录，不可使用或覆盖重试，请换新目录。头和边界检查不验证驱动私有数据或着色器语义。`compare` 应拒绝不同缓存指纹，所以分开 `stats`，人工确认只有输入缓存变化。勿将任何输出目录同步回日常数据。

### 8.2 同一缓存下复用翻译结果

Linux 1.9.0 基准的 `--shader-meta` 默认关闭。首次生成元数据，后续只在同一程序指纹下尝试读回。未命中回到正常翻译。改动二进制后需重新预热。普通启动不使用这种完整程序指纹；第十六轮起默认使用[日常翻译缓存](../records/2026-12-30-01-rk3588-dependencies.md)，在基准中用 `--daily-meta --sync-shaders` 单独复测。`--repeat` 不自动继承上轮输出，不能拿两次冷启动证明复用。以下例子继续使用上节 `walk` 函数：

```sh
walk --data "$merged" --shader-meta --out "$work/seed"
ulan stats "$work/seed"
set -- "$work"/seed/*/v190
test "$#" -eq 1 && test -d "$1/cache/spirv" || exit 1
seed=$1
ref() { walk --data "$seed" --out "$work/ref"; }
opt() { walk --data "$seed" --shader-meta --out "$work/opt"; }
ref; opt; opt; ref
ulan compare "$work/ref" "$work/opt"
grep -h 'shader-meta' "$work"/{seed,opt}/*/v190/botwrecomp.log
```

先核对 `seed` 与原始输入的存档、设置是否一致，再检查 `ref` 和 `opt` 的程序、应用缓存、存档、设置、驱动指纹完全相同。唯一开关差异是 `LARECOMP_ULAN_BENCH_META`。退出时命中和未命中数涵盖整个进程，不是测量窗口的编译次数。命中不等于省去 Vulkan 管线创建。未覆盖的新内容仍可能产生长帧，不能把两组试验的百分比相加。

### 8.3 实例：怎样解读卡顿和平均速度

第十四轮，RK3588、Mali-G610 MC4、PanVK `31ffcd5c`、内核 `6.12.69-jiuqi+`，1.9.0，输出 1280×720、场景 640×360，阴影开、FSR1、AA 关，8 工作线程，同步构建。两个独立的 A→B→B→A 实验；每格两个 38 秒窗口，合并帧统计，均有效、无跳绘，每次使用新的 Mesa 缓存目录。两次实验不是同一批输入。

| 试验与输入 | 帧数 | FPS | P99 ms | 最慢 ms | 1% Low FPS | >100 / >200 ms 帧数 |
|---|---:|---:|---:|---:|---:|---:|
| ① 原有应用缓存 | 1225 | 16.105 | 92.39 | 460.47 | 5.10 | 12 / 5 |
| ① 合并七次路线输出 | 1259 | 16.552 | 88.59 | 132.70 | 9.08 | 11 / 0 |
| ② 同一预热副本，关闭翻译复用 | 1249 | 16.426 | 90.41 | 416.35 | 7.57 | 8 / 1 |
| ② 同一预热副本，开启翻译复用 | 1255 | 16.489 | 77.09 | 94.18 | 11.82 | 0 / 0 |

① 用去掉分阶段计时的移动原型（程序指纹前缀 `8f1d7b44`）。原缓存并非全冷。前四次采集分别切换空/已预热的 Mesa 目录，另三次从首次输出逐次继承应用缓存。单次采集约 90 秒；合并本身 0.72 秒，得到 25,164,948 字节快照及 1207 个模块。诊断首轮报告 544 次构建，其中图形管线创建 366 次，真正编译顶点和片元 GLSL 仅 3 次。仅复用 Mesa 缓存的两轮最慢仍约 436 ms。

② 用本节命令对应的新入口（程序 `f2ad7444`，驱动库 `64e4f747`，设置 `ff5f25ae`，存档 `731663bd`，预热后缓存 `f2c719a9`）。从合并缓存额外跑一次约 93 秒生成元数据，未计入四个对照窗口。实测起点均为 `[1824,218.51,1002]`，按运行顺序净位移为 22.48、20.47、20.53、22.76。两次开启分别命中 594/599、603/611。两对 P99 均降低，但 FPS 分别为 16.437→16.581、16.415→16.396，不能宣称稳定提帧。第二次关闭时第 1510 帧耗时 416.35 ms，4 次构建累计 357.05 ms，主机等待 GPU 21.96 ms；缺少分阶段证据，不能归因于翻译本身。不同轨迹可能碰到不同新管线。零超时长帧仅限这两段预热后的路线，不能外推到首次到访、战斗或日常异步渲染。
