#!/bin/sh
# Makes the kit: everything that the installer puts on a server, in one file. Runs as root on x86-64 Debian or Ubuntu with Blood and:
#   make gcc clang lld flex bison bc libelf-dev libssl-dev xz-utils kmod cpio squashfs-tools e2fsprogs zstd curl file
# About fifteen minutes on eight cores the first time. The kernel, the tools and the builder are only made again if their part isn't there.
#   pack.sh FOLDER
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$(mkdir -p "$1/parts" && cd "$1" && pwd); parts=$out/parts
say() { printf '\033[1m%s\033[0m\n' "$*"; }
# What others made, and what it should weigh.
get() { # file, address, sum
  [ -f "$parts/$1" ] || curl --retry 5 -fsSL -o "$parts/$1" "$2"
  case ${#3} in 64) s=$(sha256sum "$parts/$1") ;; *) s=$(sha512sum "$parts/$1") ;; esac
  [ "${s%% *}" = "$3" ] || { echo "$parts/$1 isn't what it should be." >&2; exit 1; }
}
FC=1.19.0 CADDY=2.11.9
get firecracker.tgz https://github.com/firecracker-microvm/firecracker/releases/download/v$FC/firecracker-v$FC-x86_64.tgz \
  400ed33374acad0ab938d0462bfcc4b86a972ea0ae36c8caaab2cf9dc9df5d4a
get caddy.tgz https://github.com/caddyserver/caddy/releases/download/v$CADDY/caddy_${CADDY}_linux_amd64.tar.gz \
  0e85544340290a16ce4bfb76fe7d65e9de1bf3a6e67f5ccfff30b30d27ea4c73e078077b7bf3e58ae60b6b12e44327705287059c775bca5782e8ee85ea7edd75
[ -f "$parts/kernel/vmlinux" ] || { say "The kernel"; sh "$here/kernel/build.sh" "$parts/kernel" > "$parts/kernel.log" 2>&1 || { tail -20 "$parts/kernel.log"; exit 1; }; }
[ -f "$parts/tools/tools.squashfs" ] || { say "The tools"; sh "$here/tools/build.sh" "$parts/tools" "$parts/kernel/modules.tar" > "$parts/tools.log" 2>&1 || { tail -20 "$parts/tools.log"; exit 1; }; }
[ -f "$parts/builder/builder.disk" ] || { say "The builder"; sh "$here/builder/build.sh" "$parts/builder" > "$parts/builder.log" 2>&1 || { tail -20 "$parts/builder.log"; exit 1; }; }
say "Our programs"; sh "$here/build.sh" "$parts/programs" > "$parts/programs.log" 2>&1 || { tail -20 "$parts/programs.log"; exit 1; }

say "The kit"
kit=$(mktemp -d "$parts/kit.XXXXXX"); chmod 755 "$kit"
tar xzf "$parts/firecracker.tgz" -C "$parts"; tar xzf "$parts/caddy.tgz" -C "$kit" caddy
for p in firecracker jailer; do install -m 755 "$parts/release-v$FC-x86_64/$p-v$FC-x86_64" "$kit/$p"; done
install -m 755 "$parts/kernel/vmlinux" "$kit/kernel"; install -m 644 "$parts/programs/agent" "$kit/agent"; install -m 755 "$parts/programs/bloodhut-server" "$kit/bloodhut-server"
install -m 644 "$parts/tools/tools.squashfs" "$kit/tools"; install -m 755 "$parts/tools/ssh-keygen" "$kit/ssh-keygen"
cp --sparse=always "$parts/builder/builder.disk" "$kit/builder.disk"; chmod 644 "$kit/builder.disk"
install -m 755 "$here/install/install.sh" "$here/install/certificate" "$kit/"; cp -r "$here/images" "$kit/images"
file=$out/bloodhut-server-x86_64.tar.zst
tar -C "$kit" --sparse --owner=0 --group=0 --numeric-owner -cf - . | zstd -q -T0 -12 -f -o "$file"
(cd "$out" && sha256sum "$(basename "$file")" > "$(basename "$file").sha256")
ls -la "$kit"; ls -la "$file"
