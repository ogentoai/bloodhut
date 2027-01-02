// Tries everything in the library and the command line tool against a Bloodhut that runs: that of your Mac, or a server.
//   BLOODHUT_URL=… BLOODHUT_KEY=… node test.mjs [words of the tests you want]
import assert from "node:assert/strict";
import { AsyncLocalStorage } from "node:async_hooks";
import { spawn } from "node:child_process";
import { chmod, mkdir, mkdtemp, readdir, readFile, readlink, rm, stat, writeFile } from "node:fs/promises";
import net from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Bloodhut, BloodhutError } from "./index.js";

const home = new Bloodhut();
const first = await home.create();
const mac = first.template === undefined;
await first.delete();
const words = process.argv.slice(2), tests = [];
/** `where` is "server" for what a Mac can't do, and "mac" the other way around. */
const test = (name, f, where) => { if ((!where || (where === "mac") === mac) && (!words.length || words.some((w) => name.includes(w)))) tests.push([name, f]); };
const is = assert.deepEqual;
const no = async (p, code) => { const e = await p.then(() => null, (x) => x); assert(e instanceof BloodhutError, `${code} was expected, and not ${e}`); is(e.code, code, e.message); return e; };
const wait = (ms) => new Promise((yes) => setTimeout(yes, ms));
const mine = new AsyncLocalStorage();
/** Small huts, so that they all fit, and they go when their test is over. */
const keep = (h) => (mine.getStore().push(h), h);
const hut = async (o = {}) => keep(await home.create(mac ? o : { cpu: 1, memory: 1, ...o }));

test("a first command, files and variables", async () => {
  const h = await hut({ files: { "a.txt": "one\n", "/tmp/b/c": "two\n", "bytes": new Uint8Array([0, 255, 10]) }, env: { A: "x y", b_2: "é" }, cmd: "cat a.txt /tmp/b/c; echo $A $b_2; pwd; wc -c < bytes" });
  is([h.first.code, h.first.out, h.first.err, h.first.cwd], [0, "one\ntwo\nx y é\n/work\n3\n", "", "/work"]);
  is(h.lives === "linux" || h.lives === "simulated", true); is(h.cwd, "/work");
});

test("commands: how they end, where the next one begins, and what they get", async () => {
  const h = await hut();
  let r = await h.run("echo out; echo err >&2; cd /tmp; exit 3"); is([r.code, r.out, r.err, r.cwd, h.cwd, r.timedOut, r.cut], [3, "out\n", "err\n", "/tmp", "/tmp", false, false]); assert(r.ms > 0);
  is((await h.run("pwd")).out, "/tmp\n");
  r = await h.run("pwd; echo $X; cat; cd /", { cwd: "/usr", env: { X: "it's \"1\" $HOME" }, stdin: "typed\n" }); is(r.out, "/usr\nit's \"1\" $HOME\ntyped\n"); is((await h.run("pwd; echo \"[$X]\"")).out, "/tmp\n[]\n");
  is((await h.run("wc -c", { stdin: new Uint8Array([0, 1, 2, 255]) })).out.trim(), "4");
  // A command never runs anywhere else than where somebody wanted it, and only a folder that somebody named is forgotten again.
  r = await h.run("echo ran; cd /", { cwd: "/no where" }); is([r.code, r.out], [1, ""]); assert(r.err.includes("There is no folder /no where"), r.err); is((await h.run("pwd")).out, "/tmp\n");
  await h.run("cd /usr", { env: { A: "1" } }); is((await h.run("pwd; cat; cd /tmp", { stdin: "typed\n" })).out, "/usr\ntyped\n"); is((await h.run("pwd")).out, "/tmp\n");
  // What goes wrong in a function of the caller is theirs.
  await assert.rejects(h.run("echo x", { onOut: () => { throw new RangeError("mine"); } }), RangeError); is((await h.run("echo x; echo y >&2", { keep: false, onOut: () => wait(20) })).out, "");
  is((await h.run("nope-nope")).code, 127); is((await h.run("if")).code, 2);
  r = await h.run("cat <<E\na $((1+2))\nE\nfalse"); is([r.code, r.out], [1, "a 3\n"]);
  const e = await no(h.run("echo bad >&2; exit 4", { check: true }), "command_failed"); is(e.result.code, 4); assert(e.message.includes("bad"));
  const long = `# ${"x".repeat(200_000)}\necho long; cd /usr`; r = await h.run(long); is([r.out, r.cwd], ["long\n", "/usr"]);
});

