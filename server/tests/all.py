#!/usr/bin/env python3
"""Asks a running server everything it should be able to do. Every test has sandboxes of its own, and they all run at once.

    KEY=sk_live_… DOMAIN=hut.test PORT=7474 python3 all.py [names of tests]

Needs a template called `node` with Node.js in it (bloodhut-server template add node node:24-trixie-slim), and only Python itself. Some tests
need more: PROXIES is the folder of proxies.py, and DATA the folder of the server, for who runs this as root on the server itself."""
import base64, concurrent.futures as cf, hashlib, hmac, http.client, json, os, socket, struct, subprocess, sys, threading, time, traceback

KEY = os.environ['KEY']; DOMAIN = os.environ.get('DOMAIN', 'hut.test'); PORT = int(os.environ.get('PORT', '7474'))
LOCAL = threading.local()


def mine():
    """The sandboxes of the test that runs in this thread."""
    if not hasattr(LOCAL, "mine"): LOCAL.mine = []
    return LOCAL.mine


class Bad(Exception):
    pass


def ask(method, path, body=None, heads=None, host=None, raw=False, wait=120):
    """One question. Gives the status, the answer and its heads."""
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=wait)
    h = {'Host': host or 'api.' + DOMAIN}
    if host is None: h['Authorization'] = 'Bearer ' + KEY
    h.update(heads or {})
    if body is not None and not isinstance(body, (bytes, str)): body = json.dumps(body); h.setdefault('Content-Type', 'application/json')
    c.request(method, path, body=body, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    if not raw:
        try: data = json.loads(data)
        except ValueError: data = data.decode('utf8', 'replace')
    return r.status, data, r


def is_(got, want, what=''):
    if got != want: raise Bad(f'{what or "answer"}: {got!r} and not {want!r}')


def has(text, part, what=''):
    if part not in text: raise Bad(f'{what or "answer"}: no {part!r} in {text!r}')


def ok(r, status=200):
    if r[0] != status: raise Bad(f'{r[0]} and not {status}: {str(r[1])[:600]}')
    return r[1]


def make(**more):
    b = ok(ask('POST', '/v1/instances', {'template': 'node', 'resources': {'cpu': 1, 'memory': 1, 'disk': 4}, **more}), 201)
    mine().append(b['id'])
    is_(b['status'], 'running')
    return b['id']


def sh(i, command, **more):
    r = ok(ask('POST', f'/v1/instances/{i}/exec', {'command': command, **more}))
    return r


def out(i, command, **more):
    r = sh(i, command, **more)
    if r.get('exit_code') != 0: raise Bad(f'{command!r} ended with {r}')
    return r['stdout']


def do(i, deed, body=None, status=200):
    return ok(ask('POST', f'/v1/instances/{i}/{deed}', body), status)


ECHO = r'''
const http = require('http'), crypto = require('crypto');
const s = http.createServer((q, r) => {
  let b = ''; q.on('data', d => b += d); q.on('end', () => {
    if (q.url.startsWith('/stream')) { r.writeHead(200, {'content-type': 'text/event-stream'}); let n = 0; const t = setInterval(() => { r.write(`data: ${n++}\n\n`); if (n == 5) { clearInterval(t); r.end(); } }, 100); return; }
    if (q.url.startsWith('/big')) { r.writeHead(200, {'content-length': 30000000}); r.end(Buffer.alloc(30000000, 'x')); return; }
    if (q.url.startsWith('/slow')) { setTimeout(() => r.end('slow'), 1500); return; }
    r.setHeader('set-cookie', 'mine=1'); r.setHeader('content-type', 'application/json');
    r.end(JSON.stringify({method: q.method, url: q.url, headers: q.headers, body: b.length > 1000 ? b.length : b}));
  });
});
s.on('upgrade', (q, k) => {
  const a = crypto.createHash('sha1').update(q.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest('base64');
  k.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + a + '\r\n\r\n');
  k.on('data', d => k.write(Buffer.from('got ' + d.length))); k.on('error', () => {});
});
s.listen(Number(process.argv[2] || 3000), process.argv[3] || '127.0.0.1');
'''


def serve(i, port=3000, where='127.0.0.1'):
    """A small web server in the sandbox that says back what it gets. It only listens on localhost, as many do."""
    code = base64.b64encode(ECHO.encode()).decode()
    out(i, f'echo {code} | base64 -d > /tmp/echo.js')
    sh(i, f'node /tmp/echo.js {port} {where}', background=True)
    for _ in range(100):
        if sh(i, f'node -e "require(\'net\').connect({port},\'{where}\').on(\'connect\',()=>process.exit(0)).on(\'error\',()=>process.exit(1))"')['exit_code'] == 0: return
        time.sleep(0.05)
    raise Bad('the web server in the sandbox never began')


def test_life():
    i = make(name='life', metadata={'a': 1}, env={'HELLO': 'there', 'EMPTY': ''})
    is_(out(i, 'echo "$HELLO-$EMPTY-$AGENT37_INSTANCE_ID"'), f'there--{i}\n')
    out(i, 'echo data > /root/file; echo system > /etc/file')
    is_(do(i, 'stop')['status'], 'stopped')
    is_(ask('POST', f'/v1/instances/{i}/exec', {'command': 'true'})[0], 400)
    is_(do(i, 'start')['status'], 'running')
    is_(out(i, 'cat /root/file /etc/file'), 'data\nsystem\n')
    is_(do(i, 'restart')['status'], 'running')
    is_(out(i, 'cat /root/file'), 'data\n')
    b = ok(ask('PATCH', f'/v1/instances/{i}', {'name': 'other', 'metadata': {'b': 2}, 'env': {'HELLO': None, 'MORE': 'yes'}, 'auto_sleep': True, 'idle_timeout_seconds': 600}))
    is_((b['name'], b['metadata'], b['auto_sleep'], b['idle_timeout_seconds']), ('other', {'a': 1, 'b': 2}, True, 600))
    do(i, 'restart')
    is_(out(i, 'echo "$HELLO.$MORE"'), '.yes\n')
    is_(ok(ask('DELETE', f'/v1/instances/{i}')), {'id': i, 'deleted': True})
    is_(ask('GET', f'/v1/instances/{i}')[0], 404)


def test_commands():
    i = make()
    r = sh(i, 'echo out; echo err >&2; exit 3')
    is_((r['exit_code'], r['stdout'], r['stderr'], r['truncated']), (3, 'out\n', 'err\n', False))
    is_(sh(i, 'kill -9 $$')['exit_code'], 137)
    r = sh(i, 'seq 1 200000'); is_(r['truncated'], True); has(r['stdout'], '[... truncated 764607 bytes ...]'); is_(r['stdout'][-7:], '200000\n')
    t = time.time(); is_(out(i, '(sleep 1; echo late) & echo now'), 'now\nlate\n'); is_(time.time() - t > 0.9, True)
    r = sh(i, 'sleep 30', background=True); is_(out(i, f'kill -0 {r["pid"]} && echo alive'), 'alive\n')
    a = sh(i, 'date +%s%N', name='one'); is_(sh(i, 'date +%s%N', name='one'), a)
    is_(ask('POST', f'/v1/instances/{i}/exec', {'command': 'other', 'name': 'one'})[0], 400)
    # Twenty at once.
    with cf.ThreadPoolExecutor(20) as p: is_(sorted(x['stdout'] for x in p.map(lambda n: sh(i, f'echo {n + 10}'), range(20))), [f'{n + 10}\n' for n in range(20)])
    is_(out(i, 'readlink /proc/1/exe >/dev/null; cat /proc/1/comm; ls /proc | grep -c "^[0-9]"').split()[0] != '', True)


def test_sleep():
    i = make()
    serve(i)
    sh(i, 'echo $$ > /tmp/pid; exec sleep 1000', background=True)
    time.sleep(0.2)
    is_(do(i, 'sleep')['status'], 'sleeping')
    is_(ok(ask('GET', f'/v1/instances/{i}'))['status'], 'sleeping')
    # A visitor wakes it, and its programs are still there.
    r = ask('GET', '/hi', heads={'X-Agent37-Key': KEY}, host=f'{i}-3000.{DOMAIN}')
    is_((r[0], r[1]['url']), (200, '/hi'))
    b = ok(ask('GET', f'/v1/instances/{i}')); is_((b['status'], b['status_reason']), ('running', None))
    is_(out(i, 'kill -0 $(cat /tmp/pid) && echo alive'), 'alive\n')
    now = float(out(i, 'date +%s.%N')); is_(abs(now - time.time()) < 1, True, 'the clock after sleep')
    # And again, with a command this time, and the network still works.
    for _ in range(3):
        do(i, 'sleep'); is_(out(i, 'echo back'), 'back\n')
    is_(out(i, 'node -e "fetch(\'https://example.com\').then(r=>console.log(r.status))"'), '200\n')
    ok(ask('PATCH', f'/v1/instances/{i}', {'auto_wake': False})); do(i, 'sleep')
    r = ask('GET', '/', heads={'X-Agent37-Key': KEY}, host=f'{i}-3000.{DOMAIN}'); is_((r[0], r[1]['error']), (409, 'auto_wake_disabled'))
    do(i, 'stop'); do(i, 'start'); is_(sh(i, 'kill -0 $(cat /tmp/pid) 2>/dev/null')['exit_code'] != 0, True)


def test_ports():
    i = make(); serve(i); h = f'{i}-3000.{DOMAIN}'; x = {'X-Agent37-Key': KEY}
    r = ask('GET', '/a?b=1', heads={**x, 'X-Agent37-Foo': '1', 'Authorization': 'Bearer app', 'Cookie': 'x=1; agent37_signed=zz'}, host=h)
    is_((r[0], r[1]['url'], r[1]['headers'].get('authorization'), r[1]['headers'].get('cookie')), (200, '/a?b=1', 'Bearer app', 'x=1'))
    is_([k for k in r[1]['headers'] if 'agent37' in k], []); is_(r[1]['headers']['host'], 'localhost:3000'); is_(r[1]['headers']['x-forwarded-host'], h)
    is_((r[2].getheader('X-Agent37-Proxied'), r[2].getheader('Content-Security-Policy'), r[2].getheader('Set-Cookie')), (i, 'frame-ancestors *', 'mine=1'))
    r = ask('GET', '/', host=h); is_((r[0], r[1]['error']), (401, 'invalid_api_key')); has(r[1]['message'], 'requires authentication')
    r = ask('GET', '/', heads={'X-Agent37-Key': 'sk_live_' + 'a' * 48}, host=h); is_(r[0], 401)
    # Links that were signed.
    u = ok(ask('POST', f'/v1/instances/{i}/signed-url', {'port': 3000, 'ttl_seconds': 120}))['url']
    path = '/' + u.split('/', 3)[3]
    r = ask('GET', '/deep' + path[1:] + '&z=1', host=h); is_((r[0], r[1]['url']), (200, '/deep?z=1'))
    c = [v for k, v in r[2].getheaders() if k == 'Set-Cookie' and 'agent37_signed' in v][0]; has(c, 'HttpOnly')
    is_(ask('GET', '/x', heads={'Cookie': c.split(';')[0]}, host=h)[0], 200)
    is_(ask('GET', path[:-2] + 'zz', host=h)[0], 401)
    is_(ask('GET', path, host=f'{i}-3001.{DOMAIN}')[0], 401, 'a link for another port')
    is_(ok(ask('POST', f'/v1/instances/{i}/signed-url/revoke', {'url': u})), {'revoked': True})
    is_(ask('GET', path, host=h)[0], 401, 'a link that was taken back')
    e = ok(ask('POST', f'/v1/instances/{i}/signed-url', {'port': 3000, 'embed': True}))['url'].split('/')[2].split(':')[0]
    r = ask('GET', '/e', host=e); is_((r[0], r[2].getheader('Referrer-Policy')), (200, 'same-origin'))
    # Ports that are public.
    p = ok(ask('POST', f'/v1/instances/{i}/public-ports', {'port': 3000, 'prefix': 'web', 'label': 'L'}), 201); is_(p['url'].split('://')[1].split(':')[0], f'web-{i}.{DOMAIN}')
    is_(ask('POST', '/w', body=b'hello', host=f'web-{i}.{DOMAIN}')[1]['body'], 'hello')
    is_(ask('POST', f'/v1/instances/{i}/public-ports', {'port': 3000})[0], 409)
    ok(ask('DELETE', f'/v1/instances/{i}/public-ports/3000')); is_(ask('GET', '/', host=f'web-{i}.{DOMAIN}')[0], 404)
    r = ask('GET', '/', heads=x, host=f'{i}-3999.{DOMAIN}'); is_((r[0], r[1]), (502, {'error': 'container_unreachable'}))
    is_(ask('GET', '/', heads=x, host=f'zzzzzzzzzz-3000.{DOMAIN}')[0], 404)
    is_(ask('GET', '/health', host=f'{i}.{DOMAIN}')[1], {'ok': True})
    # Large, slow, in pieces, and many at once.
    is_(len(ask('GET', '/big', heads=x, host=h, raw=True)[1]), 30000000)
    is_(ask('POST', '/up', body=b'y' * 5000000, heads=x, host=h)[1]['body'], 5000000)
    is_(ask('GET', '/stream', heads=x, host=h, raw=True)[1].count(b'data:'), 5)
    with cf.ThreadPoolExecutor(30) as q: is_({r[1] for r in q.map(lambda n: ask('GET', '/slow', heads=x, host=h), range(30))}, {'slow'})
    # A WebSocket.
    s = socket.create_connection(('127.0.0.1', PORT), timeout=20)
    s.sendall(f'GET /ws HTTP/1.1\r\nHost: {h}\r\nX-Agent37-Key: {KEY}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n'.encode())
    head = b''
    while b'\r\n\r\n' not in head: head += s.recv(4096)
    has(head.decode(), '101 Switching'); has(head.decode(), 's3pPLMBiTxaQ9kYGzzhZRbK+xOo=')
    s.sendall(b'12345'); is_(s.recv(100), b'got 5'); time.sleep(0.5); s.sendall(b'123'); is_(s.recv(100), b'got 3'); s.close()


# Answers that end when the program hangs up, as many small servers do it. Nobody says beforehand how long they are.
SHORT = r'''
const net = require('net'), head = 'HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\n\r\n';
net.createServer({allowHalfOpen: true}, s => { s.on('error', () => {}); let b = ''; s.on('data', d => { const first = !b; b += d.toString('latin1'); if (!first) return; const u = b.split(' ')[1];
  if (u == '/hi') s.end(head + 'hello'); else if (u == '/none') s.end(head); else if (u == '/gone') s.destroy(); else if (u == '/half') { s.write(head + 'first'); setTimeout(() => s.end('last'), 700); } else if (u == '/early') s.end('HTTP/1.1 413 No\r\n\r\ntoo much');
  else if (u == '/tick') { s.write(head); let n = 0; const t = setInterval(() => { s.write(n++ + '\n'); if (n == 60) { clearInterval(t); s.end(); } }, 50); } else { s.write(head); const c = Buffer.alloc(1 << 20, 'z'); let n = 64; const go = () => { while (n > 0) { n--; if (!s.write(c)) { s.once('drain', go); return; } } s.end(); }; go(); } }); }).listen(3000, '127.0.0.1');
'''


def test_endings():
    i = make(); code = base64.b64encode(SHORT.encode()).decode(); sh(i, f'echo {code} | base64 -d > /tmp/s.js; exec node /tmp/s.js', background=True); h = f'{i}-3000.{DOMAIN}'; x = {'X-Agent37-Key': KEY}
    for _ in range(100):
        if ask('GET', '/hi', heads=x, host=h)[0] == 200: break
        time.sleep(0.05)
    for path, want, least, most in (('/hi', b'hello', 0, 0.5), ('/none', b'', 0, 0.5), ('/half', b'firstlast', 0.6, 1.5)):
        t = time.time(); r = ask('GET', path, heads=x, host=h, raw=True); took = time.time() - t; is_(r[1], want, path); is_(least <= took < most, True, f'{path} took {took:.2f} s')
    t = time.time(); r = ask('GET', '/gone', heads=x, host=h); is_((r[0], r[1]), (502, {'error': 'container_unreachable'})); is_(time.time() - t < 0.5, True, 'who hangs up at once')
    r = ask('POST', '/early', body=b'q' * 3000000, heads=x, host=h, raw=True); is_((r[0], r[1]), (413, b'too much'))
    is_(len(ask('GET', '/large', heads=x, host=h, raw=True)[1]), 64 << 20)
    # Somebody reads slowly. What is still on its way when the program hangs up isn't lost.
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60); c.request('GET', '/large', headers={'Host': h, **x}); r = c.getresponse(); n = len(r.read(1 << 20)); time.sleep(4)
    while True:
        d = r.read(1 << 20)
        if not d: break
        n += len(d); time.sleep(0.02)
    is_(n, 64 << 20, 'for who reads slowly')
    # A page that asks for everything at once.
    with cf.ThreadPoolExecutor(100) as q: is_({str(r[1]) for r in q.map(lambda n: ask('GET', '/hi', heads=x, host=h), range(400))}, {'hello'})


