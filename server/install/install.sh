#!/bin/sh
# Turns a rented server into a home for sandboxes, with the APIs of Agent37 and boat.dev.
#
#   curl -fsSL https://raw.githubusercontent.com/ogentoai/bloodhut/main/server/install/install.sh | sudo sh -s -- --domain boxes.example.com
#
# It needs Debian 12 or newer or Ubuntu 22.04 or newer on x86-64, and /dev/kvm: a real machine, or a virtual one that lets others run
# in it. Run it again at any time, to change something or to get a newer version. Sandboxes go on meanwhile.
#
#   --domain NAME      the name that all addresses are below (without one: <address>.sslip.io, which needs nothing in DNS)
#   --address A.B.C.D  where the outside finds this server, if that isn't its own address
#   --disk /dev/X      an empty disk for the sandboxes. It is formatted
#   --size GB          without one: how large the file is that takes its place (what is free, less 20 GB)
#   --memory GB        for all sandboxes that are awake together (what this server has, less 2)
#   --region NAME      what it says when somebody asks where a sandbox is
#   --email ADDRESS    for Let's Encrypt
#   --templates "A B"  which templates to begin with ("agent37-base boat-ubuntu"; "" is none)
#   --no-front         no HTTPS and no certificates: another program of yours stands in front of 127.0.0.1:7474 (--front undoes that)
#   --kit FILE         the kit, from here or from the web (the newest one)
# All of it is read before anything happens, so that it can also come through a pipe.
{
set -eu
KIT=/opt/bloodhut CONF=/etc/bloodhut DATA=/var/lib/bloodhut FRONT=bloodhut-front LOG=/var/log/bloodhut
RELEASE=https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut-server-x86_64.tar.zst
say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n%s\n' "$*" >&2; exit 1; }

# What was chosen the last time still holds, unless something else is said now.
DOMAIN='' ADDRESS='' DISK='' SIZE='' MEMORY='' REGION='' EMAIL='' ACME='' WITH_FRONT=yes TEMPLATES='agent37-base boat-ubuntu' FROM=''
[ ! -f $CONF/server.conf ] || . $CONF/server.conf
while [ $# -gt 0 ]; do
  case $1 in
    --no-front) WITH_FRONT=no; shift; continue ;;
    --front) WITH_FRONT=yes; shift; continue ;;
    --help|-h) [ -f "$0" ] && sed -n '2,/^#   --kit/p' "$0" | sed 's/^# \{0,1\}//' || echo "See https://github.com/ogentoai/bloodhut/blob/main/server/README.md"; exit 0 ;;
  esac
  [ $# -ge 2 ] || die "$1 needs a value."
  case $1 in
    --domain) DOMAIN=$(echo "$2" | tr A-Z a-z) ;; --address) ADDRESS=$2 ;; --disk) DISK=$2 ;; --size) SIZE=$2 ;; --memory) MEMORY=$2 ;;
    --region) REGION=$2 ;; --email) EMAIL=$2 ;; --acme) ACME=$2 ;; --templates) TEMPLATES=$2 ;; --kit) FROM=$2 ;;
    *) die "There is no option $1. See --help." ;;
  esac
  shift 2
done