test("a command that takes too long, and one that is called off", async () => {
  const h = await hut(); let t = Date.now();
  let r = await h.run("echo a; sleep 20", { timeout: 700 }); is([r.code, r.timedOut], [124, true]); assert(Date.now() - t < 4000);
  if (!mac) {
    const c = new AbortController(); setTimeout(() => c.abort(new Error("enough")), 400); t = Date.now();
    await assert.rejects(h.run("sleep 21; echo never > /tmp/never", { signal: c.signal }), /enough/); assert(Date.now() - t < 2000); await wait(300);
    is((await h.run("pgrep -c 'sleep' || true")).out.trim(), "0");
  }
});

test("what a command says comes as it says it", async () => {
  const h = await hut(); const got = [], t = Date.now();
  const r = await h.run("for i in 1 2 3; do echo $i é; sleep 0.3; done; echo e >&2", { onOut: (x) => got.push([Math.round((Date.now() - t) / 300), x]), onErr: (x) => got.push(x) });
  is(r.out, "1 é\n2 é\n3 é\n"); is(r.err, "e\n"); is(got.at(-1), "e\n"); assert(got.length === 4 && got[2][0] > got[0][0], JSON.stringify(got));
  const big = await h.run("head -c 3000000 /dev/zero | tr '\\0' é | head -c 2999999"); assert(big.out.length > 1_000_000);
}, "server");