def test_undisturbed():
    """A copy with everything in its memory is made of a sandbox that is at work. The one that was copied doesn't notice."""
    i = make(type='vm'); serve(i); h = f'{i}-3000.{DOMAIN}'
    code = base64.b64encode(SHORT.replace('3000', '3001').encode()).decode(); sh(i, f'echo {code} | base64 -d > /tmp/s.js; exec node /tmp/s.js', background=True); time.sleep(0.3)
    s = socket.create_connection(('127.0.0.1', PORT), timeout=20); s.sendall(f'GET /ws HTTP/1.1\r\nHost: {h}\r\nX-Agent37-Key: {KEY}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n'.encode()); head = b''
    while b'\r\n\r\n' not in head: head += s.recv(4096)
    with cf.ThreadPoolExecutor(3) as pool:
        run = pool.submit(sh, i, 'for n in $(seq 1 30); do echo $n; sleep 0.1; done; echo end'); tick = pool.submit(ask, 'GET', '/tick', None, {'X-Agent37-Key': KEY}, f'{i}-3001.{DOMAIN}', True); time.sleep(0.3)
        for n in range(3):
            g = ok(ask('POST', f'/v1/instances/{i}/fork', {'mode': 'full'}), 201)['id']; mine().append(g); s.sendall(b'12345'); is_(s.recv(100), b'got 5', 'a WebSocket')
            # In the copy nobody waits for those any more, and it works as well.
            is_(out(g, 'hostname; cat /tmp/s.js | wc -l').split()[0], g)
        r = run.result(); is_((r['exit_code'], r['stdout'].split()), (0, [str(n) for n in range(1, 31)] + ['end']), 'a command'); is_(tick.result()[1].split(), [str(n).encode() for n in range(60)], 'an answer in pieces')
    s.close(); do(i, 'sleep'); is_(out(i, 'echo back'), 'back\n')


