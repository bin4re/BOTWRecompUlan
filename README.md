# BOTWRecompUlan

BOTWRecompUlan 是《塞尔达传说：旷野之息》面向幽兰本的 Linux ARM64 静态重编译项目，基于 [BOTWRecompAndroid](https://github.com/mamcjr/BOTWRecompAndroid) 开发。

**需要自备合法提取的游戏文件。** 仓库和预编译包均不提供游戏本体、DLC、密钥、预生成的游戏代码或存档。当前重点验证游戏 **1.9.0**。

## 项目情况

幽兰本用户可以在桌面启动器里导入游戏文件，构建本机运行的 ARM64 游戏代码库。运行时将游戏的 NVN 图形命令转换为 Vulkan 命令，交给 Mesa PanVK 渲染。

针对 RK3588 和 Mali-G610，运行时通过 `memfd` 与 `udmabuf` 让 CPU 和 GPU 共享游戏内存，在渲染目标切换时提前提交任务，并对部分地形贴花直接读取瓦片内的颜色数据。项目还修复了压缩纹理视图越界导致的固定场景崩溃（`TILE_RANGE_FAULT`），已通过实机回归。

**[下载幽兰本 Linux ARM64 运行时](https://github.com/bin4re/BOTWRecompUlan/releases)** · [安装](#使用预编译包) · [升级与存档](#升级存档与配置) · [性能与兼容性](#性能与兼容性)

从 `v2026.12.30` 起，幽兰本版按构建日期独立编号。它与游戏版本（如 `1.9.0`）和 Android 上游版本无关。旧版标签和下载链接保持不变。

## 运行条件

- **实测硬件**：幽兰本（Yourland），瑞芯微 Rockchip RK3588 SoC，集成 Arm Mali-G610 MC4 GPU，16 GB 共享内存。
- **实测系统**：Ubuntu 26.04 LTS（Linux ARM64 / aarch64），Wayland 桌面，`6.12.69-jiuqi+` 内核。内核驱动为 Panthor，Vulkan 用户态驱动为 Mesa PanVK。其他 RK3588 设备需另行核对驱动、动态库和内存配置。
- 建议预留至少 30 GB 可用空间，另计原始游戏文件、DLC 和其他游戏版本。
- 当前用户需要能访问 `/dev/dri` 和读写 `/dev/udmabuf`。建议 `size_limit_mb` 至少为 `4096`。
- 建议使用随包的 Mesa 27 PanVK。测试机的系统 Mesa 26.0.8 曾出现 `vkEndCommandBuffer -2`。
- 首次游戏代码构建需要 Clang、LLD、Python 虚拟环境和生成器依赖。请在幽兰本图形桌面的终端中运行命令。

## 使用预编译包

1. 从 [Ulan Releases](https://github.com/bin4re/BOTWRecompUlan/releases) 下载 Linux aarch64 压缩包和同一版本的 `SHA256SUMS`，放在同一目录。运行 `sha256sum -c SHA256SUMS`，校验通过后解压。
2. 进入解压后的 `BOTWRecompUlan-linux-aarch64` 目录。如果缺少系统依赖，先运行 `./scripts/setup.sh --system`，该选项会通过 apt 安装软件包。系统依赖已就绪时只需运行 `./scripts/setup.sh`。两种方式都会创建 `tools/venv` 并安装 Python 依赖。
3. 运行 `./run-botw.sh`。在 **Game Files** 里选择自己提取的游戏目录，目录下应有 `exefs/` 和 `romfs/`（或 `romfs.bin`）。选择 **Set up game files**，等待首次构建完成，再选择 **PLAY**。

启动器设置入口为 **SETTINGS**。游戏中可按 `F1`、`Esc` 或手柄的 `Minus + Plus` 打开菜单。

## 升级、存档与配置

更新前退出游戏，备份当前数据目录下各版本的 `save/` 和 `botwrecompandroid.ini`。将新版解压到新目录，重新运行安装脚本，不要覆盖旧目录。**配置文件和默认数据目录保留原名**，无需手动改名。

- 启动目录已有 `extracted/` 时，使用该目录的上级作为数据根目录，即项目或便携包所在目录。
- 普通 Linux 安装默认使用 `$XDG_DATA_HOME/botwrecompandroid/`，未设置 `XDG_DATA_HOME` 时使用 `~/.local/share/botwrecompandroid/`。
- 设置 `LARECOMP_DATA_ROOT` 时，程序直接使用指定目录，不再自动追加游戏版本目录。检查启动日志的 `[paths] data:` 可确认实际位置。

| 游戏版本 | 相对数据根目录的位置 |
|---|---|
| 1.0.0 | `extracted/`、`save/` |
| 1.6.0 | `v160/extracted/`、`v160/save/` |
| 1.8.2 | `v182/extracted/`、`v182/save/` |
| 1.9.0 | `v190/extracted/`、`v190/save/` |

`game_version.txt` 记录当前选择，例如 `190`。便携安装换目录后不会自动发现旧目录中的数据。以 1.9.0 为例，可在新版目录执行 `LARECOMP_DATA_ROOT="/旧目录/v190" ./run-botw.sh`（替换为实际绝对路径）。确认读到原存档后再整理旧目录。若更新后提示重建游戏代码，在启动器中重新构建，不要删除存档。

## 性能与兼容性

幽兰本建议先用 FSR1、50% 内部渲染分辨率和 1280×720 输出。实际表现随场景、视角、驱动、温度和着色器缓存状态变化。对照数据和测试方法见下方技术记录。

- **默认启用**：本版 Linux 运行时在游戏 1.9.0 下同步构建着色器，并复用与渲染源码指纹匹配的翻译缓存。直接运行 `./run-botw.sh` 即可。首次进入新区域或更新后可能等待数秒，不需要清缓存。
- **自动修复**：缺失的顶点属性改用设备允许的空闲绑定槽。静态和动态路径均生效，无需打开任何开关。
- **可选，默认关闭**：Linux 动态顶点输入可减少管线切换，但实测重场景的慢帧并未改善。建议先用默认设置。需要对照时用 `LARECOMP_DYN_VI=1 ./run-botw.sh`，日志中出现 `[vk-cap] dynamic vertex input: on` 才表示已启用。退出后正常启动即可恢复静态输入。

需要排查画面问题时，以下命令只影响本次启动。每次只改一个选项，便于比较。

```sh
# 仅关闭翻译缓存，保留同步构建
LARECOMP_META_CACHE=0 ./run-botw.sh

# 恢复旧的异步启动方式
env -u LARECOMP_SYNC_SHADERS LARECOMP_ULAN_META=0 ./run-botw.sh

# 贴花、草地或道路异常时，恢复反馈复制
LARECOMP_ULAN_TILE=off ./run-botw.sh

# 排查提前提交导致的时序问题，保留缓存优化
LARECOMP_ULAN3_SPLIT_US=0 ./run-botw.sh

# 检查零拷贝设备和容量上限
ls -l /dev/udmabuf
cat /sys/module/udmabuf/parameters/size_limit_mb
```

启动脚本检测到可用的 `/dev/udmabuf` 时设置 `LARECOMP_VK_MEMFD=1`。否则会设为 `0`，这一模式只建议用于排查。不要用 `sudo` 运行游戏。遇到问题请向 [Ulan Issues](https://github.com/bin4re/BOTWRecompUlan/issues) 提供版本、内核、Mesa 驱动、复现步骤和相关错误日志，请勿附带游戏文件或密钥。

## 从源码构建

```sh
git clone --branch ulan https://github.com/bin4re/BOTWRecompUlan.git
cd BOTWRecompUlan
./scripts/setup.sh --system   # 依赖已齐时改用 ./scripts/setup.sh
./scripts/build-mesa.sh       # 已配置对应 Mesa 27 时可跳过
make -j5 build/botwrecomp
./run-botw.sh
```

这会先编译运行时。游戏代码可以在启动器里生成。若要手动构建 1.9.0，请先准备好 `v190/extracted/`，再执行以下命令。

```sh
mkdir -p extracted
printf '190\n' > game_version.txt
make gen EXEFS="$PWD/v190/extracted/exefs"
make -j5
cp -i build/botwgame.so build/botwgame.so.id v190/extracted/
./run-botw.sh
```

已有游戏代码库时请先备份，替换时同时更新 `.so` 和 `.so.id`。`generated/`、`botwgame.so`、版本目录、配置和缓存均为本地数据，不要提交或打包。更多细节见 [Linux 构建说明](docs/linux.md)。

## 技术记录

- [固定场景 GPU 崩溃：从 `device lost` 追到压缩纹理视图越界](docs/records/2026-12-28-01-g610-tile-range-fault.md)
- [RK3588 / Mali-G610 性能优化：四轮实验、画质校验和回退方法](docs/records/2026-12-28-02-rk3588-vulkan-performance.md)
- [第五至七轮优化与画质档位实测](docs/records/2026-12-29-01-rk3588-rendering-and-quality.md)
- [第八至十轮实测与 G-buffer 提前提交](docs/records/2026-12-29-02-rk3588-mrt-split.md)
- [第十一、十二轮计算专用化、首次加载与跨区域复测](docs/records/2026-12-29-03-rk3588-compute.md)
- [第十三轮首批提交、历史颜色和村中心实测](docs/records/2026-12-29-04-rk3588-scene.md)
- [第十四、十五轮村内长帧与翻译缓存](docs/records/2026-12-29-05-rk3588-cache.md)
- [第十六轮默认缓存策略与跨帧等待](docs/records/2026-12-30-01-rk3588-dependencies.md)
- [第十七轮首次提交前的 CPU 录制](docs/records/2026-12-30-02-rk3588-first-batch.md)
- [第十八轮管线切换归因与动态顶点输入原型](docs/records/2026-12-30-03-rk3588-pipeline-changes.md)
- [第十九轮零值槽修复、动态顶点输入与实机验证](docs/records/2026-12-30-04-rk3588-vertex-input.md)
- [幽兰本开发者工具与固定机位基准](docs/development/ulan.md)

## 上游与许可

幽兰本移植由 [BOTWRecompAndroid](https://github.com/mamcjr/BOTWRecompAndroid) 分叉，源自 [LAS Recomp](https://github.com/peiikai/LASRecomp)。项目按需移植共享运行时、渲染正确性和数据安全修复。Android 专用功能与默认设置不自动进入幽兰本版。

项目主体遵循 [MIT 许可](LICENSE)。第三方归属及例外见 [NOTICE.md](NOTICE.md)。Linux 桌面构建不链接 Android 的 LSFG 模块。Mesa、ImGui、字体等组件各自遵循其许可。
