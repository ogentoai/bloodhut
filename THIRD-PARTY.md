# Work of others

| What | Where | Licence |
|---|---|---|
| bloodkit 1.2.0 at `02c6b14`, changed | `vendor/bloodkit` | MIT, © 2026 İlyas Akın, see `vendor/bloodkit/LICENSE` |
| Mitosis at `7cfd9c3` | downloaded by `vm/setup.sh` into `vm/out` | MIT, with its own `THIRD_PARTY.md` |
| Gabarito, the typeface | `web`, `docs` and `film`, and inside the program | SIL Open Font License 1.1, see `web/OFL.txt` |
| Linux kernel and first files, from Alpine Linux | downloaded by `vm/setup.sh` | GPL-2.0 and others |
| Debian 12, Node.js | downloaded by `vm/setup.sh` | many, see `/usr/share/doc` in a hut |

For the server (`server`), nothing of this is in the repository either. `server/pack.sh` downloads or builds it and puts it in the kit:

| What | How | Licence |
|---|---|---|
| Firecracker and its jailer 1.19.0 | as published | Apache-2.0 |
| Caddy 2.11.9 | as published | Apache-2.0 |
| Linux 6.18 | built by `server/kernel/build.sh` from kernel.org, with the change in `server/kernel/copies.patch`; its settings are in `server/kernel/hut.config` | GPL-2.0 |
| OpenSSH 10.7 | built by `server/tools/build.sh` from openbsd.org, unchanged | BSD |
| busybox, certificates, musl | from Alpine Linux | GPL-2.0, MPL-2.0, MIT |
| Docker, git, e2fsprogs and what they need | from Alpine Linux, in the disk of the builder | Apache-2.0, GPL-2.0 and others |

The images of Agent37's templates are downloaded from ghcr.io/agent37-platform when somebody asks for one. They are MIT, and what is in them has licences of its own.

The kernel, Debian and Node are not in this repository. Whoever hands out a finished disk or kit also has to offer the sources that go with it. For the kit, `server/sources.py` gathers them, and every release has them next to it in `bloodhut-server-sources.tar`.
