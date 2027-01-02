#!/bin/sh
# Builds the disk with our tools that every machine sees: an SSH server, busybox, a list of certificates, and what is built into the
# kernel. Every program in it is static, so it works in any image. Runs as root on x86-64 Linux with curl and squashfs-tools.
#   build.sh FOLDER [modules.tar of the kernel]
# Gives tools.squashfs in that folder, and next to it ssh-keygen for the server itself.
set -eu
out=$(mkdir -p "$1" && cd "$1" && pwd); modules=${2:+$(readlink -f "$2")}; root=$out/alpine
SSH=openssh-10.7p2 SUM=16f91007ae0b9730bafaa2d5f2ecf085e03e815d2c4283c325b4bfbb20d12460
A=https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64
if [ ! -x "$root/bin/busybox" ]; then
  mkdir -p "$root"; cd "$out"
  curl --retry 5 -fsSL "$A/latest-releases.yaml" > list.yaml
  file=$(grep -o 'alpine-minirootfs-[0-9.]*-x86_64.tar.gz' list.yaml | head -1)
  sum=$(grep -A6 "file: $file" list.yaml | grep -o 'sha256: [0-9a-f]*' | cut -d' ' -f2)
  curl --retry 5 -fsSLO "$A/$file"
  [ "$(sha256sum "$file" | cut -d' ' -f1)" = "$sum" ] || { echo "$out/$file isn't what it should be." >&2; exit 1; }
  tar xzf "$file" -C "$root"
fi
cp /etc/resolv.conf "$root/etc/resolv.conf"
mkdir -p "$root/work"; tree=$(mktemp -d "$root/work/tree.XXXXXX"); mkdir -p "$tree/bin" "$tree/etc" "$tree/modules"; chmod 755 "$tree"
cat > "$root/work/in.sh" <<IN
set -eu
apk add -q --no-progress build-base linux-headers openssl-dev openssl-libs-static zlib-dev zlib-static busybox-static ca-certificates-bundle curl
cd /work
if [ ! -x $SSH/sshd ]; then
  curl --retry 5 -fsSLO https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/$SSH.tar.gz
  echo "$SUM  $SSH.tar.gz" | sha256sum -c -s - || { echo "$SSH.tar.gz isn't what it should be."; exit 1; }
  # The folder in it isn't always called what the file is called.
  mkdir -p $SSH; tar xzf $SSH.tar.gz -C $SSH --strip-components=1; cd $SSH
  # There is no user for the first half of a connection in most images. It is jailed in an empty folder as it is.
  ./configure -q --prefix=/.hut --bindir=/.hut/bin --sbindir=/.hut/bin --libexecdir=/.hut/bin --sysconfdir=/.hut/etc --with-privsep-user=root \
    --with-privsep-path=/.hut/empty --with-pid-dir=/.hut/run --without-pam --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx \
    --with-default-path=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin --with-ldflags=-static > configure.log 2>&1 || { tail -20 configure.log; exit 1; }
  make -s -j\$(nproc) sshd sshd-session sshd-auth sftp-server scp ssh-keygen > make.log 2>&1 || { tail -20 make.log; exit 1; }
  cd ..
fi
t=/work/$(basename "$tree")
cp $SSH/sshd $SSH/sshd-session $SSH/sshd-auth $SSH/sftp-server $SSH/scp $SSH/ssh-keygen \$t/bin/
cp /bin/busybox.static \$t/bin/busybox
cp /etc/ssl/certs/ca-certificates.crt \$t/etc/ca.pem
strip \$t/bin/* 2>/dev/null || true
for f in \$t/bin/*; do ! file \$f 2>/dev/null | grep -q dynamically || { echo "\$f isn't static"; exit 1; }; done
IN
mount -t proc proc "$root/proc" 2>/dev/null || true; mount --bind /dev "$root/dev" 2>/dev/null || true
trap 'umount "$root/proc" "$root/dev" 2>/dev/null || true' EXIT
chroot "$root" /bin/sh /work/in.sh
# Programs ask for a part of the kernel by name. These lists say that it is there already.
if [ -n "$modules" ]; then tar xf "$modules" -C "$tree/modules" --strip-components=2 --no-same-owner; fi
cp "$tree/bin/ssh-keygen" "$out/ssh-keygen"
mksquashfs "$tree" "$out/tools.new" -all-root -comp zstd -quiet -no-progress -noappend > /dev/null
mv "$out/tools.new" "$out/tools.squashfs"
ls -la "$tree/bin" "$tree/modules" "$out/tools.squashfs"