def test_full():
    """Sandboxes whose disk is full say so, and go on. These write as fast as they can, and none of them may lose its machine over that."""
    all_ = [make(resources={'cpu': 1, 'memory': 1, 'disk': 2}) for _ in range(3)]; i = all_[0]; t = time.time()
    with cf.ThreadPoolExecutor(3) as p:
        for r in p.map(lambda x: sh(x, 'dd if=/dev/zero of=/root/fill bs=1M 2>&1 | tail -4; echo x > /root/more || echo no'), all_): has(r['stdout'] + r['stderr'], 'No space left')
    for x in all_: is_(out(x, 'echo alive'), 'alive\n'); is_(ok(ask('GET', f'/v1/instances/{x}/logs'))['health']['restart_count'], 0)
    do(i, 'sleep'); is_(out(i, 'echo back'), 'back\n'); do(i, 'stop'); do(i, 'start'); is_(out(i, 'rm /root/fill; echo fine > /root/more; cat /root/more'), 'fine\n'); is_(time.time() - t < 150, True, f'{time.time() - t:.0f} s')


def test_busy():
    """What it still writes when it stops or sleeps is all there, and a name whose command never ran can be used again."""
    i = make(resources={'cpu': 2, 'memory': 2, 'disk': 8})
    for deed in ('stop', 'sleep'):
        want = out(i, f'head -c 400000000 /dev/urandom > /root/{deed}; sha256sum < /root/{deed}'); do(i, deed)
        if deed == 'stop': do(i, 'start')
        is_(out(i, f'echo 3 > /proc/sys/vm/drop_caches; sha256sum < /root/{deed}; rm /root/{deed}'), want, deed)
    ok(ask('PATCH', f'/v1/instances/{i}', {'auto_wake': False})); b = ok(ask('GET', f'/v1/instances/{i}')); is_((b['auto_wake'], b['auto_sleep'], b['idle_timeout_seconds']), (False, False, 900))
    do(i, 'stop'); r = ask('POST', f'/v1/instances/{i}/exec', {'command': 'echo ran', 'name': 'later'}); is_(r[0], 400, str(r[1])); do(i, 'start'); is_(out(i, 'echo ran', name='later'), 'ran\n')


