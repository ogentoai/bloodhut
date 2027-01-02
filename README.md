# <img align="absmiddle" width="38" alt="" src="docs/icon.svg"> Bloodhut

Sandboxes for agents, in [Blood](https://github.com/anomalyco/blood). A hut starts as a **simulated** shell that takes 12 KB and answers in 0.1 ms. When a command needs more than that, the hut becomes **real Linux**: a virtual machine with Debian, Python, Node, git, gcc and Docker, with the same files, in the same folder. The agent doesn't have to choose, and doesn't notice.

[![Watch it in 28 seconds, with sound](docs/film.jpg)](https://ogentoai.github.io/bloodhut/)

> **This is a first version, for Macs with Apple silicon.** Nobody has reviewed its security, so don't let strangers in.
>
> **For a server there is another one:** [`server`](server/README.md) turns a rented machine into a home for the same huts, which also speaks the APIs of Agent37 and boat.dev. The [command line tool and the libraries](#use-it) work with both.

## Try it

```sh
git clone https://github.com/ogentoai/bloodhut && cd bloodhut
vm/setup.sh      # once, about four minutes: a kernel, a Debian disk and the machine monitor
./run.sh         # then open http://localhost:7474
```

You need [Blood](https://github.com/anomalyco/blood#get-started) 0.0.28 in `~/.blood`, LLVM 22 (`brew install llvm@22`), `ld.lld` (it comes with [Rust](https://rustup.rs), or `brew install lld`), the Xcode command line tools and 3 GB of disk.

```sh
curl localhost:7474/huts -d '{"cmd": "echo hello > a.txt; ls"}'                   # a new hut and its first command
curl localhost:7474/huts/ID/run -d '{"cmd": "python3 -c \"print(open(0).read())\" < a.txt"}'
curl localhost:7474/huts/ID/fork -d '{"count": 3}'                                # copies, with the programs that run in it
curl localhost:7474/huts/ID/sleep -X POST                                         # saves its memory and lets go of it
curl "localhost:7474/huts/ID/files?path=a.txt"                                    # PUT writes a file
curl localhost:7474/huts/ID -X DELETE
```

A new hut also takes `files`, `env`, `internet: false` and `only: "linux"`. A command takes `timeout_ms`, `cwd`, `env` and `stdin`. [Here is everything](sdk/API.md).

## Use it

From your terminal, from JavaScript and from Python. The same commands and the same code work with the Bloodhut on your Mac and with one on a server.

```sh
npm install -g https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut.tgz
bloodhut run 'echo hello from $(hostname)'
bloodhut login boxes.example.com KEY     # from now on the huts are on your server
```

```js
import { Bloodhut } from "bloodhut";     // npm install https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut.tgz
const hut = await new Bloodhut().create({ files: { "sum.py": "print(1 + 1)" } });
console.log((await hut.run("python3 sum.py")).out);
```

```python
from bloodhut import Bloodhut            # pip install https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut-python.tar.gz
with Bloodhut().create(files={"sum.py": "print(1 + 1)"}) as hut: print(hut.run("python3 sum.py").out)
```

More about them: [JavaScript and the terminal](sdk/js/README.md), [Python](sdk/python/README.md), [the API](sdk/API.md).

## The one rule

**The simulation says what Linux would say, or it says nothing.** It knows some sixty commands, and of each the options that were compared with Linux. Everything else it leaves: an unknown program or option, an error message, a date, a path outside `/work` and `/tmp`, `$RANDOM`, a very long list, a file that is read and written at the same time. What the script did until then is undone, and Linux does the whole script instead. That is always possible, because a simulated hut can't touch anything but its own files in memory.

`tests/same.py` checks this. It runs scripts in both worlds and compares what they say, how they end, and every file they leave.

## How fast

On an M1 Max, from asking until the first command has answered:

| | half of them within | 95% within |
|---|---:|---:|
| a simulated hut | 0.10 ms | 0.16 ms |
| real Linux, and a machine was waiting | 2.4 ms | 3.2 ms |
| real Linux, and the machine had to be made | 14 ms | 16 ms |
| a simulated hut with 20 files becomes Linux and runs Python | 17 ms | 19 ms |
| a sleeping hut wakes up, with its memory | 104 ms | 115 ms |
| a copy of a running hut, with a Python program of some 40 MB in it | 327 ms | 352 ms |
| 100 simulated huts at once | 6.2 ms | 11 ms |
| 100 real Linux huts at once | 202 ms | 252 ms |

After that a command takes 0.08 ms in the simulation. In Linux, bash takes 2.2 ms, Python some 10 ms and Node 18 ms.

Hosted sandboxes, measured over the internet by others: boat takes 1.1 s and Agent37 2.1 s ([aisandboxbench](https://aisandboxbench.com), read on 31 December 2026). With 100 at once it is 7.2 s and 4.2 s, and 0.04 s for the fastest, Kedge ([ComputeSDK](https://www.computesdk.com/benchmarks/sandboxes/burst-tti), 25 December 2026). Bloodhut has no internet in between here, so this is not a fair race yet.

`bench/speed.py` measures this over HTTP on the same computer, and `bench/memory.py` the memory. A hut takes 12 KB while it is simulated, 21 MB as Linux after one command, and nothing but disk while it sleeps.

## How it works

- **bloodhut** is the front door: the web server, and who lives where. A few machines are always waiting, so that a hut that needs one doesn't.
- **bloodhut-quick** runs eight times and holds the simulated huts. It may read its input and write its output. The compiler refuses the program if any part of it could open a file, a connection or a process. If it crashes or thinks for more than two seconds it is replaced, and its huts are built up again in Linux.
- **Mitosis** makes the machines. Linux boots once and is saved with Python and Node already read in. Every machine is a copy of that moment, and shares its memory until it writes to it.

## What it can't do yet

- **Servers.** What you read about here runs on a Mac. [On a server](server/README.md) every sandbox is real Linux from the start, and nothing is simulated.
- **Keeping huts.** When you stop Bloodhut all huts are gone, also those that sleep. Get your files out first.
- **Security.** Nobody reviewed it. A copy of a machine also has the secrets that were in its memory.
- **More than one processor per machine.** On a Mac, Mitosis then answers 10 ms later.
- About 120 machines at once, which is what macOS allows.
- No terminal programs such as `vim`, no output while a command still runs, and no ports to the outside. A server has all three.
- A copy of a hut has the programs that run in the background, but not the command that is still running at that moment.
- `find` and `grep -r` list files by name in the simulation. Linux lists them in the order of its disk, which can be any order.

## Where it comes from

The simulated shell is [bloodkit](https://github.com/ilyasakin/bloodkit) by İlyas Akın, with changes; `git log vendor/bloodkit` has them, and `strict.blood` is the largest. The machines are [Mitosis](https://github.com/jackoregankenny/mitosis) by [jackoregankenny](https://github.com/jackoregankenny), unchanged. Both are MIT. The idea of several levels under one agent is from Cloudflare's [Project Think](https://blog.cloudflare.com/project-think/). See [THIRD-PARTY.md](THIRD-PARTY.md).
