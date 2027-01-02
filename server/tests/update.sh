#!/bin/sh
# A newer version of the server arrives while sandboxes run and sleep with the one before: who ran goes on, who slept wakes up with their
# memory and with what they had, and new ones get what is new. In a container with systemd that install.sh of these tests made.
#   update.sh KIT IMAGE          like: update.sh bloodhut-server-x86_64.tar.zst hut-debian-13
set -eu
KIT=$(readlink -f "$1"); N=hut-update; D=/var/lib/bloodhut; say() { printf '%-36s %s\n' "$1" "$2"; }
inside() { docker exec -i "$N" "$@"; }
docker rm -f "$N" > /dev/null 2>&1 || true
docker run -d --name "$N" --hostname server --privileged --cgroupns private --tmpfs /run --tmpfs /tmp -v "$KIT:/kit.tar.zst:ro" "$2" > /dev/null
trap '[ -n "${KEEP:-}" ] || docker rm -f "$N" > /dev/null 2>&1' EXIT
i=0; until inside systemctl is-system-running 2> /dev/null | grep -q 'running\|degraded'; do i=$((i+1)); [ $i -lt 150 ] || { echo "systemd doesn't start"; exit 1; }; sleep 0.2; done
tar --zstd -xOf "$KIT" ./install.sh | inside sh -s -- --kit /kit.tar.zst --size 24 --memory 8 --templates "" --no-front > /tmp/update.txt 2>&1 || { tail -20 /tmp/update.txt; exit 1; }
key=$(grep -o 'sk_live_[0-9a-f]*' /tmp/update.txt); inside bloodhut-server template add agent37-base alpine:3 > /dev/null; say "the version before" ok
api() { m=$1; p=$2; shift 2; inside curl -sS -X "$m" -H "Authorization: Bearer $key" -H 'Content-Type: application/json' "http://127.0.0.1:7474$p" "$@"; }
make() { api POST /v1/instances -d '{"resources":{"cpu":1,"memory":1,"disk":4}}' | sed 's/.*"id":"\([a-z0-9]*\)".*/\1/'; }
run() { api POST "/v1/instances/$1/exec" -d "{\"command\":\"$2\"}"; }
kits() { inside ls "$D/kit" | wc -l; }
runs=$(make); sleeps=$(make); for b in $runs $sleeps; do run "$b" 'echo in memory > /dev/shm/word' > /dev/null; done; api POST "/v1/instances/$sleeps/sleep" > /dev/null
# The same agent, packed otherwise, is another one for the server.
inside sh -c 'cd /opt/bloodhut && zcat agent | gzip -1 > agent.new && ! cmp -s agent agent.new && mv agent.new agent && systemctl restart bloodhut'
i=0; until api GET /health 2> /dev/null | grep -q true; do i=$((i+1)); [ $i -lt 100 ] || { inside journalctl -u bloodhut -n 10 --no-pager -o cat; exit 1; }; sleep 0.1; done
[ "$(kits)" = 2 ] || { echo "there should be two kits"; exit 1; }
run "$runs" 'cat /dev/shm/word' | grep -q 'in memory' || { echo "who ran doesn't go on"; exit 1; }; say "who ran goes on" ok
run "$sleeps" 'cat /dev/shm/word' | grep -q 'in memory' || { api GET "/v1/instances/$sleeps"; echo "who slept lost their memory"; exit 1; }; say "who slept wakes up as they were" ok
new=$(make); run "$new" 'echo fine' | grep -q fine || { echo "a new one doesn't work"; exit 1; }; say "a new one begins" ok
api POST "/v1/instances/$runs/sleep" > /dev/null; run "$runs" 'cat /dev/shm/word' | grep -q 'in memory' || { echo "who ran lost their memory in a sleep"; exit 1; }; say "sleep and wake with the older kit" ok
for b in $runs $sleeps; do api DELETE "/v1/instances/$b" > /dev/null; done; inside systemctl restart bloodhut
i=0; until api GET /health 2> /dev/null | grep -q true; do i=$((i+1)); [ $i -lt 100 ] || exit 1; sleep 0.1; done
[ "$(kits)" = 1 ] || { echo "the older kit stays"; exit 1; }; run "$new" 'echo fine' | grep -q fine; say "the older kit goes when nobody needs it" ok
echo "all ok"
