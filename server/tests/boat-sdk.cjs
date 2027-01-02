// Uses boat's own library for JavaScript with our server. It only gets another address.
//   KEY=boat_… BASE=https://api.hut.test/api/v1 SDK=/path/to/@boatdev/sdk node boat-sdk.cjs
const B = require(process.env.SDK), fs = require('fs'), os = require('os'), path = require('path');
const config = new B.Configuration({ basePath: process.env.BASE, accessToken: process.env.KEY });
const api = new (B.BoatApi || B.SandboxApi)(config);
const is = (a, b, what) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${what}: ${JSON.stringify(a)} and not ${JSON.stringify(b)}`); };
const all = async g => { const r = []; for await (const x of g) r.push(x); return r; };
const say = (what, t) => console.log(what.padEnd(34), 'ok,', Date.now() - t, 'ms');
(async () => {
  let t = Date.now();
  const made = await api.create({ createSandboxRequest: { type: 'small', ttlSeconds: 600, labels: { from: 'sdk' } } });
  const sandboxId = made.sandbox.id;
  try {
    const s = await B.waitUntilReady(api, sandboxId, { intervalMs: 50 }); is(s.type, 'small', 'type'); say('create, waitUntilReady', t); t = Date.now();
    const r = await B.execCommand(api, sandboxId, 'echo hello; exit 2'); is([r.stdout, r.exitCode], ['hello\n', 2], 'execCommand'); say('execCommand', t); t = Date.now();
    await B.writeText(api, sandboxId, 'x/y.txt', 'text é'); is(await B.readText(api, sandboxId, 'x/y.txt'), 'text é', 'readText'); say('writeText, readText', t); t = Date.now();
    let f = await all(B.streamCommand(api, sandboxId, 'for i in 1 2 3; do echo $i; sleep 0.05; done')); is([f[0].type, f.filter(x => x.type === 'stdout').map(x => x.data).join(''), f.at(-1).exitCode], ['started', '1\n2\n3\n', 0], 'streamCommand'); say('streamCommand', t); t = Date.now();
    f = await all(B.runCommand(api, sandboxId, 'for i in 1 2 3; do echo $i; sleep 0.3; done; exit 7')); is([f.filter(x => x.type === 'stdout').map(x => x.data).join(''), f.at(-1).type, f.at(-1).exitCode], ['1\n2\n3\n', 'exit', 7], 'runCommand'); say('runCommand', t); t = Date.now();
    const d = fs.mkdtempSync(path.join(os.tmpdir(), 'boat-')); fs.writeFileSync(path.join(d, 'a'), 'A'); fs.mkdirSync(path.join(d, 'b')); fs.writeFileSync(path.join(d, 'b/c'), 'x'.repeat(3e6));
    await B.pushDir(api, sandboxId, d, 'repo'); is((await B.execCommand(api, sandboxId, 'cat repo/a; wc -c < repo/b/c')).stdout, 'A3000000\n', 'pushDir');
    const e = path.join(d, 'back'); await B.pullDir(api, sandboxId, 'repo', e); is(fs.statSync(path.join(e, 'b/c')).size, 3e6, 'pullDir'); say('pushDir, pullDir', t); t = Date.now();
    const h = await api.hostPort({ sandboxId, hostPortRequest: { port: 3000 } }); is(/_token=/.test(h.url), true, 'hostPort');
    const many = await B.createMany(api, [{ type: 'small', ttlSeconds: 300 }, { type: 'small', ttlSeconds: 300 }]); is(many.length, 2, 'createMany'); for (const m of many) await B.stopAndRemove(api, m.id || m.sandbox.id, { delete: true }); say('createMany', t); t = Date.now();
    await api.stop({ sandboxId }); for (;;) { const x = (await api.get({ sandboxId })).sandbox; if (x.state === 'archived') break; await new Promise(r => setTimeout(r, 50)); }
    await api.resume({ sandboxId, resumeRequest: {} }); is((await B.execCommand(api, sandboxId, 'cat x/y.txt')).stdout, 'text é', 'after a resume'); say('stop, resume', t); t = Date.now();
    try { await api.get({ sandboxId: 'bx_22222222' }); throw new Error('no error'); } catch (e) { is(e.response && e.response.status, 404, 'an unknown sandbox'); }
  } finally { await B.stopAndRemove(api, sandboxId, { delete: true }); }
  say('stopAndRemove', t); console.log('all ok');
})().catch(async e => { console.error('FAILED', e.message, e.response ? await e.response.text().catch(() => '') : ''); process.exit(1); });
