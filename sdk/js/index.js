// Bloodhut for JavaScript: huts for agents, on your Mac or on a server of your own. Only needs fetch, so it works in Node, Bun, Deno and
// Workers. index.d.ts says what everything takes and gives.

const HERE = "http://localhost:7474";

/** Something that Bloodhut said no to. `code` is a word for programs, and `status` that of HTTP. */
export class BloodhutError extends Error {
  constructor(message, { status = 0, code = "", result } = {}) {
    super(message);
    this.name = "BloodhutError";
    this.status = status;
    this.code = code;
    if (result) this.result = result;
  }
}

/** What `bloodhut login` wrote down, if there is a computer around us that can have that. */
async function saved() {
  try {
    const [{ readFile }, { homedir }, { join }] = await Promise.all([import("node:fs/promises"), import("node:os"), import("node:path")]);
    return JSON.parse(await readFile(join(process.env.XDG_CONFIG_HOME || join(homedir(), ".config"), "bloodhut", "config.json"), "utf8"));
  } catch {
    return {};
  }
}

const env = (name) => globalThis.process?.env?.[name] || undefined;
const quoted = (s) => `'${String(s).replaceAll("'", "'\\''")}'`;
const isBytes = (x) => x instanceof Uint8Array || x instanceof ArrayBuffer || x instanceof Blob;
/** A name that nobody else has. */
const word = () => Array.from(crypto.getRandomValues(new Uint8Array(6)), (b) => b.toString(16).padStart(2, "0")).join("");
/** What is left out stays out of the request. */
const only = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));

export class Bloodhut {
  #where;

  constructor({ url, key, fetch: f } = {}) {
    this.#where = { url, key, fetch: f ?? ((...a) => fetch(...a)) };
  }

  /** The address and the key: what was said here, or in BLOODHUT_URL and BLOODHUT_KEY, or by `bloodhut login`. Otherwise this computer. */
  async where() {
    const w = this.#where;
    if (!w.ready) {
      let { url, key } = w;
      url ??= env("BLOODHUT_URL");
      key ??= env("BLOODHUT_KEY");
      if (!url) {
        const s = await saved();
        url = s.url ?? HERE;
        key ??= s.key;
      }
      w.ready = { url: url.replace(/\/+$/, ""), key };
    }
    return w.ready;
  }

  /** One request, as the API has it. Gives the answer of fetch, or throws what Bloodhut said. */
  async ask(method, path, { body, headers, signal } = {}) {
    const { url, key } = await this.where();
    const h = { ...headers };
    if (key) h.authorization = `Bearer ${key}`;
    if (body !== undefined && typeof body !== "string" && !isBytes(body)) {
      body = JSON.stringify(body);
      h["content-type"] = "application/json";
    }
    let r;
    try {
      r = await this.#where.fetch(url + path, { method, headers: h, body, signal });
    } catch (e) {
      if (signal?.aborted) throw signal.reason ?? e;
      throw new BloodhutError(`There is no Bloodhut at ${url}${url === HERE ? ". Start one on your Mac with ./run.sh, or say where your server is: bloodhut login" : ""} (${e.cause?.code ?? e.cause?.message ?? e.message})`, { code: "unreachable" });
    }
    if (r.ok) return r;
    throw wrong(await r.text().catch(() => ""), r.status);
  }

  /** The same, for an answer in JSON. */
  async json(method, path, o) {
    const r = await this.ask(method, path, o);
    return r.status === 204 ? undefined : arriving(r.json(), o?.signal);
  }

  async create(o = {}) {
    const { sleepAfter, deleteAfter, cmd, timeout, signal, files = {}, ...rest } = o;
    const text = {}, bytes = [];
    for (const [path, data] of Object.entries(files)) if (isBytes(data)) bytes.push([path, data]); else text[path] = data;
    const body = only({ ...rest, files: Object.keys(text).length ? text : undefined, sleep_after: sleepAfter, delete_after: deleteAfter });
    const hut = new Hut(this, await this.json("POST", "/huts", { body, signal }));
    try {
      // What isn't text goes in afterwards, and then comes the command. It can take long, and only by itself it says that it still goes on.
      for (const [path, data] of bytes) await hut.write(path, data);
      if (cmd !== undefined) hut.first = await hut.run(cmd, { timeout, signal });
    } catch (e) {
      await hut.delete().catch(() => {});
      throw e;
    }
    return hut;
  }

  async get(id) {
    return new Hut(this, await this.json("GET", `/huts/${encodeURIComponent(id)}`));
  }

  async list() {
    return (await this.json("GET", "/huts")).huts.map((h) => new Hut(this, h));
  }

  /** What huts can begin from. */
  async templates() {
    return (await this.json("GET", "/templates")).templates;
  }

