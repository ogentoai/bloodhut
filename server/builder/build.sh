#!/bin/sh
# Makes the disk of the builder: a small Linux with Docker, that turns Dockerfiles and images into disks. Runs as root on
# x86-64 Linux, and leaves builder.disk in the folder $1. It works in a new folder in there every time, and leaves that behind.
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$(mkdir -p "${1:-$here/out}" && cd "${1:-$here/out}" && pwd)
A=https://dl-cdn.alpinelinux.org/alpine/v3.25
cd "$out"; root=$(mktemp -d "$out/root.XXXXXX")
# The list says which file is the newest, and what it should weigh.
curl --retry 5 -fsSL "$A/releases/x86_64/latest-releases.yaml" > list.yaml
file=$(grep -o 'alpine-minirootfs-[0-9.]*-x86_64.tar.gz' list.yaml | head -1)
sum=$(grep -A6 "file: $file" list.yaml | grep -o 'sha256: [0-9a-f]*' | cut -d' ' -f2)
[ -f "$file" ] || curl --retry 5 -fsSLO "$A/releases/x86_64/$file"
[ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sum" ] || { echo "$out/$file isn't what it should be." >&2; exit 1; }
tar xzf "$file" -C "$root"
chmod 755 "$root"
cp /etc/resolv.conf "$root/etc/resolv.conf"
printf '%s\n' "$A/main" "$A/community" > "$root/etc/apk/repositories"
chroot "$root" /sbin/apk add --no-progress --no-cache -q docker-engine docker-cli docker-cli-buildx e2fsprogs zstd tar gzip coreutils findutils iptables git openssh-client ca-certificates
mkdir -p "$root/etc/docker" "$root/data"
# The layers of an image have to be folders that we can look into.
cat > "$root/etc/docker/daemon.json" <<'END'
{"data-root": "/data/docker", "storage-driver": "overlay2", "features": {"containerd-snapshotter": false}, "live-restore": false, "ipv6": false, "log-level": "warn", "max-concurrent-downloads": 8}
END
: > "$root/etc/resolv.conf"
size=$(du -s -B1M --apparent-size "$root" | cut -f1)
: > builder.disk; truncate -s $((size + 2048))M builder.disk
mkfs.ext4 -q -F -m 0 -N 131072 -E lazy_itable_init=1,lazy_journal_init=1 -d "$root" builder.disk
du -h builder.disk
