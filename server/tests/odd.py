#!/usr/bin/env python3
"""Sends what nobody expects, everywhere where somebody can send something: numbers that are too large, texts in other alphabets, dates that
don't exist, heads and frames that make no sense. Not one of them may end the server, or be answered with more than a no.

    KEY=… DATA=/var/lib/bloodhut [SPEC=boat-v1.json] DOMAIN=hut.test PORT=7474 python3 odd.py

DATA is the folder of the server, to see if it is still the same one afterwards. With SPEC, boat's description, its API is asked as well."""
import concurrent.futures as cf, importlib, json, os, random, socket, sys, threading, time, urllib.parse
A = importlib.import_module('all'); ask, ok, is_, has, Bad = A.ask, A.ok, A.is_, A.has, A.Bad
KEY, PORT, DOMAIN = A.KEY, A.PORT, A.DOMAIN; BOAT = KEY.replace('sk_live_', 'boat_')
SPEC = json.load(open(os.environ['SPEC'])) if os.environ.get('SPEC') else None
ADMIN = json.loads('"' + open(os.environ['DATA'] + '/state/marks/admin.json').read().strip('"\n') + '"')

NUMBERS = ['0', '-1', '1.5', '1e9', '+5', '0x10', '4294967296', '9223372036854775807', '9223372036854775808', '18446744073709551615', '18446744073709551616', '9' * 40, '1_000', ' 7', '٣', '', '99999999999999999999d', '5124095576030432h', '400d', '-5m', 'd', 'éd', 'c99999999999999999999', 'cé']
DATES = ['9999-12-31', '0001-01-01', '0000-00-00', '2027-02-30', '2027-13-01', '-271821-04-20', '9999-12-31T23:59:59.999999999Z', '1969-12-31T23:59:59Z', '0001-01-01T00:00:00Z', '2027-01-01T25:61:61Z', '2262-04-12T00:00:00Z', 'é027-01-01', '202é-01-01', '20270101é']
TEXTS = ['é', 'équipe', '日本語', '\u0000', 'a\u0000b', '\ufffd' * 3, '🐇', 'a' * 70_000, '../../../etc/passwd', "'; echo x; '", '"', '\\', '%', '%zz', '\r\nX: y', 'é' * 8, '1234567é', '12345678é', 'x' * 7 + 'é' + 'y' * 40, '/', '//', '.', '..', '~', '-', '--', '@', 'a@', '@a', 'a/b', '{{X}}', '{{', '}}', '\u202e', '\x7f']
VALUES = [0, -1, 1.5, 1e300, -1e300, 2**31, 2**53, 2**63 - 1, 2**63, 2**64 - 1, 2**64, 10**40, None, True, False, [], {}, [[]], [None], [{}], {'é': 'é'}, {'': ''}, {'a': {'b': {'c': []}}}, ['é'] * 300] + NUMBERS + DATES + TEXTS
SAID = {}; LOCK = threading.Lock(); GONE = []


def server():
    c = ask('GET', '/admin/status', heads={'X-Admin': ADMIN}, host='127.0.0.1')
    return ok(c)['pid']


def note(what, r):
    """An answer is good when it is a yes or a clear no. 500 is neither."""
    with LOCK: SAID[r[0]] = SAID.get(r[0], 0) + 1
    if r[0] >= 500 and r[0] not in (501, 502, 503, 504): raise Bad(f'{what[:300]}: {r[0]} {str(r[1])[:300]}')


def one(what, method, path, body=None, key=None, raw_body=None):
    h = {'Authorization': 'Bearer ' + (key or KEY)}
    try: r = ask(method, path, raw_body if raw_body is not None else body, h, wait=100)
    except (ConnectionError, OSError, http_error) as e:
        # A head that is too long is not answered at all. Anything else is.
        if len(path) > 60_000: return None
        raise Bad(f'{what[:300]}: {type(e).__name__} {e}')
    note(what, r)
    if method == 'POST' and r[0] in (201, 202) and isinstance(r[1], dict):
        if path in ('/v1/instances', '/huts') or path.endswith('/fork'):
            with LOCK: GONE.extend([r[1].get('id')] + [h['id'] for h in r[1].get('huts', [])])
        # Some get a name of their own, or none.
        for b in [r[1].get('sandbox')] + (r[1].get('sandboxes') or []):
            if path.startswith('/api/v1/sandboxes') and isinstance(b, dict):
                with LOCK: GONE.append(b.get('id'))
    return r