  /** Makes a template: from { image }, from { folder } with a Dockerfile in it, or from { tar }, which is such a folder as a tar file. */
  async addTemplate(name, { image, folder, tar, description, onLog, signal } = {}) {
    if (folder !== undefined) tar = await packed(folder);
    if (image === undefined && tar === undefined) throw new BloodhutError("Say which image, or which folder with a Dockerfile.");
    const r = await this.ask("PUT", `/templates/${encodeURIComponent(name)}${description ? `?description=${encodeURIComponent(description)}` : ""}`, image !== undefined ? { body: { image }, signal } : { body: tar, headers: { "content-type": "application/gzip" }, signal });
    let last;
    for await (const m of lines(r, signal)) if (m.log !== undefined) await onLog?.(m.log); else last = m;
    return ended(last);
  }

  async deleteTemplate(name) {
    await this.json("DELETE", `/templates/${encodeURIComponent(name)}`);
  }
}

function wrong(text, status) {
  let e = {};
  try { e = JSON.parse(text); } catch { /* Something in between said this, and not Bloodhut. */ }
  return new BloodhutError(typeof e.error === "string" ? e.error : `Bloodhut answered with ${status}${text ? `: ${text.slice(0, 300)}` : ""}`, { status, code: e.code ?? "" });
}

/** The last line of an answer that comes in lines. */
function ended(last) {
  if (!last) throw new BloodhutError("The connection broke before the end.", { code: "cut_off" });
  if (last.error !== undefined) throw new BloodhutError(last.error, { code: last.code });
  return last;
}

/** Waits for more of an answer. If the connection breaks it says so, and if the caller had enough it throws what they wanted. */
async function arriving(more, signal) {
  try {
    return await more;
  } catch (e) {
    if (signal?.aborted) throw signal.reason ?? e;
    throw new BloodhutError(`The connection broke before the end (${e.cause?.code ?? e.message}).`, { code: "cut_off" });
  }
}

/** An answer as it comes. */
async function* pieces(r, signal) {
  const reader = r.body.getReader();
  try {
    for (let p; !(p = await arriving(reader.read(), signal)).done;) yield p.value;
  } finally {
    // Whoever stops listening also hangs up.
    await reader.cancel().catch(() => {});
  }
}

/** The same line by line, each of them JSON. Empty ones are only signs of life. */
async function* lines(r, signal) {
  const letters = new TextDecoder();
  let rest = "";
  for await (const p of pieces(r, signal)) {
    const all = (rest + letters.decode(p, { stream: true })).split("\n");
    rest = all.pop();
    for (const l of all) if (l.trim()) yield JSON.parse(l);
  }
  // A line that has no end broke off.
  if (rest.trim()) throw new BloodhutError("The connection broke in the middle of a line.", { code: "cut_off" });
}

const said = (m) => ({ code: m.code, out: m.out ?? "", err: m.err ?? "", cwd: m.cwd, ms: m.us / 1000, timedOut: m.timed_out ?? false, cut: m.cut ?? false, ...(m.ran === "simulated" ? { simulated: true } : {}) });

/** A folder with a Dockerfile as a tar file, without the history of git. */
async function packed(folder) {
  const [{ access }, { join }] = await Promise.all([import("node:fs/promises"), import("node:path")]);
  await access(join(folder, "Dockerfile")).catch(() => { throw new BloodhutError(`There is no Dockerfile in ${folder}.`); });
  return inTar(folder, [".git"], (data) => data);
}

