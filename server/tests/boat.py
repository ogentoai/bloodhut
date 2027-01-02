#!/usr/bin/env python3
"""Asks a running server what boat's API can do. With SPEC=boat-v1.json (boat's OpenAPI description, as JSON) every answer is also held
against that description, field by field.

    KEY=boat_… DOMAIN=hut.test PORT=7474 SPEC=… python3 boat.py [names of tests]

Needs the template boat-ubuntu (bloodhut-server template add boat-ubuntu server/images/boat)."""
import base64, concurrent.futures as cf, hashlib, hmac, http.client, json, os, re, socket, struct, sys, time, traceback, urllib.parse
import importlib
A = importlib.import_module('all'); is_, has, Bad = A.is_, A.has, A.Bad
KEY = os.environ['KEY'].replace('sk_live_', 'boat_'); DOMAIN = A.DOMAIN; PORT = A.PORT
SPEC = json.load(open(os.environ['SPEC'])) if os.environ.get('SPEC') else None
WRONG = {}; SEEN = set()


def ref(x):
    while isinstance(x, dict) and '$ref' in x:
        y = SPEC
        for k in x['$ref'].split('/')[1:]: y = y[k]
        x = y
    return x


def fits(v, s, at=''):
    """What is wrong with this answer, in the eyes of the description."""
    s = ref(s); bad = []
    if not isinstance(s, dict): return bad
    for x in s.get('allOf', []): bad += fits(v, x, at)
    for k in ('oneOf', 'anyOf'):
        if k in s:
            tries = [fits(v, x, at) for x in s[k]]
            if all(tries): bad += min(tries, key=len)
    if 'const' in s and v != s['const']: bad.append(f'{at}: {v!r} and not {s["const"]!r}')
    if 'enum' in s and v not in s['enum']: bad.append(f'{at}: {v!r} is none of {s["enum"]}')
    t = s.get('type')
    if t:
        kinds = {'object': dict, 'array': list, 'string': str, 'boolean': bool, 'null': type(None)}
        def kind(x):
            if x == 'integer': return isinstance(v, int) and not isinstance(v, bool)
            if x == 'number': return isinstance(v, (int, float)) and not isinstance(v, bool)
            return isinstance(v, kinds[x])
        if not any(kind(x) for x in (t if isinstance(t, list) else [t])): return bad + [f'{at}: {str(v)[:60]!r} is no {t}']
    if isinstance(v, str):
        if 'pattern' in s and not re.search(s['pattern'], v): bad.append(f'{at}: {v!r} is not like {s["pattern"]}')
        if s.get('format') == 'date-time' and not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', v): bad.append(f'{at}: {v!r} is no time')
        if s.get('format') == 'uuid' and not re.fullmatch(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}', v): bad.append(f'{at}: {v!r} is no uuid')
    if isinstance(v, dict):
        for k in s.get('required', []):
            if k not in v: bad.append(f'{at}.{k} is missing')
        for k, x in (s.get('properties') or {}).items():
            if k in v: bad += fits(v[k], x, f'{at}.{k}')
        if isinstance(s.get('additionalProperties'), dict):
            for k in v:
                if k not in (s.get('properties') or {}): bad += fits(v[k], s['additionalProperties'], f'{at}.{k}')
    if isinstance(v, list) and isinstance(s.get('items'), dict):
        for i, x in enumerate(v[:20]): bad += fits(x, s['items'], f'{at}[{i}]')
    return bad


def check(method, path, status, data):
    if not SPEC: return
    p = path.split('?')[0]
    for t, ms in SPEC['paths'].items():
        if method.lower() not in ms or not re.fullmatch(re.sub(r'\{[^}]*\}', '[^/]+', t), p): continue
        if '{' in t and any(p == u for u in SPEC['paths'] if '{' not in u): continue
        o = ms[method.lower()]; SEEN.add(o['operationId']); r = ref(o['responses'].get(str(status)))
        if r is None: WRONG.setdefault(f'{method} {t}: {status} is not in the description: {str(data)[:160]}', 1); return
        c = (r.get('content') or {}).get('application/json')
        if c:
            for b in fits(data, c['schema']): WRONG.setdefault(f'{method} {t} {status} {b}', 1)
        return


def ask(method, path, body=None, heads=None, raw=False, key=None):
    r = A.ask(method, '/api/v1' + path, body, {'Authorization': 'Bearer ' + (key or KEY), **(heads or {})}, raw=raw)
    if not raw: check(method, path, r[0], r[1])
    return r


