# How the server works

One server with KVM becomes a home for sandboxes. It has a small API of its own, the same as on a Mac (`huts.blood`), and speaks Agent37's
(`a37.blood`) and boat's (`boat*.blood`), so programs that know those need another address and nothing else.

## Parts

| Part | Where | What it does |
|---|---|---|
| `bloodhut-server` | `host` (Blood, static) | The only program that the outside talks to: the three APIs, the addresses of ports, sleep and wake, templates, backups, webhooks, crons, names |
| the agent | `guest` (Blood, static) | The first program in every machine. Mounts the disks, starts the image's program, runs commands, opens ports |
| Firecracker and its jailer | downloaded | One machine, one process, one user of its own, in a jail |
| the kernel | `kernel` | Linux 6.18 with everything built in, and one small change for copies (below) |
| the tools | `tools` | A small read-only disk that every machine sees: an SSH server, busybox, certificates |
| the builder | `builder` | A machine with Docker that turns a Dockerfile or an image into a disk |
| Caddy | downloaded | HTTPS in front, and the program that adds keys on the way out |
| stunnel, certbot | from the distribution | TLS with a proxy that wants it, and certificates |

Firecracker and not Mitosis: it has filters for system calls and a jailer. Both speak the same API, so this can change later. What else a
server can be set to, like turning hyperthreading off, is in [its own guide](https://github.com/firecracker-microvm/firecracker/blob/main/docs/prod-host-setup.md).

## A machine

Three drives: `vda` the tools (read-only, shared), `vdb` the system (a copy of the template's disk), `vdc` the data (mounted at
`mount_path`; what an `update` keeps). Sandboxes of boat have everything on `vdb`. The disks are files on XFS that share their blocks, so
a copy of any disk takes a millisecond.

**Seeds.** A machine is booted once per size, with only the agent in it and no disk mounted, and saved with its memory. Every start loads
that seed, puts the sandbox's own disks behind `vdb` and `vdc`, and tells the agent `go`. So create, start and restart take the same
time for any template.

**Inside.** The agent stays in the first memory file system and keeps its own view of the processes. The image's program runs in new
pid, mount and cgroup namespaces, and can't see or stop the agent. Number 1 there is a small program of ours that passes signals on and
buries the dead, unless the image brings one that has to be first (systemd, s6, tini). Commands join those namespaces. The program
starts again when it ends, slower each time.

**Talking.** Over vsock, one connection for each thing. A frame is four bytes of length, one of kind, and the body. The first frame is the
question. Ports of a sandbox are reached this way too, so a service on `localhost` works and no network policy can lock its owner out.
What a program says on a port goes in frames as well, and a last one says that this was all: vsock can't be closed one way only, and many
small servers end their answer by hanging up.

**Network.** One network namespace per machine, made before it is needed. Inside, all machines have the same address (172.30.0.2), so a
copy with its memory just works. Everything leaves through two translations. Private addresses, this server and other machines can't be
reached. What needs names, keys or a proxy goes through the gate: `bloodhut-server gate`, one small process in that machine's namespace
with a user of its own. It answers questions for names, reads where a connection wants to go from its first bytes, and lets it through or
not. Sites with a rule go to a Caddy beside it, which opens the connection with a certificate of ours, adds the key, and closes it again
on the other side.

**Sleep.** First the machine writes down what it still has for its disks. Then it stands still, and its memory is written over a copy of
what was saved the time before, so only what changed is written. Then the process ends. Waking loads it again. A moment later everything is
written through to the disk, and only then the memory counts after a power cut. Memory belongs to its disks: from the moment a machine goes
on, what was saved is no longer used. If saving was interrupted, nobody knows what changed, and the next time everything is written. A
sandbox that slept with an older kernel or Firecracker wakes up with that one.

**Copies.** A machine that is copied with its memory stands still for a moment and goes on. Firecracker tells it that all its connections are
gone, which is only so for the copy. Our change in the kernel (`kernel/copies.patch`) looks at the number that Firecracker gives every
copy, and only the copy lets go. So commands and visitors of the original don't notice.

**A disk grows while it is in use.** The file gets larger, Firecracker tells the machine, and the file system follows with the call that
`resize2fs` uses. This server never looks into a disk of a sandbox.

## A build

The builder is a machine like any other, with 80 GB for Docker. It gets the context, builds, and writes the layers of the image into a file
system. Only that one file comes back, and only if it is a file. What another build of the same workspace can use again, which is the cache of
Docker and nothing else, is kept as a disk. Passwords and secrets are in the machine for as long as the build takes.

## What is kept, and where

Everything is under `--data` (`/var/lib/bloodhut`): `state/` has one JSON file per thing, written whole, brought to the disk and then
renamed; then `disks/ID/`, `templates/`, `backups/ID/`, `seeds/`, `kit/`, `jail/`, `logs/`, `usage/`, `lost/`. The server has all state in
memory too, and reads the files when it starts. Machines are processes of their own: when the server stops or crashes they go on, and it
finds them again.

**When it ends in the middle of something.** Every deed writes down where it is before it goes on. The next start finishes each of them, or
puts it back, and holds the sandbox until that is done (`care.blood`, `mend`). Two machines never have the same disks: a new one only begins
when Linux says that the one before is gone. What makes no sense is set aside and never deleted at once: a file of state that can't be read
keeps its place with `.unread` behind it, and disks of somebody unknown go to `lost/` for two weeks. `tests/breaks.py` tries all of this.

**When a newer one takes over**, `bloodhut-server finish` closes the door, lets what is going on end, and then the next one begins. Caddy
waits for it, so nobody hears a no.

Before the whole server stops, `bloodhut-rest.service` lets everybody sleep, and they wake up when it is back.

**What others send.** Blood ends a program when a number doesn't fit or a text is cut in the middle of a letter, and here that would be the
server. So everything from outside is counted and cut with `amount` and `piece` (`words.blood`), also what a machine says about itself.
`tests/odd.py` sends some twenty thousand things that nobody expects.

## Many at once

Blood's threads are as many as `BLOOD_THREADS` says. Each of the first two dozen has work of its own: moving bytes (two, for all
connections together), networks, sleep and goodbyes, logs and figures, webhooks, builds, SSH, names, certificates. The other 200 each
help one visitor at a time. A connection to a port of a sandbox takes none of them once it stands. At most 32 help visitors of the same
sandbox into it, and who comes after that waits in a line without one. So a page can ask for hundreds of things at once, and a sandbox that
answers nobody keeps only its own visitors waiting.

## The judges

Agent37's answers were asked from the real thing in January 2027, and boat's are checked against its OpenAPI file. Above all, the tools of
both services are run against this server as they are: `agent37` on npm, the one-file libraries, `langchain-agent37`, `boat`, `@boatdev/sdk` and
`boat-sdk`.