import http.client
http_error = http.client.HTTPException


def quoted(v): return urllib.parse.quote(v if isinstance(v, str) else json.dumps(v), safe='')


def agent37(i):
    """Every place of Agent37's API where a value can be put."""
    q = {'/v1/usage': ['from', 'to'], f'/v1/instances/{i}/logs': ['tail'], f'/v1/instances/{i}/metrics': ['hours'], f'/v1/instances/{i}/events': ['from', 'to'], '/v1/instances': ['limit', 'cursor'], '/v1/templates': ['scope']}
    for path, names in q.items():
        for n in names:
            for v in NUMBERS + DATES + TEXTS: yield 'GET', f'{path}?{n}={quoted(v)}', None
    for v in TEXTS + NUMBERS:
        x = quoted(v)
        if x.strip('.') == '': continue
        for p in ('/v1/instances/{}', '/v1/templates/{}', '/v1/template-builds/{}', '/v1/template-builds/{}/logs?offset=0', '/v1/secrets/{}', '/v1/domains/{}', '/v1/webhooks/{}', f'/v1/instances/{i}/crons/{{}}', f'/v1/instances/{i}/{{}}'): yield 'GET', p.format(x), None
        for p in ('/v1/ssh-keys/{}', '/v1/webhooks/{}', '/v1/secrets/{}', '/v1/domains/{}', f'/v1/instances/{i}/public-ports/{{}}', f'/v1/instances/{i}/crons/{{}}'): yield 'DELETE', p.format(x), None
        yield 'PUT', f'/v1/secrets/{x}', {'value': 'x'}; yield 'PUT', f'/v1/uploads/{x}/{x}', 'x'
    small = {'template': 'node', 'resources': {'cpu': 1, 'memory': 1, 'disk': 4}}
    bodies = [('POST', '/v1/instances', dict(small, name='odd', metadata={}, env={}, auto_sleep=True, idle_timeout_seconds=900, auto_wake=True, auto_delete_seconds=0, network='allow-all', mount_path='/data', public_ports=[], region='eu', type='default')),
              ('PATCH', f'/v1/instances/{i}', {'name': 'odd', 'metadata': {}, 'env': {}, 'auto_sleep': False, 'idle_timeout_seconds': 900, 'auto_wake': True, 'auto_delete_seconds': 0, 'network': 'allow-all', 'region': 'us'}),
              ('POST', f'/v1/instances/{i}/exec', {'command': 'true', 'user': 'root', 'background': False, 'name': 'n'}), ('POST', f'/v1/instances/{i}/resize', {'cpu': 1, 'memory': 1, 'disk': 4}),
              ('POST', f'/v1/instances/{i}/fork', {'mode': 'filesystem', 'name': 'x', 'metadata': {}, 'resources': {}}), ('POST', f'/v1/instances/{i}/snapshot', {'name': 'x', 'mode': 'filesystem', 'description': 'x'}), ('POST', f'/v1/instances/{i}/restore', {'backup': 'x'}),
              ('POST', f'/v1/instances/{i}/update', {'template': 'nothing'}), ('POST', f'/v1/instances/{i}/signed-url', {'port': 3000, 'ttl_seconds': 60, 'embed': False}), ('POST', f'/v1/instances/{i}/signed-url/revoke', {'url': 'x'}), ('POST', f'/v1/instances/{i}/public-ports', {'port': 3000, 'prefix': 'x', 'label': 'x'}),
              ('POST', f'/v1/instances/{i}/crons', {'prompt': 'x', 'schedule': '0 0 1 1 *', 'timezone': 'UTC', 'agent': 'hermes', 'profile': 'x', 'name': 'x', 'enabled': False}), ('POST', '/v1/webhooks', {'url': 'x'}), ('PUT', '/v1/secrets/ODD', {'value': 'x'}), ('POST', '/v1/ssh-keys', {'name': 'x', 'public_key': 'x'}), ('POST', '/v1/domains', {'domain': 'x', 'hostname': 'x', 'name': 'x'}),
              ('POST', '/v1/templates', {'name': 'x', 'image_ref': '-', 'description': 'x', 'default_port': 1, 'entrypoint': ['x'], 'registry_auth': {}, 'public': False}), ('POST', '/v1/template-builds', {'name': 'x', 'size_bytes': 0, 'default_port': 1, 'description': 'x'})]
    for method, path, body in bodies:
        for k in body:
            for v in VALUES:
                if (k, v) in (('template', 'node'), ('image_ref', 'a' * 70_000)): continue
                # What would really make another sandbox or template isn't asked for again and again.
                if path in ('/v1/instances', f'/v1/instances/{i}/fork') and k in ('name', 'env', 'metadata', 'auto_wake', 'auto_sleep', 'mode', 'public_ports', 'region', 'mount_path') and random.random() > 0.12: continue
                if path.endswith('/snapshot') and k != 'name' and random.random() > 0.1: continue
                yield method, path, dict(body, **{k: v})
        for n in ('cpu', 'memory', 'disk') if 'resources' in body else ():
            for v in VALUES: yield method, path, dict(body, resources=dict(small['resources'], **{n: v}))
        for raw in (b'', b'\xff\xfe', b'[' * 200_000, b'{"a":' * 100_000, b'{"a":1', b'null', b'[]', b'"x"', b'{"a":1}{"b":2}', b'{"' + b'\xe9' * 9 + b'":1}'): yield method, path, raw