say "Looking at this server"
[ "$(id -u)" = 0 ] || die "Run this as root."
mkdir -p -m 700 $LOG
[ "$(uname -m)" = x86_64 ] || die "This needs a server with an x86-64 processor. This one is $(uname -m)."
. /etc/os-release
case "$ID ${ID_LIKE:-}" in *debian*|*ubuntu*) ;; *) die "This needs Debian or Ubuntu. This is $PRETTY_NAME." ;; esac
[ -d /run/systemd/system ] || die "This needs systemd."
[ -f /sys/fs/cgroup/cgroup.controllers ] || die "This needs cgroup v2. Start this server without systemd.unified_cgroup_hierarchy=0."
[ -e /dev/kvm ] || modprobe kvm_amd 2> /dev/null || modprobe kvm_intel 2> /dev/null || true
[ -e /dev/kvm ] || die "This server has no /dev/kvm, so it can't run machines of its own. Rent a real server (like a dedicated one at Hetzner or OVH), or a
virtual one with nested virtualization (like Vultr's VX1, or C8i, M8i and R8i at Amazon). Hetzner's cloud servers can't do this."
export DEBIAN_FRONTEND=noninteractive
need=''
for p in curl:curl zstd:zstd nft:nftables ip:iproute2 openssl:openssl mkfs.xfs:xfsprogs mkfs.ext4:e2fsprogs modprobe:kmod certbot:certbot pgrep:procps stunnel4:stunnel4; do
  [ "$p" = certbot:certbot ] && [ $WITH_FRONT = no ] && continue
  command -v "${p%:*}" > /dev/null || need="$need ${p#*:}"
done
if [ -n "$need" ]; then
  say "Getting$need"
  apt-get update -q > /dev/null; apt-get install -y -q --no-install-recommends ca-certificates $need > $LOG/apt 2>&1 || { tail -20 $LOG/apt; die "These packages can't be installed."; }
fi

# Where it is in the world.
HERE=$(ip -4 route get 1.1.1.1 2> /dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -1)
[ -n "$HERE" ] || die "This server has no IPv4 address that leads to the internet."
if [ -z "$ADDRESS" ]; then
  case $HERE in
    10.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|100.6[4-9].*|100.[7-9][0-9].*|100.1[01][0-9].*|100.12[0-7].*|169.254.*)
      ADDRESS=$(curl -4 -fsS --max-time 10 https://www.cloudflare.com/cdn-cgi/trace 2> /dev/null | sed -n 's/^ip=//p') ;;
    *) ADDRESS=$HERE ;;
  esac
  [ -n "$ADDRESS" ] || die "The address of this server in the world isn't known. Say it with --address."
fi
[ -n "$DOMAIN" ] || DOMAIN=$(echo "$ADDRESS" | tr . -).sslip.io

say "Putting the programs in $KIT"
mkdir -p $KIT; new=$(mktemp -d $KIT/new.XXXXXX)
[ -n "$FROM" ] || FROM=$RELEASE
case $FROM in
  http*) curl --retry 5 -fL --progress-bar -o "$new/kit" "$FROM" || die "The kit can't be read from $FROM."
    curl --retry 5 -fsSL -o "$new/sum" "$FROM.sha256" && [ "$(cut -d' ' -f1 < "$new/sum")" = "$(sha256sum "$new/kit" | cut -d' ' -f1)" ] || die "The kit from $FROM isn't what it should be." ;;
  *) ln -s "$(readlink -f "$FROM")" "$new/kit" ;;
esac
mkdir "$new/all"; tar --zstd -xSf "$new/kit" -C "$new/all" --no-same-owner
# Each file takes the place of the old one at once. What runs keeps the one it began with.
(cd "$new/all" && find . -type d -exec mkdir -p $KIT/{} \; && find . -type f) | while read -r f; do mv -f "$new/all/$f" "$KIT/$f"; done
unlink "$new/kit"; [ ! -f "$new/sum" ] || unlink "$new/sum"; find "$new" -depth -type d -empty -delete
ln -sf $KIT/bloodhut-server /usr/local/bin/bloodhut-server

