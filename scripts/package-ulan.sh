#!/bin/sh
# Build a Linux ARM64 release from an explicit allowlist. No game files or local caches.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT"
VERSION=$(sed -n 's/^#define RT_ULAN_VERSION "\([0-9A-Za-z.-]*\)"$/\1/p' runtime/paths.h)
[ -n "$VERSION" ] || { echo 'Missing RT_ULAN_VERSION' >&2; exit 1; }
MESA_SRC=${MESA_SRC:-"$ROOT/deps/mesa-src"}
MESA_LIB=${MESA_LIB:-"$ROOT/deps/mesa/build/src/panfrost/vulkan/libvulkan_panfrost.so"}
PIN=$(sed -n 's/^MESA_COMMIT=//p' scripts/build-mesa.sh)
[ "$(git -C "$MESA_SRC" rev-parse HEAD)" = "$PIN" ] || { echo 'Mesa source revision differs from build-mesa.sh' >&2; exit 1; }
for f in build/botwrecomp "$MESA_LIB"; do
    LC_ALL=C readelf -h "$f" | grep -q 'Machine:.*AArch64' || { echo "Expected AArch64: $f" >&2; exit 1; }
done
strings build/botwrecomp | grep -Fxq "$VERSION" || { echo 'Rebuild the tagged runtime first' >&2; exit 1; }
OUT=${1:-"$ROOT/dist/v$VERSION"}
[ ! -e "$OUT" ] || { echo "Choose a fresh output directory: $OUT" >&2; exit 1; }
NAME=BOTWRecompUlan-linux-aarch64
ARCHIVE=BOTWRecompUlan-v$VERSION-linux-aarch64.tar.gz
PKG=$OUT/$NAME
mkdir -p "$PKG/tools" "$PKG/scripts" "$PKG/gamelib-src" "$PKG/deps/mesa" "$PKG/docs" "$PKG/licenses/mesa"
install -m 755 build/botwrecomp run-botw.sh "$PKG/"
install -m 755 scripts/build-mesa.sh scripts/setup.sh "$PKG/scripts/"
install -m 644 "$MESA_LIB" "$PKG/deps/mesa/libvulkan_panfrost.so"
install -m 644 README.md NOTICE.md LICENSE "$PKG/"
install -m 644 docs/linux.md "$PKG/docs/"
# Keep the offline README links usable. Never copy traces, saves or captures.
mkdir -p "$PKG/docs/records" "$PKG/docs/development" "$PKG/tools/ulan/panvk" "$PKG/runtime/nvn/vulkan/lsfg"
install -m 644 docs/BENCHMARK.md "$PKG/docs/"
install -m 644 docs/development/ulan.md docs/development/real-scenes.md "$PKG/docs/development/"
install -m 644 tools/ulan/panvk/README.md "$PKG/tools/ulan/panvk/"
# NOTICE links to these license texts, not to an Android binary or module.
install -m 644 runtime/nvn/vulkan/lsfg/LICENSE.md runtime/nvn/vulkan/lsfg/COPYING "$PKG/runtime/nvn/vulkan/lsfg/"
install -m 644 docs/records/????-??-??-??-*.md "$PKG/docs/records/"
install -m 644 tools/gen.py tools/nso.py tools/analyze.py tools/lifter.py tools/passes.py tools/patches.py tools/simd_c.py "$PKG/tools/"
install -m 644 runtime/cpu.h runtime/simd.h runtime/simd_fp.h runtime/gamelib.h runtime/hle/hle_symbols.txt tools/gamelib_entry.c "$PKG/gamelib-src/"
install -m 644 assets/artwork/great-plateau-background-v2.png "$PKG/launcher-background.png"
install -m 644 docs/icon/icon_1024.png "$PKG/icon.png"
install -m 644 third_party/fonts/Baloo2/Baloo2-SemiBold.ttf "$PKG/"
install -m 644 third_party/fonts/Baloo2/OFL.txt "$PKG/licenses/Baloo2-OFL.txt"
install -m 644 third_party/imgui/LICENSE.txt "$PKG/licenses/ImGui.txt"
install -m 644 third_party/smaa/LICENSE.txt "$PKG/licenses/SMAA.txt"
install -m 644 third_party/licenses/SavageWindRecomp.txt "$PKG/licenses/"
install -m 644 "$MESA_SRC/docs/license.rst" "$PKG/licenses/mesa/"
cp -R "$MESA_SRC/licenses" "$PKG/licenses/mesa/"
cd "$OUT"
tar -czf "$ARCHIVE" "$NAME"
sha256sum "$ARCHIVE" > SHA256SUMS
sha256sum -c SHA256SUMS