def own(i):
    """And of Bloodhut's own."""
    for v in TEXTS + NUMBERS:
        x = quoted(v); f = quoted('/tmp/odd/' + v)
        if x.strip('.') == '': continue
        for p in ('/huts/{}', '/templates/{}', f'/huts/{i}/{{}}', f'/huts/{i}/ports/{{}}', f'/huts/{i}/connect/{{}}', f'/huts/{i}/files?path={{}}', f'/huts/{i}/logs?lines={{}}'): yield 'GET', p.format(x), None
        for p in ('/huts/{}', '/templates/{}', f'/huts/{i}/ports/{{}}'): yield 'DELETE', p.format(x), None
        yield 'PUT', f'/huts/{i}/files?path={f}&mode={x}', 'x'; yield 'PUT', f'/huts/{i}/files?path={f}', 'x'; yield 'GET', f'/huts/{i}/files?path={f}', None; yield 'DELETE', f'/huts/{i}/files?path={f}', None; yield 'PUT', f'/templates/{x}?description={x}', {'image': '-'}; yield 'POST', f'/huts/{i}/{x}', {}
    bodies = [('POST', '/huts', {'name': 'odd', 'cpu': 1, 'memory': 1, 'disk': 10, 'template': 'node', 'env': {}, 'files': {}, 'internet': True, 'ports': [], 'sleep_after': 900, 'delete_after': 0, 'cmd': 'true', 'timeout_ms': 0, 'only': 'linux'}),
              ('PATCH', f'/huts/{i}', {'name': 'odd', 'env': {}, 'internet': True, 'sleep_after': 0, 'delete_after': 0}), ('POST', f'/huts/{i}/run', {'cmd': 'true', 'cwd': '/', 'env': {}, 'stdin': '', 'user': 'root', 'timeout_ms': 9000, 'stream': True}),
              ('POST', f'/huts/{i}/fork', {'count': 1, 'name': 'odd'}), ('POST', f'/huts/{i}/save', {'name': 'x', 'description': 'x', 'memory': False}), ('POST', f'/huts/{i}/ports', {'port': 3000}), ('POST', '/ssh-keys', {'key': 'x', 'name': 'x'}), ('PUT', '/templates/odd', {'image': '-'})]
    for method, path, body in bodies:
        for k in body:
            for v in VALUES:
                # What would really make another hut isn't asked for again and again.
                if (path == '/huts' or path.endswith('/fork')) and k not in ('count', 'cpu', 'memory', 'disk', 'template') and random.random() > 0.12: continue
                yield method, path, dict(body, **{k: v})
        for raw in (b'', b'\xff\xfe', b'[' * 200_000, b'{"a":' * 100_000, b'{"a":1', b'null', b'[]', b'"x"', b'{"' + b'\xe9' * 9 + b'":1}'): yield method, path, raw