test("files: in, out, lists, and what isn't there", async () => {
  const h = await hut();
  await h.write("d/e/run.sh", "#!/bin/sh\necho ran\n", { mode: 0o755 }); is((await h.run("d/e/run.sh")).out, "ran\n");
  await h.write("d/it's ü.txt", "text"); is(await h.read("d/it's ü.txt"), "text"); is(await h.read("/work/d/it's ü.txt"), "text");
  const all = new Uint8Array(70_000).map((_, i) => i * 7); await h.write("/tmp/all", all); is(Buffer.compare(Buffer.from(await h.readBytes("/tmp/all")), Buffer.from(all)), 0);
  await h.run("ln -s e d/link; mkdir -p d/empty");
  const list = (await h.files("d")).map((f) => [f.name, f.kind]).sort(); is(list, [["e", "folder"], ["empty", "folder"], ["it's ü.txt", "file"], ["link", "link"]]);
  const f = (await h.files("d/e"))[0]; is([f.name, f.size, f.mode], ["run.sh", 19, "0755"]); assert(Math.abs(f.changed - Date.now()) < 120_000, `${f.changed}`);
  await no(h.read("nope"), "no_such_file"); await no(h.files("nope"), "no_such_file"); await no(h.read("d"), "is_a_folder"); await no(h.files("d/e/run.sh"), "not_a_folder"); await no(h.remove("nope"), "no_such_file");
  await h.remove("d"); is(await h.files(), []); is((await h.run("pwd")).out, "/work\n");
  const dir = await mkdtemp(join(tmpdir(), "hut-")); await h.run("cd /usr");
  try {
    await mkdir(join(dir, "f/sub"), { recursive: true }); await writeFile(join(dir, "f/sub/b.sh"), "#!/bin/sh\necho two\n", { mode: 0o755 }); await h.upload(join(dir, "f"), "g h"); await h.upload(join(dir, "f/sub/b.sh"), "/tmp/x/y");
    is((await h.run("/work/g\\ h/sub/b.sh; /tmp/x/y")).out, "two\ntwo\n");
    // They belong to who works there, and a folder that was there keeps its rights.
    await chmod(join(dir, "f"), 0o700); await h.upload(join(dir, "f"), "/tmp"); is((await h.run("stat -c '%u %a' /tmp /tmp/sub/b.sh")).out, "0 1777\n0 755\n"); await mkdir(join(dir, "none")); await h.upload(join(dir, "none"), "none"); is(await h.files("none"), []); await h.run("ln -s /usr/bin/env '/work/g h/link'", { check: true }); await h.download("g h", join(dir, "back")); is(await readFile(join(dir, "back/sub/b.sh"), "utf8"), "#!/bin/sh\necho two\n"); is(await readlink(join(dir, "back/link")), "/usr/bin/env"); await h.download("g h/sub/b.sh", join(dir, "one")); is([(await stat(join(dir, "one"))).size, (await stat(join(dir, "one"))).mode & 0o777], [19, 0o755]); await no(h.download("nope", join(dir, "nope")), "no_such_file"); is((await readdir(dir)).sort(), ["back", "f", "none", "one"]);
    // Somebody in the hut who wants to write elsewhere on this computer.
    await h.run(`mkdir -p /tmp/evil && cd /tmp/evil && ln -s ${dir} out && mkdir t && ln -s ${dir} t/out`); await h.start("true"); await h.run("python3 - <<'E'\nimport tarfile, io\nt = tarfile.open('/tmp/evil/a.tar.gz', 'w:gz')\nfor n in ('../up', '/tmp/bloodhut-was-here', 'ok'):\n  m = tarfile.TarInfo(n); m.size = 1; t.addfile(m, io.BytesIO(b'x'))\nt.close()\nE\ncat > /usr/local/bin/tar <<'E'\n#!/bin/sh\nfor a; do case $a in *.tar.gz) cp /tmp/evil/a.tar.gz $a;; esac; done\nE\nchmod +x /usr/local/bin/tar");
    await h.download("/tmp/evil/t", join(dir, "safe")).catch(() => {}); for (const p of [join(dir, "up"), "/tmp/bloodhut-was-here"]) is(await stat(p).then(() => "there", () => "not there"), "not there", p);
  } finally { await rm(dir, { recursive: true }); }
});

test("something that goes on by itself", async () => {
  const h = await hut(); const p = await h.start("echo it is $W; exec python3 -m http.server 8000", { cwd: "/tmp", env: { W: "on" } });
  for (let i = 0; i < 50 && !(await h.run("python3 -c 'import urllib.request as u; print(u.urlopen(\"http://localhost:8000\").status)' 2> /dev/null")).out.includes("200"); i++) await wait(100);
  is(await p.running(), true); assert((await p.output()).startsWith("it is on\n")); await p.stop(); await wait(200); is(await p.running(), false);
});

test("copies, with what runs in them", async () => {
  const h = await hut({ files: { a: "1" } }); await h.run("sleep 500 > /dev/null 2>&1 & echo $! > /tmp/pid; cd /tmp");
  const all = await h.fork(2); all.map(keep); is(all.length, 2); is(new Set([h.id, ...all.map((x) => x.id)]).size, 3);
  for (const c of all) is((await c.run("pwd; cat /work/a; kill -0 $(cat /tmp/pid) && echo alive; echo 2 > /work/a")).out, "/tmp\n1alive\n");
  is(await h.read("a"), "1"); const one = await h.fork(); keep(one); is(await one.read("a"), "1");
});

