# Bloodhut for JavaScript, and for your terminal

Huts for agents: small Linux machines, on your Mac or on [a server of your own](https://github.com/ogentoai/bloodhut/blob/main/server/README.md). The same code works with both.

## In your terminal

```sh
npm install -g https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut.tgz
bloodhut login boxes.example.com KEY     # your server. Without this it uses the Bloodhut on this Mac
bloodhut run "python3 -V"                # in a new hut, which goes away afterwards
```

```sh
bloodhut new my-agent                    # one that stays
bloodhut exec my-agent "git clone https://github.com/you/app && cd app && npm install"
bloodhut exec my-agent npm test          # the next command begins where the last one ended
bloodhut copy ./data my-agent:           # files and folders, in and out
bloodhut shell my-agent                  # work in it yourself, over SSH
bloodhut open my-agent 3000              # an address on the internet for a port
bloodhut forward my-agent 5432           # or that port on your own computer
bloodhut fork my-agent 3                 # copies, with the programs that run in it
bloodhut template add my-stack .         # a template from a folder with a Dockerfile, or from an image
```

`bloodhut --help` has the rest. With `--json` every answer is JSON, and a command ends the way it ended in the hut, so it fits into scripts.

## In your code

```sh
npm install https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut.tgz
```

```js
import { Bloodhut } from "bloodhut";

const bloodhut = new Bloodhut();         // or new Bloodhut({ url: "https://boxes.example.com", key: "hut_…" })
const hut = await bloodhut.create({ files: { "sum.py": "print(1 + 1)" } });

const r = await hut.run("python3 sum.py");
console.log(r.code, r.out);              // 0 "2\n"

await hut.delete();
```

It needs nothing but `fetch`, comes with types, and was tried in Node, Bun and Cloudflare Workers. Without an address it looks at `BLOODHUT_URL` and `BLOODHUT_KEY`, then at what `bloodhut login` wrote down, and then at `http://localhost:7474`.

**Commands**

```js
await hut.run("npm install", { onOut: (text) => process.stdout.write(text) });   // as it comes
await hut.run("npm test", { timeout: 60_000, check: true });                     // throws if it doesn't end with 0
await hut.run("psql", { stdin: "select 1", env: { PGUSER: "me" }, cwd: "/tmp" }); // only for this one

const server = await hut.start("python3 -m http.server 3000");                   // goes on by itself
console.log(await server.output()); await server.stop();
```

A command begins in the folder where the last one ended, like in a terminal. Everything else is new each time. What it says is text, and with `keep: false` it only goes to `onOut`, for what would be too much to keep. An `AbortSignal` ends a command (on a Mac it goes on in the hut).

**Files**

```js
await hut.write("src/app.js", code);     // text or bytes. Folders are made
await hut.read("src/app.js");            // readBytes for what isn't text
await hut.files("src");                  // [{ name, kind, size, mode, changed }]
await hut.upload("./data", "data"); await hut.download("out", "./out");
```

**Copies, sleep and ports**

```js
const copies = await hut.fork(10);       // as it is now, with its memory and what runs in it
await hut.sleep();                       // lets go of its memory. Whatever you ask of it next wakes it up
const url = await hut.open(3000);        // for everybody who knows it. Only on a server, like everything below
```

**Templates and sizes**

```js
await bloodhut.addTemplate("my-stack", { folder: "./agent", onLog: console.log });   // or { image: "python:3.13" }
const big = await bloodhut.create({ template: "my-stack", name: "worker-1", cpu: 4, memory: 8, internet: ["api.openai.com"], sleepAfter: 300 });
await big.save("warm-stack", { memory: true });                                      // the next ones begin where this one is
```

**When something goes wrong** you get a `BloodhutError` with a sentence for people in `message` and a word for programs in `code`, like `no_such_hut`, `name_taken` or `only_on_a_server`.

Everything that isn't here is in [the API](https://github.com/ogentoai/bloodhut/blob/main/sdk/API.md): `bloodhut.json("GET", "/huts")` asks it anything.

MIT