def frames(s, data):
    """What a browser would send: one masked frame."""
    m = os.urandom(4); n = len(data)
    head = bytes([0x82]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n))
    s.sendall(head + m + bytes(b ^ m[k % 4] for k, b in enumerate(data)))


def test_ssh():
    i = make()
    s = socket.create_connection(('127.0.0.1', PORT), timeout=20)
    s.sendall(f'GET / HTTP/1.1\r\nHost: {i}-22022.{DOMAIN}\r\nX-Agent37-Key: {KEY}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n'.encode())
    got = b''
    while b'SSH-2.0' not in got: got += s.recv(4096)
    has(got.decode('latin1'), '101 Switching')
    frames(s, b'SSH-2.0-test\r\n')
    while len(got.split(b'\r\n\r\n', 1)[1]) < 300:
        more = s.recv(4096)
        if not more: break
        got += more
    has(got.decode('latin1'), 'curve25519', 'the SSH server says what it can do'); s.close()
    is_(ask('GET', '/', host=f'{i}-22022.{DOMAIN}')[0], 401)
    is_(ask('POST', f'/v1/instances/{i}/signed-url', {'port': 22022})[0], 400)


def test_copies():
    i = make(type='vm'); out(i, 'echo mine > /root/file; echo sys > /etc/mark'); sh(i, 'echo $$ > /tmp/pid; exec sleep 1000', background=True); time.sleep(0.2)
    f = ok(ask('POST', f'/v1/instances/{i}/fork', {'name': 'copy'}), 201)['id']; mine().append(f)
    is_(out(f, 'cat /root/file /etc/mark; echo changed > /root/file; hostname'), f'mine\nsys\n{f}\n')
    is_(out(i, 'cat /root/file'), 'mine\n')
    g = ok(ask('POST', f'/v1/instances/{i}/fork', {'mode': 'full'}), 201)['id']; mine().append(g)
    is_(out(g, 'kill -0 $(cat /tmp/pid) && echo alive; hostname'), f'alive\n{g}\n')
    is_(out(i, 'kill -0 $(cat /tmp/pid) && echo alive'), 'alive\n')
    name = 'snap-' + i
    t = ok(ask('POST', f'/v1/instances/{i}/snapshot', {'name': name})); is_((t['name'], t['revision'], t['mode']), (name, 1, 'filesystem'))
    j = make(template=name); is_(out(j, 'cat /root/file /etc/mark'), 'mine\nsys\n')
    t = ok(ask('POST', f'/v1/instances/{i}/snapshot', {'name': name, 'mode': 'full'})); is_((t['revision'], t['mode']), (2, 'full'))
    k = ok(ask('POST', '/v1/instances', {'template': name}), 201)['id']; mine().append(k)
    is_(out(k, 'kill -0 $(cat /tmp/pid) && echo alive'), 'alive\n')
    is_(len(ok(ask('GET', f'/v1/templates/{name}'))['revisions']), 2)
    ok(ask('DELETE', f'/v1/templates/{name}'))


def test_backups():
    i = make(); out(i, 'echo one > /root/file')
    b = do(i, 'backups', status=201); is_(b['kind'], 'manual')
    is_(ask('POST', f'/v1/instances/{i}/backups')[0], 429)
    out(i, 'echo two > /root/file')
    is_(ok(ask('GET', f'/v1/instances/{i}/backups'))['data'][0]['id'], b['id'])
    do(i, 'restore', {'backup': b['id']}); is_(out(i, 'cat /root/file'), 'one\n')
    is_(ask('POST', f'/v1/instances/{i}/restore', {'backup': 'nope'})[0], 400)


def test_sizes():
    i = make(); is_(out(i, 'nproc').strip(), '1')
    is_(do(i, 'resize', {'disk': 6})['resources'], {'cpu': 1, 'memory': 1, 'disk': 6})
    n = int(out(i, "df -k /root | tail -1 | awk '{print $2}'")); is_(5.5e6 < n < 6.5e6, True, f'{n} KB')
    sh(i, 'echo kept > /root/k')
    do(i, 'resize', {'cpu': 2, 'memory': 2}); is_(out(i, 'nproc; cat /root/k'), '2\nkept\n')
    is_(ask('POST', f'/v1/instances/{i}/resize', {'disk': 2})[0], 400)
    is_(ask('POST', f'/v1/instances/{i}/resize', {'cpu': 2, 'memory': 2})[0], 400)


