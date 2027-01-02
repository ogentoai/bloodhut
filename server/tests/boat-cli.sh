#!/bin/bash
# Uses boat's own command line tool with our server, through HTTPS: everything in it that has to do with a sandbox. Runs as root on a
# machine that is only for tests.
#   KEY=boat_… DOMAIN=hut.test CLI=/path/to/boat CADDY=/opt/bloodhut/caddy bash boat-cli.sh
set -uo pipefail
D=${DOMAIN:-hut.test}; W=$(mktemp -d); export HOME=$W/home; mkdir -p "$HOME"; cd "$W"; bad=0
cat > "$W/Caddyfile" <<END
{
	admin off
	skip_install_trust
	http_port ${HTTP:-8480}
	https_port ${HTTPS:-8443}
}
*.$D {
	tls internal
	reverse_proxy 127.0.0.1:${PORT:-7474} {
		flush_interval -1
	}
}
END
name() { grep -q " $1\$" /etc/hosts || echo "127.0.0.1 $1" >> /etc/hosts; }
name "api.$D"; name "ssh.$D"; P=${HTTPS:-8443}
"$CADDY" run --config "$W/Caddyfile" > "$W/caddy.log" 2>&1 & C=$!
trap 'kill $C 2> /dev/null' EXIT
ca=$HOME/.local/share/caddy/pki/authorities/local/root.crt
i=0; until [ -f "$ca" ] && curl -s --cacert "$ca" "https://api.$D:$P/health" | grep -q true; do i=$((i+1)); [ $i -lt 100 ] || { tail -5 "$W/caddy.log"; exit 1; }; sleep 0.1; done
export BOAT_API_URL="https://api.$D:$P" BOAT_CA_CERTIFICATE="$ca" BOAT_NO_UPDATE=1
boat() { timeout 40 "$CLI" "$@"; }
wrong() { bad=$((bad+1)); printf '%-26s FAILED: %s\n' "$1" "$2"; }
# What is tried, what its answer has to have in it, and the words.
try() { # title, pattern, words…
  local t=$1 want=$2 s r; shift 2; s=$(date +%s%N); r=$(boat "$@" 2>&1); local c=$?
  if [ $c = 0 ] && grep -qE -- "$want" <<< "$r"; then printf '%-26s ok, %5d ms\n' "$t" $((($(date +%s%N) - s) / 1000000)); else wrong "$t" "($c) boat $* $(head -c 900 <<< "$r")"; fi
  last=$r
}
boat login --key-stdin --json <<< "$KEY" > "$W/login" 2>&1 || { cat "$W/login"; exit 1; }
echo "login                      ok"
try new '"ready"' new --json --label try=1
id=$(grep -oE 'bx_[a-z0-9]{8}' <<< "$last" | head -1); [ -n "$id" ] || exit 1
try info "$id" info "$id" --json
try list "$id" list --json
try exec '"stdout":"user.n"' exec "$id" whoami
boat exec "$id" 'exit 7' > /dev/null 2>&1; [ $? = 7 ] && echo "exec, its exit code        ok" || wrong "exec" "another exit code"
try "exec, as it is said" '^{.*two' exec "$id" --stream 'echo one; sleep 0.2; echo two'
mkdir -p src/sub; echo one > src/a.txt; echo two > src/sub/b.txt; head -c 3000000 /dev/urandom > src/big
try push . push "$id" src
try "what was pushed" '"two.n"' exec "$id" 'cat /home/user/src/sub/b.txt'
try "files ls" 'a.txt' files ls "$id" /home/user/src --json
try scp . scp "$id:/home/user/src/big" back; cmp -s src/big back || wrong scp "the file came back otherwise"
try ssh '^one$' ssh "$id" -- cat /home/user/src/a.txt
boat exec "$id" --detach 'cd /home/user/src && exec python3 -m http.server 3000' > "$W/detach" 2>&1 || wrong detach "$(cat "$W/detach")"
n=$(grep -oE '"processId":[0-9]+' "$W/detach" | cut -d: -f2); sleep 0.4
try "exec --status" '"running":true' exec "$id" --status "$n" --json
try host 'https://' host "$id" 3000 --json
u=$(grep -oE "https://[^\" ]*" <<< "$last" | head -1); h=${u#https://}; h=${h%%[/?:]*}; q=; [ "$u" = "${u#*\?}" ] || q="?${u#*\?}"; name "$h"
i=0; until r=$(curl -s --cacert "$ca" -L -b "$W/jar" -c "$W/jar" "https://$h:$P/a.txt$q"); [ "$r" = one ]; do i=$((i+1)); [ $i -lt 50 ] || break; sleep 0.1; done; [ "$r" = one ] && echo "what the port says         ok" || wrong "the port" "$u says $r"
(boat forward "$id" --remote 3000 --local 13000 > "$W/forward" 2>&1 & echo $! > "$W/fw"); i=0; until [ "$(curl -s http://127.0.0.1:13000/a.txt)" = one ]; do i=$((i+1)); [ $i -lt 50 ] || break; sleep 0.1; done
[ $i -lt 50 ] && echo "forward                    ok" || wrong forward "$(head -c 400 "$W/forward")"; kill "$(cat "$W/fw")" 2> /dev/null
try ps 'http.server' ps "$id" --json
try "exec --kill" . exec "$id" --kill "$n" --json
try history 'whoami' history "$id" --json
c=$(boat history "$id" --json | python3 -c 'import json, sys; print([x.get("commandId") or x["id"] for x in json.load(sys.stdin)["commands"] if x["command"] == "whoami"][0])')
try "history of one" 'user' history "$id" "$c"
try "network get" 'open' network get "$id" --json
try "network set" 'deny' network set "$id" deny --json
try "what that does" '"stdout":"shut' exec "$id" 'curl -s -m 3 https://example.com > /dev/null && echo open || echo shut'
try "network set back" 'open' network set "$id" open --json
try rename . rename "$id" "a new name" --json
try extend . extend "$id" --hours 3 --json
try usage . usage "$id" --json
try limits . limits --all --json
try status . status --json
try snapshot . snapshot "$id" first-save --json
try snapshots 'bx_' snapshots --json
try "new from a snapshot" '"ready"' new --from first-save --json; f=$(grep -oE 'bx_[a-z0-9]{8}' <<< "$last" | head -1)
try "what is in it" '"two.n"' exec "$f" 'cat /home/user/src/sub/b.txt'; boat delete "$f" --yes --json > /dev/null 2>&1
try fork '"ready"' fork "$id" --wait --json; f=$(grep -oE 'bx_[a-z0-9]{8}' <<< "$last" | grep -v "$id" | head -1)
try "what is in the fork" '"two.n"' exec "$f" 'cat /home/user/src/sub/b.txt'; try "delete the fork" . delete "$f" --yes --json
try "snapshot rm" . snapshot rm first-save --json
try stop . stop "$id" --json
i=0; until boat info "$id" --json | grep -qE '"state":"(archived|stopped)"'; do i=$((i+1)); [ $i -lt 50 ] || break; sleep 0.1; done
try "history while stopped" 'whoami' history "$id" --json
try resume . resume "$id" --json
i=0; until boat info "$id" --json | grep -q '"state":"ready"'; do i=$((i+1)); [ $i -lt 100 ] || break; sleep 0.1; done
try "after the resume" '"two.n"' exec "$id" 'cat /home/user/src/sub/b.txt'
try "env list" . env list --json
try "webhook list" . webhook list --json
try "api-key list" . api-key list --json
try run '^8$|"8.n"|8' run 'echo $((3 + 5))'
try delete . delete "$id" --yes --json
[ $bad = 0 ] && echo "all ok" || { echo "$bad went wrong"; exit 1; }
