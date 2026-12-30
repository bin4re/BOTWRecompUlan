# 幽兰本 Linux 开发者工具

[上游基准格式](../BENCHMARK.md) · [PanVK 深度诊断](../../tools/ulan/panvk/README.md) · [崩溃排查](../records/2026-12-28-01-g610-tile-range-fault.md) · [性能实验](../records/2026-12-28-02-rk3588-vulkan-performance.md)

适用于 Linux ARM64 源码工作树。主入口是 `python3 tools/ulan/ulan.py`，Python 3.10 及以上，仅用标准库。普通发行包不带这套工具。以下命令都从仓库根目录执行，使用已登录桌面的普通用户。

## 1. 不启动游戏的检查

先按 [Linux 指南](../linux.md) 安装构建依赖。测试使用真实工作树的源码，修改私有函数名或移动边界后，可能需要同步更新 `tests/ulan/native/run.py` 的提取标记。测试在临时目录内编译，不改动运行时源码。

```sh
# 统计、隔离、上传缓存、着色器哈希、保护页、提交条件及模拟 GPU 故障
make test-ulan

# 需要指定普通 PanVK ICD，安装 Khronos 验证层
export VK_DRIVER_FILES="$PWD/deps/mesa-icd/panfrost_devel.json"
make test-ulan-vulkan

# 也可按需要分别执行
python3 -B -m unittest discover -s tests/ulan -v
python3 tests/ulan/native/run.py --cpu-only --sanitize
python3 tests/ulan/native/run.py       # 运行离屏测试，不启用验证层
python3 tools/ulan/ulan.py panvk selftest
```

`make test-ulan` 需要 C 编译器、UBSan 运行库和 Vulkan 头文件，模拟故障不需要实际 GPU。离屏测试另需 Clang、SDL3、Vulkan 开发包和 `pkg-config`。可通过 `CC` 指定缓存测试编译器，`CLANG` 指定离屏编译器。离屏测试先断言附件范围正确，再提交命令，避免把已知越界工作发给 GPU。

## 2. 准备可重复的输入

只支持游戏 1.9.0。先退出游戏，准备一个能正常加载的独立存档副本、设置及缓存。给 `--data` 的目录应包含 `save/`、`botwrecompandroid.ini`、`cache/` 和 `extracted/`。已有游戏代码库 `extracted/botwgame.so` 及游戏输入须可用。可以通过 `--extracted` 单独指定游戏输入。存档和缓存内部不允许符号链接。没有缓存时传 `--cold`。

```sh
make -j5 build/botwrecomp
umask 077
work=$(mktemp -d "$HOME/ulan-bench.XXXXXXXX")
data="$PWD/v190"  # 按需改成存档副本的绝对路径
icd="$PWD/deps/mesa-icd/panfrost_devel.json"
ulan() { python3 tools/ulan/ulan.py "$@"; }
bench() { ulan bench --data "$data" --icd "$icd" "$@"; }
ulan doctor --data "$data" --icd "$icd"
bench plateau-heavy --out "$work/baseline"    # 默认只预检，不启动游戏
```

使用本分支构建的运行时。旧 RC1 正式程序缺少 Linux 普通帧回调。`doctor` 检查架构、程序、DRM、udmabuf、ICD 路径和指定的输入，不能代替实际创建 Vulkan 设备。SSH 会话没有桌面环境时，给 `bench` 加 `--systemd`，通过同一用户已登录的图形会话启动。两种方式都需要 `pgrep`。

每次启动都在 `--out` 下创建新的私有目录。测试复制作业所需的设置、存档和应用缓存，另设空的 XDG 缓存目录，运行时再使用独立存档副本。`--cold` 从空应用缓存开始，不清空系统页缓存。只有 `extracted` 通过符号链接共用，这不是文件系统沙箱。仅使用可信的程序和游戏输入，测试期间不要运行其他实例、重建游戏代码或修改原数据。工具在批次前后核对源存档、设置及所用应用缓存的内容指纹。

**不要把整个测试目录提交到 Git 或上传到 Issues。** 目录含私人副本、游戏输入链接、日志和本机路径。用独立目录存放每一组实验，预留足够空间。工具不主动删除失败现场。

## 3. 固定机位和自定义机位

跨区域、动态路线和长时间对照请先读[真实场景测量方法](real-scenes.md)，特别是测量位置、缓存层次、失败窗口和长帧的判定。

以下机位在初始台地使用相同位置 `-1038 251 1815`、时间 165、天气 0。选用能够在此处保持稳定的存档。进度、事件、重生点或碰撞可能使场景校验失败。原崩溃路线不属于这三个机位。

| 名称 | 水平角 | 俯仰角 | 用途 |
|---|---:|---:|---|
| `plateau-heavy` | 105° | −9° | 高复制地形贴花 |
| `plateau-light` | 155° | −7° | 低复制对照 |
| `plateau-view` | 0° | 0° | 远景对照 |

