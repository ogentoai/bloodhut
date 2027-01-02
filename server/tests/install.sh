#!/bin/sh
# Tries the installer on a fresh Linux: a container with systemd, on a machine with Docker and /dev/kvm that is only for tests. Certificates
# come from Pebble, which is Let's Encrypt's own stand-in for tests, and it asks our server for names the way the real one does.
#   install.sh KIT [IMAGE]       like: install.sh bloodhut-server-x86_64.tar.zst debian:13
# With KEEP=1 the container stays, and with AGAIN=1 the next run goes on with it.
set -eu
KIT=$(readlink -f "$1"); FROM=${2:-ubuntu:24.04}; N=hut-$(echo "$FROM" | tr -c 'a-z0-9\n' -); D=boxes.test OWN=acme.test
W=$(mktemp -d); say() { printf '%-36s %s\n' "$1" "$2"; }
inside() { docker exec -i "$N" "$@"; }
if [ -n "${AGAIN:-}" ]; then
  ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$N"); acme=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$N-acme"); key=$(inside cat /root/key)
else
# What a server that somebody rents has, and no more.
printf 'FROM %s\nRUN apt-get update -q && apt-get install -y -q --no-install-recommends systemd systemd-sysv iproute2 kmod curl ca-certificates sudo && apt-get clean\nRUN systemctl mask getty@.service systemd-udevd.service systemd-networkd-wait-online.service systemd-networkd.service systemd-resolved.service || true\nSTOPSIGNAL SIGRTMIN+3\nCMD ["/sbin/init"]\n' "$FROM" > "$W/Dockerfile"
docker build -q -t "$N" "$W" > /dev/null
docker rm -f "$N" "$N-acme" > /dev/null 2>&1 || true
docker run -d --name "$N" --hostname server --privileged --cgroupns private --tmpfs /run --tmpfs /tmp -v "$KIT:/kit.tar.zst:ro" "$N" > /dev/null
trap '[ -n "${KEEP:-}" ] || docker rm -f "$N" "$N-acme" > /dev/null 2>&1' EXIT
ip=$(docker inspect -f '{{.NetworkSettings.IPAddress}}' "$N" 2> /dev/null || true); [ -n "$ip" ] || ip=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$N")
docker run -d --name "$N-acme" -e PEBBLE_VA_NOSLEEP=1 ghcr.io/letsencrypt/pebble:latest -dnsserver "$ip:53" > /dev/null
acme=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$N-acme")
docker cp -q "$N-acme:/test/certs/pebble.minica.pem" "$W/acme.pem" && docker cp -q "$W/acme.pem" "$N:/root/acme.pem"
i=0; until inside systemctl is-system-running 2> /dev/null | grep -q 'running\|degraded'; do i=$((i+1)); [ $i -lt 150 ] || { echo "systemd doesn't start"; exit 1; }; sleep 0.2; done
inside sh -c "echo '$acme pebble' >> /etc/hosts; mkdir -p /etc/systemd/system/bloodhut.service.d; printf '[Service]\nEnvironment=REQUESTS_CA_BUNDLE=/root/acme.pem\n' > /etc/systemd/system/bloodhut.service.d/test.conf; mkdir /root/i; tar --version > /dev/null"
tar --zstd -xOf "$KIT" ./install.sh > "$W/install.sh"; docker cp -q "$W/install.sh" "$N:/root/install.sh"
s=$(date +%s)
inside env REQUESTS_CA_BUNDLE=/root/acme.pem sh /root/install.sh --kit /kit.tar.zst --domain $D --address "$ip" --size 24 --memory 8 --acme https://pebble:14000/dir --templates "${TEMPLATES-agent37-base}" > "$W/out" 2>&1 || { cat "$W/out"; inside tail -5 /tmp/bloodhut-certificate.log || true; inside journalctl -u bloodhut -n 15 --no-pager -o cat; exit 1; }
say "install.sh on $FROM" "ok, $(($(date +%s) - s)) s"
key=$(grep -o 'sk_live_[0-9a-f]*' "$W/out"); [ -n "$key" ] || { cat "$W/out"; exit 1; }
echo "$key" | inside sh -c 'cat > /root/key'
fi
curl -fsSk "https://$acme:15000/roots/0" > "$W/root.pem"
api() { m=$1; p=$2; shift 2; curl -sS --cacert "$W/root.pem" --resolve "api.$D:443:$ip" -X "$m" -H "Authorization: Bearer $key" -H 'Content-Type: application/json' "https://api.$D$p" "$@"; }
api GET /health | grep -q true || { echo "no answer over HTTPS"; exit 1; }
say "HTTPS with a certificate for all" "ok: $(echo | openssl s_client -connect "$ip:443" -servername "x.$D" 2> /dev/null | openssl x509 -noout -ext subjectAltName | tail -1 | tr -d ' ')"
[ "$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' --resolve "api.$D:80:$ip" "http://api.$D/v1/me")" = "308 https://api.$D/v1/me" ] || { echo "http doesn't lead to https"; exit 1; }
[ "$(api GET /admin/status -o /dev/null -w '%{http_code}')" = 404 ] || { echo "the owner's part answers the outside"; exit 1; }
say "the owner's part is closed" ok
if [ -n "${TEMPLATES-x}" ]; then
  for x in $(api GET "/v1/instances?limit=100" | grep -o '"id":"[a-z0-9]\{10\}"' | cut -d'"' -f4); do api DELETE "/v1/instances/$x" > /dev/null; done
  s=$(date +%s%N); b=$(api POST /v1/instances -d '{}'); id=$(echo "$b" | sed 's/.*"id":"\([a-z0-9]*\)".*/\1/'); [ ${#id} = 10 ] || { echo "$b"; exit 1; }
  say "a sandbox" "ok, $((($(date +%s%N) - s) / 1000000)) ms: $id"
  r=$(api POST "/v1/instances/$id/exec" -d '{"command":"node -v && python3 -V && curl -s -o /dev/null -w %{http_code} https://example.com && grep -q overlay /lib/modules/$(uname -r)/modules.builtin && echo fine"}'); echo "$r" | grep -q '200fine' || { echo "$r"; exit 1; }
  say "a command and the internet" "ok: $(echo "$r" | tr -d '\n' | grep -o '"stdout":"[^"]*' | cut -c11-60)"
  # The server starts again while the sandbox and a visitor of it go on.
  api POST "/v1/instances/$id/exec" -d '{"command":"cd /tmp && echo still here > index.html && (setsid python3 -m http.server 8000 > /dev/null 2>&1 &) ; sleep 0.3; cat /proc/sys/kernel/random/boot_id"}' > "$W/boot1"
  inside systemctl restart bloodhut
  api POST "/v1/instances/$id/exec" -d '{"command":"cat /proc/sys/kernel/random/boot_id"}' > "$W/boot2"
  [ "$(grep -o '[0-9a-f]\{8\}-[0-9a-f-]*' "$W/boot1")" = "$(grep -o '[0-9a-f]\{8\}-[0-9a-f-]*' "$W/boot2")" ] || { cat "$W/boot1" "$W/boot2"; echo "the machine began again"; exit 1; }
  say "the server starts again" "ok: nobody noticed"
  # A domain that somebody brings, as Agent37 has it: its name servers are ours.
  api POST /v1/domains -d "{\"domain\":\"$OWN\"}" > "$W/domain"; grep -q "ns1.$D" "$W/domain" || { cat "$W/domain"; exit 1; }
  inside sh -c "cp /etc/resolv.conf /root/resolv.conf; echo nameserver $ip > /etc/resolv.conf"
  api POST "/v1/domains/$OWN/verify" | grep -q '"active"' || { echo "the domain isn't active"; exit 1; }
  i=0; until api GET "/v1/domains/$OWN" | grep -q '"certificate":"ready"'; do i=$((i+1)); [ $i -lt 120 ] || { inside journalctl -u bloodhut -n 5 --no-pager -o cat; echo "no certificate for $OWN"; exit 1; }; sleep 0.5; done
  r=$(curl -sS --cacert "$W/root.pem" --resolve "$id-8000.$OWN:443:$ip" -H "X-Agent37-Key: $key" "https://$id-8000.$OWN/"); [ "$r" = "still here" ] || { echo "$r"; exit 1; }
  say "a domain of one's own" "ok, its certificate after $i half seconds: $r"
  inside sh -c 'cat /root/resolv.conf > /etc/resolv.conf'
  [ "$(api DELETE "/v1/domains/$OWN" -o /dev/null -w '%{http_code}')" = 200 ]; i=0; while inside test -f "/etc/bloodhut/certificates/$OWN.pem"; do i=$((i+1)); [ $i -lt 60 ] || { echo "its certificate stays"; exit 1; }; sleep 0.5; done
  say "and it goes again" ok
fi
s=$(date +%s); inside env REQUESTS_CA_BUNDLE=/root/acme.pem sh /opt/bloodhut/install.sh --kit /kit.tar.zst --templates "" > "$W/again" 2>&1 || { cat "$W/again"; exit 1; }
! grep -q sk_live "$W/again" || { echo "a second first key"; exit 1; }
say "install.sh once more" "ok, $(($(date +%s) - s)) s"
[ -z "${id:-}" ] || { api POST "/v1/instances/$id/exec" -d '{"command":"cat /proc/sys/kernel/random/boot_id"}' > "$W/boot3"; grep -q "$(grep -o '[0-9a-f]\{8\}-[0-9a-f-]*' "$W/boot1")" "$W/boot3" || { echo "the machine began again"; exit 1; }; say "the sandbox goes on" ok; }
if [ -n "${id:-}" ]; then
  # The whole server starts again. What ran begins again with its files, and what slept wakes up where it was.
  deep=$(api POST /v1/instances -d '{"resources":{"cpu":1,"memory":1,"disk":4}}' | sed 's/.*"id":"\([a-z0-9]*\)".*/\1/')
  api POST "/v1/instances/$deep/exec" -d '{"command":"(setsid sh -c \"while :; do date +%s > /dev/shm/tick; sleep 1; done\" > /dev/null 2>&1 &) ; echo in memory > /dev/shm/word; echo on disk > /root/word; cat /proc/sys/kernel/random/boot_id"}' > "$W/boot4"
  api POST "/v1/instances/$id/exec" -d '{"command":"echo on disk > /root/word"}' > /dev/null
  api POST "/v1/instances/$deep/sleep" -d '{}' > /dev/null
  i=0; until api GET "/v1/instances/$deep" | grep -q '"status":"sleeping"'; do i=$((i+1)); [ $i -lt 50 ] || { api GET "/v1/instances/$deep"; exit 1; }; sleep 0.1; done
  docker restart -t 20 "$N" > /dev/null; s=$(date +%s%N)
  i=0; until [ "$(api GET /health 2> /dev/null)" = '{"ok":true}' ]; do i=$((i+1)); [ $i -lt 600 ] || { echo "no answer after the restart"; inside journalctl -b -u bloodhut -u bloodhut-front -n 20 --no-pager -o cat; exit 1; }; sleep 0.1; done
  i=0; until r=$(api POST "/v1/instances/$id/exec" -d '{"command":"cat /root/word"}') && echo "$r" | grep -q 'on disk'; do i=$((i+1)); [ $i -lt 200 ] || { echo "$r"; inside journalctl -b -u bloodhut -n 20 --no-pager -o cat; exit 1; }; sleep 0.1; done
  say "the whole server starts again" "ok, the sandbox is back $((($(date +%s%N) - s) / 1000000)) ms later"
  r=$(api POST "/v1/instances/$deep/exec" -d '{"command":"cat /dev/shm/word /root/word /proc/sys/kernel/random/boot_id; sleep 1.2; echo $(($(date +%s) - $(cat /dev/shm/tick)))"}'); echo "$r" | tr -d '\n' | grep -qE 'in memory.*on disk.*[01]"' && echo "$r" | grep -q "$(grep -o '[0-9a-f]\{8\}-[0-9a-f-]*' "$W/boot4")" || { echo "$r"; cat "$W/boot4"; exit 1; }
  say "what slept wakes up as it was" ok
  for x in "$id" "$deep"; do api DELETE "/v1/instances/$x" > /dev/null; done
fi
echo "all ok"
