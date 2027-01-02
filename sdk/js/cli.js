#!/usr/bin/env node
// bloodhut: huts for agents, from your terminal. Works with the Bloodhut on your Mac and with a server of your own.
import { spawnSync } from "node:child_process";
import { once } from "node:events";
import { chmod, mkdir, readFile, stat, writeFile } from "node:fs/promises";
import http from "node:http";
import https from "node:https";
import net from "node:net";
import { homedir } from "node:os";
import { basename, join, posix, resolve } from "node:path";
import { createInterface } from "node:readline/promises";
import { fileURLToPath } from "node:url";
import { Bloodhut, BloodhutError } from "./index.js";

const HELP = `Huts for agents: small Linux machines, on your Mac or on a server of your own.

  bloodhut login ADDRESS KEY              use your server. Without this it is the Bloodhut on this Mac
  bloodhut run COMMAND                    run something in a new hut, which goes away afterwards
  bloodhut new [NAME]                     make a hut that stays, and say what it is called
  bloodhut exec HUT COMMAND               run something in it
  bloodhut shell HUT                      work in it yourself
  bloodhut list                           all your huts
  bloodhut copy FROM TO                   files in and out, with HUT:PATH for the side of the hut
  bloodhut open HUT PORT                  give a port an address on the internet (close takes it away)
  bloodhut forward HUT PORT [HERE]        reach a port of a hut on this computer
  bloodhut fork HUT [COUNT]               copies, with the programs that run in it
  bloodhut sleep | wake | restart | delete HUT…
  bloodhut logs HUT                       what the program of its template says
  bloodhut save HUT NAME                  keep it as a template
  bloodhut templates                      what huts can begin from
  bloodhut template add NAME IMAGE        make one from an image, or from a folder with a Dockerfile
  bloodhut template delete NAME

HUT is a name or an id. Options of run and new:
  --template NAME   --cpu N   --memory GB   --disk GB   --env NAME=VALUE   --name NAME
  --no-internet, or --allow SITE for only that one (as often as you like)
  --sleep-after SECONDS, --delete-after SECONDS (0 is never)
And of run and exec: --cwd FOLDER, --timeout SECONDS, --user NAME, and -i to pass on what comes in.
--json gives every answer in JSON.`;

/** Something that ends this program, with a sentence for whoever started it. */
class Over extends Error {
  constructor(text, code) { super(text); this.code = code; }
}
const die = (text, code = 1) => { throw new Over(text, code); };
const SETTINGS = join(process.env.XDG_CONFIG_HOME || join(homedir(), ".config"), "bloodhut");
const home = new Bloodhut();

/** Options first, then words. What comes after the first `plain` words is left as it is, because it is a command. */
function read(args, known, plain = Infinity) {
  const o = {}, words = [];
  while (args.length) {
    const a = args.shift();
    if (words.length >= plain || a === "--") {
      words.push(...(a === "--" ? [] : [a]), ...args);
      break;
    }
    if (!a.startsWith("-") || a === "-") { words.push(a); continue; }
    const at = a.indexOf("=");
    const name = at > 0 && a.startsWith("--") ? a.slice(0, at) : a;
    const kind = known[name] ?? die(`There is no option ${name} here. bloodhut --help has all of them.`, 2);
    if (kind === true) { o[name] = true; continue; }
    const v = at > 0 && a.startsWith("--") ? a.slice(at + 1) : args.shift() ?? die(`${name} needs a value.`, 2);
    if (kind === "many") (o[name] ??= []).push(v);
    else if (kind === "number") o[name] = /^\d+(\.\d+)?$/.test(v) ? Number(v) : die(`${name} needs a number.`, 2);
    else o[name] = v;
  }
  return [o, words];
}

const MAKE = { "--template": "text", "--cpu": "number", "--memory": "number", "--disk": "number", "--env": "many", "--name": "text", "--no-internet": true, "--allow": "many", "--sleep-after": "number", "--delete-after": "number" };
const RUN = { "--cwd": "text", "--timeout": "number", "--user": "text", "-i": true };
const ALL = { "--json": true };

const env = (o) => o["--env"] && Object.fromEntries(o["--env"].map((e) => { const at = e.indexOf("="); return at > 0 ? [e.slice(0, at), e.slice(at + 1)] : [e, process.env[e] ?? die(`There is no ${e} here to pass on. Say ${e}=VALUE.`, 2)]; }));
const wish = (o) => ({ template: o["--template"], name: o["--name"], cpu: o["--cpu"], memory: o["--memory"], disk: o["--disk"], env: env(o), internet: o["--allow"] ?? (o["--no-internet"] ? false : undefined), sleepAfter: o["--sleep-after"], deleteAfter: o["--delete-after"] });
const quoted = (s) => /^[\w@%+=:,./-]+$/.test(s) ? s : `'${s.replaceAll("'", "'\\''")}'`;
/** One word is a script of its own. Several are a program with what it is given, just like here. */
const script = (words) => words.length === 1 ? words[0] : words.map(quoted).join(" ");