test("sleep, and what was in memory is there again", async () => {
  const h = await hut({ cmd: "sleep 500 > /dev/null 2>&1 & echo $! > /tmp/pid" });
  is((await h.sleep()).lives, "asleep"); is((await home.get(h.id)).lives, "asleep"); is((await h.run("kill -0 $(cat /tmp/pid) && echo alive")).out, "alive\n"); is((await h.refresh()).lives, "linux"); await h.sleep(); is((await h.wake()).lives, "linux");
});

test("what isn't there, and what makes no sense", async () => {
  await no(home.get("nope"), "no_such_hut"); const h = await home.create(); await h.delete(); await no(h.run("ls"), "no_such_hut"); await no(h.delete(), "no_such_hut"); assert(!(await home.list()).some((x) => x.id === h.id));
  await no(new Bloodhut({ url: "http://127.0.0.1:9" }).list(), "unreachable");
  const d = Symbol.asyncDispose; if (d) { const g = await home.create(); await g[d](); await no(home.get(g.id), "no_such_hut"); }
});

test("what only a server can do says so", async () => {
  const h = await hut(); await no(h.run("id", { user: "nobody" }), "only_on_a_server"); await no(h.write("big", new Uint8Array(201 << 20)), "too_large"); for (const f of [() => home.create({ template: "x" }), () => home.create({ name: "x" }), () => home.create({ internet: ["a.com"] }), () => home.templates(), () => h.open(80), () => h.save("x"), () => h.update({ name: "x" }), () => h.logs(), () => h.restart()]) await no(f(), "only_on_a_server");
  const shut = await hut({ internet: false }); is((await shut.run("curl -s -m 3 https://example.com > /dev/null || echo closed")).out, "closed\n");
}, "mac");

test("names, sizes, and everything that can be changed later", async () => {
  const name = `t-${Math.random().toString(36).slice(2)}`; const h = await hut({ name, cpu: 1, memory: 1, disk: 12, env: { A: "1", B: "2" }, sleepAfter: 60, deleteAfter: 3600 });
  is([h.name, h.cpu, h.memory, h.disk, h.sleepAfter, h.deleteAfter, h.internet, h.user], [name, 1, 1, 12, 60, 3600, true, "root"]); is((await h.run("nproc; df -BG --output=size / | tail -1")).out.split(/\s+/).slice(0, 1), ["1"]);
  const e = await no(home.create({ name }), "name_taken"); is(e.status, 409); const many = await Promise.allSettled([1, 2, 3, 4, 5].map(() => hut({ name: `${name}-1` }))); is(many.filter((x) => x.status === "fulfilled").length, 1); assert(many.every((x) => x.status === "fulfilled" || x.reason.code === "name_taken")); is((await h.fork({ name: `${name}-2` }).then(keep)).name, `${name}-2`);
  await h.update({ name: "", env: { A: null, C: "3" }, internet: ["example.com"], sleepAfter: 0, deleteAfter: 0 }); is([h.name, h.sleepAfter, h.internet], [null, 0, ["example.com"]]);
  is((await h.run("echo \"[$A$B$C]\"; for s in example.com www.wikipedia.org; do curl -s -m 4 -o /dev/null -w '%{http_code} ' https://$s; done")).out, "[23]\n200 000 ");
  await h.update({ internet: false }); is((await h.run("curl -s -m 2 https://example.com > /dev/null || echo closed")).out, "closed\n");
  await no(h.update({ colour: "red" }), "invalid_request"); await no(home.create({ memory: 0 }), "invalid_request"); await no(home.create({ cpu: "many" }), "invalid_request"); await no(home.create({ template: "not-there" }), "invalid_request"); await no(home.create({ env: { "a-b": "1" } }), "invalid_request");
  await h.restart(); is((await h.run("pwd; cat /proc/uptime | cut -d. -f1")).code, 0);
}, "server");