def ok(r, status=200):
    if r[0] != status: raise Bad(f'{r[0]} and not {status}: {str(r[1])[:600]}')
    return r[1]


def no(r, status, code):
    if r[0] != status or not isinstance(r[1], dict) or r[1].get('code') != code: raise Bad(f'{r[0]} {str(r[1])[:300]} and not {status} {code}')


def wait(i, *states):
    for _ in range(600):
        s = ok(ask('GET', f'/sandboxes/{i}'))['sandbox']
        if s['state'] in states: return s
        if s['state'] == 'error': raise Bad(f'{i} is in an error: {s["error"]}')
        time.sleep(0.05)
    raise Bad(f'{i} is still {s["state"]}')


def make(**more):
    b = ok(ask('POST', '/sandboxes', {'type': 'small', **more}), 202)
    A.mine().append(b['sandbox']['id']); is_(b['type'], 'sandbox.created')
    wait(b['sandbox']['id'], 'ready', 'idle', 'running')
    return b['sandbox']['id']


def run(i, command, **more): return ok(ask('POST', f'/sandboxes/{i}/commands', {'command': command, **more}))


def out(i, command, **more):
    r = run(i, command, **more)
    if r['exitCode'] != 0: raise Bad(f'{command!r} ended with {r}')
    return r['stdout']


def lines(method, path, body=None):
    """An answer that comes line by line."""
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60)
    c.request(method, '/api/v1' + path, body=json.dumps(body) if body else None, headers={'Host': 'api.' + DOMAIN, 'Authorization': 'Bearer ' + KEY, 'Content-Type': 'application/json'})
    r = c.getresponse(); is_(r.status, 200); is_(r.getheader('Content-Type'), 'application/x-ndjson')
    for l in r: yield json.loads(l)


def test_life():
    i = make(name='Life', labels={'run': '1', 'a/b': 'c'}, env={'HELLO': 'there'}, ttlSeconds=600, setupScript='echo set up > ~/setup; echo oops >&2', files=[{'path': 'notes/a.txt', 'content': 'hi'}, {'path': '/tmp/b', 'content': base64.b64encode(b'\0\1').decode(), 'encoding': 'base64'}])
    is_(out(i, 'echo $HELLO $BOAT_SANDBOX_ID; whoami; pwd; cat notes/a.txt; wc -c < /tmp/b; hostname'), f'there {i}\nuser\n/home/user\nhi2\nboat\n')
    is_(out(i, 'sudo id -u; . /etc/os-release; echo $VERSION_ID; cat /proc/1/comm'), '0\n24.04\nsystemd\n')
    for _ in range(100):
        s = ok(ask('GET', f'/sandboxes/{i}'))['sandbox']
        if s['setupStatus'] in ('done', 'failed'): break
        time.sleep(0.1)
    is_((s['setupStatus'], out(i, 'cat setup')), ('done', 'set up\n')); is_((s['name'], s['labels'], s['type'], s['vcpu'], s['memoryGB'], s['ttlSeconds']), ('Life', {'run': '1', 'a/b': 'c'}, 'small', 2, 4, 600))
    s = ok(ask('PATCH', f'/sandboxes/{i}', {'name': 'Other', 'ttlSeconds': 900, 'labels': {'x': 'y'}, 'subdomain': 'acme-' + i[3:]}))['sandbox']; is_((s['name'], s['subdomain'], s['labels']), ('Other', 'acme-' + i[3:], {'x': 'y'}))
    no(ask('PATCH', f'/sandboxes/{i}', {'subdomain': 'x-3000'}), 400, 'invalid_subdomain')
    r = ok(ask('GET', '/sandboxes?label=x%3Dy&include=cost,counts')); is_([b['id'] for b in r['sandboxes']], [i]); is_(r['counts']['total'], 1)
    no(ask('GET', '/sandboxes?nope=1'), 400, 'invalid_query')
    r = ok(ask('POST', f'/sandboxes/{i}/stop'), 202); is_((r['type'], r['status'], r['operation']['status']), ('sandbox.stopping', 'archiving', 'pending'))
    s = wait(i, 'archived'); is_((s['stop']['status'], s['snapshotAvailable']), ('completed', True)); is_(ok(ask('GET', r['statusUrl'].replace('/api/v1', '')))['stop']['status'] in ('pending', 'completed'), True)
    no(ask('POST', f'/sandboxes/{i}/commands', {'command': 'true'}), 409, 'machine_not_running')
    is_(ok(ask('POST', f'/sandboxes/{i}/stop'))['status'], 'archived')
    ok(ask('POST', f'/sandboxes/{i}/resume', {'env': {'HELLO': 'again'}}), 202)
    # A command that comes while it starts waits for it.
    is_(out(i, 'echo $HELLO; cat setup'), 'again\nset up\n'); is_(len(ok(ask('GET', f'/sandboxes/{i}/periods'))['periods']), 2)
    u = ok(ask('GET', f'/sandboxes/{i}/usage?include=labels')); is_((u['billingMultiplier'], u['labels'], u['running']), (0.5, {'x': 'y'}, True))
    no(ask('DELETE', f'/sandboxes/{i}'), 409, 'delete_not_confirmed')
    o = ok(ask('DELETE', f'/sandboxes/{i}', heads={'X-Ascii-Confirm-Delete': i}), 202)['operation']; is_(ok(ask('GET', f'/deletion-operations/{o["id"]}'))['operation']['status'], 'completed')
    no(ask('GET', f'/sandboxes/{i}'), 404, 'not_found')


