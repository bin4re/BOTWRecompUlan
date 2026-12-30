# Linux / 幽兰本构建说明

本文是开发/构建细节，普通使用看 README 即可。

## 依赖

```sh
sudo apt install build-essential clang lld pkg-config meson ninja-build python3-venv \
    libsdl3-dev libavformat-dev libavcodec-dev libavutil-dev libswscale-dev \
    libvulkan-dev libshaderc-dev \
    libdrm-dev libwayland-dev libwayland-egl-backend-dev libdisplay-info-dev \
    llvm-21-dev libllvmspirvlib-21-dev python3-mako
```

`scripts/setup.sh --system` 会安装这些包；随后 `scripts/setup.sh` 创建
`tools/venv` 并安装 `capstone`、`lz4`、`unicorn`、`Pillow`。

## 构建

```sh
./scripts/setup.sh
./scripts/build-mesa.sh          # Mesa 27 -> deps/mesa + deps/mesa-icd
make gen -j$(nproc)              # 生成 generated/main、generated/sdk
make -j$(nproc)                  # build/botwrecomp、build/botwgame.so
```

`Makefile` 在 Linux 上默认使用本机架构（aarch64），交叉编译时用
`ARCH=`、`SYSROOT=`、`GEN=`、`B=` 覆盖。

## Mesa 27

`scripts/build-mesa.sh` 固定到实测的 Mesa 27.0.0-devel 提交 `31ffcd5c6056fe6c07d7fca86ecef1ba7fc49183`。Meson 使用以下选项。

```
--buildtype=release -Dplatforms=wayland
-Dvulkan-drivers=panfrost -Dgallium-drivers=panfrost -Dglx=disabled
```

产物：`deps/mesa/build/src/panfrost/vulkan/libvulkan_panfrost.so`。
ICD：`deps/mesa-icd/panfrost_devel.json`，`run-botw.sh` 通过
`VK_DRIVER_FILES` 指向它。

系统 Mesa 26.0.8 会在 BOTW 上触发 `vkEndCommandBuffer -2`，不要用它运行游戏。

## 零拷贝

BOTW 的 guest heap 约 3.1 GB，建议默认启用 zero-copy：

```sh
ls -l /dev/udmabuf
cat /sys/module/udmabuf/parameters/size_limit_mb   # >= 4096
```

6.12 vendor 内核默认关闭 `CONFIG_UDMABUF`。需要：

- `CONFIG_DMA_SHARED_BUFFER=y`、`CONFIG_MEMFD_CREATE=y`；
- `CONFIG_UDMABUF=y`（6.12 上游为 bool；改成 tristate 后可 `=m`）；
- 上限：内建用启动参数 `udmabuf.size_limit_mb=4096`，模块用
  `/etc/modprobe.d/udmabuf.conf` 的 `options udmabuf size_limit_mb=4096`；
- 权限：`/dev/udmabuf` 对当前用户可读写（kvm 组或 udev `MODE="0666"`）。

`run-botw.sh` 检测到设备可读写时设置 `LARECOMP_VK_MEMFD=1`，否则设置为 `0`。Linux 不包含完整的 Android 拷贝实现，建议只在临时排查时关闭此选项。

## 游戏数据

根目录已有 `extracted/` 时，启动器按版本使用项目目录内的 `v160/`、`v182/`、`v190/`，1.0.0 使用根目录的 `extracted/`。否则默认使用 `$XDG_DATA_HOME/botwrecompandroid/` 或 `~/.local/share/botwrecompandroid/`。设置 `LARECOMP_DATA_ROOT` 时直接使用指定版本的数据目录。原配置名 `botwrecompandroid.ini` 保留。数据目录和 `generated/` 都不提交。

## 回归与排查

持续维护的安装和构建步骤放在本文。针对具体问题的调查、实验和复测放在 `docs/records/`，按 `YYYY-MM-DD-NN-英文主题.md` 命名。日期取北京时间的整理日，`NN` 是当天两位序号。正文另写实际测试日期、提交、测试环境、失败尝试和适用范围。版本变更写入发布说明。新增记录时在项目首页补充入口。

- [固定场景崩溃的诊断和修复](records/2026-12-28-01-g610-tile-range-fault.md)
- [四轮性能实验和实机验证](records/2026-12-28-02-rk3588-vulkan-performance.md)
- [第五至七轮优化与画质档位实测](records/2026-12-29-01-rk3588-rendering-and-quality.md)
- [第八至十轮实测与 G-buffer 提前提交](records/2026-12-29-02-rk3588-mrt-split.md)
- [第十一、十二轮计算专用化、首次加载与跨区域复测](records/2026-12-29-03-rk3588-compute.md)
- [第十三轮首批提交、历史颜色和村中心实测](records/2026-12-29-04-rk3588-scene.md)
- [第十四、十五轮村内移动与缓存复用](records/2026-12-29-05-rk3588-cache.md)
- [第十六轮默认翻译缓存与跨帧等待](records/2026-12-30-01-rk3588-dependencies.md)
- [第十七轮首次提交前的 CPU 录制](records/2026-12-30-02-rk3588-first-batch.md)
- [第十八轮管线切换归因](records/2026-12-30-03-rk3588-pipeline-changes.md)
- [第十九轮零值槽修复与可选动态顶点输入](records/2026-12-30-04-rk3588-vertex-input.md)
- [开发者工具、回归测试与 GPU 计时](development/ulan.md)

`f8335c9` 修正了压缩纹理整数视图的渲染范围。曾触发 `TILE_RANGE_FAULT` 的 262×40 纹理按 4×4 块换算后为 66×10。再次遇到 GPU 故障时请保留内核异常类型、设备驱动版本及复现位置。

- `LARECOMP_ULAN_TILE=off` 恢复普通快照，`verify` 仅用于校验，会等待 GPU 读回结果。
- Linux PanVK G610 在游戏 1.9.0 的指定 640×360 G-buffer 通道中默认尝试在第 1536 次绘制后提交。遇到闪烁或帧时回退，先用 `LARECOMP_ULAN_MRT_SPLIT=0 ./run-botw.sh` 单独关闭通道内拆分。退出后正常启动即可恢复默认行为。
- `LARECOMP_ULAN3_SPLIT_US=0` 同时关闭通道内拆分和目标切换时的提前提交。PanVK G610 在 1.9.0 的直接瓦片读取模式下默认 7000 微秒，其他正常计时路径沿用 9000 微秒。
- `LARECOMP_ULAN_DIRECT_CS=0 LARECOMP_ULAN3_SPLIT_US=9000 ./run-botw.sh` 临时恢复第十轮计算和提交策略。仅想排查专用管线时使用 `LARECOMP_ULAN_FAST_CS=0 ./run-botw.sh`，仍允许合格的共享堆直读。无需删除缓存。
- `LARECOMP_ULAN3=0` 关闭第三轮可选优化，`LARECOMP_ULAN_OPT=0` 关闭第一轮可选优化。

## 制作发行包

在干净的 ARM64 源码目录编译好运行时和 Mesa 后运行 `./scripts/package-ulan.sh`。脚本只打包允许分发的运行文件、工具、项目界面资源和许可，生成压缩包及 `SHA256SUMS`。不要把本机的 `extracted/`、`v190/`、缓存、虚拟环境或已生成的游戏代码库放进压缩包。