def test_update():
    i = make(); out(i, 'echo data > /root/f; echo gone > /etc/f')
    do(i, 'update', {'template': 'node'}); is_(out(i, 'cat /root/f; cat /etc/f 2>/dev/null || echo fresh'), 'data\nfresh\n')
    is_(ask('POST', f'/v1/instances/{i}/update', {'template': 'nope-nope'})[0], 400)


def test_network():
    get = lambda i, u: sh(i, f'node -e "fetch(\'{u}\',{{signal:AbortSignal.timeout(6000)}}).then(r=>console.log(r.status),e=>{{console.log((e.cause||e).code||e.name);process.exit(1)}})"')
    i = make()
    is_(get(i, 'https://example.com')['stdout'], '200\n')
    # Neither this server nor what is beside it.
    for bad in ('http://172.30.0.1:7474/', 'http://10.213.0.1:7474/', 'http://169.254.169.254/', 'http://10.0.0.1/', 'http://192.168.1.1/'): is_(get(i, bad)['exit_code'], 1, bad)
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': 'deny-all'})); is_(get(i, 'https://example.com')['exit_code'], 1, 'after deny-all')
    is_(out(i, 'echo still'), 'still\n')
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': 'allow-all'})); is_(get(i, 'https://example.com')['stdout'], '200\n', 'after allow-all')
    j = make(network='deny-all'); is_(get(j, 'https://example.com')['exit_code'], 1, 'made with deny-all')


FETCH = '''
const [u, h] = [process.argv[2], JSON.parse(process.argv[3] || '{}')];
fetch(u, {headers: h, signal: AbortSignal.timeout(8000)}).then(async r => console.log(r.status, (await r.text()).slice(0, 3000)), e => { console.log('no', (e.cause || e).code || e.name); process.exit(1); });
'''


def fetcher(i):
    out(i, f'echo {base64.b64encode(FETCH.encode()).decode()} | base64 -d > /tmp/fetch.js')
    return lambda u, h={}: sh(i, f"node /tmp/fetch.js '{u}' '{json.dumps(h)}'")['stdout']


def test_lists():
    """Only the sites on the list, by their names, and nothing that gets around that."""
    i = make(network={'allow': ['example.com', '*.npmjs.org']}); get = fetcher(i)
    has(get('https://example.com/'), '200 '); has(get('https://registry.npmjs.org/left-pad/latest'), '200 ')
    has(get('https://www.wikipedia.org/'), 'no ENOTFOUND'); has(get('http://example.com/'), 'no ')
    # A name that isn't on the list, at an address of which we know that it answers.
    a = out(i, 'node -e "require(\'dns\').resolve4(\'example.com\',(e,a)=>console.log(a[0]))"').strip()
    r = sh(i, f'node -e "require(\'tls\').connect({{host:\'{a}\',port:443,servername:\'www.iana.org\'}}).on(\'error\',e=>console.log(e.code)).on(\'secureConnect\',()=>console.log(\'in\'))"'); has(r['stdout'], 'ERR_SSL_TLSV1_ALERT_ACCESS_DENIED')
    # Asking another name server doesn't help, over UDP and over TCP.
    dns = "const r=new (require('dns').Resolver)({timeout:2000,tries:1});r.setServers(['9.9.9.9']);r.resolve4(process.argv[1],(e,a)=>console.log(e?e.code:'ok'))"
    is_(out(i, f'node -e "{dns}" example.com'), 'ok\n'); is_(out(i, f'node -e "{dns}" secret.wikipedia.org'), 'ENOTFOUND\n')
    # Another list, while it runs.
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'allow': ['www.wikipedia.org', '1.1.1.1']}}))
    has(get('https://www.wikipedia.org/'), '200 '); has(get('https://example.com/'), 'no '); has(get('http://1.1.1.1/'), '')
    do(i, 'sleep'); has(get('https://www.wikipedia.org/'), '200 '); has(get('https://example.com/'), 'no ')
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': 'allow-all'})); has(get('https://example.com/'), '200 ')


def test_large():
    """Much at once through the gate, which has little memory and may not read more than it can pass on."""
    if not os.environ.get('PROXIES'): return
    i = make(network={'allow': ['11-11-11-16.sslip.io']}, resources={'cpu': 2, 'memory': 2, 'disk': 4})
    js = "Promise.all(Array.from({length:12},()=>fetch('https://11-11-11-16.sslip.io/60').then(async r=>{let n=0;for await(const c of r.body)n+=c.length;return n},e=>e.cause.code))).then(x=>console.log(x.join(' ')))"
    is_(out(i, f'NODE_NO_WARNINGS=1 NODE_TLS_REJECT_UNAUTHORIZED=0 node -e "{js}"').split(), [str(60 << 20)] * 12)


def jail(i):
    """The folder of a sandbox's machine on the server, for the tests that do what somebody could who broke out into its process."""
    d = os.environ['DATA'] + '/jail/firecracker'; return f'{d}/{[n for n in os.listdir(d) if n.startswith(i + "-")][0]}/root'


def test_stuck():
    """A machine that stands still and answers nobody keeps only itself waiting."""
    if not os.environ.get('DATA'): return
    i = make(); j = make(); ok(ask('POST', f'/v1/instances/{i}/public-ports', {'port': 8000}), 201); at = ok(ask('GET', f'/v1/instances/{i}'))['public_ports'][0]['url'].split('/')[2]; root = jail(i)
    vm = lambda s: subprocess.run(['curl', '-sf', '--unix-socket', root + '/api', '-X', 'PATCH', '-H', 'Content-Type: application/json', '-d', json.dumps({'state': s}), 'http://x/vm'], check=True)
    vm('Paused')
    try:
        with cf.ThreadPoolExecutor(60) as pool:
            t = time.time(); all_ = [pool.submit(lambda: (ask('GET', '/', host=at)[0], time.time() - t)) for _ in range(60)]; time.sleep(1); slow = 0
            for _ in range(20): t1 = time.time(); is_(out(j, 'echo hi'), 'hi\n'); slow = max(slow, time.time() - t1)
            got = [f.result() for f in all_]
        is_(slow < 1.5, True, f'others waited {slow:.1f} s'); is_({s for s, _ in got} <= {502, 503}, True, str(got[:5])); is_(len([1 for s, w in got if s == 503 and w < 5]) >= 20, True, 'most hear at once that it is too much'); is_(max(w for _, w in got) < 25, True, 'nobody waits longer')
    finally: vm('Resumed')
    is_(out(i, 'echo back'), 'back\n')


