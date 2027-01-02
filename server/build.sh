#!/bin/sh
# Builds our two programs for x86-64 Linux: bloodhut-server, and the agent that is the first program in every machine. Both are static,
# so they don't care which Linux they are on. Runs on such a Linux, with Blood, clang, lld, curl and cpio.
#   build.sh FOLDER [server] [agent]
# Gives bloodhut-server and agent in that folder. The agent is packed the way the kernel wants to begin with it.
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$(mkdir -p "$1" && cd "$1" && pwd); shift
export PATH="$HOME/.blood/bin:$PATH" BLOOD_CC="${BLOOD_CC:-clang}"
# Blood looks for musl in the order of a cross compiler. Alpine's files have what Debian's lack.
sys=$out/sysroot; lib=$sys/usr/lib/x86_64-linux-musl
if [ ! -f "$lib/libgcc.a" ]; then
  mkdir -p "$lib" "$out/dl"; cd "$out/dl"
  A=https://dl-cdn.alpinelinux.org/alpine/v3.25/main/x86_64
  curl --retry 5 -fsSL "$A/" > list.html
  for p in musl-dev-1.2.6 compiler-rt-23.1.6; do
    f=$(grep -o "$p-r[0-9]*\.apk" list.html | sort -V | tail -1); [ -n "$f" ] || { echo "Alpine has no $p any more." >&2; exit 1; }
    curl --retry 5 -fsSL "$A/$f" | tar xz --warning=no-unknown-keyword 2>/dev/null || true
  done
  cp usr/lib/*.o usr/lib/*.a "$lib/"
  : > none.c
  for o in crtbeginT crtend; do "$BLOOD_CC" --target=x86_64-linux-musl -c none.c -o "$lib/$o.o"; done
  printf '!<arch>\n' > "$lib/libgcc_eh.a"
  cp "$(find usr -name 'libclang_rt.builtins*.a' | head -1)" "$lib/libgcc.a"
fi
cd "$here/.."
for what in ${*:-server agent}; do
  BLOOD_MUSL_SYSROOT=$sys blood build "hut.$what.main" --release --target x86_64-unknown-linux-musl -o "$out/$what.new"
  file "$out/$what.new" | grep -q 'statically linked\|static-pie linked' || { echo "$what isn't static." >&2; exit 1; }
  if [ "$what" = agent ]; then
    d=$(mktemp -d "$out/first.XXXXXX"); mv "$out/agent.new" "$d/init"; chmod 755 "$d/init"
    (cd "$d" && echo init | cpio -o -H newc -R 0:0 --quiet) | gzip -9n > "$out/agent.gz"; mv "$out/agent.gz" "$out/agent"
  else mv "$out/server.new" "$out/bloodhut-server"; fi
done
ls -la "$out/agent" "$out/bloodhut-server" 2>/dev/null || true