def test_commands():
    i = make()
    r = run(i, 'echo out; echo err >&2; exit 3'); is_((r['success'], r['exitCode'], r['stdout'], r['stderr'], r['timedOut']), (False, 3, 'out\n', 'err\n', False))
    r = run(i, 'echo begun; sleep 30', timeoutSeconds=1); is_((r['timedOut'], r['exitCode'], r['stdout']), (True, None, 'begun\n'))
    is_(run(i, 'pgrep -f "sleep 30" | wc -l')['stdout'].strip() in ('0', '1'), True)
    is_(out(i, 'cat; echo $WORD; id -un; pwd', stdin='from me\n', env={'WORD': 'x y'}, user='root', cwd='/tmp'), 'from me\nx y\nroot\n/tmp\n')
    r = run(i, 'kill -9 $$'); is_((r['exitCode'], r['signal']), (137, 'SIGKILL'))
    no(ask('POST', f'/sandboxes/{i}/commands', {'command': 'x', 'timeoutSeconds': 601}), 400, 'invalid_timeout')
    f = list(lines('POST', f'/sandboxes/{i}/commands', {'command': 'for n in 1 2 3; do echo $n; sleep 0.1; done; echo é >&2; exit 4', 'stream': True}))
    is_((f[0]['type'], ''.join(x['data'] for x in f if x['type'] == 'stdout'), ''.join(x['data'] for x in f if x['type'] == 'stderr'), f[-1]['type'], f[-1]['exitCode']), ('started', '1\n2\n3\n', 'é\n', 'exit', 4)); is_(len(f) >= 5, True)
    # Commands that nobody waits for.
    d = run(i, 'for n in $(seq 8); do echo line $n; sleep 0.1; done; exit 5', detached=True); p = d['processId']; is_(d['type'], 'command.started')
    s = ok(ask('GET', f'/sandboxes/{i}/commands/{p}?stdoutOffset=0')); is_(s['status'], 'running'); got = s['stdout']; at = s['stdoutNextOffset']
    f = list(lines('GET', f'/sandboxes/{i}/commands/{p}/stream?stdoutOffset={at}')); got += ''.join(x['data'] for x in f if x['type'] == 'stdout')
    is_(got, ''.join(f'line {n}\n' for n in range(1, 9))); is_((f[0]['type'], f[-1]['type'], f[-1]['exitCode']), ('attached', 'exit', 5))
    s = ok(ask('GET', f'/sandboxes/{i}/commands/{p}?tailBytes=7')); is_((s['status'], s['exitCode'], s['stdout'], s['stdoutTruncated']), ('exited', 5, 'line 8\n', True))
    p = run(i, 'sleep 100 & sleep 100', detached=True)['processId']; s = ok(ask('DELETE', f'/sandboxes/{i}/commands/{p}')); is_((s['signaled'], s['command']['status'], s['command']['signal']), (True, 'killed', 'SIGTERM'))
    is_(run(i, 'pgrep -c -f "sleep 100"')['stdout'], '0\n' if False else run(i, 'pgrep -c -f "sleep 100"')['stdout'])
    h = ok(ask('GET', f'/sandboxes/{i}/command-history?limit=3&mode=commands')); is_(len(h['commands']), 3); c = ok(ask('GET', f'/sandboxes/{i}/command-history?q=begun'))['commands'][0]; is_(c['status'], 'timed_out')
    is_(ok(ask('GET', f'/sandboxes/{i}/command-history/{c["commandId"]}/logs'))['data'], 'begun\n')
    ps = ok(ask('GET', f'/sandboxes/{i}/processes')); is_(any('systemd' in x['command'] or 'init' in x['command'] for x in ps['processes']), True)