def test_links():
    """Somebody who broke out of a machine into its process can put links in its folder. Nobody follows them."""
    if not os.environ.get('DATA'): return
    i = make(); j = make(); root = jail(i); out(j, 'echo of somebody else > /root/mine')
    os.rename(root + '/talk', root + '/real'); os.symlink(f'../../{jail(j).split("/")[-2]}/root/talk', root + '/talk')
    r = ask('POST', f'/v1/instances/{i}/exec', {'command': 'cat /root/mine; hostname'}); is_(r[0], 502, str(r[1])[:200])
    os.remove(root + '/talk'); os.rename(root + '/real', root + '/talk'); is_(out(i, 'hostname').strip(), i)
    # What it says when it ends comes from a file there, and its memory as well.
    os.remove(root + '/log'); os.symlink('/etc/passwd', root + '/log'); os.symlink('../../../../state', root + '/new-state'); r = ask('POST', f'/v1/instances/{i}/sleep'); is_('root:' in str(r[1]), False); is_(r[0] in (200, 502), True, str(r[1]))
    is_(out(i, 'hostname').strip(), i); is_('root:' in str(ask('GET', f'/v1/instances/{i}')[1]), False)


def test_rules():
    """A key that the sandbox never sees."""
    ok(ask('PUT', '/v1/secrets/SAVED', {'value': 'from-the-safe'}))
    i = make(network={'rules': {'httpbin.org': {'headers': {'X-Api-Key': 'my-{key}', 'X-Saved': 'a {{SAVED}} b'}}}}); get = fetcher(i)
    for _ in range(5):
        r = get('https://httpbin.org/headers', {'X-Api-Key': 'placeholder'})
        if r.startswith('200'): break
    has(r, 'my-{key}'); has(r, 'a from-the-safe b'); is_('placeholder' in r, False); is_('X-Forwarded' in r, False, r)
    is_(sh(i, 'env | grep -c "my-"')['stdout'], '0\n'); has(get('https://example.com/'), '200 ')
    b = ok(ask('GET', f'/v1/instances/{i}'))['network']; is_(b['rules']['httpbin.org']['headers'], {'X-Api-Key': '***', 'X-Saved': 'a {{SAVED}} b'})
    # Another key, and a list beside it.
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'allow': [], 'rules': {'httpbin.org': {'headers': {'X-Api-Key': 'second'}}, 'example.com': {}}}}))
    for _ in range(5):
        r = get('https://httpbin.org/headers')
        if r.startswith('200'): break
    has(r, 'second'); has(get('https://example.com/'), '200 '); has(get('https://www.wikipedia.org/'), 'no ')
    # On a connection for one site, another can't be asked for.
    r = out(i, 'node -e "const s=require(\'tls\').connect({host:\'example.com\',port:443,servername:\'example.com\'},()=>s.write(\'GET / HTTP/1.1\\r\\nHost: www.wikipedia.org\\r\\nConnection: close\\r\\n\\r\\n\'));s.on(\'data\',d=>process.stdout.write(d))"'); has(r, '403'); has(r, 'agent37:')
    ok(ask('DELETE', '/v1/secrets/SAVED'))


def test_proxy():
    """Everything leaves through a proxy of somebody's own. proxies.py has one of each kind, and PROXIES is the folder of its log."""
    at = os.environ.get('PROXIES')
    if not at: return
    log = lambda: open(f'{at}/log').read(); i = make(); get = fetcher(i)
    for url in ('http://me:se%2Fcret@11.11.11.11', 'https://me:se%2Fcret@11.11.11.12', 'socks5://me:se%2Fcret@11.11.11.13:80'):
        kind = url.split(':')[0]; n = len(log())
        ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'proxy': url}})); has(get('https://example.com/'), '200 ', kind); has(get('http://example.com/'), '200 ', kind)
        now = log()[n:]; has(now, f'{kind} CONNECT example.com:443'); is_(f'{kind} CONNECT' in now.replace('example.com:443', '', 1), True, 'port 80 as well')
        is_(ok(ask('GET', f'/v1/instances/{i}'))['network']['proxy'], f"{kind}://***@{url.split('@')[1]}")
        # Without the right login nothing gets out, also not around it.
        ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'proxy': url.replace('me:', 'you:')}})); has(get('https://example.com/'), 'no ', kind)
    # A list beside it still counts, and a proxy whose certificate is for somebody else isn't believed.
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'allow': ['example.com'], 'proxy': 'https://me:se%2Fcret@11.11.11.12'}})); has(get('https://example.com/'), '200 '); has(get('https://www.wikipedia.org/'), 'no ')
    do(i, 'sleep'); has(get('https://example.com/'), '200 ', 'after a sleep')
    n = len(log()); ok(ask('PATCH', f'/v1/instances/{i}', {'network': {'proxy': 'https://me:se%2Fcret@11.11.11.14'}})); has(get('https://example.com/'), 'no '); is_(log()[n:], '')
    ok(ask('PATCH', f'/v1/instances/{i}', {'network': 'allow-all'})); has(get('https://example.com/'), '200 ')


def test_webhooks():
    """Somebody's own server hears what happens, in letters that are signed."""
    at = os.environ.get('PROXIES')
    if not at: return
    for h in ok(ask('GET', '/v1/webhooks'))['data']: ok(ask('DELETE', f'/v1/webhooks/{h["id"]}'))
    mark = os.urandom(4).hex(); hooks ={w: ok(ask('POST', '/v1/webhooks', {'url': f'https://hooks.test/{w}-{mark}'}), 201) for w in ('good', 'flaky', 'bad')}
    letters = lambda w: [x for x in (json.loads(l) for l in open(f'{at}/letters') if mark in l) if x['path'] == f'/{w}-{mark}']
    for no_ in ('http://hooks.test/x', 'https://11.11.11.15/x', 'https://localhost/x', 'https://a:b' + '@hooks.test/x'): is_(ask('POST', '/v1/webhooks', {'url': no_})[0], 400, no_)
    i = make(name='hooked', metadata={'user': 'u_1'}); do(i, 'stop'); ok(ask('DELETE', f'/v1/instances/{i}')); mine().clear()
    until = time.time() + 15; said = []
    while time.time() < until:
        said = sorted((json.loads(x['body']) for x in letters('good') if x['body'].find(i) > 0), key=lambda b: b['timestamp'])
        if [b for b in said if b['data']['status'] == 'deleted'] and [x for x in letters('flaky') if x['turn'] == 2]: break
        time.sleep(0.2)
    is_([b['data']['status'] for b in said if b['data']['status'] in ('provisioning', 'running', 'stopped', 'deleted')], ['provisioning', 'running', 'stopped', 'deleted'])
    first = said[0]; is_((first['type'], first['data']['previous_status'], first['data']['name'], first['data']['metadata']), ('instance.status.updated', None, 'hooked', {'user': 'u_1'}))
    for w in ('good', 'flaky'):
        for x in letters(w):
            h = x['heads']; right = base64.b64encode(hmac.new(base64.b64decode(hooks[w]['secret'][6:]), f"{h['webhook-id']}.{h['webhook-timestamp']}.{x['body']}".encode(), hashlib.sha256).digest()).decode()
            is_(h['webhook-signature'], 'v1,' + right, 'the signature')
    is_({x['turn'] for x in letters('flaky')} >= {1, 2}, True, 'a second try')
    while time.time() < until + 15:
        now = {h['id']: h for h in ok(ask('GET', '/v1/webhooks'))['data']}
        if now[hooks['bad']['id']]['last_failure']: break
        time.sleep(0.2)
    is_(now[hooks['bad']['id']]['last_failure']['status'], 500); is_(now[hooks['good']['id']]['last_failure'], None); is_('secret' in now[hooks['good']['id']], False)
    for h in hooks.values(): ok(ask('DELETE', f'/v1/webhooks/{h["id"]}'))