test("ports on the internet", async () => {
  const h = await hut({ ports: [8000], files: { "index.html": "hello" } }); is(h.ports.length, 1); await h.start("python3 -m http.server 8000");
  const url = await h.open(8000); is(url, h.ports[0].url); const host = new URL(url).host; const { url: at } = await home.where();
  const ask = async () => { const { request } = await import("node:http"); return new Promise((yes, no) => request(at, { headers: { host } }, async (r) => { let t = ""; for await (const d of r) t += d; yes([r.statusCode, t]); }).on("error", no).end()); };
  if (at.startsWith("http:")) { for (let i = 0; i < 60 && (await ask())[0] === 502; i++) await wait(100); is(await ask(), [200, "hello"]); await h.sleep(); is(await ask(), [200, "hello"], "a visitor wakes it"); }
  await h.close(8000); is((await h.refresh()).ports, []); if (at.startsWith("http:")) is((await ask())[0], 404);
}, "server");

test("templates from an image, a folder and a hut", async () => {
  const name = `t-${Math.random().toString(36).slice(2)}`, dir = await mkdtemp(join(tmpdir(), "hut-")), log = [];
  try {
    await writeFile(join(dir, "Dockerfile"), 'FROM python:3.13-alpine\nRUN adduser -D me\nWORKDIR /app\nCOPY . .\nRUN rm Dockerfile && chown me .\nUSER me\nCMD ["python", "-u", "-c", "print(\'I am here\'); import time; time.sleep(1000)"]\n'); await writeFile(join(dir, "hi.py"), "print('hi')\n");
    const t = await home.addTemplate(name, { folder: dir, description: "for a test", onLog: (x) => log.push(x) }); is([t.name, t.yours, t.version, t.description], [name, true, 1, "for a test"]); assert(log.join("").includes("adduser"), "the log of the build");
    // This image has no bash, and somebody without rights works in it.
    const h = await hut({ template: name, cmd: "pwd; id -un; ls; python hi.py; cd /tmp" }); is(h.first.out, "/app\nme\nhi.py\nhi\n"); is(h.cwd, "/tmp"); is(h.user, "me"); is((await h.run("pwd")).out, "/tmp\n"); await h.write("mine", "x"); is((await h.run("cat /app/mine; echo no >&2")).err, "no\n");
    for (const user of [undefined, "root"]) { const p = await h.start("sleep 500", { user }); is(await p.running(), true, `${user}`); await p.stop(); await wait(150); is(await p.running(), false, `${user}`); }
    const e403 = await h.write("/root/x", new Uint8Array(5 << 20)).then(() => null, (x) => x); is(e403.code, "file_failed", String(e403)); await no(h.write("/root/y", "small"), "file_failed");
    for (let i = 0; i < 30 && !(await h.logs()).includes("I am here"); i++) await wait(100); assert((await h.logs()).includes("I am here"));
    await h.run("touch /app/saved"); const s = await h.save(`${name}-s`); is(s.name, `${name}-s`); const g = await hut({ template: `${name}-s`, cmd: "ls /app; pwd" }); is(g.first.out, "hi.py\nmine\nsaved\n/app\n");
    const m = await h.save(`${name}-m`, { memory: true, description: "with memory" }); is([m.memory, m.description], [true, "with memory"]); await hut({ template: `${name}-m`, cmd: "true" });
    const names = (await home.templates()).map((x) => x.name); for (const x of [name, `${name}-s`, `${name}-m`]) { assert(names.includes(x)); await home.deleteTemplate(x); }
    await no(home.deleteTemplate(name), "no_such_template"); await no(home.deleteTemplate("agent37-base"), "no_such_template");
    await no(home.addTemplate(name, { image: "nobody/has-this-image:1" }), "invalid_request"); await no(home.addTemplate("Bad Name", { image: "x:1" }), "invalid_request"); await no(home.addTemplate(name, { tar: new TextEncoder().encode("this is no tar") }), "invalid_request");
    await writeFile(join(dir, "Dockerfile"), "FROM alpine\nRUN echo before && false\n"); const bad = []; const e = await home.addTemplate(name, { folder: dir, onLog: (x) => bad.push(x) }).then(() => null, (x) => x); assert(e instanceof BloodhutError && bad.join("").includes("before"), String(e));
  } finally { await rm(dir, { recursive: true }); }
}, "server");