/** Packs what is in a folder, and gives that to somebody. Everything in between is in a file, so it may be larger than the memory. */
async function inTar(folder, without, f) {
  const [{ mkdtemp, readdir, rm }, { tmpdir }, { join }] = await Promise.all([import("node:fs/promises"), import("node:os"), import("node:path")]);
  const dir = await mkdtemp(join(tmpdir(), "bloodhut-"));
  try {
    // One by one, and not as a dot: the folder there keeps its own rights.
    const names = (await readdir(folder)).filter((n) => !without.includes(n));
    await tar(["-czf", join(dir, "a"), "-C", folder, "--null", "-T", "-"], [names.map((n) => `./${n}\0`).join("")]);
    return await f(await contents(join(dir, "a")));
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
}

/** What is in a file. Node can't hold the largest ones in memory, so those stay where they are. */
async function contents(path) {
  const fs = await import("node:fs");
  return (await fs.promises.stat(path)).size < 1 << 30 ? new Uint8Array(await fs.promises.readFile(path)) : fs.openAsBlob(path);
}

/** Runs the tar of this computer. By itself it never writes outside of the folder that it is given. */
async function tar(args, input) {
  const [{ spawn }, { pipeline }] = await Promise.all([import("node:child_process"), import("node:stream/promises")]);
  // On a Mac it would otherwise add files of its own.
  const t = spawn("tar", args, { stdio: ["pipe", "ignore", "pipe"], env: { ...process.env, COPYFILE_DISABLE: "1" } });
  let err = "", broke;
  t.stderr.on("data", (d) => (err += d));
  const ended = new Promise((yes, no) => { t.on("error", no); t.on("close", yes); });
  // If tar stops listening it says why itself.
  const [code] = await Promise.all([ended, pipeline(input, t.stdin).catch((e) => { if (e instanceof BloodhutError) broke = e; })]);
  if (broke) throw broke;
  if (code !== 0) throw new BloodhutError(`This can't be packed or unpacked: ${err}`);
}

export class Hut {
  #home;

  constructor(home, now) {
    this.#home = home;
    this.#take(now);
  }

  #take({ sleep_after, delete_after, ...now }) {
    Object.assign(this, now);
    if (sleep_after !== undefined) this.sleepAfter = sleep_after;
    if (delete_after !== undefined) this.deleteAfter = delete_after;
    return this;
  }

  #at(rest = "") { return `/huts/${this.id}${rest}`; }
  #file(path, more = "") { return this.#at(`/files?path=${encodeURIComponent(path)}${more}`); }

  /** Runs a command, as `bash -c` does. The next one begins in the folder where this one ended. */
  async run(cmd, { cwd, env, stdin, user, timeout, onOut, onErr, keep = true, check = false, signal } = {}) {
    let file;
    if (isBytes(stdin)) {
      file = `/tmp/.hut-in-${word()}`;
      await this.write(file, stdin);
      stdin = undefined;
      // A command of its own, so that everything in it reads the same file.
      cmd = `{ ${cmd}\n} < ${file}`;
    }
    const body = only({ cmd, cwd, env, stdin, user, timeout_ms: timeout, stream: true });
    let out = "", err = "", last;
    try {
      for await (const m of lines(await this.#home.ask("POST", this.#at("/run"), { body, signal }), signal)) {
        if (m.error !== undefined) ended(m);
        if (m.code !== undefined) last = m;
        // A Mac says everything at once, at the end. Whoever listens may take their time, and then the command waits.
        if (m.out) { if (keep) out += m.out; await onOut?.(m.out); }
        if (m.err) { if (keep) err += m.err; await onErr?.(m.err); }
      }
    } finally {
      if (file) await this.remove(file).catch(() => {});
    }
    const result = said({ ...ended(last), out, err });
    this.cwd = result.cwd;
    if (check && result.code !== 0) throw new BloodhutError(`${cmd.split("\n")[0].slice(0, 100)} ended with ${result.code}${result.timedOut ? ", because it took too long" : ""}${err.trim() ? `: ${err.trim().slice(-500)}` : ""}`, { code: "command_failed", result });
    return result;
  }

  /** Starts something that goes on by itself, like a web server. */
  async start(cmd, { cwd, env, user } = {}) {
    const log = `/tmp/hut-${word()}.log`;
    // In a group of its own, so that it can be ended with everything that it started.
    const r = await this.run(`setsid "$(command -v bash || echo sh)" -c ${quoted(cmd)} > ${log} 2>&1 < /dev/null & echo $!`, { cwd, env, user, check: true });
    return new Background(this, Number(r.out.trim()), log, user);
  }

  async read(path) { return arriving((await this.#get(path, false)).text()); }

  async readBytes(path) { return new Uint8Array(await arriving((await this.#get(path, false)).arrayBuffer())); }

  /** Writes a file, and the folders above it. */
  async write(path, data, { mode } = {}) {
    await this.#home.json("PUT", this.#file(path, mode === undefined ? "" : `&mode=${typeof mode === "number" ? mode.toString(8) : mode}`), { body: data });
  }

  /** What is in a folder. */
  async files(path = ".") {
    return (await arriving((await this.#get(path, true)).json())).files;
  }

  /** The same address gives a file as it is, and says of a folder what is in it. */
  async #get(path, folder) {
    const r = await this.#home.ask("GET", this.#file(path));
    if ((r.headers.get("content-type") ?? "").startsWith("application/json") === folder) return r;
    await r.body?.cancel();
    throw new BloodhutError(folder ? `${path} is a file, and not a folder.` : `${path} is a folder.`, { status: 400, code: folder ? "not_a_folder" : "is_a_folder" });
  }

  /** Takes a file away, or a folder with everything in it. */
  async remove(path) { await this.#home.json("DELETE", this.#file(path)); }

  /** For a command, which may begin in any folder. */
  #whole(path) { return path.startsWith("/") ? path : `${this.folder}/${path}`; }

  /** Brings a file of this computer into the hut, or a folder with everything in it, under that name. */
  async upload(here, there) {
    const { stat } = await import("node:fs/promises");
    const s = await stat(here);
    if (!s.isDirectory()) return this.write(there, await contents(here), { mode: s.mode & 0o777 });
    const file = `/tmp/.hut-${word()}.tar.gz`, to = quoted(this.#whole(there));
    await inTar(here, [], (data) => this.write(file, data));
    // The files belong to who works in the hut, whatever number their owner has here.
    await this.run(`mkdir -p ${to} && tar -xzof ${file} -C ${to}; c=$?; rm -f ${file}; exit $c`, { cwd: "/", check: true });
  }

  /** Brings a file of the hut to this computer, or a folder with everything in it, under that name. */
  async download(there, here) {
    const [{ createWriteStream, promises: fs }, { pipeline }] = await Promise.all([import("node:fs"), import("node:stream/promises")]);
    const path = this.#whole(there);
    const r = await this.#get(path, false).catch((e) => { if (e.code !== "is_a_folder") throw e; });
    if (r) {
      // Half a file must not look like a whole one. Something like /dev/stdout stays what it is.
      const plain = await fs.stat(here).then((s) => s.isFile(), () => true), part = plain ? `${here}.part-${word()}` : here;
      try {
        await pipeline(pieces(r), createWriteStream(part));
        if (!plain) return;
        const mode = parseInt((await this.run(`stat -Lc %a ${quoted(path)} 2> /dev/null`, { cwd: "/" })).out, 8);
        if (mode) await fs.chmod(part, mode & 0o777);
        return await fs.rename(part, here);
      } catch (e) {
        if (plain) await fs.rm(part, { force: true });
        throw e;
      }
    }
    const file = `/tmp/.hut-${word()}.tar.gz`;
    try {
      await this.run(`tar -czf ${file} -C ${quoted(path)} .`, { cwd: "/", check: true });
      await fs.mkdir(here, { recursive: true });
      await tar(["-xzof", "-", "-C", here], pieces(await this.#get(file, false)));
    } finally {
      await this.remove(file).catch(() => {});
    }
  }

  /** Gives a port an address on the internet, for everybody who knows it. */
  async open(port) { return (await this.#home.json("POST", this.#at("/ports"), { body: { port } })).url; }

  async close(port) { await this.#home.json("DELETE", this.#at(`/ports/${port}`)); }

  /** Copies of this hut as it is now, with its memory and the programs that run in it. */
  async fork(count) {
    const { name, ...rest } = typeof count === "object" ? count : { count };
    const all = (await this.#home.json("POST", this.#at("/fork"), { body: only({ count: rest.count ?? 1, name }) })).huts.map((h) => new Hut(this.#home, h));
    return rest.count === undefined ? all[0] : all;
  }

  /** Saves it with its memory, and lets go of that. It wakes up by itself when somebody needs it. */
  async sleep() { return this.#take(await this.#home.json("POST", this.#at("/sleep"))); }
  async wake() { return this.#take(await this.#home.json("POST", this.#at("/wake"))); }
  async restart() { return this.#take(await this.#home.json("POST", this.#at("/restart"))); }

  /** How it is now. */
  async refresh() { return this.#take(await this.#home.json("GET", this.#at())); }

  async update({ sleepAfter, deleteAfter, ...rest }) {
    return this.#take(await this.#home.json("PATCH", this.#at(), { body: only({ ...rest, sleep_after: sleepAfter, delete_after: deleteAfter }) }));
  }

  /** Keeps it as a template, for others to begin from. With `memory` also what runs in it. */
  async save(name, { description, memory } = {}) { return this.#home.json("POST", this.#at("/save"), { body: only({ name, description, memory }) }); }

  /** What the program of its template says. */
  async logs(count) { return arriving((await this.#home.ask("GET", this.#at(`/logs${count ? `?lines=${count}` : ""}`))).text()); }

  async delete() { await this.#home.json("DELETE", this.#at()); }

  /** `await using hut = await bloodhut.create()` deletes it at the end. */
  async [Symbol.asyncDispose ?? Symbol.for("Symbol.asyncDispose")]() { await this.delete(); }
}

/** Something that runs by itself in a hut. */
class Background {
  #hut;
  #as;
  constructor(hut, pid, log, user) {
    this.#hut = hut;
    // Only who started it may end it.
    this.#as = { cwd: "/", user };
    this.pid = pid;
    this.log = log;
  }

  /** What it said until now. */
  async output() { return this.#hut.read(this.log); }

  async running() { return (await this.#hut.run(`kill -0 ${this.pid} 2> /dev/null`, this.#as)).code === 0; }

  async stop() { await this.#hut.run(`kill -- -${this.pid} 2> /dev/null || kill ${this.pid} 2> /dev/null; true`, this.#as); }
}

export default Bloodhut;