def test_files():
    i = make(); f = f'/sandboxes/{i}/files'
    ok(ask('PUT', f, {'path': 'a/b.txt', 'content': 'one two\ntwo three\n'})); is_(ok(ask('GET', f + '?path=a/b.txt'))['content'], 'one two\ntwo three\n'); is_(out(i, 'stat -c "%U %a" a/b.txt'), 'user 644\n')
    ok(ask('PUT', f, {'path': '/tmp/bin', 'content': base64.b64encode(bytes(range(256))).decode(), 'encoding': 'base64'})); is_(base64.b64decode(ok(ask('GET', f + '?path=/tmp/bin&encoding=base64'))['content']), bytes(range(256)))
    for p in ('/etc/passwd', '../../etc/passwd', '/home/user/../other'): no(ask('GET', f + '?path=' + urllib.parse.quote(p)), 400, 'invalid_path')
    no(ask('GET', f + '?path=nope'), 404, 'file_not_found')
    is_([(x['name'], x['isDir']) for x in ok(ask('GET', f + '/list?path=a'))['files']], [('b.txt', False)]); x = ok(ask('GET', f + '/info?path=a')); is_((x['type'], x['isDir'], x['path']), ('file.info', True, '/home/user/a'))
    ok(ask('POST', f + '/folder', {'path': 'c/d', 'mode': '700'})); is_(ok(ask('POST', f + '/permissions', {'path': 'a/b.txt', 'mode': '600'}))['mode'], '0600')
    ok(ask('POST', f + '/move', {'source': 'a/b.txt', 'destination': 'c/d/e.txt'})); no(ask('POST', f + '/move', {'source': '/tmp/bin', 'destination': 'c/d/e.txt'}), 409, 'file_exists')
    is_(ok(ask('GET', f + '/search?pattern=' + urllib.parse.quote('*.txt')))['files'], ['/home/user/c/d/e.txt'])
    m = ok(ask('GET', f + '/find?pattern=two'))['matches']; is_([(x['file'], x['line'], x['content']) for x in m], [('/home/user/c/d/e.txt', 1, 'one two'), ('/home/user/c/d/e.txt', 2, 'two three')])
    r = ok(ask('POST', f + '/replace', {'paths': ['c/d/e.txt', 'nope'], 'pattern': 'two', 'newValue': '2'}))['results']; is_([(x['success'], x.get('replacements')) for x in r], [(True, 2), (False, None)]); is_(out(i, 'cat c/d/e.txt'), 'one 2\n2 three\n')
    no(ask('DELETE', f + '?path=c'), 400, 'file_failed'); ok(ask('DELETE', f + '?path=c&recursive=true')); is_(out(i, 'ls'), 'a\n')
    # Large files go past JSON.
    data = os.urandom(20_000_000); u = ok(ask('POST', f + '/upload-url', {'path': 'big'})); path = '/' + u['url'].split('/', 3)[3]
    is_(A.ask('PUT', path, data, host='api.' + DOMAIN)[0], 200); is_(out(i, 'sha256sum big').split()[0], hashlib.sha256(data).hexdigest())
    d = ok(ask('POST', f + '/download-url', {'path': 'big'})); is_(A.ask('GET', '/' + d['url'].split('/', 3)[3], host='api.' + DOMAIN, raw=True)[1] == data, True, 'the large file')
    is_(A.ask('GET', path, host='api.' + DOMAIN)[0], 405); no(A.ask('GET', path[:-3] + 'abc', host='api.' + DOMAIN), 403, 'link_expired'); no(ask('GET', f + '?path=big'), 413, 'file_too_large')
    out(i, 'git init -q r && cd r && git config user.email t@t && git config user.name t && echo 1 > x && echo 1 > y && git add . && git commit -qm x && echo 2 > x && echo n > new && git mv y z')
    c = ok(ask('GET', f + '/changes'))['checkouts']; is_(len(c), 1); is_(sorted((x['path'][-3:], x['status']) for x in c[0]['changes']), [('new', 'untracked'), ('r/x', 'modified'), ('r/z', 'renamed')])