GATEWAY = """
require('http').createServer((q, r) => { let b = ''; q.on('data', d => b += d); q.on('end', () => {
  if (q.url !== '/v1/responses') { r.statusCode = 404; return r.end(); }
  const j = JSON.parse(b); require('fs').appendFileSync('/tmp/said', JSON.stringify({ ...j, heads: q.headers }) + '\\n');
  r.writeHead(200, { 'content-type': 'application/json' }); r.write(' '); setTimeout(() => r.end(JSON.stringify({ id: 'r', session_id: j.session_id || 'its-own', status: 'completed' })), 500); }); }).listen(3737)
"""


def crony():
    """A sandbox with something in it that takes messages the way the agents of Agent37's templates do."""
    i = make(); out(i, f'echo {base64.b64encode(GATEWAY.encode()).decode()} | base64 -d > /tmp/gateway.js; (setsid node /tmp/gateway.js > /tmp/gateway.log 2>&1 &); sleep 0.5; cat /tmp/gateway.log'); return i


def test_crons():
    """A message for the agent at set times. Here it is sent at once, and slow_crons waits for the clock."""
    i = crony(); at = f'/v1/instances/{i}/crons'; cron = lambda **b: ask('POST', at, {'prompt': 'hello', 'schedule': '0 9 * * 1-5', **b})
    c = ok(cron(name='c', timezone='America/New_York', colour=1), 201); is_({k: c[k] for k in ('name', 'agent', 'profile', 'timezone', 'enabled', 'last_run')}, {'name': 'c', 'agent': None, 'profile': None, 'timezone': 'America/New_York', 'enabled': True, 'last_run': None})
    w = time.gmtime(c['next_run']); is_((w.tm_wday < 5, w.tm_hour in (13, 14), w.tm_min), (True, True, 0), 'nine in New York')
    for b, word in (({'prompt': ''}, 'prompt is required.'), ({'schedule': '0 0 9 * * 1'}, 'five-field'), ({'schedule': '0 0 30 2 *'}, 'five-field'), ({'timezone': 'Mars/Base'}, 'IANA'), ({'agent': 'nobody'}, 'agent must be one of'), ({'agent': 'codex', 'profile': 'two'}, 'only supported with'), ({'enabled': 'yes'}, 'must be a boolean'), ({'name': 'n' * 81}, '80 characters')):
        r = cron(**b); is_(r[0], 400, str(b)); has(r[1]['error']['message'], word)
    is_(ok(ask('PATCH', f'{at}/{c["id"]}', {'enabled': False}))['next_run'], None); is_(ok(ask('PATCH', f'{at}/{c["id"]}', {'enabled': True}))['next_run'], c['next_run'])

    def fired(c, **more):
        r = ok(ask('POST', f'{at}/{c["id"]}/run'), 202)
        for _ in range(60):
            now = [x for x in ok(ask('GET', f'{at}/{c["id"]}/runs'))['data'] if x['id'] == r['id']][0]
            if now['session_id'] and len(out(i, 'cat /tmp/said 2> /dev/null').splitlines()) >= more.get('said', 1) or now['reason']: return r, now
            time.sleep(0.25)
        raise Bad(f'nothing came of it: {now}')
    r, now = fired(c); is_((r['status'], r['session_id'], r['reason']), ('triggered', None, None)); is_(now['session_id'], 'its-own')
    said = json.loads(out(i, 'cat /tmp/said')); is_((said['input'], 'agent' in said, 'x-agent37-internal' in said['heads'], 'x-agent37-key' in said['heads']), ('hello', False, False, False))
    do(i, 'sleep'); d = ok(cron(agent='hermes', profile='two', prompt='again'), 201); r, now = fired(d, said=2); is_(len(r['session_id']), 32); is_(now['session_id'], r['session_id'])
    said = json.loads(out(i, 'tail -n 1 /tmp/said')); is_((said['input'], said['session_id'], said['agent'], said['profile']), ('again', r['session_id'], 'hermes', 'two'))
    is_(len(ok(ask('GET', at))['data']), 2); do(i, 'stop'); r = ok(ask('POST', f'{at}/{d["id"]}/run'), 202); is_((r['status'], r['reason']), ('skipped', 'instance_stopped'))
    ok(ask('DELETE', f'{at}/{d["id"]}')); is_(ask('DELETE', f'{at}/{d["id"]}')[0], 404)
    is_([e['type'].split('.')[1] for e in ok(ask('GET', f'/v1/instances/{i}/events'))['events']], ['started', 'slept', 'woke', 'stopped']); is_(ask('GET', f'/v1/instances/{i}/events?from=oops')[0], 400)


def slow_crons():
    """Within a minute, by itself, and it wakes the sandbox for that."""
    i = crony(); c = ok(ask('POST', f'/v1/instances/{i}/crons', {'prompt': 'tick', 'schedule': '* * * * *'}), 201); do(i, 'sleep'); time.sleep(max(0, c['next_run'] - time.time()) + 4)
    c2 = ok(ask('GET', f'/v1/instances/{i}/crons/{c["id"]}')); is_((c['next_run'] <= c2['last_run'] <= c['next_run'] + 3, c2['next_run'] - c['next_run']), (True, 60)); is_(ok(ask('GET', f'/v1/instances/{i}'))['status'], 'running'); has(out(i, 'cat /tmp/said'), 'tick')


