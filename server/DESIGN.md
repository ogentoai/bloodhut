# Bloodhut on a rented server

One server with KVM becomes a home for sandboxes. It speaks Agent37's API, boat's API and Bloodhut's own, so programs that
know those need another address and nothing else.

## Parts

| Part | Where | What it does |
|---|---|---|
| `bloodhut-server` | `server/host` (Blood) | The only program that the outside talks to: APIs, addresses of ports, sleep and wake, templates, backups, webhooks |
| `hut-agent` | `server/guest` (Blood, static) | The first program in every machine. Mounts the disks, starts the image's program, runs commands, opens ports |
| Firecracker 1.19 and its jailer | downloaded | One machine, one process, one user of its own, in a jail |
| kernel | `server/kernel` | Linux 6.18 with everything built in |
| tools | `server/tools` | A small read-only disk that every machine sees: sshd, busybox, resize2fs |
| builder | `server/builder` | A machine with Docker that turns a Dockerfile or an image from a registry into a disk |
| Caddy | downloaded | HTTPS in front |

Firecracker instead of Mitosis on servers: it is audited, has seccomp filters and a jailer, and runs AWS Lambda. Mitosis says
about itself that it isn't ready for code you don't trust. Both speak the same API, so this can change later.

## A machine

Three drives: `vda` the tools (read-only, shared), `vdb` the system (a copy of the template's disk), `vdc` the data (mounted at
`mount_path`; what an `update` keeps). Files on XFS with shared blocks, so a copy of any disk takes a millisecond.

**Seeds.** A machine is booted once per size, with only the agent in it and no disk mounted, and saved with its memory. Every
start loads that seed, puts the sandbox's own disks behind `vdb` and `vdc`, and tells the agent `go`. So create, start and
restart all take the same few milliseconds, for any template.

**Inside.** The agent stays in the first memory file system and keeps its own view of the processes. The image's program runs in
new pid, mount and cgroup namespaces, so it is number 1 there (systemd works) and can't see or stop the agent. Commands join
those namespaces. The program starts again when it ends, slower each time.

**Talking.** Over vsock, port 1024, one connection for each thing. A frame is four bytes of length, one of kind, and the body.
The first frame is the question. Ports of a sandbox are reached this way too (`dial`), so a service on `localhost` works and
no network policy can lock its owner out.

**Network.** One network namespace per machine, made before it is needed. Inside all machines have the same address
(172.30.0.2), so a copy with its memory just works. Everything leaves through two translations. Private addresses, this server
and other machines can't be reached. What needs names, keys or another proxy goes through `bloodhut-server egress`, one small
process in that machine's namespace.

**Sleep.** Pause, save the memory over a copy of the file it was loaded from (only pages that are in memory are written), end
the process. Waking loads it again. The disks stay where they are.

## What is kept, and where

Everything is under `--data` (`/var/lib/bloodhut`), on one XFS file system: `state/` one JSON file per thing, written whole and
renamed; `disks/ID/`; `templates/`; `backups/ID/`; `seeds/`; `jail/`. The server keeps all state in memory too, and reads the
files at the start. Machines are processes of their own: when the server stops or crashes they go on, and it finds them again.

## Answers

Agent37's texts were asked from the real thing on 1 January 2027 (`tests/agent37-answers.txt`). Boat's shapes come from its
OpenAPI file. The judges are their own clients: `agent37` on npm, the one-file SDKs, `boat-sdk`, `@boatdev/sdk`.