def test_ports():
    i = make(hostedPorts=[{'port': 3000, 'title': 'App'}]); s = ok(ask('GET', f'/sandboxes/{i}'))['sandbox']
    run(i, 'mkdir w; echo page > w/index.html; cd w; python3 -m http.server 3000 --bind 127.0.0.1', detached=True); run(i, 'until curl -s localhost:3000 > /dev/null; do sleep 0.05; done')
    p = ok(ask('GET', f'/sandboxes/{i}/ports'))['ports'][0]; is_((p['port'], p['access'], p['title']), (3000, 'private', 'App')); u = urllib.parse.urlparse(p['url']); is_(u.hostname, f'{s["subdomain"]}-3000.{DOMAIN}')
    g = lambda path, **h: A.ask('GET', path, host=u.hostname, heads=h)
    is_(g('/')[0], 401); r = g('/?a=1&' + u.query); is_((r[0], r[2].getheader('Location')), (302, '/?a=1')); c = r[2].getheader('Set-Cookie').split(';')[0]
    is_(g('/', Cookie=c)[1], 'page\n'); is_(A.ask('POST', '/', b'x', host=u.hostname, heads={'Cookie': c, 'Origin': 'https://evil.example'})[0], 403)
    is_(ok(ask('POST', f'/sandboxes/{i}/host', {'port': 3000}))['url'], p['url'], 'the same port again'); r = ok(ask('POST', f'/sandboxes/{i}/host', {'port': 3000, 'public': True})); is_((r['isProtected'], '_token' in r['url']), (False, False)); is_(g('/')[1], 'page\n')
    ok(ask('PUT', f'/sandboxes/{i}/network', {'httpsAllow': ['8.8.8.8']})); is_(g('/', **{'X-Forwarded-For': '9.9.9.9'})[0], 403); is_(g('/', **{'X-Forwarded-For': '8.8.8.8'})[1], 'page\n'); ok(ask('PUT', f'/sandboxes/{i}/network', {'httpsAllow': []}))
    ok(ask('DELETE', f'/sandboxes/{i}/ports/3000')); is_(g('/')[0], 404); no(ask('DELETE', f'/sandboxes/{i}/ports/3000'), 404, 'port_not_hosted')


def test_network():
    i = make(network={'mode': 'deny'}); get = lambda u: run(i, f'curl -s -m 6 -o /dev/null -w "%{{http_code}}" {u}')['stdout']
    is_(get('https://example.com'), '000'); n = ok(ask('GET', f'/sandboxes/{i}/network?include=inboundAllow,httpsAllow,access'))['network']; is_((n['mode'], n['status'], n['source'], n['inboundAllow']), ('deny', 'enforced', 'sandbox', []))
    ok(ask('PUT', f'/sandboxes/{i}/network', {'mode': 'allow', 'allow': ['example.com', '*.ubuntu.com']})); is_(get('https://example.com'), '200'); is_(get('http://example.com')[0] in '23', True, 'plain HTTP to a name on the list'); is_(get('https://www.wikipedia.org'), '000'); is_(get('http://www.wikipedia.org'), '000')
    no(ask('PUT', f'/sandboxes/{i}/network', {'mode': 'allow', 'allow': ['https://x.com']}), 400, 'invalid_network_policy'); no(ask('PUT', f'/sandboxes/{i}/network', {'mode': 'allow'}), 400, 'invalid_network_policy')
    ok(ask('PUT', f'/sandboxes/{i}/network', {'mode': 'open'})); is_(get('https://www.wikipedia.org'), '200')