# The disks of sandboxes share what is the same in them. XFS can do that, and ext4 can't.
mkdir -p $DATA
shares() { : > "$1/.try" && cp --reflink=always "$1/.try" "$1/.try2" 2> /dev/null; r=$?; for f in .try .try2; do [ ! -f "$1/$f" ] || unlink "$1/$f"; done; return $r; }
if ! shares $DATA; then
  if [ -n "$DISK" ]; then
    [ -b "$DISK" ] || die "$DISK isn't a disk."
    if [ "$(blkid -o value -s LABEL "$DISK" 2> /dev/null)" != bloodhut ]; then
      [ -z "$(wipefs -n "$DISK" 2> /dev/null)" ] && [ "$(lsblk -n "$DISK" | wc -l)" = 1 ] || die "$DISK isn't empty. Nothing was changed on it. Clear it yourself if nobody needs it: wipefs -a $DISK"
      say "Formatting $DISK"; mkfs.xfs -q -L bloodhut -m reflink=1 "$DISK"
    fi
    grep -q "^LABEL=bloodhut " /etc/fstab || echo "LABEL=bloodhut $DATA xfs noatime,nofail 0 2" >> /etc/fstab
  else
    file=/var/lib/bloodhut.disk
    if [ ! -f $file ]; then
      free=$(df -BG --output=avail /var/lib | tail -1 | tr -dc 0-9); [ -n "$SIZE" ] || SIZE=$((free - 20))
      [ "$SIZE" -ge 20 ] && [ "$SIZE" -lt "$free" ] || die "There are $free GB free. Sandboxes need at least 20 GB, and the server itself needs some as well."
      say "Making a disk of $SIZE GB for the sandboxes, in $file"
      truncate -s "${SIZE}G" $file.new; chmod 600 $file.new; mkfs.xfs -q -L bloodhut -m reflink=1 $file.new; mv $file.new $file
    fi
    grep -q "^$file " /etc/fstab || echo "$file $DATA xfs loop,noatime,nofail 0 0" >> /etc/fstab
  fi
  systemctl daemon-reload; mountpoint -q $DATA || mount $DATA
  shares $DATA || die "$DATA can't share what is the same in two files. It has to be on XFS or Btrfs."
fi

say "Starting the server"
mkdir -p $CONF/certificates
OPTIONS="--data $DATA --kit $KIT --domain $DOMAIN --address $ADDRESS"
[ $WITH_FRONT = no ] || OPTIONS="$OPTIONS --dns $HERE"
[ -z "$MEMORY" ] || OPTIONS="$OPTIONS --memory $MEMORY"
[ -z "$REGION" ] || OPTIONS="$OPTIONS --region $REGION"
cat > $CONF/server.conf.new <<END
# What was chosen when this was installed. Run $KIT/install.sh again to change something.
OPTIONS="$OPTIONS"
DOMAIN="$DOMAIN"
ADDRESS="$ADDRESS"
DISK="$DISK"
SIZE="$SIZE"
MEMORY="$MEMORY"
REGION="$REGION"
EMAIL="$EMAIL"
ACME="$ACME"
WITH_FRONT="$WITH_FRONT"
END
mv $CONF/server.conf.new $CONF/server.conf
# Many machines, many connections.
cat > /etc/sysctl.d/80-bloodhut.conf <<END
net.ipv4.ip_forward = 1
net.ipv4.neigh.default.gc_thresh1 = 4096
net.ipv4.neigh.default.gc_thresh2 = 16384
net.ipv4.neigh.default.gc_thresh3 = 32768
net.core.somaxconn = 8192
net.core.rmem_max = 7500000
net.core.wmem_max = 7500000
fs.inotify.max_user_instances = 8192
kernel.pid_max = 4194304
END
sysctl -q -p /etc/sysctl.d/80-bloodhut.conf 2> /dev/null || true
cat > /etc/systemd/system/bloodhut.service <<END
[Unit]
Description=Bloodhut, a home for sandboxes
After=network-online.target nftables.service
Wants=network-online.target
RequiresMountsFor=$DATA
# However often it ends: it begins again. Otherwise systemd gives up after five times.
StartLimitIntervalSec=0

[Service]
EnvironmentFile=$CONF/server.conf
Environment=BLOOD_THREADS=254
ExecStart=$KIT/bloodhut-server serve \$OPTIONS
# What is going on gets a moment to end, and nobody new comes in meanwhile. The front waits for the next one.
ExecStop=-$KIT/bloodhut-server finish --data $DATA
TimeoutStopSec=90
Restart=always
RestartSec=1
# The machines live on while this is started again.
KillMode=process
LimitNOFILE=1048576
TasksMax=infinity
OOMScoreAdjust=-900

[Install]
WantedBy=multi-user.target
END
# When this whole server stops, everybody sleeps first, with everything in their memory. They wake up when it is back.
cat > /etc/systemd/system/bloodhut-rest.service <<END
[Unit]
Description=Lets all sandboxes sleep while this server starts again
After=bloodhut.service
RequiresMountsFor=$DATA

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/true
ExecStop=$KIT/bloodhut-server rest --data $DATA
TimeoutStopSec=300

