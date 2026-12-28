# Mali-G610 PanVK 故障诊断

这组开发工具用于把 Vulkan 提交、GPU 子队列和 Panthor 内核故障联系起来。适配的是 Linux ARM64 上 Mesa PanVK 的 v10 CSF 实现。诊断驱动会影响时序，请把性能测试和故障采集分开进行。普通玩家运行游戏不需要这些步骤。

## 先分析已有记录

在项目根目录执行以下命令。离线解析仅需 Python 3 标准库，支持历史采集目录及单独保存的环形缓冲区快照。

```sh
panvk() { python3 tools/ulan/panvk/cli.py "$@"; }
panvk analyze "$RUN" --tail 3
panvk analyze "$RUN/events.bin" --raw
```

`RUN` 指向一次采集的目录。`--raw` 按记录序号列出原始事件。`--tail` 限制最近展示的片元任务组数。先确认缺口、残缺及截断情况，再用成功的等待或计数器读取确定提交下界。把异常任务的 `seq`、`frame`、`RENDER`、`ATT`、`FRAG` 与同一时间段的内核错误对照。

- `RENDER` 使用偏移和宽高。`FRAG` 的 `ra` 使用包含末像素的上界。最终绑定视图的 `size` 可能以压缩块为单位。
- `fbd` 是依据当前 Mesa 算法推算的边界，`box` 包含瓦片边界对齐。跨 16×16 网格只作为复查提示。仅凭对齐差异不能判定 GPU 越界。
- 缺少提交标记时无法关联游戏帧号。缺少故障采样、同步对象已报错或数据不完整时，不要把最后一个任务当作故障位置。队列计数邻域仅提供候选。
- 本工具拦截部分动态链接的 Vulkan 调用。不同的加载方式、隐藏的 `renderer_present_count` / `vk_pending_seq` 符号或不同的同步路径都可能导致应用标记缺失。请核对 `game.log` 中的 `[tile-diag]` 和分析结果的 `API`、`SEND`、`FRAG` 数量。

## 自测及独立构建

在 Linux 上安装 C 编译器和 Vulkan 头文件后，即使没有游戏和 GPU，也可以运行模拟提交、等待、设备丢失、记录回卷、半写事件及边界判断测试。

```sh
panvk selftest
```

深度采集需要已经完成构建的 Mesa 源码和对应 Meson/Ninja 构建目录。可先参考 [Linux 指南](../../../docs/linux.md) 构建项目固定的 Mesa `31ffcd5c6056fe6c07d7fca86ecef1ba7fc49183`。仅使用可信的本地构建目录，工具将运行其中记录的编译及链接命令。源码版本、已跟踪文件或内部结构改变时应先复核插桩位置，勿跳过检查。

```sh
umask 077
work=$(mktemp -d "$HOME/ulan-diag.XXXXXXXX")
panvk build --mesa-src "$PWD/deps/mesa-src" \
    --mesa-build "$PWD/deps/mesa/build" --out "$work/driver"
panvk selftest --driver-dir "$work/driver"
```

`--out` 需为两个 Mesa 目录以外的全新位置，路径不含空格或冒号。工具复制并重新编译六个插桩源文件，再链接独立驱动，不替换系统或常用 ICD。输出包括 `hooks.diff`、`libtile.so`、`libvulkan_tile_diag.so` 和 `diag.json`。这些文件使用绝对路径，移动后需要重新构建。可选的 `--driver-dir` 会额外检查动态依赖及 Vulkan 加载器接口协商。

## 预检及隔离采集

使用普通桌面用户，先退出其他游戏实例。需要可读写的 `/dev/udmabuf`、已生成游戏代码库及足够的存档和缓存副本空间。保持版本目录名称，如 `v190`。`--data` 可以是预先准备的存档副本，`--extracted` 可独立指定已有游戏输入目录，默认是 `--data` 下的 `extracted`。仅用可信运行时，采集通过符号链接共享游戏输入，未提供文件系统沙箱。请勿在采集期间重建或删除游戏数据。

```sh
capture() {
    panvk capture --driver-dir "$work/driver" \
        --binary "$PWD/build/botwrecomp" --data "$PWD/v190" \
        --out "$work/runs" "$@"
}
capture                       # 仅检查环境和指纹
capture --run --stop-frame 140 # 自动截图退出，用于检查采集链路
capture --run                 # 手动复现故障，正常退出后分析
```

没有内核日志读取权限时加 `--no-kernel`，并在报告中注明这一限制。不要使用 root 启动游戏。默认 `--run` 使用 `--play` 直接运行已有代码库。工具移除继承的游戏与 Vulkan 调试变量，在新的私有子目录复制 `save`、`cache` 和设置，重定向数据目录及 Mesa 缓存。若存档或缓存树包含符号链接，先准备普通副本。不会自动上传或删除任何内容。

终端输出每次的采集目录。其中 `session.json` 含内核、文件指纹及进程状态，`events.bin` 是 8 MiB 的环形记录（32768 条，每条 256 字节），`kernel.log` 为筛选后的内核消息，`game.log` 保存启动输出，版本目录下另有 `botwrecomp.log`。短暂事件可能被后续帧覆盖，必要时在目标出现后立即将 `events.bin` 另存为快照，检查是否半写。异常退出后可重新运行 `panvk analyze`。采集目录含私人存档、缓存、游戏输入链接、进程地址及系统信息，**不要直接压缩上传**。提交问题时只摘录脱敏后的必要字段。

完整的故障证据与判断边界见[固定场景崩溃排查记录](../../../docs/records/2026-12-28-01-g610-tile-range-fault.md)。