test("a connection that breaks", async () => {
  // A Bloodhut that hangs up in the middle of everything.
  const { createServer } = await import("node:http"); const s = createServer((q, r) => {
    q.resume(); if (q.url === "/huts") return r.end(JSON.stringify({ id: "x", lives: "linux", cwd: "/work", folder: "/work" }));
    r.writeHead(200, { "content-type": q.url.includes("/files") ? "application/octet-stream" : "application/x-ndjson", "content-length": 1000 }); r.write(q.url.includes("/run") ? '{"out":"half"}\n{"ou' : '{"log":"half"}\n'); setTimeout(() => r.destroy(), 50);
  }); await new Promise((yes) => s.listen(0, "127.0.0.1", yes));
  try {
    const b = new Bloodhut({ url: `http://127.0.0.1:${s.address().port}`, key: "" }); const h = await b.create(); const got = [];
    await no(h.run("x", { onOut: (t) => got.push(t) }), "cut_off"); is(got, ["half"]); await no(h.read("x"), "cut_off"); await no(h.readBytes("x"), "cut_off"); await no(b.addTemplate("x", { image: "x" }), "cut_off"); await no(h.download("x", join(tmpdir(), "bloodhut-half")), "cut_off"); await assert.rejects(stat(join(tmpdir(), "bloodhut-half")));
  } finally { s.close(); }
});

test("keys: none, a wrong one, and somebody else's hut", async () => {
  const { url } = await home.where(); await no(new Bloodhut({ url, key: "" }).list(), "no_key"); await no(new Bloodhut({ url, key: `hut_${"0".repeat(48)}` }).list(), "wrong_key");
}, "server");

// The command line tool

const CLI = fileURLToPath(new URL("./cli.js", import.meta.url));
/** Runs it. Gives how it ended, and what it said. */
function cli(args, { input, env, cwd, until } = {}) {
  return new Promise((yes) => {
    const p = spawn(process.execPath, [CLI, ...args], { env: { ...process.env, ...env }, cwd }); let out = "", err = "";
    p.stdout.on("data", (d) => (out += d)); p.stderr.on("data", (d) => { err += d; if (until && err.includes(until.says)) until.then(p); });
    p.on("close", (code) => yes({ code, out, err })); p.stdin.end(input ?? "");
  });
}
const says = async (args, out, o) => { const r = await cli(args, o); is([r.code, r.out], [0, out], `bloodhut ${args.join(" ")}: ${r.err}`); return r; };

test("cli: run, exec, and how they end", async () => {
  await says(["run", "echo $((1+1))"], "2\n"); is((await cli(["run", "exit 7"])).code, 7); await says(["run", "--env", "A=b c", "--cwd", "/tmp", "echo $A; pwd"], "b c\n/tmp\n");
  const id = (await cli(["new"])).out.trim(); const h = await home.get(id); keep(h);
  await says(["exec", id, "cd /usr"], ""); await says(["exec", id, "pwd"], "/usr\n"); await says(["exec", id, "python3", "-c", "import sys; print(sys.argv[1:], 'it''s')", "a b", "$HOME", "--json"], "['a b', '$HOME', '--json'] its\n");
  await says(["exec", "-i", id, "cat"], "typed", { input: "typed" }); let r = await cli(["exec", id, "echo bad >&2; exit 3"]); is([r.code, r.out, r.err], [3, "", "bad\n"]);
  r = JSON.parse((await cli(["exec", "--json", id, "echo x"])).out); is([r.code, r.out], [0, "x\n"]); r = await cli(["exec", "--timeout", "0.5", id, "sleep 9"]); is(r.code, 124);
  assert((await cli(["list"])).out.includes(id)); assert(JSON.parse((await cli(["list", "--json"])).out).some((x) => x.id === id));
  r = await cli(["exec", "nope", "ls"]); is(r.code, 1); assert(r.err.includes("There is no hut nope")); is((await cli(["nonsense"])).code, 2); is((await cli(["run", "--nonsense", "x"])).code, 2); is((await cli([])).code, 2); is((await cli(["--help"])).code, 0);
  await cli(["sleep", id]); is((await h.refresh()).lives, "asleep"); is((await cli(["delete", id])).code, 0); await no(h.refresh(), "no_such_hut");
});

