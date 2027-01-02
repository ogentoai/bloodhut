#!/bin/sh
# Builds the Linux that runs in a hut, from kernel.org's long-term 6.18. Needs Debian or Ubuntu with: make gcc flex bison bc
# libelf-dev libssl-dev xz-utils kmod patch. About five minutes on eight cores. Gives vmlinux and modules.tar in the folder $1.
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=${1:-$here/out}; work=${WORK:-$out/work}
VERSION=6.18.71
BASE=https://raw.githubusercontent.com/firecracker-microvm/firecracker/v1.19.0/resources/guest_configs/microvm-kernel-ci-x86_64-6.18.config
mkdir -p "$out" "$work"; cd "$work"
if [ ! -d "linux-$VERSION" ]; then
  curl -fsSLO "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-$VERSION.tar.xz"
  curl -fsSL https://cdn.kernel.org/pub/linux/kernel/v6.x/sha256sums.asc | grep "linux-$VERSION.tar.xz" | sha256sum -c -
  tar xJf "linux-$VERSION.tar.xz"
fi
cd "linux-$VERSION"
# Our own change, once.
[ -e "$work/patched-$VERSION" ] || { patch -p1 < "$here/copies.patch"; touch "$work/patched-$VERSION"; }
curl -fsSL -o "$work/base.config" "$BASE"
./scripts/kconfig/merge_config.sh -m "$work/base.config" "$here/hut.config" > "$work/merge.log" 2>&1
make -s olddefconfig
# What was asked for and didn't come through: an option that is gone, or one that misses what it depends on.
grep -E '^CONFIG_[A-Z0-9_]+=' "$here/hut.config" | while read -r line; do
  name=${line%%=*}; value=${line#*=}
  case $value in
    n) ! grep -q "^$name=" .config || echo "still on: $name" ;;
    *) grep -qxF "$line" .config || echo "missing: $line" ;;
  esac
done | tee "$work/missing.txt"
# Anything that is still a module becomes part of the kernel.
sed -i 's/=m$/=y/' .config; make -s olddefconfig
make -s -j"$(nproc)" vmlinux modules
rm -rf "$work/mods"; make -s INSTALL_MOD_PATH="$work/mods" modules_install; rm -f "$work"/mods/lib/modules/*/build "$work"/mods/lib/modules/*/source
depmod -b "$work/mods" "$(make -s kernelrelease)"
strip -o "$out/vmlinux" vmlinux; cp .config "$out/kernel.config"
tar -C "$work/mods/lib/modules" -cf "$out/modules.tar" .
ls -la "$out"
