# Bloodhut on a server of your own

One rented server becomes a home for sandboxes. Each sandbox is a virtual machine of its own, and the server speaks the APIs of [Agent37](https://www.agent37.com/docs/agents-api/overview.md) and of [boat.dev](https://docs.boat.dev). What works with one of those works here with another address: their command line tools, their libraries, and your own code. Neither of the two has anything to do with Bloodhut.

> **Nobody outside has reviewed the security of this yet.** The walls around a sandbox are Firecracker's, which Amazon uses for Lambda. What stands in front of them is new. Read [Who can do what](#who-can-do-what) before you let strangers in.

## What you need

- **A server with x86-64 and `/dev/kvm`.** A real machine (Hetzner's AX and EX, OVH, Latitude and the like), or a virtual one that lets others run in it (Vultr's VX1, Amazon's C8i, M8i and R8i, Google's and Azure's with nested virtualization on). Hetzner's *cloud* servers can't do this.
- **Debian 12 or newer, or Ubuntu 22.04 or newer**, and nothing else of importance on it.
- **Open ports:** 80 and 443, 53 (TCP and UDP, for certificates), and 24000 to 24999 if you use boat's SSH.
- **A domain, if you like.** Without one the server uses `<its address>.sslip.io`, and you can start at once.

A sandbox that does nothing takes some 60 to 100 MB of memory, and next to nothing while it sleeps. Its disk only takes what it wrote.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/ogentoai/bloodhut/main/server/install/install.sh | sudo sh -s -- --domain boxes.example.com
```

It takes two to four minutes, and prints your first key at the end. With a domain, make these three records first:

| Name | Type | Value |
|---|---|---|
| `boxes.example.com` | A | the address of the server |
| `*.boxes.example.com` | A | the address of the server |
| `_acme-challenge.boxes.example.com` | NS | `boxes.example.com` |

The third one lets the server prove by itself that the names are yours, so it gets one certificate for all of them from Let's Encrypt and keeps it fresh. No key of your DNS provider is needed.

`sh install.sh --help` has every option. The ones that matter:

- `--disk /dev/nvme1n1` gives the sandboxes a disk of their own. Without it they get a large file on the disk that is there. At Hetzner you can also make the partition while you install Linux: `PART /var/lib/bloodhut xfs all`.
- `--memory 120` is how many GB all sandboxes that are awake may have together. You may say more than there is, as long as they don't all use it at once.
- `--no-front` leaves out HTTPS and certificates, for when something of yours already stands in front of `127.0.0.1:7474`. `--front` brings them back.

Run it again at any time, to change an option or to get a newer version. Sandboxes go on meanwhile.

## Use it

**With Agent37's tools**

```sh
export AGENT37_API_URL=https://api.boxes.example.com AGENT37_PROXY_DOMAIN=boxes.example.com AGENT37_API_KEY=sk_live_…
npx agent37 templates build . --name my-agent
npx agent37 ssh ab12cd34ef
```

In their one-file libraries for Node.js and Python, and in code of your own, put `https://api.boxes.example.com` where `https://api.agent37.com` and `https://sandbox.agent37.app` are. A sandbox is at `https://ab12cd34ef.boxes.example.com`, and its port 3000 at `https://ab12cd34ef-3000.boxes.example.com`.

```sh
curl -X POST https://api.boxes.example.com/v1/instances -H "Authorization: Bearer $AGENT37_API_KEY"
```

**With boat's tools**

```sh
export BOAT_API_URL=https://api.boxes.example.com
boat login --key-stdin <<< "boat_…"
boat new && boat exec current "uname -a"
```

```js
import { Configuration, Sandbox } from "@boatdev/sdk";
const config = new Configuration({ accessToken: "boat_…", basePath: "https://api.boxes.example.com/api/v1" });
```

**Keys.** `bloodhut-server key new NAME` makes one, in the form that each of the two services uses. `bloodhut-server key new NAME WORKSPACE` makes one for another workspace, which sees nothing of the first.

## Templates

`agent37-base` is there from the start, and `boat-ubuntu` for boat. Agent37 publishes the images of its own templates under the MIT licence, and the server knows them by name:

```sh
bloodhut-server template add agent37-hermes      # also -openclaw, -claude-code, -codex, -grok, -opencode, -pi, -n8n and -ubuntu
bloodhut-server template add tools python:3.13   # any image, for everybody on this server
bloodhut-server template add tools ./folder      # or a folder with a Dockerfile
```

Everybody makes templates of their own through the API, from a Dockerfile or from an image. `images/boat/Dockerfile` is what a sandbox of boat begins with. Change it as you like, and add it again under the name `boat-ubuntu`.

## Day to day

| | |
|---|---|
| What is going on | `bloodhut-server status`, `journalctl -u bloodhut -f` |
| A newer version | run `install.sh` again. What is going on gets a moment to end, visitors wait for about a second, and sandboxes don't notice |
| Restart the whole server | `reboot`. Every sandbox goes to sleep first, with its memory, and goes on afterwards |
| After a power cut | what ran begins again from its disk, and what slept wakes up. The server itself forgets nothing that it has said yes to |
| Something is left over | a disk that belongs to nobody the server knows is never thrown away at once. It is in `/var/lib/bloodhut/lost` for two weeks, and the log says so |
| What to back up | `/var/lib/bloodhut`, and `/etc/bloodhut`. Every night each sandbox of Agent37's kind gets a copy of its data, on the same disk |
| The disk gets full | nothing new begins when little is left. `bloodhut-server template drop NAME` and deleting sandboxes make room |
| Take it all away | `systemctl disable --now bloodhut-rest bloodhut bloodhut-front`, unmount `/var/lib/bloodhut`, and delete it with `/opt/bloodhut` and `/etc/bloodhut` |

## What is the same, and what isn't

**Agent37.** Everything about instances: making them, all sizes, exec, logs and figures, sleeping and waking by themselves, stop, restart, resize while it runs, fork with memory, snapshots, backups, update, public ports, signed links, SSH, network lists, proxies, keys that the sandbox never sees, crons, events. Also templates and builds, saved keys, webhooks, domains of your own, and usage. Different:

- Every instance is a virtual machine, whatever `type` you ask for, and there is one region. Any whole number of processors and GB is fine.
- No services of Agent37's own: no managed model, no integrations, no search. An agent needs keys of its own. `agent37 cron` *inside* a sandbox needs them too, so make crons from outside.
- Money is not counted. `billing` says what the server has, and there are no limits but its memory and its disk.
- People don't get invited. Make them a key.

**boat.** Sandboxes, commands in all three ways, files, ports, networks, environments with versions and secrets, snapshots with and without a name, forks, SSH, webhooks, scoped keys, history, labels, limits, usage. Different:

- No coding agents behind `boat prompt`, no desktop and browser streams, no terminal in the browser, no CI, no organizations, no AI proxy. Those answer `501 not_supported`.
- Snapshots stay on this server. They can't be shared with other accounts, listed file by file, or downloaded.
- SSH goes to a port of this server, and a sandbox has no address of its own in the world.

Bloodhut's own API (`/huts`), with huts that are simulated until they need Linux, is only in the version for the Mac.

## Who can do what

- **A sandbox** is a Firecracker machine with a kernel of its own. The process of that machine runs as a user without rights, in a jail, with limits on memory and processor, in a network of its own. It can't reach this server, other sandboxes, or private addresses. The server believes nothing that comes out of one: it never mounts their disks and never follows their links.
- **A key** is good for one workspace, and for everything in it. Keys can be taken back with `bloodhut-server key drop ID`.
- **The owner** is root on the server, and can read everything on it. What a sandbox sends to the world comes from this server's address, so you are the one who hears about it.
- **Fair shares.** Every sandbox gets its processors and its memory, and not more. The disk and the network are shared, and nobody is held back there.
- If people you don't know run things here, also turn off [hyperthreading](https://github.com/firecracker-microvm/firecracker/blob/main/docs/prod-host-setup.md) and keep Linux up to date, as Firecracker advises.

## How fast

On a virtual machine with eight processors that itself runs in another one, which is the slowest way to do this, asked over HTTP on the same computer:

| | half of them within | 95% within |
|---|---:|---:|
| a new sandbox, with its program running | 152 ms | 191 ms |
| a command | 4 ms | 11 ms |
| go to sleep, with its memory | 107 ms | 150 ms |
| wake up, and a command | 84 ms | 101 ms |
| 48 new sandboxes, 16 at a time | 1.1 s | 1.6 s |
| a page of a sandbox | 1.2 ms | 2.5 ms |
| a page of a sandbox, for 100 visitors at once | 70 ms | 110 ms |

It stays like that with 400 sandboxes on the server that are stopped or asleep. `tests/quick.py`, `tests/many.py` and `tests/lots.py` measure this on your server.

## Build it yourself

`pack.sh FOLDER` makes the kit that the installer puts on a server: the kernel, the tools, the builder and our two programs from their sources, and Firecracker and Caddy as they are published. It wants a Debian or Ubuntu with [Blood](https://github.com/anomalyco/blood) 0.0.28. Give the result to the installer with `--kit FILE`. If you hand it out, `sources.py FOLDER` gathers the sources that have to go with it.

The tests run against a server. [DESIGN.md](DESIGN.md) says how it works inside.

| | |
|---|---|
| `tests/all.py`, `tests/boat.py` | ask everything of both APIs |
| `tests/cli.sh`, `tests/boat-cli.sh`, `tests/boat-sdk.*`, `tests/agent37-libs.sh` | use the tools of both services as they are |
| `tests/odd.py` | sends what nobody expects, everywhere where something can be sent |
| `tests/breaks.py` | ends the server in the middle of everything, hands over to a newer one, and cuts the power. Only for a server that nobody uses |
| `tests/install.sh`, `tests/update.sh` | install on a fresh Linux, and bring a newer version |
| `tests/quick.py`, `tests/many.py`, `tests/lots.py` | measure how long things take, also with many at once and with hundreds of sandboxes |