```sh
bench --all --out "$work/baseline" --run
ulan stats "$work/baseline"

# 每轮重新启动独立进程，默认每个机位计时 17 秒
bench plateau-view --repeat 2 --window 30 --out "$work/view" --run
```

固定游戏目标帧率 30，默认着色器工作线程 8，可通过 `--workers` 调整。预热最少 5 秒，要求平静期 3 秒，预热上限 15 秒。`--window` 接受 5～600 秒，`--repeat` 接受 1～30。计时不包括启动、载入、镜头转向、预热和收尾。普通桌面启动与 `--systemd` 均设有超时保护。

自定义机位用下例替换六个字段，保存为独立 JSON。名称最多 31 个 ASCII 字母、数字、下划线或连字符。时间取值 `[0,360)`，天气为 0～8 的整数。载入位置不安全或未通过校验时，修改输入或更换测试副本，不放宽校验阈值。

```sh
printf '%s\n' '{"scene":"cliff-test","pos":[-1038,251,1815],"time":165,"weather":0,"yaw":105,"pitch":-9}' > "$work/custom.json"
bench --scene-file "$work/custom.json" --out "$work/custom" --run
```

固定机位在预热、测量和收尾期间持续检查主地图和目标位置。日志中的 `[benchmark] measurement position` 是窗口起点。角色的 X/Z 与目标的平面距离超过 3 个游戏单位、位置不可用或离开主地图时，窗口以 `position` 失败。落地高度可变，Y 仅供核对。仍要检查窗口内位移、镜头、时间及天气。剧情可能在加载后把角色送回台地，请使用已能正常进入目标区域的独立存档副本。旧程序缺少这项复查，地名提示不能证明实际测量位置。

村内移动单独使用 `bench --village-walk --sync-shaders --out "$work/walk" --run`，窗口固定 38 秒，不在 `--all` 内。需要支持该协议的程序和已能正常进入村庄的私有副本。离线合并、实验性 `--shader-meta` 的预热与对照步骤见[真实场景测量方法](real-scenes.md)。这两个工具都不会自动更新日常缓存。

## 4. 性能对照

```sh
# A 关闭瓦片读取，B 保持自动选择。按 A→B、B→A 运行
bench plateau-heavy --tile off --out "$work/A" --run
bench plateau-heavy --out "$work/B" --run
bench plateau-heavy --out "$work/B" --run
bench plateau-heavy --tile off --out "$work/A" --run
ulan compare "$work/A" "$work/B"
```

可另用 `--split-us 0` 关闭提前提交，用 `--binary` 选择另一份支持相同回调的构建。启动子进程会清理继承的游戏和 Vulkan 调试环境变量。参数写入 `run.json`，不要靠外层 `export LARECOMP_…` 改变实验。核实日志的 `[tile] mode`、`[r3]` 和实际命中，避免把无命中的功能当作性能差异的原因。

- `stats` 接受单次目录、其 `test.scene.out` 或多次运行的父目录。旧版无 `run.json` 的结果仅用于复算，单独处理每个历史机位，旧数据可能共用 `plateau` 名称。
- `compare` 计算 B 相对 A 的变化。核对机位、存档、应用缓存、设置、驱动和已有的游戏代码库等元数据。两组可改变程序、工作线程或实验开关，工具会列出差异。同组不能混入不同开关或程序。先控制变量，再解释结果。
- 只接受 `status=ok` 的有效窗口。逐帧检查 `window=1`、帧数与序号连续性。帧率为 `1000 × 帧数 / 总帧时毫秒数`。默认 P50/P95/P99 与运行时一致，在升序数组取 `floor((n-1) × p)`。另列 `p99_nearest_rank_ms`，其下标为 `ceil(n × 0.99)-1`。1% Low 和 0.1% Low 取最慢对应比例帧的平均帧时换算帧率。
- `over_15fps_budget_pct` 表示超过 66.67 ms 的比例，另列超过 100/200 ms 的比例。Linux 使用完整帧周期，超过 100 ms 的帧仍计入。`cpu_ms` 是扣除阻塞时间后的墙钟估算，`gpu_wait_ms` 是 CPU 等待 GPU 的时间。`gpu_ms=N/A` 代表没有完整 GPU 执行时间，不能用等待值替代。
- `skipped_draws` 是总跳绘次数，包括关闭阴影时主动省去的绘制。`skipped_building` 单列因编译未完成而跳过的次数，旧报表缺列时显示 `N/A`。`shader_compiles` 统计编译次数。还要结合 P99、温度、后台任务和人工画质检查。截图、验证层和插桩驱动应单独运行。

## 5. 分开测量提交和大型通道

沿用第 2 节的 `bench` 函数。以下开关只影响本次启动。详见[第五至七轮实测](../records/2026-12-29-01-rk3588-rendering-and-quality.md)、[第八至十轮实测](../records/2026-12-29-02-rk3588-mrt-split.md)和[第十一、十二轮实测](../records/2026-12-29-03-rk3588-compute.md)。