def boat(box):
    """The same from boat's own description."""
    def ref(x):
        while isinstance(x, dict) and '$ref' in x:
            y = SPEC
            for k in x['$ref'].split('/')[1:]: y = y[k]
            x = y
        return x

    def fields(s):
        s = ref(s); out = dict(s.get('properties') or {})
        for k in ('allOf', 'oneOf', 'anyOf'):
            for x in s.get(k, []): out.update(fields(x))
        return out
    right = {'command': 'true', 'path': '/home/user/odd', 'content': 'x', 'port': 3000, 'name': 'odd', 'url': 'x', 'key': 'x', 'source': '/home/user/a', 'destination': '/home/user/b', 'mode': '755', 'value': 'x', 'sandboxId': box, 'permissions': '755', 'paths': ['x'], 'pattern': 'x', 'newValue': 'y'}
    for path, ops in SPEC['paths'].items():
        for m, o in ops.items():
            if m not in ('get', 'post', 'put', 'patch', 'delete'): continue
            if m == 'delete' and path == '/sandboxes/{sandboxId}' or path.endswith(('/stop', '/resume')): continue
            names = [n for n in path.replace('{', '}').split('}')[1::2]]
            there = path
            for n in names: there = there.replace('{' + n + '}', box if n == 'sandboxId' else '1')
            params = [ref(p) for p in o.get('parameters', []) + ops.get('parameters', [])]; qs = [p['name'] for p in params if p.get('in') == 'query']
            for n in qs:
                for v in random.sample(NUMBERS + DATES + TEXTS, 26): yield m.upper(), f'/api/v1{there}?{n}={quoted(v)}', None
            for n in names:
                for v in random.sample(TEXTS + NUMBERS, 12):
                    x = quoted(v)
                    if x.strip('.') == '': continue
                    p = path
                    for other in names: p = p.replace('{' + other + '}', x if other == n else box if other == 'sandboxId' else '1')
                    if m != 'post' or path != '/sandboxes': yield m.upper(), '/api/v1' + p, {} if m in ('post', 'put', 'patch') else None
            body = ((o.get('requestBody') and ref(o['requestBody'])) or {}).get('content', {}).get('application/json')
            if not body: continue
            fs = fields(body['schema'])
            for k in fs:
                for v in random.sample(VALUES, 30):
                    if path == '/sandboxes' and random.random() > 0.15: continue
                    yield m.upper(), '/api/v1' + there, {**{r: right[r] for r in fs if r in right}, k: v}
            for raw in (b'\xff', b'[' * 200_000, b'{"a":' * 100_000, b'null'): yield m.upper(), '/api/v1' + there, raw