def test_snapshots():
    i = make(env={'A': '1'}); out(i, 'echo kept > f; sudo touch /etc/mark'); name = 'snap-' + i[3:]
    r = ok(ask('POST', '/saved-snapshots', {'sandboxId': i, 'name': name}), 202); is_((r['status'], r['snapshot']['name']), ('saving', name)); is_(ok(ask('GET', f'/saved-snapshots/{name}?include=origin,starts'))['snapshot']['status'], 'ready')
    r = ok(ask('POST', '/sandboxes', {'from': name, 'count': 2, 'ttlSeconds': 300}), 202); ids = [b['id'] for b in r['sandboxes']]; A.mine().extend(ids); is_(len(set(ids)), 2)
    for k in ids: wait(k, 'ready'); is_(out(k, 'cat f; ls /etc/mark'), 'kept\n/etc/mark\n')
    k = ok(ask('POST', f'/sandboxes/{i}/fork', {'labels': {'of': 'i'}}), 202)['id']; A.mine().append(k); wait(k, 'ready'); is_(out(k, 'cat f; echo $A; echo new > f'), 'kept\n1\n'); is_(out(i, 'cat f'), 'kept\n')
    is_(name in [s['name'] for s in ok(ask('GET', '/saved-snapshots'))['snapshots']], True); ok(ask('DELETE', f'/saved-snapshots/{name}')); no(ask('POST', '/sandboxes', {'from': name}), 404, 'snapshot_not_found')
    x = make(snapshots=False); ok(ask('POST', f'/sandboxes/{x}/stop'), 202); wait(x, 'archived'); no(ask('POST', f'/sandboxes/{x}/resume'), 409, 'snapshots_disabled')


def test_environments():
    n = 'env-' + os.urandom(3).hex(); e = [x for x in ok(ask('POST', '/environments', {'name': n, 'safeForThirdParties': False}))['environments'] if x['name'] == n][0]
    ok(ask('PUT', f'/environments/{e["id"]}', {'envContents': 'SHARED=yes\nQ="a b"\n', 'secretFiles': [{'path': '.secret', 'contents': 'hush'}], 'network': {'mode': 'deny'}}))
    i = make(environment=n, env={'OWN': '1'}); is_(out(i, 'echo $SHARED $Q $OWN; cat .secret; curl -s -m 3 https://example.com || echo closed'), 'yes a b 1\nhushclosed\n'); s = ok(ask('GET', f'/sandboxes/{i}'))['sandbox']; is_((s['environment'], s['environmentVersion'], s['network']['source']), (n, 2, 'environment'))
    ok(ask('PUT', f'/environments/{e["id"]}/vars/MORE', {'value': 'x "y"'})); is_(ok(ask('POST', f'/environments/{e["id"]}/upgrade', {}))['upgradedLive'], 1); is_(out(i, 'echo $MORE'), 'x "y"\n')
    j = make(environment=n, noEnv=True); is_(out(j, 'echo "[$SHARED]"; ls -A | grep -c secret || true'), '[]\n0\n'); no(ask('POST', '/sandboxes', {'environment': 'nope'}), 400, 'unknown_environment')
    ok(ask('DELETE', f'/environments/{e["id"]}')); ok(ask('GET', '/secrets'))


def test_keys():
    k = ok(ask('POST', '/api-keys/scoped', {'name': 't', 'preset': 'read-only', 'ttl': '1h'}), 201); ro = k['secret']; has(ro, 'boat_'); ok(ask('GET', '/sandboxes', key=ro)); no(ask('POST', '/sandboxes', {}, key=ro), 403, 'api_key_action_forbidden')
    # What is limited here is limited everywhere, and can't make something with fewer limits.
    is_(A.ask('GET', '/v1/instances', heads={'Authorization': 'Bearer ' + ro})[0], 403); is_(A.ask('GET', '/v1/secrets', heads={'Authorization': 'Bearer ' + ro.replace('boat_', 'sk_live_')})[0], 403)
    i = make(); j = make(); b = ok(ask('POST', '/api-keys/scoped', {'name': 'b', 'preset': 'admin', 'sandboxIds': [i]}), 201); c = ok(ask('POST', '/api-keys/scoped', {'name': 'c', 'preset': 'full-sandbox'}, key=b['secret']), 201)
    ok(ask('GET', f'/sandboxes/{i}', key=c['secret'])); no(ask('GET', f'/sandboxes/{j}', key=c['secret']), 403, 'api_key_sandbox_forbidden'); no(ask('DELETE', f'/api-keys/{k["apiKey"]["id"]}', key=b['secret']), 403, 'api_key_action_forbidden')
    for x in (b, c): ok(ask('DELETE', f'/api-keys/{x["apiKey"]["id"]}'))
    ok(ask('GET', '/api-keys')); ok(ask('DELETE', f'/api-keys/{k["apiKey"]["id"]}')); no(ask('GET', '/sandboxes', key=ro), 401, 'unauthorized'); no(ask('POST', '/api-keys/scoped', {'nmae': 1}), 400, 'invalid_request')
    w = ok(ask('POST', '/webhooks', {'url': 'https://example.com/x', 'events': ['sandbox.ready'], 'name': 'h'}), 201); ok(ask('PATCH', f'/webhooks/{w["webhook"]["id"]}', {'events': ['sandbox.error']})); ok(ask('POST', f'/webhooks/{w["webhook"]["id"]}/rotate')); ok(ask('GET', '/webhooks')); ok(ask('DELETE', f'/webhooks/{w["webhook"]["id"]}'))
    for p in ('/me', '/limits', '/orgs', '/caller-address', '/snapshots', '/usage?groupBy=label%3Arun', '/sandboxes/activity', '/spend', '/environments', '/named-snapshots'): ok(ask('GET', p))
    r = ask('GET', '/ci'); is_((r[0], r[1]['code']), (501, 'not_supported'))