/** A hut by its id or its name. */
async function find(word) {
  if (!word) die("Say which hut. bloodhut list shows them.", 2);
  try { return await home.get(word); } catch (e) { if (e.code !== "no_such_hut" && e.status !== 404) throw e; }
  const all = (await home.list()).filter((h) => h.name === word);
  if (all.length > 1) die(`There are ${all.length} huts called ${word}: ${all.map((h) => h.id).join(", ")}. Say which one by its id.`);
  return all[0] ?? die(`There is no hut ${word}. bloodhut list shows yours.`);
}

const show = (x) => process.stdout.write(`${JSON.stringify(x, null, 2)}\n`);

/** Columns that are as wide as what is in them. */
function table(heads, rows) {
  const all = [heads, ...rows.map((r) => r.map((x) => String(x ?? "")))];
  const wide = heads.map((_, i) => Math.max(...all.map((r) => r[i].length)));
  for (const r of all) process.stdout.write(`${r.map((x, i) => x.padEnd(wide[i])).join("  ").trimEnd()}\n`);
}

const ago = (s) => { const n = Math.max(0, Date.now() / 1000 - s); return n < 90 ? `${Math.round(n)} s` : n < 5400 ? `${Math.round(n / 60)} min` : n < 129600 ? `${Math.round(n / 3600)} h` : `${Math.round(n / 86400)} days`; };

/** Everything that comes in. */
async function stdin(signal) {
  const all = [], enough = () => process.stdin.destroy();
  signal.addEventListener("abort", enough);
  try {
    for await (const d of process.stdin) all.push(d);
  } catch (e) {
    signal.throwIfAborted();
    throw e;
  }
  signal.throwIfAborted();
  signal.removeEventListener("abort", enough);
  return new Uint8Array(Buffer.concat(all));
}

/** What is to be stopped if somebody has had enough of it. */
let going;

/** Whoever presses Ctrl-C ends the command in the hut, and not only this program. The second time it ends at once. */
function stopper() {
  going = new AbortController();
  for (const [signal, code] of [["SIGHUP", 129], ["SIGINT", 130], ["SIGTERM", 143]]) process.once(signal, () => going.abort(new Interrupted(code)));
  return going;
}

/** Writes as fast as somebody reads it, so that it never piles up here. */
const passing = (to, signal) => async (text) => { if (!to.write(text) && !to.destroyed) await once(to, "drain", { signal }); };

/** Runs something and shows what it says. Gives how it ended. */
async function go(hut, words, o, stop = stopper()) {
  const json = o["--json"];
  const r = await hut.run(script(words), {
    cwd: o["--cwd"], user: o["--user"], timeout: o["--timeout"] === undefined ? undefined : Math.round(o["--timeout"] * 1000), env: o.env, stdin: o["-i"] ? await stdin(stop.signal) : undefined, signal: stop.signal,
    keep: Boolean(json), onOut: json ? undefined : passing(process.stdout, stop.signal), onErr: json ? undefined : passing(process.stderr, stop.signal),
  }).catch((e) => { stop.signal.throwIfAborted(); throw e; });
  if (json) show(r);
  else if (r.timedOut) process.stderr.write("This took too long, so it was stopped.\n");
  return r.code;
}

class Interrupted extends Error {
  constructor(code) { super("Interrupted"); this.code = code; }
}

