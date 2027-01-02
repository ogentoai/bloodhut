# Bloodhut's own API

A small API for huts, the same on a Mac and on [a server](../server/README.md). The [command line tool and the JavaScript library](js/README.md) and the [Python library](python/README.md) use nothing else.

| | On a Mac | On a server |
|---|---|---|
| Where | `http://localhost:7474` | `https://boxes.example.com`, the name that you gave it |
| Key | none. Only this computer can ask | `Authorization: Bearer hut_…`, from `bloodhut-server key new NAME` |
| One request | up to 200 MB | up to 64 MB of JSON. Files that you send or get have no limit but the disk |

```sh
curl localhost:7474/huts -d '{"cmd": "echo hello > a.txt; ls"}'
curl localhost:7474/huts/ID/run -d '{"cmd": "python3 -V"}'
```

## Everything there is

| | |
|---|---|
| `GET /huts` | `{"huts": […]}` |
| `POST /huts` | a new hut. See [below](#a-new-hut) |
| `GET /huts/ID` | how it is |
| `DELETE /huts/ID` | it goes, with everything in it |
| `POST /huts/ID/run` | run a command. See [below](#a-command) |
| `GET /huts/ID/files?path=P` | a file as it is, or `{"files": [{name, kind, size, mode, changed}]}` for a folder |
| `PUT /huts/ID/files?path=P` | write a file, with the folders above it. `&mode=755` makes it a program |
| `DELETE /huts/ID/files?path=P` | take a file away, or a folder with everything in it |
| `POST /huts/ID/fork` | `{"count": 3}` gives copies as it is now, with its memory and what runs in it |
| `POST /huts/ID/sleep`, `/wake` | save it with its memory and let go of that. Whatever you ask of it next wakes it up as well |
| **Only on a server** | A Mac answers these with `501` and `only_on_a_server` |
| `PATCH /huts/ID` | change its `name`, `env` (`null` takes one away), `internet`, `sleep_after` or `delete_after` |
| `POST /huts/ID/restart` | begin again from its disk |
| `POST /huts/ID/ports` | `{"port": 3000}` gives `{"port", "url"}`, for everybody who knows the address. `DELETE /huts/ID/ports/3000` closes it |
| `GET /huts/ID/connect/3000` | a line to that port, or with `/connect/ssh` to its SSH server. Send `Connection: Upgrade` and `Upgrade: tcp`. After the `101` it is only bytes, both ways |
| `GET /huts/ID/logs?lines=500` | what the program of its template says |
| `POST /huts/ID/save` | `{"name": "my-template", "description", "memory": true}` makes a template of it |
| `GET /templates` | what huts can begin from |
| `PUT /templates/NAME` | make one: from an image with `{"image": "python:3.13"}`, or send a folder with a Dockerfile as a tar file. Comes in [lines](#lines) |
| `DELETE /templates/NAME` | huts that began from it go on |
| `POST /ssh-keys` | `{"key": "ssh-ed25519 …"}` may come into all your huts over SSH |

A path without a slash in front lies in the hut's own folder. That is `/work`, or what the image says.

## A new hut

Everything can be left out.

| | |
|---|---|
| `files` | `{"a.txt": "text"}`, to begin with |
| `env` | `{"NAME": "value"}`, for every command |
| `internet` | `true`, or `false` for none. On a server also a list, like `["github.com", "*.npmjs.org"]` |
| `cmd`, `timeout_ms` | a first command. What it said is in `first` |
| `template`, `name`, `cpu`, `memory`, `disk` | only on a server. In GB. Without a template it is Debian with Python, Node, git and gcc |
| `sleep_after`, `delete_after` | only on a server. So many seconds without anybody until it sleeps (900), and so many seconds of sleep until it goes for good (never). `0` is never |
| `ports` | only on a server. `[3000]` is open from the start |

The answer is the hut: `id`, `lives` (`linux`, `asleep`, and on a Mac also `simulated`), `cwd` and `folder`, and on a server everything else that you can say.

## A command

`{"cmd": "ls"}` runs as with `bash -c`. It begins in the folder where the last one ended. For this one command you can also say `cwd`, `env`, `stdin`, `timeout_ms`, and on a server `user`.

```json
{"code": 0, "out": "a.txt\n", "err": "", "cwd": "/work", "ran": "linux", "us": 4200, "timed_out": false, "cut": false}
```

`us` is how long it took, in millionths of a second. A command that takes longer than `timeout_ms` ends with `124`. If `cwd` isn't there, nothing runs, and the code is `1`. What a command says is text. For anything else, let it write a file and get that.

### Lines

With `"stream": true` the answer is a line of JSON for each thing it says: `{"out": "…"}` or `{"err": "…"}`. The last line has the `code`. Empty lines are only signs of life, so this is also for commands that take long. Hang up, and the command ends. On a Mac everything comes in the last line, and a command goes on when you hang up.

A template is made the same way: `{"log": "…"}` for what happens, and a last line with the template, or with `error`.

## When the answer is no

```json
{"error": "There is no such hut.", "code": "no_such_hut"}
```

`error` is for people and `code` for programs. A server also speaks the APIs of Agent37 and boat.dev. A hut is an instance of the first one, so what you make here is there as well, and the other way around. That one also has what isn't here: crons, webhooks, backups, domains, and keys that a hut never sees. Sandboxes of boat's API are only in that one.