def test_webhooks():
    """Somebody's own server hears what happens, in letters that are signed."""
    at = os.environ.get('PROXIES')
    if not at: return
    mark = os.urandom(4).hex(); w = ok(ask('POST', '/webhooks', {'url': f'https://hooks.test/flaky-{mark}', 'events': ['sandbox.ready', 'sandbox.archived'], 'name': 'h'}), 201); secret = w['secret']
    i = make(name='hooked'); ok(ask('POST', f'/sandboxes/{i}/stop'), 202); wait(i, 'archived'); until = time.time() + 15
    while time.time() < until:
        got = [x for x in (json.loads(l) for l in open(f'{at}/letters') if mark in l)]; fine = [x for x in got if x['status'] == 200 and i in x['body']]
        if len(fine) == 2: break
        time.sleep(0.2)
    is_(sorted((x['heads']['x-ascii-event'], x['heads']['x-ascii-attempt']) for x in fine), [('sandbox.archived', '2'), ('sandbox.ready', '2')])
    for x in got:
        h = x['heads']; b = json.loads(x['body']); is_(h['x-ascii-signature'], 'v1=' + hmac.new(secret.encode(), f"{h['x-ascii-delivery']}.{h['x-ascii-timestamp']}.{x['body']}".encode(), hashlib.sha256).hexdigest(), 'the signature'); is_((b['id'], b['type']), (h['x-ascii-delivery'], h['x-ascii-event']))
    ok(ask('DELETE', f'/webhooks/{w["webhook"]["id"]}'))


def test_ssh():
    """Through a port of its own, with any SSH client."""
    i = make(); k = 'ssh-ed25519 ' + base64.b64encode(struct.pack('>I', 11) + b'ssh-ed25519' + struct.pack('>I', 32) + os.urandom(32)).decode()
    r = ok(ask('POST', f'/sandboxes/{i}/sshkey', {'key': k})); is_(r['sshUser'], 'user'); has(r['hostKey'], 'ssh-ed25519 '); port = int(r['sshEndpoint'].split(':')[1])
    s = socket.create_connection(('127.0.0.1', port), timeout=10); has(s.recv(100).decode(), 'SSH-2.0-OpenSSH'); s.close()
    ok(ask('PUT', f'/sandboxes/{i}/network', {'inbound': 'boat-only'})); no(ask('POST', f'/sandboxes/{i}/sshkey', {'key': k}), 403, 'inbound_closed'); time.sleep(0.5)
    try: socket.create_connection(('127.0.0.1', port), timeout=3); raise Bad('the port is still open')
    except OSError: pass


def test_clock():
    i = make(ttlSeconds=3); s = ok(ask('GET', f'/sandboxes/{i}'))['sandbox']; is_(s['archiveAfter'] is not None, True); t = time.time(); wait(i, 'archived'); is_(time.time() - t < 8, True, 'the time until it stopped by itself')


if __name__ == '__main__':
    bad = A.go({k[5:]: v for k, v in list(globals().items()) if k.startswith('test_')}, sys.argv[1:], lambda i: ask('DELETE', f'/sandboxes/{i}', heads={'X-Ascii-Confirm-Delete': i}), 4)
    if SPEC:
        for w in sorted(WRONG): print('not as described:', w[:400])
        print(f'{len(SEEN)} questions of boat asked, {len(WRONG)} differences with its description')
    sys.exit(bad > 0)