const verbs = {
  async login(args) {
    const [, words] = read(args, ALL);
    let [url, key] = words;
    const ask = async (what) => {
      if (!process.stdin.isTTY) die("bloodhut login ADDRESS KEY", 2);
      const r = createInterface({ input: process.stdin, output: process.stderr });
      try { return (await r.question(what)).trim(); } finally { r.close(); }
    };
    url ??= await ask("The address of your server, like boxes.example.com: ");
    if (!/^https?:\/\//.test(url)) url = `${/^(localhost|127\.0\.0\.1)(:|$)/.test(url) ? "http" : "https"}://${url}`;
    url = url.replace(/\/+$/, "");
    key ??= process.env.BLOODHUT_KEY ?? (/^http:\/\/(localhost|127\.0\.0\.1)/.test(url) ? undefined : await ask("A key. On the server, \"bloodhut-server key new NAME\" makes one: "));
    if (key && /^http:/.test(url) && !/^http:\/\/(localhost|127\.0\.0\.1)(:|$)/.test(url)) process.stderr.write("This address has no HTTPS, so others on the way can read your key.\n");
    const n = (await new Bloodhut({ url, key: key || undefined }).list()).length;
    await mkdir(SETTINGS, { recursive: true, mode: 0o700 });
    const file = join(SETTINGS, "config.json");
    await writeFile(file, `${JSON.stringify({ url, key: key || undefined }, null, 2)}\n`, { mode: 0o600 });
    await chmod(file, 0o600);
    process.stdout.write(`From now on bloodhut uses ${url}. ${n === 1 ? "There is 1 hut." : `There are ${n} huts.`}\n`);
  },

  async new(args) {
    const [o, words] = read(args, { ...ALL, ...MAKE });
    const hut = await home.create({ ...wish(o), ...(words[0] ? { name: words[0] } : {}) });
    if (o["--json"]) show(hut); else process.stdout.write(`${hut.id}\n`);
  },

  async run(args) {
    const [o, words] = read(args, { ...ALL, ...MAKE, ...RUN }, 1);
    if (!words.length) die("Say what to run: bloodhut run COMMAND", 2);
    // Somebody may have had enough before there is a hut. Then it still has to go.
    const stop = stopper();
    const hut = await home.create(wish(o));
    try {
      stop.signal.throwIfAborted();
      return await go(hut, words, o, stop);
    } finally {
      await hut.delete().catch((e) => process.stderr.write(`The hut ${hut.id} is still there: ${e.message}\n`));
    }
  },

  async exec(args) {
    const [o, words] = read(args, { ...ALL, ...RUN, "--env": "many" }, 2);
    if (words.length < 2) die("bloodhut exec HUT COMMAND", 2);
    return go(await find(words[0]), words.slice(1), { ...o, env: env(o) });
  },

  async list(args) {
    const [o] = read(args, ALL);
    const all = await home.list();
    if (o["--json"]) return show(all);
    if (!all.length) return process.stdout.write("There are no huts. bloodhut new makes one.\n");
    if (all[0].created === undefined) table(["HUT", "LIVES", "FOLDER"], all.map((h) => [h.id, h.lives, h.cwd]));
    else table(["HUT", "NAME", "LIVES", "TEMPLATE", "SIZE", "AGE", "PORTS"], all.map((h) => [h.id, h.name, h.lives, h.template, `${h.cpu} cpu, ${h.memory} GB`, ago(h.created), h.ports.map((p) => p.port).join(", ")]));
  },

  async copy(args) {
    const [, words] = read(args, ALL);
    if (words.length !== 2) die("bloodhut copy FROM TO, with HUT:PATH for the side of the hut", 2);
    const side = (w) => { const m = /^([A-Za-z0-9][\w.-]*):(.*)$/s.exec(w); return m && !/^[A-Za-z]:[\\/]/.test(w) ? { hut: m[1], path: m[2] || "." } : { path: w }; };
    const [from, to] = words.map(side);
    if (!from.hut === !to.hut) die("One of the two has to be HUT:PATH, and the other one is here.", 2);
    if (to.hut) await bring(await find(to.hut), from.path, to.path); else await fetch_(await find(from.hut), from.path, to.path);
  },

  async open(args) {
    const [o, [hut, port]] = read(args, ALL);
    const url = await (await find(hut)).open(number(port));
    if (o["--json"]) show({ port: number(port), url }); else process.stdout.write(`${url}\n`);
  },

  async close(args) {
    const [, [hut, port]] = read(args, ALL);
    await (await find(hut)).close(number(port));
  },

  async forward(args) {
    const [, [word, port, here]] = read(args, ALL);
    const hut = await find(word);
    number(port);
    const server = net.createServer({ allowHalfOpen: true }, (c) => {
      c.on("error", () => {});
      line(hut.id, port).then((s) => { s.on("error", () => c.destroy()); c.on("close", () => s.destroy()); s.pipe(c); c.pipe(s); }, (e) => { process.stderr.write(`${e.message}\n`); c.destroy(); });
    });
    await new Promise((yes, no) => { server.on("error", no); server.listen(here === undefined ? number(port) : number(here), "127.0.0.1", yes); });
    process.stderr.write(`localhost:${server.address().port} leads to port ${port} of ${word}. Ctrl-C ends it.\n`);
    await new Promise(() => {});
  },

  async fork(args) {
    const [o, [hut, count]] = read(args, ALL);
    const all = await (await find(hut)).fork(count === undefined ? 1 : number(count));
    if (o["--json"]) show(all); else for (const h of all) process.stdout.write(`${h.id}\n`);
  },

  async logs(args) {
    const [, [hut, count]] = read(args, ALL);
    process.stdout.write(await (await find(hut)).logs(count && number(count)));
  },

  async save(args) {
    const [o, [hut, name]] = read(args, { ...ALL, "--with-memory": true });
    if (!name) die("bloodhut save HUT NAME", 2);
    const t = await (await find(hut)).save(name, { memory: o["--with-memory"] });
    if (o["--json"]) show(t); else process.stdout.write(`bloodhut new --template ${t.name} begins from it.\n`);
  },

  async templates(args) {
    const [o] = read(args, ALL);
    const all = await home.templates();
    if (o["--json"]) show(all); else table(["TEMPLATE", "WHOSE", "WHAT"], all.map((t) => [t.name, t.yours ? "yours" : "everybody's", t.description]));
  },

  async template(args) {
    const what = args.shift();
    const [o, [name, from]] = read(args, ALL);
    if (what === "delete" && name) return home.deleteTemplate(name);
    if (what !== "add" || !from) die("bloodhut template add NAME IMAGE|FOLDER, or bloodhut template delete NAME", 2);
    const folder = await stat(from).then((s) => s.isDirectory(), () => false);
    if (!folder && /^[./~]/.test(from)) die(`There is no folder ${from}.`);
    const t = await home.addTemplate(name, { ...(folder ? { folder: from } : { image: from }), onLog: (text) => process.stderr.write(text) });
    if (o["--json"]) show(t); else process.stdout.write(`bloodhut new --template ${t.name} begins from it.\n`);
  },

  async shell(args) {
    const [, [word, ...more]] = read(args, ALL, 1);
    const hut = await find(word);
    if (hut.template === undefined) return simple(hut);
    const key = await sshKey();
    await home.json("POST", "/ssh-keys", { body: { key: (await readFile(`${key}.pub`, "utf8")).trim(), name: "bloodhut" } });
    // What a server says ends up in the words for another program here, so it has to be a name and nothing else.
    const plain = (s) => /^[A-Za-z0-9_][\w.-]*$/.test(s);
    if (!plain(hut.id)) die("This server gives its huts names that make no sense.");
    const user = [(hut.user || "root").split(":")[0]].find(plain) ?? "root";
    const words = [...(more.length ? [] : ["-t"]), `cd ${quoted(hut.cwd)} 2> /dev/null; ${more.length ? script(more) : 'exec "$SHELL" -l'}`];
    const r = spawnSync("ssh", ["-i", key, "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=no", "-o", `UserKnownHostsFile=${process.platform === "win32" ? "NUL" : "/dev/null"}`, "-o", "LogLevel=ERROR", "-o", "ServerAliveInterval=30",
      "-o", `ProxyCommand="${process.execPath}" "${fileURLToPath(import.meta.url)}" connect ${hut.id} ssh`, `${user}@${hut.id}`, ...words], { stdio: "inherit" });
    if (r.error) die(`There is no ssh on this computer (${r.error.code}).`);
    return r.status ?? 1;
  },

  /** A line to a port, or to SSH, over what comes in and goes out here. For ssh, scp, rsync and editors, as their ProxyCommand. */
  async connect(args) {
    const [, [hut, port]] = read(args, ALL);
    const s = await line((await find(hut)).id, port ?? "ssh");
    await new Promise((yes) => { s.on("error", yes); s.on("close", yes); s.pipe(process.stdout); process.stdin.pipe(s); });
    process.exit(0);
  },
};

for (const [verb, past] of [["sleep", "sleeps"], ["wake", "is awake"], ["restart", "began again"], ["delete", "is gone"]]) {
  verbs[verb] = async (args) => {
    const [o, words] = read(args, { ...ALL, ...(verb === "delete" ? { "--all": true } : {}) });
    const all = o["--all"] ? await home.list() : await Promise.all((words.length ? words : [undefined]).map(find));
    await Promise.all(all.map(async (h) => { await h[verb](); process.stderr.write(`${h.name ?? h.id} ${past}.\n`); }));
  };
}
Object.assign(verbs, { ls: verbs.list, rm: verbs.delete, cp: verbs.copy, ssh: verbs.shell });

const number = (s) => /^\d{1,5}$/.test(s ?? "") && Number(s) > 0 && Number(s) < 65536 ? Number(s) : die("Say which port, as a number.", 2);

/** A line to a port of a hut, for bytes of any kind. */
async function line(id, port) {
  const { url, key } = await home.where();
  const u = new URL(`${url}/huts/${id}/connect/${port}`);
  return new Promise((yes, no) => {
    const q = (u.protocol === "https:" ? https : http).request(u, { headers: { connection: "Upgrade", upgrade: "tcp", ...(key ? { authorization: `Bearer ${key}` } : {}) }, agent: false });
    q.on("upgrade", (_r, s, first) => { s.setNoDelay(true); if (first.length) s.unshift(first); yes(s); });
    q.on("response", async (r) => {
      let text = "";
      for await (const d of r) text += d;
      let why = `Bloodhut answered with ${r.statusCode}.`;
      try { why = JSON.parse(text).error; } catch { /* Something in between said this. */ }
      no(new BloodhutError(why));
    });
    q.on("error", no);
    q.end();
  });
}

/** The key of this computer for SSH into huts. It is made once. */
async function sshKey() {
  const file = join(SETTINGS, "ssh_key");
  if (await stat(`${file}.pub`).then(() => true, () => false)) return file;
  await mkdir(SETTINGS, { recursive: true, mode: 0o700 });
  const r = spawnSync("ssh-keygen", ["-q", "-t", "ed25519", "-N", "", "-C", "bloodhut", "-f", file]);
  if (r.error || r.status !== 0) die(`A key for SSH can't be made: ${r.error?.code ?? r.stderr}`);
  return file;
}

/** A shell for a Bloodhut that has no SSH, like that on a Mac: one line after the other. */
async function simple(hut) {
  const r = createInterface({ input: process.stdin, output: process.stdout, terminal: process.stdin.isTTY });
  const ask = () => { if (process.stdin.isTTY) { r.setPrompt(`${hut.cwd} $ `); r.prompt(); } };
  if (process.stdin.isTTY) process.stderr.write(`You are in ${hut.id}. Every line is a command of its own, so programs like vim don't work here. Ctrl-D ends this.\n`);
  ask();
  let last = 0;
  for await (const l of r) {
    if (l.trim() === "exit") break;
    if (l.trim()) last = (await hut.run(l, { onOut: (t) => process.stdout.write(t), onErr: (t) => process.stderr.write(t) })).code;
    ask();
  }
  r.close();
  return last;
}

/** Files and folders into a hut, the way cp does it: into a folder if that is there already, and otherwise under that name. */
async function bring(hut, from, to) {
  await stat(from).catch(() => die(`There is no ${from} here.`));
  const path = await full(hut, to);
  const inside = to.endsWith("/") || (await hut.run(`[ -d ${quoted(path)} ]`, { cwd: "/" })).code === 0;
  await hut.upload(from, inside ? posix.join(path, basename(resolve(from))) : path);
}

/** And out of it. */
async function fetch_(hut, from, to) {
  const path = await full(hut, from);
  const inside = to.endsWith("/") || await stat(to).then((s) => s.isDirectory(), () => false);
  await hut.download(path, inside ? join(to, posix.basename(path)) : to);
}

/** Where a file lies, for whoever is in the folder that the hut is in now. */
async function full(hut, path) {
  if (path === "~" || path.startsWith("~/")) return `${(await hut.run("echo ~", { cwd: "/" })).out.trim()}${path.slice(1)}`;
  return path.startsWith("/") ? path : posix.normalize(`${hut.cwd}/${path}`);
}

async function main([verb, ...args]) {
  if (verb === undefined || verb === "--help" || verb === "-h" || verb === "help" || (args.includes("--help") && verb !== "run" && verb !== "exec" && verb !== "shell")) {
    process.stdout.write(`${HELP}\n`);
    return verb === undefined ? 2 : 0;
  }
  if (verb === "--version" || verb === "version") return void process.stdout.write(`bloodhut ${JSON.parse(await readFile(new URL("./package.json", import.meta.url), "utf8")).version}\n`);
  if (!Object.hasOwn(verbs, verb)) die(`There is no "bloodhut ${verb}". bloodhut --help has everything.`, 2);
  return verbs[verb](args);
}

// Somebody who read enough of a long answer and left, as in "bloodhut exec HUT COMMAND | head". Other programs end with 141 then.
process.stdout.on("error", (e) => {
  const code = e.code === "EPIPE" ? 141 : 1;
  if (going) going.abort(new Interrupted(code)); else process.exit(code);
});
try {
  const code = await main(process.argv.slice(2));
  // What is still on its way out gets there, because nothing ends this program before that.
  process.exitCode = typeof code === "number" ? code : 0;
} catch (e) {
  if (e instanceof Interrupted) process.exit(e.code);
  process.stderr.write(`${e instanceof Over || e instanceof BloodhutError ? e.message : e.stack ?? e}\n`);
  process.exitCode = e instanceof Over ? e.code : 1;
}