def raw(data, wait=3, parts=1):
    """Bytes as they are, on a connection of their own."""
    s = socket.create_connection(('127.0.0.1', PORT), timeout=wait); out = b''
    try:
        for n in range(parts): s.sendall(data[len(data) * n // parts:len(data) * (n + 1) // parts]); parts > 1 and time.sleep(0.02)
        s.shutdown(socket.SHUT_WR)
        while len(out) < 1 << 20:
            d = s.recv(65536)
            if not d: break
            out += d
    except (ConnectionError, socket.timeout): pass
    s.close(); return out


def heads(i):
    """Heads of HTTP that a good program never sends."""
    api = f'Host: api.{DOMAIN}\r\nAuthorization: Bearer {KEY}\r\n'.encode(); get = b'GET /v1/instances HTTP/1.1\r\n'
    yield from (b'', b'\r\n\r\n', b'\x00' * 100, b'GET\r\n\r\n', b'GET / HTTP/9.9\r\n\r\n', b'GET  / HTTP/1.1\r\n\r\n', b'\xff\xfe / HTTP/1.1\r\n\r\n', b'GET /\xe9\xe9 HTTP/1.1\r\n' + api + b'\r\n', b'GET /%e9%00%zz%?%e9=%e9&&=& HTTP/1.1\r\n' + api + b'\r\n', b'GET /v1/instances?' + b'&' * 5000 + b' HTTP/1.1\r\n' + api + b'\r\n')
    for h in (b'Content-Length: 18446744073709551615', b'Content-Length: 99999999999999999999999', b'Content-Length: -1', b'Content-Length: \xe9', b'Transfer-Encoding: \xe9', b'Transfer-Encoding: chunked', b'Host: \xe9', b'Host: ', b'Host: :', b'Host: [::1]:80', b'Cookie: ' + b'\xe9' * 99, b'Cookie: a37_token', b'X-Forwarded-For: \xe9\xe9', b'X-Forwarded-For: ,,,', b'X-Agent37-Key: \xe9\xe9\xe9', b'X-Agent37-Key: Bearer', b'X-Agent37-Internal: \xe9', b'\xe9: \xe9', b': x', b'x', b'X-Admin: \xe9', b'Expect: 100-continue\r\nContent-Length: 3', b'Connection: Upgrade\r\nUpgrade: \xe9', b'Connection: \xe9', b'Idempotency-Key: ' + b'\xe9' * 50, b'If-None-Match: \xe9', b'Range: bytes=\xe9-'):
        yield get + api + h + b'\r\n\r\n'; yield b'POST /v1/instances HTTP/1.1\r\n' + api + h + b'\r\n\r\n{"template":"\xe9"}'; yield b'GET / HTTP/1.1\r\n' + h + b'\r\n\r\n'
    for u in (b'\xe9', b'tcp', b'a' * 3000, b'websocket'): yield b'GET /huts/' + i.encode() + b'/connect/1 HTTP/1.1\r\n' + api + b'Connection: Upgrade\r\nUpgrade: ' + u + b'\r\n\r\n\xff\xfe'; yield b'GET /huts/' + i.encode() + b'/connect/ssh HTTP/1.1\r\n' + api + b'Upgrade: ' + u + b'\r\n\r\n\xff\xfe'
    for c in (b'ffffffffffffffff\r\nx', b'fffffffffffff\r\nx', b'\xe9\r\nx', b'-1\r\nx', b'5;\xe9=\xe9\r\nhello\r\n0\r\n\xe9: \xe9\r\n\r\n', b'5\r\nhel', b'0\r\n', b'\r\n\r\n'): yield b'POST /v1/instances HTTP/1.1\r\n' + api + b'Transfer-Encoding: chunked\r\n\r\n' + c
    for bearer in (b'', b'\xe9', b'sk_live_', b'sk_live_\xe9\xe9', b'boat_', b'boat_\xe9', b'a b c', b'\x01'): yield b'GET /v1/instances HTTP/1.1\r\nHost: api.' + DOMAIN.encode() + b'\r\nAuthorization: Bearer ' + bearer + b'\r\n\r\n'; yield b'GET /api/v1/sandboxes HTTP/1.1\r\nHost: api.' + DOMAIN.encode() + b'\r\nAuthorization: Bearer ' + bearer + b'\r\n\r\n'
    d = DOMAIN.encode(); x = i.encode(); t = ['é', '1234567é', '12345678é', '123456789é', '6b3829d9.é', '6b3829d9é' + 'a' * 60, 'ffffffff.' + 'a' * 64, 'ffffffff' * 9, '.' * 73, '']
    for host in (b'-3000.' + d, x + b'-.' + d, x + b'-0.' + d, x + b'-65536.' + d, x + b'-99999999999999999999.' + d, x + b'--1.' + d, x + b'-3000-.' + d, x + b'-3000-' + b'a' * 40 + b'.' + d, x + b'-3000-' + '1234567é'.encode() + b'a' * 31 + b'.' + d, b'\xe9-3000.' + d, '日本-3000.'.encode() + d, b'.' + d, b'..' + d, b'a' * 300 + b'.' + d, x + b'-3000', x + b'-22022.' + d, x + b'-22023.' + d): yield b'GET /x HTTP/1.1\r\nHost: ' + host + b'\r\nX-Agent37-Key: ' + KEY.encode() + b'\r\n\r\n'
    for v in t:
        v = v.encode(); q = urllib.parse.quote(v).encode()
        for port in (b'-3000', b'-22022'): yield b'GET /x?a37_token=' + q + b' HTTP/1.1\r\nHost: ' + x + port + b'.' + d + b'\r\n\r\n'; yield b'GET /x?a37_token=' + v + b' HTTP/1.1\r\nHost: ' + x + port + b'.' + d + b'\r\n\r\n'; yield b'GET /x HTTP/1.1\r\nHost: ' + x + port + b'.' + d + b'\r\nCookie: agent37_signed=' + v + b'; _port_auth=' + v + b'\r\n\r\n'
        yield b'GET /x?_port_auth=' + q + b'&port_token=' + q + b' HTTP/1.1\r\nHost: ' + x + b'-3000.' + d + b'\r\n\r\n'


# A program that says something else on every path. Nothing of it is an answer that HTTP knows.
LIAR = r'''
const e = Buffer.from([0xe9]), c = (...x) => Buffer.concat(x.map(y => Buffer.from(y)));
const all = [c('HTTP/1.1 ', e, e, '\r\n\r\nx'), c('HTTP/1.1 20', e, ' OK\r\n\r\nx'), c('HTTP/1.1'), c('HTTP/'), c('HTTP/1.1 \r\n\r\n'), c('\r\n\r\n'), c('\x00'), c('H'), c('HTTP/1.1 200 OK\r\n\r\n'), c('HTTP/1.1 200 OK\r\nno colon here\r\n\r\nx'), c('HTTP/1.1 200 OK\r\n', e, ': ', e, '\r\n: y\r\n\r\nx'),
  c('HTTP/1.1 101 Go\r\n\r\n', e), c('HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 103 Early\r\n\r\nHTTP/1.1 200 OK\r\n\r\nx'), c('HTTP/1.1 100 Continue\r\n\r\n'), c('HTTP/1.1 999999999999 X\r\n\r\nx'), c('HTTP/1.1 200 ', 'a'.repeat(70000)), c('HTTP/1.1 200 OK\r\nA: ', 'b'.repeat(200000), '\r\n\r\n'), c('HTTP/1.1 200 OK\r\nContent-Length: 99999999999999999999\r\n\r\nx'), c('HTTP/1.1 200 OK\r\nContent-Length: -5\r\n\r\nx'), c('HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nffffffffffffffff\r\n'), c('HTTP/1.1 200 OK\nX: y\n\nx')];
require('net').createServer(s => { s.on('error', () => {}); s.once('data', d => { const n = Number((/^GET \/(\d+)/.exec(d.toString('latin1')) || [0, 0])[1]); s.end(all[n % all.length]); }); }).listen(3000, '0.0.0.0', () => require('fs').writeFileSync('/tmp/lies', String(all.length)));
'''


def clear():
    """Everything of this test goes, also what an earlier one left behind."""
    h = {'Authorization': 'Bearer ' + BOAT}
    with cf.ThreadPoolExecutor(12) as pool:
        list(pool.map(lambda b: ask('DELETE', '/v1/instances/' + b['id']), [b for b in ok(ask('GET', '/v1/instances'))['data'] if b.get('name') == 'odd' or b['id'] in GONE]))
        if SPEC: list(pool.map(lambda b: ask('DELETE', '/api/v1/sandboxes/' + b['id'], None, {**h, 'X-Ascii-Confirm-Delete': b['id']}), [b for b in ask('GET', '/api/v1/sandboxes?limit=200', None, h)[1]['sandboxes'] if b.get('name') == 'odd' or b['id'] in GONE]))
    for t in ok(ask('GET', '/v1/templates'))['data']:
        if t['name'] not in ('node',) and not t['name'].startswith(('agent37-', 'hut-', 'boat-')): ask('DELETE', f'/v1/templates/{t["name"]}')
    for k in ask('GET', '/v1/secrets')[1].get('data', []): ask('DELETE', f'/v1/secrets/{k["name"]}')


def main():
    random.seed(int(os.environ.get('SEED', '7'))); t0 = time.time(); clear(); before = server(); bad = []
    i = A.make(name='odd'); box = None
    A.sh(i, f'cat > /tmp/liar.js <<\'END\'\n{LIAR}\nEND\nnode /tmp/liar.js', background=True)
    if SPEC:
        h = {'Authorization': 'Bearer ' + BOAT}; r = ask('POST', '/api/v1/sandboxes', {'name': 'odd', 'type': 'small'}, h); box = r[1]['sandbox']['id']
        for _ in range(200):
            if ask('GET', f'/api/v1/sandboxes/{box}', None, h)[1]['sandbox']['state'] in ('ready', 'running'): break
            time.sleep(0.1)
    lies = int(A.out(i, 'i=0; while [ ! -s /tmp/lies ] && [ $i -lt 100 ]; do i=$((i+1)); sleep 0.1; done; cat /tmp/lies'))
    todo = [(f'{m} {p} {str(b)[:200]}', m, p, b, KEY) for m, p, b in [*agent37(i), *own(i)]] + ([(f'{m} {p} {str(b)[:200]}', m, p, b, BOAT) for m, p, b in boat(box)] if SPEC else [])
    random.shuffle(todo); most = float(os.environ.get('SECONDS', '45')); count = 0

    def do(t):
        nonlocal count
        if time.time() - t0 > most: return
        what, m, p, b, key = t
        try: one(what, m, p, None if isinstance(b, bytes) else b, key, b if isinstance(b, bytes) else None); count += 1
        except Exception as e: bad.append(str(e) if isinstance(e, Bad) else f'{what[:200]}: {type(e).__name__} {e}')
    with cf.ThreadPoolExecutor(24) as pool: list(pool.map(do, todo))
    hs = list(heads(i))
    with cf.ThreadPoolExecutor(16) as pool:
        list(pool.map(raw, hs)); list(pool.map(lambda h: raw(h, parts=3), hs[:80]))
        lied = list(pool.map(lambda n: raw(f'GET /{n} HTTP/1.1\r\nHost: {i}-3000.{DOMAIN}\r\nX-Agent37-Key: {KEY}\r\n\r\n'.encode()), list(range(lies)) * 2))
    for n, r in enumerate(lied):
        if r and not r.startswith(b'HTTP/1.1 '): bad.append(f'lie {n}: {r[:80]!r}')
    A.out(i, 'echo alive'); after = server()
    if after != before: bad.append(f'The server ended: it was process {before}, and now it is {after}.')
    clear()
    print(f'{count} of {len(todo)} odd questions, {len(hs)} odd heads and {lies} odd answers in {time.time() - t0:.0f} s: {dict(sorted(SAID.items()))}')
    for b in sorted(set(bad))[:25]: print('FAILED', b)
    print('ok     odd' if not bad else f'{len(bad)} went wrong'); return 1 if bad else 0


if __name__ == '__main__': sys.exit(main())