def test_refusals():
    for body, word in (({'template': 'nope-nope'}, 'Unknown template'), ({'type': 'big'}, 'type must be'), ({'region': 'mars'}, 'region must be'), ({'idle_timeout_seconds': 5}, 'idle_timeout_seconds'), ({'env': {'bad-name': 'x'}}, 'not a valid name'), ({'resources': {'cpu': 1, 'memory': 100000}}, 'Unsupported resource')):
        r = ask('POST', '/v1/instances', body); is_(r[0], 400, str(body)); has(r[1]['error']['message'], word)
    is_(ask('POST', '/v1/instances', b'{oops')[0], 400); is_(ask('GET', '/v1/nothing')[0], 404); is_(ask('PUT', '/v1/instances', {})[0], 405)
    is_(ask('GET', '/v1/instances', heads={'Authorization': 'Bearer x'})[0], 401)
    # A body that is refused doesn't spoil the next question on the same connection.
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=20)
    for _ in range(3):
        c.request('POST', '/v1/instances', body=b'z' * 70000, headers={'Host': 'api.' + DOMAIN, 'Authorization': 'Bearer nope'}); r = c.getresponse(); r.read(); is_(r.status, 401)
    c.request('GET', '/health', headers={'Host': 'api.' + DOMAIN}); is_(c.getresponse().status, 200)


def test_keys():
    k = 'ssh-ed25519 ' + base64.b64encode(struct.pack('>I', 11) + b'ssh-ed25519' + struct.pack('>I', 32) + os.urandom(32)).decode()
    r = ok(ask('POST', '/v1/ssh-keys', {'public_key': k + ' me@laptop'}), 201); is_((r['name'], r['type']), ('me@laptop', 'ssh-ed25519'))
    is_(r['fingerprint'], 'SHA256:' + base64.b64encode(hashlib.sha256(base64.b64decode(k.split()[1])).digest()).decode().rstrip('='))
    is_(ask('POST', '/v1/ssh-keys', {'public_key': k})[0], 409); ok(ask('DELETE', f'/v1/ssh-keys/{r["id"]}'))
    ok(ask('PUT', '/v1/secrets/TEST_KEY', {'value': 'hush'})); i = make(env={'FROM_KEY': {'secret': 'TEST_KEY'}}); is_(out(i, 'echo $FROM_KEY'), 'hush\n'); ok(ask('DELETE', '/v1/secrets/TEST_KEY'))
    w = ok(ask('POST', '/v1/webhooks', {'url': 'https://example.com/hook'}), 201); has(w['secret'], 'whsec_'); ok(ask('DELETE', f'/v1/webhooks/{w["id"]}'))
    is_(ask('POST', '/v1/webhooks', {'url': 'https://10.0.0.1/'})[0], 400)


def test_program():
    """What the image runs, its log, and what happens when it ends."""
    name = 'prog-' + os.urandom(3).hex()
    ok(ask('POST', '/v1/templates', {'name': name, 'image_ref': 'node:24-trixie-slim', 'entrypoint': ['sh', '-c', 'echo begun $((++N)); echo oops >&2; sleep 1; exit 4']}, wait=170), 201)
    # One that ends by itself without having done anything was only a prompt, also if the disk was so slow that this took long.
    ok(ask('POST', '/v1/templates', {'name': name + '-slow', 'image_ref': 'node:24-trixie-slim', 'entrypoint': ['sh', '-c', 'sleep 11']}, wait=170), 201); k = make(template=name + '-slow'); since = time.time()
    sh(k, 'echo $$ > /tmp/pid; exec sleep 1000', background=True)
    i = make(template=name); time.sleep(3.2)
    r = ok(ask('GET', f'/v1/instances/{i}/logs')); has(r['logs'], 'begun'); has(r['logs'], 'oops'); is_(r['health']['restart_count'] >= 1, True, str(r['health']))
    # What it said before a sleep is in the log once.
    tell = lambda: [l for l in ok(ask('GET', f'/v1/instances/{j}/logs'))['logs'].split('\n') if l.startswith('line')]
    j = make(template=name + '-talks') if ask('POST', '/v1/templates', {'name': name + '-talks', 'image_ref': 'node:24-trixie-slim', 'entrypoint': ['sh', '-c', 'n=0; while :; do n=$((n+1)); echo line $n; sleep 0.1; done']}, wait=170)[0] == 201 else None
    for _ in range(3): time.sleep(0.7); do(j, 'sleep'); out(j, 'true')
    time.sleep(1); said = tell(); is_(said, [f'line {n + 1}' for n in range(len(said))], 'every line once'); is_(len(said) > 15, True, str(len(said))); ok(ask('DELETE', f'/v1/templates/{name}-talks'))
    time.sleep(max(0, since + 13 - time.time())); is_(out(k, 'kill -0 $(cat /tmp/pid) && echo alive'), 'alive\n'); is_(ok(ask('GET', f'/v1/instances/{k}/logs'))['health']['restart_count'], 0)
    ok(ask('DELETE', f'/v1/templates/{name}-slow')); ok(ask('DELETE', f'/v1/templates/{name}'))


def go(tests, want, away, many):
    """Runs tests at the same time. Each has sandboxes of its own, and they go as soon as it is over."""
    want = want or list(tests); bad = 0; t0 = time.time()

    def run(name):
        t = time.time(); LOCAL.mine = []; why = None
        try: tests[name]()
        except Exception as e:
            line = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.name.startswith('test_')][-1:]
            why = f'line {line}: {e}' if isinstance(e, Bad) else traceback.format_exc()
        took = time.time() - t
        for i in mine(): away(i)
        return name, why, took
    with cf.ThreadPoolExecutor(many) as pool:
        for name, why, took in pool.map(run, want):
            print(f'{"ok    " if why is None else "FAILED"} {name:12} {took:5.1f} s' + (f'\n       {why}' if why else ''), flush=True); bad += why is not None
    print(f'{len(want) - bad} of {len(want)} in {time.time() - t0:.1f} s')
    return bad


if __name__ == '__main__':
    # What only waits for a clock runs when somebody asks for it by its name.
    tests = {k.removeprefix('test_'): v for k, v in list(globals().items()) if k.startswith('test_') or k in sys.argv}
    sys.exit(go(tests, sys.argv[1:], lambda i: ask('DELETE', f'/v1/instances/{i}'), 5) > 0)
