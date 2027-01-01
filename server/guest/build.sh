#!/bin/sh
# Builds the agent as one static program for x86-64 Linux, in the folder $1. Runs on such a Linux, with Blood, clang, lld and
# musl's development files (musl-dev and musl-tools on Debian and Ubuntu).
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$(mkdir -p "${1:-$here/out}" && cd "${1:-$here/out}" && pwd)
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
cd "$here/../.."
BLOOD_MUSL_SYSROOT=$sys blood build hut.agent.main --release --target x86_64-unknown-linux-musl -o "$out/hut-agent"
file "$out/hut-agent" | cut -c1-160; ls -la "$out/hut-agent"