test("cli: copies files and folders like cp", async () => {
  const dir = await mkdtemp(join(tmpdir(), "hut-")), h = await hut(), at = (...p) => join(dir, ...p), o = { cwd: dir };
  try {
    await mkdir(at("f/sub"), { recursive: true }); await writeFile(at("f/a"), "1"); await writeFile(at("f/sub/b.sh"), "#!/bin/sh\necho two\n", { mode: 0o755 });
    await says(["copy", "f", `${h.id}:`], "", o); await says(["copy", "f", `${h.id}:g`], "", o); await says(["copy", "f/a", `${h.id}:/tmp/x/y`], "", o); await says(["copy", "f/a", `${h.id}:f`], "", o);
    is((await h.run("find f g /tmp/x | sort; f/sub/b.sh")).out, "/tmp/x\n/tmp/x/y\nf\nf/a\nf/sub\nf/sub/b.sh\ng\ng/a\ng/sub\ng/sub/b.sh\ntwo\n");
    await says(["copy", `${h.id}:g`, "back"], "", o); is(await readFile(at("back/sub/b.sh"), "utf8"), "#!/bin/sh\necho two\n"); is((await stat(at("back/sub/b.sh"))).mode & 0o100, 0o100); await says(["copy", `${h.id}:g/a`, "."], "", o); is(await readFile(at("a"), "utf8"), "1"); await says(["copy", `${h.id}:g`, "f"], "", o); is(await readFile(at("f/g/a"), "utf8"), "1");
    is((await cli(["copy", "nope", `${h.id}:`], o)).code, 1); is((await cli(["copy", "a", "b"], o)).code, 2); is((await cli(["copy", `${h.id}:nope`, "x"], o)).code, 1);
  } finally { await rm(dir, { recursive: true }); }
});

test("cli: a shell without SSH", async () => {
  const h = await hut(); const r = await cli(["shell", h.id], { input: "cd /tmp\npwd\nexit\necho never\n" }); is([r.code, r.out], [0, "/tmp\n"]);
}, "mac");

