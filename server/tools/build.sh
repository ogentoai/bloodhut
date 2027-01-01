#!/bin/sh
# Builds the disk with our tools that every machine sees: an SSH server, busybox, resize2fs and a list of certificates. Everything
# in it is static, so it works in any image. Runs as root on x86-64 Linux with curl and squashfs-tools. Gives tools.squashfs in
# the folder $1.
set -eu
out=$(mkdir -p "$1" && cd "$1" && pwd); root=$out/alpine
SSH=openssh-10.7p2 E2FS=1.47.4
if [ ! -x "$root/bin/busybox" ]; then
  mkdir -p "$root"
  base=https://dl-cdn.alpinelinux.org/alpine/v3.25/releases/x86_64
  file=$(curl --retry 5 -fsSL "$base/latest-releases.yaml" | grep -o 'alpine-minirootfs-[0-9.]*-x86_64.tar.gz' | head -1)
  curl --retry 5 -fsSL "$base/$file" | tar xz -C "$root"
  cp /etc/resolv.conf "$root/etc/resolv.conf"
fi
mkdir -p "$root/work"; rm -rf "$root/work/tree"; mkdir -p "$root/work/tree/bin" "$root/work/tree/etc"
cat > "$root/work/in.sh" <<IN
set -eu
apk add -q --no-progress build-base linux-headers openssl-dev openssl-libs-static zlib-dev zlib-static busybox-static ca-certificates-bundle curl
cd /work
if [ ! -x $SSH/sshd ]; then
  curl --retry 5 -fsSLO https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/$SSH.tar.gz
  tar xzf $SSH.tar.gz; cd $SSH
  # There is no user for the first half of a connection in most images. It is jailed in an empty folder as it is.
  ./configure -q --prefix=/.hut --bindir=/.hut/bin --sbindir=/.hut/bin --libexecdir=/.hut/bin --sysconfdir=/.hut/etc --with-privsep-user=root \
    --with-privsep-path=/.hut/empty --with-pid-dir=/.hut/run --without-pam --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx \
    --with-default-path=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin --with-ldflags=-static > configure.log 2>&1 || { tail -20 configure.log; exit 1; }
  make -s -j\$(nproc) sshd sshd-session sshd-auth sftp-server scp ssh-keygen > make.log 2>&1 || { tail -20 make.log; exit 1; }
  cd ..
fi
if [ ! -x e2fsprogs-$E2FS/resize/resize2fs ]; then
  curl --retry 5 -fsSLO https://mirrors.edge.kernel.org/pub/linux/kernel/people/tytso/e2fsprogs/v$E2FS/e2fsprogs-$E2FS.tar.gz
  tar xzf e2fsprogs-$E2FS.tar.gz; cd e2fsprogs-$E2FS
  ./configure -q --disable-nls --disable-fsck --disable-uuidd LDFLAGS=-static > configure.log 2>&1 || { tail -20 configure.log; exit 1; }
  make -s -j\$(nproc) libs > make.log 2>&1 && make -s -C resize resize2fs >> make.log 2>&1 && make -s -C e2fsck e2fsck >> make.log 2>&1 || { tail -20 make.log; exit 1; }
  cd ..
fi
cp $SSH/sshd $SSH/sshd-session $SSH/sshd-auth $SSH/sftp-server $SSH/scp $SSH/ssh-keygen e2fsprogs-$E2FS/resize/resize2fs e2fsprogs-$E2FS/e2fsck/e2fsck tree/bin/
cp /bin/busybox.static tree/bin/busybox
cp /etc/ssl/certs/ca-certificates.crt tree/etc/ca.pem
strip tree/bin/* 2>/dev/null || true
for f in tree/bin/*; do file \$f 2>/dev/null | grep -q dynamically && { echo "\$f isn't static"; exit 1; } || true; done
IN
mount -t proc proc "$root/proc" 2>/dev/null || true; mount --bind /dev "$root/dev" 2>/dev/null || true
trap 'umount "$root/proc" "$root/dev" 2>/dev/null || true' EXIT
chroot "$root" /bin/sh /work/in.sh
rm -f "$out/tools.squashfs"
mksquashfs "$root/work/tree" "$out/tools.squashfs" -all-root -comp zstd -quiet -no-progress > /dev/null
ls -la "$root/work/tree/bin" "$out/tools.squashfs"