```sh
bench plateau-heavy --sync-shaders --window 20 --out "$work/default" --run
bench plateau-heavy --sync-shaders --window 20 --mrt-split 0 --out "$work/previous" --run
ulan compare "$work/previous" "$work/default"
bench plateau-heavy --sync-shaders --window 20 --mrt-split 0 --first-us 1000 --out "$work/first" --run
bench plateau-heavy --sync-shaders --window 20 --mrt-split 0 --first-us 1000 --direct-cs --out "$work/direct" --run
bench plateau-heavy --sync-shaders --mrt-trace --out "$work/trace" --run
```

- `--sync-shaders` 让编译中的绘制等待，适合隔离异步跳绘的影响。仍需检查窗口内的编译次数与慢帧。
- `--daily-meta --sync-shaders` 测试 Linux 1.9.0 日常翻译缓存，与绑定完整程序指纹的 `--shader-meta` 互斥。第十六轮起普通启动默认启用同步和翻译缓存，基准仍须显式开启。日常用 `LARECOMP_META_CACHE=0 ./run-botw.sh` 只禁用翻译复用；要恢复旧异步路径，先 `unset LARECOMP_SYNC_SHADERS` 再用 `LARECOMP_ULAN_META=0 ./run-botw.sh`。见[第十六轮实测](../records/2026-12-30-01-rk3588-dependencies.md)和[预热及复测步骤](../records/2026-12-29-05-rk3588-cache.md)。
- `--mrt-split` 以绘制次数为单位。指定通道默认 1536，也可试 1280。传 0 仅关闭通道内拆分，便于复现第五至七轮的调度。`--tile off`、`--split-us 0`、`--mrt-trace` 均自动禁用拆分，与显式非零拆分值互斥。用 `--gpu-trace` 检查日志中的 `[mrt-split] frame=… draws=…`。初始化时的 `threshold` 仅表示策略选择。
- `--first-us` 单独改变目标切换时首次提前提交的计时阈值。省略或传 0 时跟随后续阈值。PanVK G610、1.9.0、直接瓦片读取且未启用 MRT 跟踪时默认 7000 微秒。其他正常计时路径沿用 9000 微秒。两种路径共享每帧的提前提交次数限制。
- `--staged-cs` 强制暂存复制，`--direct-cs` 仅开启普通直读，`--fast-cs` 请求专用直读，三者互斥。上述 7000 微秒默认条件下自动请求专用直读，实际使用还要满足堆和管线条件。`--sync-shaders` 仍允许可选专用管线在后台构建。要复测第十轮策略，加 `--staged-cs --split-us 9000`，保留 1536 次绘制拆分。
- `--gpu-trace` 使用本机 Vulkan 测试校准时间戳，统计主命令缓冲的时间跨度、覆盖区间并集和间隙。`--mrt-trace` 同时打开该选项，在每帧首个六颜色附件带深度的通道前后打点。检查 `mrt.csv` 的样本数和绘制数，确认两个版本测到同一段工作。
- `record_ms` 是主机录制时间，`pass_ms` 是第二个标记到通道结束的 GPU 时间。`entry_marker_ms` 涵盖入口屏障附近的两个标记。标记本身会改变调度，不能把这个数当作可省掉的等待。CPU 与 GPU 部分重叠。正式帧率对照关闭两种跟踪。
- 首批 CPU 回放计到首次队列提交之前，不等同于第二批的 `record_ms`。对照时同时核对首批绘制数、跨帧间隙和整帧，见[第十七轮首批录制实测](../records/2026-12-30-02-rk3588-first-batch.md)。
- 管线绑定数不等于着色器变化次数。对比布局变更、同句柄重新绑定和真实阶段内容时，参见[第十八轮管线切换归因](../records/2026-12-30-03-rk3588-pipeline-changes.md)。

- 第十九轮的零值槽修复始终生效。Linux 日常启动可用 `LARECOMP_DYN_VI=1 ./run-botw.sh` 尝试动态输入，`LARECOMP_NO_DYN_VI=1` 优先禁用。基准启动器会清理外部 `LARECOMP_*`；不要将外层变量当作实际生效的证据。见[布局检查、实机对照和限制](../records/2026-12-30-04-rk3588-vertex-input.md)。

## 6. 故障处理

先看单次目录中的 `start.log`、`v190/botwrecomp.log` 和 `test.scene.out/report.json`。若出现 `harness_error`，按失败阶段排查存档、位置、锁时和相机。未完成的目录会导致整组统计失败，请保留现场并对有效目录显式运行 `stats`。GPU 丢失时按 [PanVK 诊断指南](../../tools/ulan/panvk/README.md) 使用独立驱动复现。没有内核日志权限可以用 `--no-kernel`，不要以 root 运行游戏。