[Install]
WantedBy=multi-user.target
END
if [ $WITH_FRONT = yes ]; then
  getent passwd $FRONT > /dev/null || useradd --system --user-group --home-dir /var/lib/$FRONT --shell /usr/sbin/nologin $FRONT
  chgrp $FRONT $CONF/certificates; chmod 750 $CONF/certificates
  # Something has to be there until the first real one comes.
  [ -n "$(ls $CONF/certificates)" ] || { openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN=nothing.invalid -addext subjectAltName=DNS:nothing.invalid \
    -keyout $CONF/certificates/key -out $CONF/certificates/cert 2> /dev/null; (cd $CONF/certificates && cat cert key > nothing.pem && unlink cert && unlink key && chgrp $FRONT nothing.pem && chmod 640 nothing.pem); }
  [ -f $CONF/Caddyfile ] && ! grep -q '^# The installer writes this' $CONF/Caddyfile || cat > $CONF/Caddyfile <<END
# The installer writes this. Take away this line to keep your own changes.
{
	admin unix//run/$FRONT/admin.sock
	auto_https disable_redirects
	skip_install_trust
}
http:// {
	redir https://{host}{uri} 308
}
https:// {
	tls {
		load $CONF/certificates
	}
	reverse_proxy 127.0.0.1:7474 {
		flush_interval -1
		# Nobody notices when the server starts again, or when a certificate is new.
		lb_try_duration 10s
		lb_try_interval 50ms
		stream_close_delay 24h
	}
}
END
  cat > /etc/systemd/system/$FRONT.service <<END
[Unit]
Description=The front door of Bloodhut, with HTTPS
After=network-online.target bloodhut.service
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
User=$FRONT
Group=$FRONT
RuntimeDirectory=$FRONT
RuntimeDirectoryMode=0700
StateDirectory=$FRONT
Environment=HOME=/var/lib/$FRONT
ExecStart=$KIT/caddy run --config $CONF/Caddyfile
ExecReload=$KIT/caddy reload --config $CONF/Caddyfile --address unix//run/$FRONT/admin.sock --force
Restart=always
RestartSec=1
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=full
ProtectHome=yes
PrivateTmp=yes
LimitNOFILE=1048576

[Install]
WantedBy=multi-user.target
END
elif [ -f /etc/systemd/system/$FRONT.service ]; then
  # Its ports are for somebody else now.
  systemctl disable -q --now $FRONT 2> /dev/null || true
fi
if command -v ufw > /dev/null && ufw status 2> /dev/null | grep -q '^Status: active'; then
  for p in 53 80/tcp 443 24000:24999/tcp; do ufw allow "$p" > /dev/null; done
  ufw route allow from 10.213.0.0/16 > /dev/null
fi
systemctl daemon-reload; systemctl enable -q bloodhut; systemctl restart bloodhut
i=0; until curl -fs http://127.0.0.1:7474/health > /dev/null; do i=$((i+1)); [ $i -lt 150 ] || { journalctl -u bloodhut -n 20 --no-pager -o cat; die "The server doesn't start."; }; sleep 0.2; done
systemctl enable -q --now bloodhut-rest
if [ $WITH_FRONT = yes ]; then
  # Connections stay open, unless the program itself is another one now.
  mark=$(cat $KIT/caddy /etc/systemd/system/$FRONT.service | sha256sum); systemctl enable -q $FRONT
  if systemctl is-active -q $FRONT && [ "$(cat $CONF/front 2> /dev/null)" = "$mark" ]; then systemctl reload $FRONT; else systemctl restart $FRONT; fi
  echo "$mark" > $CONF/front
  i=0; until ss -Hltn 'sport = :443' | grep -q .; do i=$((i+1)); [ $i -lt 100 ] || { journalctl -u $FRONT -n 20 --no-pager -o cat; die "Port 443 doesn't open. Another program may have it."; }; sleep 0.1; done
fi

key=''
if ! bloodhut-server key list --data $DATA | grep -q '"id"'; then key=$(bloodhut-server key new first --data $DATA); fi

