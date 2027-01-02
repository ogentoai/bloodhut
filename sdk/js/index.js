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
const isBytes = (x) => x instanceof Uint8Array || x instanceof ArrayBuffer;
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
    if (body !== undefined && typeof body !== "string" && !isBytes(body) && !(globalThis.ReadableStream && body instanceof ReadableStream)) {
      body = JSON.stringify(body);
      h["content-type"] = "application/json";
    }
    let r;
    try {
      r = await this.#where.fetch(url + path, { method, headers: h, body, signal, ...(globalThis.ReadableStream && body instanceof ReadableStream ? { duplex: "half" } : {}) });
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
    return r.status === 204 ? undefined : r.json();
  }

  async create(o = {}) {
    const { sleepAfter, deleteAfter, timeout, signal, files = {}, ...rest } = o;
    // What isn't text goes in afterwards.
    const text = {}, bytes = [];
    for (const [path, data] of Object.entries(files)) if (isBytes(data)) bytes.push([path, data]); else text[path] = data;
    const late = bytes.length > 0 && rest.cmd !== undefined;
    const body = only({ ...rest, cmd: late ? undefined : rest.cmd, files: Object.keys(text).length ? text : undefined, sleep_after: sleepAfter, delete_after: deleteAfter, timeout_ms: late ? undefined : timeout });
    const hut = new Hut(this, await this.json("POST", "/huts", { body, signal }));
    if (hut.first) hut.first = said(hut.first);
    try {
      for (const [path, data] of bytes) await hut.write(path, data);
      if (late) hut.first = await hut.run(rest.cmd, { timeout });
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
    for await (const m of lines(r)) if (m.log !== undefined) onLog?.(m.log); else last = m;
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

/** What comes in, line by line, each of them JSON. Empty ones are only signs of life. */
async function* lines(r) {
  const letters = new TextDecoder();
  let rest = "";
  const reader = r.body.getReader();
  try {
    while (true) {
      const { done, value } = await reader.read();
      rest += done ? letters.decode() : letters.decode(value, { stream: true });
      const all = rest.split("\n");
      rest = done ? "" : all.pop();
      for (const l of all) if (l.trim()) yield JSON.parse(l);
      if (done) return;
    }
  } finally {
    // Whoever stops listening also hangs up.
    await reader.cancel().catch(() => {});
  }
}

const said = (m) => ({ code: m.code, out: m.out ?? "", err: m.err ?? "", cwd: m.cwd, ms: m.us / 1000, timedOut: m.timed_out ?? false, cut: m.cut ?? false, ...(m.ran === "simulated" ? { simulated: true } : {}) });

/** A folder with a Dockerfile as a tar file, without the history of git. */
async function packed(folder) {
  const [{ access }, { join }] = await Promise.all([import("node:fs/promises"), import("node:path")]);
  await access(join(folder, "Dockerfile")).catch(() => { throw new BloodhutError(`There is no Dockerfile in ${folder}.`); });
  return tar(["-czf", "-", "--exclude", "./.git", "-C", folder, "."]);
}

/** Runs the tar of this computer. By itself it never writes outside of the folder that it is given. */
async function tar(args, input) {
  const { spawn } = await import("node:child_process");
  return new Promise((yes, no) => {
    // On a Mac it would otherwise add files of its own.
    const t = spawn("tar", args, { env: { ...process.env, COPYFILE_DISABLE: "1" } }), out = [], err = [];
    t.stdout.on("data", (d) => out.push(d));
    t.stderr.on("data", (d) => err.push(d));
    t.stdin.on("error", () => {});
    t.on("error", no);
    t.on("close", (code) => code === 0 ? yes(new Uint8Array(Buffer.concat(out))) : no(new BloodhutError(`This can't be packed or unpacked: ${Buffer.concat(err)}`)));
    t.stdin.end(input);
  });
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
  async run(cmd, { cwd, env, stdin, user, timeout, onOut, onErr, check = false, signal } = {}) {
    let file;
    if (isBytes(stdin)) {
      file = `/tmp/.hut-in-${word()}`;
      await this.write(file, stdin);
      stdin = undefined;
      // A command of its own, so that everything in it reads the same file.
      cmd = `{ ${cmd}\n} < ${file}`;
    }
    const body = only({ cmd, cwd, env, stdin, user, timeout_ms: timeout, stream: true });
    const r = await this.#home.ask("POST", this.#at("/run"), { body, signal });
    let out = "", err = "", last;
    try {
      for await (const m of lines(r)) {
        if (m.code !== undefined && m.error === undefined) last = m;
        else if (m.error !== undefined) ended(m);
        // A Mac says everything at once, at the end.
        if (m.out) { out += m.out; onOut?.(m.out); }
        if (m.err) { err += m.err; onErr?.(m.err); }
      }
    } catch (e) {
      if (signal?.aborted) throw signal.reason ?? e;
      throw e instanceof BloodhutError ? e : new BloodhutError(`The connection broke before the command ended (${e.cause?.code ?? e.message}).`, { code: "cut_off" });
    } finally {
      if (file) this.remove(file).catch(() => {});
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
    const r = await this.run(`setsid bash -c ${quoted(cmd)} > ${log} 2>&1 < /dev/null & echo $!`, { cwd, env, user, check: true });
    return new Background(this, Number(r.out.trim()), log);
  }

  async read(path) { return (await this.#get(path, false)).text(); }

  async readBytes(path) { return new Uint8Array(await (await this.#get(path, false)).arrayBuffer()); }

  /** Writes a file, and the folders above it. */
  async write(path, data, { mode } = {}) {
    await this.#home.json("PUT", this.#file(path, mode === undefined ? "" : `&mode=${typeof mode === "number" ? mode.toString(8) : mode}`), { body: data });
  }

  /** What is in a folder. */
  async files(path = ".") {
    return (await (await this.#get(path, true)).json()).files;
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
    const { readFile, stat } = await import("node:fs/promises");
    const s = await stat(here);
    if (!s.isDirectory()) return this.write(there, new Uint8Array(await readFile(here)), { mode: s.mode & 0o777 });
    const file = `/tmp/.hut-${word()}.tar.gz`, to = quoted(this.#whole(there));
    await this.write(file, await tar(["-czf", "-", "-C", here, "."]));
    await this.run(`mkdir -p ${to} && tar -xzf ${file} -C ${to}; c=$?; rm -f ${file}; exit $c`, { cwd: "/", check: true });
  }

  /** Brings a file of the hut to this computer, or a folder with everything in it, under that name. */
  async download(there, here) {
    const { mkdir, writeFile } = await import("node:fs/promises");
    const path = this.#whole(there);
    const data = await this.readBytes(path).catch((e) => { if (e.code !== "is_a_folder") throw e; });
    if (data) return writeFile(here, data);
    const file = `/tmp/.hut-${word()}.tar.gz`;
    await this.run(`tar -czf ${file} -C ${quoted(path)} .`, { cwd: "/", check: true });
    try {
      await mkdir(here, { recursive: true });
      await tar(["-xzf", "-", "-C", here], await this.readBytes(file));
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
  async logs(count) { return (await this.#home.ask("GET", this.#at(`/logs${count ? `?lines=${count}` : ""}`))).text(); }

  async delete() { await this.#home.json("DELETE", this.#at()); }

  /** `await using hut = await bloodhut.create()` deletes it at the end. */
  async [Symbol.asyncDispose ?? Symbol.for("Symbol.asyncDispose")]() { await this.delete(); }
}

/** Something that runs by itself in a hut. */
class Background {
  #hut;
  constructor(hut, pid, log) {
    this.#hut = hut;
    this.pid = pid;
    this.log = log;
  }

  /** What it said until now. */
  async output() { return this.#hut.read(this.log); }

  async running() { return (await this.#hut.run(`kill -0 ${this.pid} 2> /dev/null`, { cwd: "/" })).code === 0; }

  async stop() { await this.#hut.run(`kill -- -${this.pid} 2> /dev/null || kill ${this.pid} 2> /dev/null; true`, { cwd: "/" }); }
}

export default Bloodhut;