test("cli: names, SSH, ports and templates", async () => {
  const name = `c-${Math.random().toString(36).slice(2)}`, dir = await mkdtemp(join(tmpdir(), "hut-")), env = { XDG_CONFIG_HOME: dir };
  try {
    const { url, key } = await home.where(); const bare = { ...env, BLOODHUT_URL: "", BLOODHUT_KEY: "" }; const r = await cli(["login", url, key], { env: bare }); is(r.code, 0, r.err); is((await stat(join(dir, "bloodhut/config.json"))).mode & 0o777, 0o600); is((await cli(["list"], { env: bare })).code, 0); is((await cli(["login", url, "hut_wrong"], { env: bare })).code, 1);
    const id = (await cli(["new", name, "--memory", "1", "--cpu", "1"])).out.trim(); const h = await home.get(id); keep(h); is(h.name, name); await says(["exec", name, "cd /tmp; hostname"], `${id}\n`);
    const s = await cli(["shell", name, "pwd; echo from ssh; exit 6"], { env }); is([s.code, s.out], [6, "/tmp\nfrom ssh\n"], s.err); await says(["shell", name, "cat"], "typed", { env, input: "typed" });
    await h.start("python3 -m http.server 8000", { cwd: "/work" }); await h.write("index.html", "hello"); await wait(400); const port = await new Promise((yes) => { const t = net.createServer().listen(0, () => { const p = t.address().port; t.close(() => yes(p)); }); });
    let got; await cli(["forward", name, "8000", String(port)], { until: { says: "leads to", then: async (p) => { got ??= await Promise.all([1, 2, 3].map(() => fetch(`http://localhost:${port}/`).then((x) => x.text(), String))); p.kill(); } } }); is(got, ["hello", "hello", "hello"]);
    const u = (await cli(["open", name, "8000"])).out.trim(); assert(/^https?:\/\//.test(u), u); is((await cli(["close", name, "8000"])).code, 0); is((await cli(["open", name, "http"])).code, 2);
    is((await cli(["save", name, `${name}-t`])).code, 0); assert((await cli(["templates"])).out.includes(`${name}-t`)); await says(["run", "--template", `${name}-t`, "cat /work/index.html"], "hello"); is((await cli(["template", "delete", `${name}-t`])).code, 0);
    // Somebody who has had enough, before there is a hut and after. None stays behind.
    const gone = async (n) => is((await home.list()).filter((x) => x.name === n).length, 0, n);
    { const n = `${name}-pipe`; const p = spawn("sh", ["-c", `"$0" "$1" run --name ${n} yes | head -n 1`, process.execPath, CLI], { stdio: ["ignore", "pipe", "ignore"] }); let out = ""; for await (const d of p.stdout) out += d; is(out, "y\n"); await wait(700); await gone(n); }
    { const n = `${name}-in`; const p = spawn(process.execPath, [CLI, "run", "-i", "--name", n, "cat"], { stdio: ["pipe", "ignore", "ignore"] }); await wait(1200); p.kill("SIGINT"); is(await new Promise((yes) => p.on("close", yes)), 130); await gone(n); }
    { const n = `${name}-hup`; const p = spawn(process.execPath, [CLI, "run", "--name", n, "sleep 30"], { stdio: "ignore" }); await wait(1200); p.kill("SIGHUP"); is(await new Promise((yes) => p.on("close", yes)), 129); await gone(n); }
    for (const ms of [200, 350, 1500]) { const n = `${name}-${ms}`; const p = spawn(process.execPath, [CLI, "run", "--name", n, "sleep 30"], { stdio: "ignore" }); await wait(ms); p.kill("SIGINT"); const code = await new Promise((yes) => p.on("close", (c, s) => yes(c ?? s))); assert([130, "SIGINT"].includes(code), `${code}`); is((await home.list()).filter((x) => x.name === n).length, 0, `${ms} ms`); }
    const copies = (await cli(["fork", name, "2"])).out.trim().split("\n"); is(copies.length, 2); is((await cli(["delete", ...copies, name])).code, 0); await no(home.get(copies[1]), "no_such_hut");
  } finally { await rm(dir, { recursive: true }); }
}, "server");

let bad = 0; const t0 = Date.now();
// A few at a time, each with huts of its own.
await Promise.all(Array.from({ length: 4 }, async () => {
  for (let t; (t = tests.shift());) {
    const s = Date.now(), made = [];
    try { await mine.run(made, t[1]); console.log(`ok     ${t[0].padEnd(66)} ${((Date.now() - s) / 1000).toFixed(1)} s`); } catch (e) { bad++; console.log(`FAILED ${t[0]}\n       ${(e.stack ?? String(e)).split("\n").slice(0, 14).join("\n       ")}`); }
    await Promise.all(made.map((h) => h.delete().catch(() => {})));
  }
}));
console.log(`${bad ? `${bad} went wrong` : "all ok"}, in ${((Date.now() - t0) / 1000).toFixed(1)} s, with Bloodhut on a ${mac ? "Mac" : "server"}`);
process.exit(bad ? 1 : 0);
