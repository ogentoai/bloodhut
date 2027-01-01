# What a sandbox of boat begins with: Ubuntu 24.04 with systemd, Docker, and a user called `user` who may do everything. Add what you
# like, build it with the server under the name boat-ubuntu, and every new sandbox has it.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -q && apt-get install -y -q --no-install-recommends \
      systemd systemd-sysv systemd-resolved- dbus dbus-user-session libpam-systemd sudo locales tzdata ca-certificates gnupg \
      bash-completion build-essential cmake cron curl dnsutils file git git-lfs htop iproute2 iptables iputils-ping jq less lsof man-db nano \
      net-tools openssh-client pkg-config procps psmisc python3 python3-dev python3-pip python3-venv ripgrep rsync socat sqlite3 strace \
      tmux tree unzip vim-tiny wget xz-utils zip zstd \
 && locale-gen en_US.UTF-8 \
 && install -m 755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/github.gpg \
 && chmod a+r /etc/apt/keyrings/* \
 && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list \
 && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/github.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github.list \
 && apt-get update -q && apt-get install -y -q --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin gh \
 && apt-get clean && find /var/lib/apt/lists -type f -delete
# Node.js and uv, for everybody.
RUN V=$(curl -fsSL https://nodejs.org/dist/index.tab | awk '$1 ~ /^v24\./ {print $1; exit}') \
 && curl -fsSL "https://nodejs.org/dist/$V/node-$V-linux-x64.tar.xz" | tar xJ -C /usr/local --strip-components=1 --exclude='*.md' --exclude=LICENSE \
 && curl -fsSL https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
# The user. The one that Ubuntu brings along would have the same number.
RUN (userdel -r ubuntu 2> /dev/null || true) \
 && useradd -m -u 1000 -s /bin/bash -G sudo,docker -p '*' user \
 && echo 'user ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/user && chmod 440 /etc/sudoers.d/user \
 && echo 'export PATH="$HOME/.local/bin:$PATH"' > /etc/profile.d/local-bin.sh
# A machine has its own clock, network, log and disks already, so what would only wait for those doesn't run.
RUN systemctl mask getty@.service console-getty.service systemd-networkd-wait-online.service systemd-timesyncd.service systemd-udevd.service \
      systemd-udev-trigger.service systemd-modules-load.service systemd-firstboot.service systemd-machine-id-commit.service apt-daily.timer apt-daily-upgrade.timer \
      motd-news.timer e2scrub_all.timer e2scrub_reap.service fstrim.timer systemd-remount-fs.service systemd-hostnamed.service > /dev/null 2>&1 || true; \
    systemctl enable docker.service containerd.service cron.service > /dev/null 2>&1; systemctl set-default multi-user.target > /dev/null 2>&1; \
    mkdir -p /etc/systemd/journald.conf.d && printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/size.conf; : > /etc/machine-id
ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8
STOPSIGNAL SIGRTMIN+3
WORKDIR /home/user
CMD ["/sbin/init"]
