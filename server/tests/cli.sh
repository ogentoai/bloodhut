#!/bin/sh
# Uses Agent37's own command line tool with our server: builds a template from a Dockerfile, and comes in over SSH. It needs HTTPS, so
# it puts Caddy in front with certificates of its own, and names in /etc/hosts. Runs as root on a machine that is only for tests.
#   KEY=sk_live_… DOMAIN=hut.test CLI=/path/to/agent37/bin/agent37.js CADDY=/opt/bloodhut/caddy sh cli.sh
set -eu
D=${DOMAIN:-hut.test}; W=$(mktemp -d); export HOME=$W/home; mkdir -p "$HOME" "$W/app"
say() { printf '%-34s %s\n' "$1" "$2"; }
cat > "$W/Caddyfile" <<END
{
	admin off
	skip_install_trust
	default_bind 127.0.0.1
}
*.$D {
	tls internal
	reverse_proxy 127.0.0.1:${PORT:-7474} {
		flush_interval -1
	}
}
END
name() { grep -q " $1\$" /etc/hosts || echo "127.0.0.1 $1" >> /etc/hosts; }
name "api.$D"
"$CADDY" run --config "$W/Caddyfile" > "$W/caddy.log" 2>&1 & C=$!
trap 'kill $C 2> /dev/null || true' EXIT
ca=$HOME/.local/share/caddy/pki/authorities/local/root.crt
i=0; until [ -f "$ca" ] && curl -s --cacert "$ca" "https://api.$D/health" | grep -q true; do i=$((i+1)); [ $i -lt 100 ] || { tail -5 "$W/caddy.log"; exit 1; }; sleep 0.1; done
say "HTTPS in front" ok
export AGENT37_API_URL="https://api.$D" AGENT37_PROXY_DOMAIN="$D" AGENT37_API_KEY="$KEY" NODE_EXTRA_CA_CERTS="$ca"
api() { m=$1; p=$2; shift 2; curl -sS --cacert "$ca" -X "$m" -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' "https://api.$D$p" "$@"; }
T=cli-test
cat > "$W/app/Dockerfile" <<'END'
FROM node:24-trixie-slim
RUN --mount=type=secret,id=WORD sh -c 'echo "UNIQUE, secret of $(wc -c < /run/secrets/WORD) letters"'
RUN useradd -m -p '*' -s /bin/bash worker
WORKDIR /srv/app
COPY server.js .
ENV GREETING="hello there" PORT=3000
EXPOSE 3000
CMD ["node", "server.js"]
END
echo "require('http').createServer((q,r)=>r.end(process.env.GREETING+' from '+process.cwd()+' as '+require('os').userInfo().username)).listen(process.env.PORT,()=>console.log('listening'))" > "$W/app/server.js"
sed -i "s/UNIQUE/$(date +%s%N)/" "$W/app/Dockerfile"; s=$(date +%s); WORD=hush node "$CLI" templates build "$W/app" --name $T --default-port 3000 --secret id=WORD > "$W/build.log" 2>&1 || { tail -20 "$W/build.log"; exit 1; }
grep -q 'secret of 4 letters' "$W/build.log" || { echo "no secret in the build"; tail -20 "$W/build.log"; exit 1; }
say "agent37 templates build" "ok, $(($(date +%s) - s)) s: $(tail -1 "$W/build.log" | cut -c1-90)"
B=$(api POST /v1/instances -d "{\"template\":\"$T\",\"resources\":{\"cpu\":1,\"memory\":1,\"disk\":4}}" | sed 's/.*"id":"\([a-z0-9]*\)".*/\1/')
for n in "$B" "$B-22022" "$B-3000"; do name "$n.$D"; done
i=0; until r=$(curl -s --cacert "$ca" -H "X-Agent37-Key: $KEY" "https://$B.$D/") && [ "$r" = "hello there from /srv/app as root" ]; do i=$((i+1)); [ $i -lt 50 ] || { echo "the program says: $r"; exit 1; }; sleep 0.1; done
say "its program answers" "ok: $r"
mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"; ssh-keygen -q -t ed25519 -N '' -C test -f "$HOME/.ssh/id_ed25519"
# The tool leaves the choice of the key to ssh, which looks in the real home. An agent gives it the one of this test.
eval "$(ssh-agent -s)" > /dev/null; ssh-add -q "$HOME/.ssh/id_ed25519"; trap 'kill $C $SSH_AGENT_PID 2> /dev/null || true' EXIT
node "$CLI" ssh setup > "$W/setup.log" 2>&1 < /dev/null || { cat "$W/setup.log"; exit 1; }
say "agent37 ssh setup" "ok"
s=$(date +%s%N); r=$(node "$CLI" ssh "$B" -- 'echo "$GREETING; $(whoami); $(hostname)"' 2> "$W/ssh.log") || { cat "$W/ssh.log"; exit 1; }
[ "$r" = "hello there; root; $B" ] || { echo "ssh says: $r"; exit 1; }
say "agent37 ssh" "ok, $((($(date +%s%N) - s) / 1000000)) ms: $r"
# ssh reads the home of the user and not \$HOME, so it is told where its settings are.
X="-F $HOME/.ssh/config -o IdentityFile=$HOME/.ssh/id_ed25519 -o LogLevel=ERROR"
r=$(ssh $X "worker@$B.$D" 'whoami; pwd' | tr '\n' ' '); [ "$r" = "worker /home/worker " ] || { echo "another user: $r"; exit 1; }
say "ssh as the image's user" "ok: $r"
head -c 30000000 /dev/urandom > "$W/big"; s=$(date +%s%N); scp -q $X "$W/big" "$B.$D:/root/big"; scp -q $X "$B.$D:/root/big" "$W/back"; cmp "$W/big" "$W/back"
say "scp, 30 MB there and back" "ok, $((($(date +%s%N) - s) / 1000000)) ms"
ssh $X -N -L 18888:localhost:3000 "$B.$D" & P=$!; i=0; until r=$(curl -s http://127.0.0.1:18888/); do i=$((i+1)); [ $i -lt 50 ] || exit 1; sleep 0.1; done; kill $P
say "a port over ssh" "ok: $(echo "$r" | cut -c1-40)"
r=$(ssh $X -tt "$B.$D" 'tty; exit' 2> /dev/null | tr -d '\r'); case $r in /dev/pts/*) say "a terminal" "ok: $r";; *) echo "no terminal: $r"; exit 1;; esac
api DELETE "/v1/instances/$B" > /dev/null; api DELETE "/v1/templates/$T" > /dev/null
k=$(api GET /v1/ssh-keys | sed 's/.*"id":"\([a-f0-9]*\)".*/\1/'); api DELETE "/v1/ssh-keys/$k" > /dev/null
echo "all ok"