# What the world says about a name.
ask() { curl -fsS --max-time 10 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$1&type=$2" 2> /dev/null | grep -o '"data":"[^}]*' | cut -d'"' -f4- | tr -d '\\"'; }
ready=yes
if [ $WITH_FRONT = yes ] && ! [ -f "$CONF/certificates/$DOMAIN.pem" ]; then
  say "Getting a certificate for $DOMAIN and everything below it"
  word=check-$(date +%s)
  CERTBOT_DOMAIN=$DOMAIN CERTBOT_VALIDATION=$word bloodhut-server proof add --data $DATA > /dev/null
  missing=''
  for n in "$DOMAIN" "any.$DOMAIN"; do [ -n "$ACME" ] || ask "$n" A | grep -qxF "$ADDRESS" || missing=yes; done
  [ -n "$ACME" ] || ask "_acme-challenge.$DOMAIN" TXT | grep -qF "$word" || missing=yes
  CERTBOT_DOMAIN=$DOMAIN CERTBOT_VALIDATION=$word bloodhut-server proof drop --data $DATA > /dev/null
  # Something small can go wrong once.
  if [ -z "$missing" ] && { $KIT/certificate > $LOG/certificate 2>&1 || { sleep 5; $KIT/certificate >> $LOG/certificate 2>&1; }; }; then :; else ready=no; fi
fi

for t in $TEMPLATES; do
  if curl -fs http://127.0.0.1:7474/admin/templates/"$t" -H "X-Admin: $(tr -d '"' < $DATA/state/marks/admin.json)" > /dev/null; then continue; fi
  say "Making the template $t"
  case $t in
    boat-ubuntu) bloodhut-server template add boat-ubuntu $KIT/images/boat --data $DATA > $LOG/template 2>&1 || { tail -5 $LOG/template; echo "Later: bloodhut-server template add boat-ubuntu $KIT/images/boat"; } ;;
    *) bloodhut-server template add "$t" --data $DATA > $LOG/template 2>&1 || { tail -5 $LOG/template; echo "Later: bloodhut-server template add $t"; } ;;
  esac
done

echo
if [ $ready = no ]; then
  say "Almost there. $DOMAIN doesn't lead here yet."
  case $DOMAIN in *.sslip.io) ;; *) cat <<END
Make these three records where the DNS of this domain is:

  $DOMAIN                   A    $ADDRESS
  *.$DOMAIN                 A    $ADDRESS
  _acme-challenge.$DOMAIN   NS   $DOMAIN

END
  esac
  cat <<END
Let the outside reach the ports 53 (TCP and UDP), 80, 443 and 24000 to 24999 of this server. Many providers have a firewall of their own
in front. Then run this again:

  $KIT/install.sh
END
  [ ! -s $LOG/certificate ] || { echo; echo "What Let's Encrypt said is in $LOG/certificate"; }
else
  say "Ready"
  if [ $WITH_FRONT = yes ]; then echo "Bloodhut's own API is at https://$DOMAIN, the one of Agent37 at https://api.$DOMAIN/v1, and the one of boat.dev at https://api.$DOMAIN/api/v1."
  else echo "Bloodhut's own API is at http://127.0.0.1:7474, the one of Agent37 at http://127.0.0.1:7474/v1, and the one of boat.dev at http://127.0.0.1:7474/api/v1. Put your own program in front."; fi
fi
[ -z "$key" ] || { echo; echo "Your first key. It is only shown now:"; echo "$key" | tr ',' '\n' | sed -n 's/.*"hut_key":"\([^"]*\)".*/  for Bloodhut'"'"'s own API   \1/p; s/.*"key":"\([^"]*\)".*/  for Agent37'"'"'s API        \1/p; s/.*"boat_key":"\([^"]*\)".*/  for boat.dev'"'"'s API       \1/p'
  echo; echo "On your own computer:"; echo "  npm install -g https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut.tgz"
  echo "  bloodhut login $([ $WITH_FRONT = yes ] && echo "$DOMAIN" || echo ADDRESS) $(echo "$key" | sed 's/.*"hut_key":"\([^"]*\)".*/\1/')"; echo '  bloodhut run "uname -a"'; }
echo; echo "More keys: bloodhut-server key new NAME. More templates: bloodhut-server template add agent37-hermes. All choices: bloodhut-server --help."
[ $ready = yes ] || exit 1
exit 0
}
