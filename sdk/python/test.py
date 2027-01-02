"""Tries everything in the library against a Bloodhut that runs: that of your Mac, or a server.

    BLOODHUT_URL=… BLOODHUT_KEY=… python3 test.py [words of the tests you want]"""
import concurrent.futures as cf, os, pathlib, socket, sys, tempfile, threading, time, traceback, urllib.request, uuid
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from bloodhut import Bloodhut, BloodhutError, Hut

home = Bloodhut(); first = home.create(); MAC = not hasattr(first, 'template'); first.delete()
TESTS = []; LOCAL = threading.local()


def test(name, where=''):
    def take(f):
        if (not where or (where == 'mac') == MAC) and (len(sys.argv) < 2 or any(w in name for w in sys.argv[1:])): TESTS.append((name, f))
        return f
    return take


def is_(got, want, what=''):
    if got != want: raise AssertionError(f'{what or "answer"}: {got!r} and not {want!r}')


def no(f, code):
    try: f()
    except BloodhutError as e: is_(e.code, code, str(e)); return e
    raise AssertionError(f'{code} was expected')


def attempt(f):
    try: return f()
    except BloodhutError as e: return e.code


def keep(h): LOCAL.mine.append(h); return h
def hut(*a, **k): return keep(home.create(*a, **(k if MAC else {'cpu': 1, 'memory': 1, **k})))


@test('a first command, files and variables')
def _():
    h = hut('cat a.txt /tmp/b/c; echo $A $b_2; pwd; wc -c < bytes', files={'a.txt': 'one\n', '/tmp/b/c': 'two\n', 'bytes': b'\x00\xff\n'}, env={'A': 'x y', 'b_2': 'é'})
    is_((h.first.code, h.first.out, h.first.err, h.first.cwd), (0, 'one\ntwo\nx y é\n/work\n3\n', '', '/work')); is_(h.cwd, '/work'); is_(h.lives in ('linux', 'simulated'), True); is_(hut('echo hi').first.out, 'hi\n')


@test('commands: how they end, where the next one begins, and what they get')
def _():
    h = hut(); r = h.run('echo out; echo err >&2; cd /tmp; exit 3'); is_((r.code, r.out, r.err, r.cwd, h.cwd, r.timed_out, r.cut), (3, 'out\n', 'err\n', '/tmp', '/tmp', False, False)); is_(h.run('pwd').out, '/tmp\n')
    r = h.run('pwd; echo $X; cat; cd /', cwd='/usr', env={'X': 'it\'s "1" $HOME'}, stdin='typed\n'); is_(r.out, '/usr\nit\'s "1" $HOME\ntyped\n'); is_(h.run('pwd; echo "[$X]"').out, '/tmp\n[]\n'); is_(h.run('wc -c', stdin=b'\x00\x01\x02\xff').out.strip(), '4')
    # A command never runs anywhere else than where somebody wanted it, and only a folder that somebody named is forgotten again.
    r = h.run('echo ran; cd /', cwd='/no where'); is_((r.code, r.out, 'There is no folder /no where' in r.err), (1, '', True)); h.run('cd /usr', env={'A': '1'}); is_(h.run('pwd; cat; cd /tmp', stdin='typed\n').out, '/usr\ntyped\n'); is_(h.run('pwd', keep=False, on_out=lambda x: is_(x, '/tmp\n')).out, '')
    is_(h.run('nope-nope').code, 127); is_(h.run('if').code, 2); e = no(lambda: h.run('echo bad >&2; exit 4', check=True), 'command_failed'); is_((e.result.code, 'bad' in str(e)), (4, True))
    t = time.time(); r = h.run('echo a; sleep 20', timeout=0.7); is_((r.code, r.timed_out, time.time() - t < 4), (124, True, True))


@test('what a command says comes as it says it, and who raises something ends it', 'server')
def _():
    h = hut(); got = []; t = time.time(); r = h.run('for i in 1 2 3; do echo $i é; sleep 0.3; done; echo e >&2', on_out=lambda x: got.append(time.time() - t), on_err=got.append)
    is_((r.out, r.err, got[-1], len(got)), ('1 é\n2 é\n3 é\n', 'e\n', 'e\n', 4)); is_(got[2] - got[0] > 0.4, True, str(got))
    def enough(x): raise KeyError('enough')
    t = time.time()
    try: h.run('echo begun; sleep 21; echo never', on_out=enough); raise AssertionError('it went on')
    except KeyError: pass
    is_(time.time() - t < 3, True); time.sleep(0.6); is_(h.run('pgrep -c sleep || true').out.strip(), '0')


@test("files: in, out, lists, and what isn't there")
def _():
    h = hut(); h.write('d/e/run.sh', '#!/bin/sh\necho ran\n', mode=0o755); is_(h.run('d/e/run.sh').out, 'ran\n'); h.write("d/it's ü.txt", 'text'); is_(h.read("d/it's ü.txt"), 'text'); data = bytes(i * 7 % 256 for i in range(70_000)); h.write(pathlib.PurePosixPath('/tmp/all'), data); is_(h.read_bytes('/tmp/all'), data)
    is_(sorted((f.name, f.kind) for f in h.files('d')), [('e', 'folder'), ("it's ü.txt", 'file')]); f = h.files('d/e')[0]; is_((f.name, f.size, f.mode), ('run.sh', 19, '0755'))
    for f, code in ((lambda: h.read('nope'), 'no_such_file'), (lambda: h.files('nope'), 'no_such_file'), (lambda: h.read('d'), 'is_a_folder'), (lambda: h.files('d/e/run.sh'), 'not_a_folder'), (lambda: h.remove('nope'), 'no_such_file')): no(f, code)
    with tempfile.TemporaryDirectory() as t:
        p = pathlib.Path(t); (p / 'f/sub').mkdir(parents=True); (p / 'f/a').write_text('1'); (p / 'f/sub/b.sh').write_text('#!/bin/sh\necho two\n'); (p / 'f/sub/b.sh').chmod(0o755)
        h.upload(p / 'f', 'g h'); h.upload(p / 'f/a', '/tmp/x/y'); is_(h.run("find 'g h' /tmp/x | sort; 'g h/sub/b.sh'").out, '/tmp/x\n/tmp/x/y\ng h\ng h/a\ng h/sub\ng h/sub/b.sh\ntwo\n')
        # They belong to who works there, and a folder that was there keeps its rights.
        (p / 'f').chmod(0o700); h.upload(p / 'f', '/tmp'); is_(h.run("stat -c '%u %a' /tmp /tmp/sub/b.sh").out, '0 1777\n0 755\n'); h.run("cd '/work/g h'; ln -s /usr/bin/env link; ln a same; mkdir none; chmod 500 none", check=True, cwd='/')
        h.download('g h', p / 'back'); is_((p / 'back/sub/b.sh').read_text(), '#!/bin/sh\necho two\n'); is_((p / 'back/sub/b.sh').stat().st_mode & 0o777, 0o755); is_(os.readlink(p / 'back/link'), '/usr/bin/env'); is_((p / 'back/same').read_text(), '1'); h.download('g h', p / 'back')
        h.download('g h/sub/b.sh', p / 'one'); is_(((p / 'one').stat().st_size, (p / 'one').stat().st_mode & 0o777), (19, 0o755)); no(lambda: h.download('nope', p / 'nope'), 'no_such_file'); is_(sorted(x.name for x in p.iterdir()), ['back', 'f', 'one'])
        # Somebody in the hut who wants to write elsewhere on this computer.
        evil = f"""mkdir -p /tmp/evil && cat > /tmp/evil/make.py <<'E'
import tarfile, io, sys
t = tarfile.open('/tmp/evil/a.tar.gz', 'w:gz'); n, link = sys.argv[1:]
m = tarfile.TarInfo('ok'); m.size = 1; t.addfile(m, io.BytesIO(b'x'))
if link: m = tarfile.TarInfo('l'); m.type = tarfile.SYMTYPE; m.linkname = link; t.addfile(m)
m = tarfile.TarInfo(n); m.size = 1; t.addfile(m, io.BytesIO(b'x')); t.close()
E
printf '#!/bin/sh\\nfor a; do case $a in *.tar.gz) cp /tmp/evil/a.tar.gz $a;; esac; done\\n' > /usr/local/bin/tar; chmod +x /usr/local/bin/tar"""
        h.run(evil, check=True); (p / 'safe').mkdir(); (p / 'safe/mine').symlink_to(p)
        for n, link in (('../up', ''), (str(p / 'up'), ''), ('l/up', str(p)), ('l/up', '..'), ('mine/up', '')):
            h.run(f"python3 /tmp/evil/make.py '{n}' '{link}'", check=True)
            try: h.download('/tmp/evil', p / 'safe')
            except BloodhutError as e: is_(e.code, 'leads_out')
            is_((p / 'up').exists(), False, f'{n} {link}')
        h.run('rm /usr/local/bin/tar')
    h.remove('d'); h.remove('g h'); is_(h.files(), [])


@test('something that goes on by itself')
def _():
    h = hut(); p = h.start('echo it is $W; exec python3 -m http.server 8000', cwd='/tmp', env={'W': 'on'})
    for _ in range(50):
        if '200' in h.run('python3 -c \'import urllib.request as u; print(u.urlopen("http://localhost:8000").status)\' 2> /dev/null').out: break
        time.sleep(0.1)
    is_(p.running(), True); is_(p.output().startswith('it is on\n'), True); p.stop(); time.sleep(0.2); is_(p.running(), False)


@test('copies and sleep, with what runs in them')
def _():
    h = hut('sleep 500 > /dev/null 2>&1 & echo $! > /tmp/pid', files={'a': '1'}); alive = 'cat /work/a; kill -0 $(cat /tmp/pid) && echo alive; echo 2 > /work/a'; all_ = [keep(c) for c in h.fork(2)]; is_(len({h.id, *(c.id for c in all_)}), 3)
    for c in all_: is_(c.run(alive).out, '1alive\n')
    is_(keep(h.fork()).read('a'), '1'); is_(h.sleep().lives, 'asleep'); is_(home.get(h.id).lives, 'asleep'); is_(h.run(alive).out, '1alive\n'); h.sleep(); is_(h.wake().lives, 'linux')


@test("what isn't there, and what makes no sense")
def _():
    no(lambda: home.get('nope'), 'no_such_hut')
    with home.create() as h: is_(h.id in [x.id for x in home.list()], True)
    no(lambda: h.run('ls'), 'no_such_hut'); no(h.delete, 'no_such_hut'); no(lambda: Bloodhut('http://127.0.0.1:9').list(), 'unreachable'); is_('Hut' in repr(h), True)


@test('many threads with one Bloodhut, and a connection that was closed meanwhile')
def _():
    h = hut()
    with cf.ThreadPoolExecutor(16) as p: is_(list(p.map(lambda i: h.run(f'echo {i}').out, range(60))), [f'{i}\n' for i in range(60)])
    for c in home._ready: c.sock.shutdown(2)
    is_(h.run('echo still').out, 'still\n')


@test('a connection that breaks, and one that says no before it has heard everything')
def _():
    def serve(c):
        q = c.recv(65536).decode('latin1').split(' ')[1]
        if 'path=big' in q: c.sendall(b'HTTP/1.1 413 No\r\nContent-Length: 39\r\nConnection: close\r\n\r\n{"error": "too big", "code": "no_room"}'); c.shutdown(1); time.sleep(0.3); c.close(); return
        if q == '/huts': b = b'{"id": "x", "lives": "linux", "cwd": "/work", "folder": "/work"}'; c.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n' % len(b) + b)
        else: c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\nContent-Length: 1000\r\n\r\n' + (b'{"out": "half"}\n{"ou' if '/run' in q else b'{"log": "half"}\n'))
        time.sleep(0.05); c.close()
    def wait():
        try:
            while True: threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
        except OSError: pass
    s = socket.create_server(('127.0.0.1', 0)); threading.Thread(target=wait, daemon=True).start()
    b = Bloodhut(f'http://127.0.0.1:{s.getsockname()[1]}', ''); h = b.create(); got = []; no(lambda: h.run('x', on_out=got.append), 'cut_off'); is_(got, ['half']); no(lambda: h.read('x'), 'cut_off'); no(lambda: b.add_template('x', image='x'), 'cut_off')
    with tempfile.TemporaryDirectory() as t: no(lambda: h.download('x', pathlib.Path(t, 'half')), 'cut_off'); is_(list(pathlib.Path(t).iterdir()), [])
    # Depending on who was first its words may be lost, but never that it was a no.
    try: h.write('big', b'x' * 9_000_000); raise AssertionError('it was taken')
    except BloodhutError as e: is_(e.status, 413, str(e))
    s.close()


@test('what only a server can do says so', 'mac')
def _():
    h = hut(); no(lambda: h.run('id', user='nobody'), 'only_on_a_server'); no(lambda: h.write('big', b'x' * (201 << 20)), 'too_large')
    for f in (lambda: home.create(template='x'), lambda: home.create(internet=['a.com']), home.templates, lambda: h.open(80), lambda: h.save('x'), lambda: h.update(name='x'), h.logs, h.restart): no(f, 'only_on_a_server')


@test('names, sizes, ports and changes', 'server')
def _():
    name = 'p-' + uuid.uuid4().hex[:8]; h = hut(name=name, disk=12, env={'A': '1'}, sleep_after=60, delete_after=3600); is_((h.name, h.cpu, h.memory, h.disk, h.sleep_after, h.delete_after, h.internet), (name, 1, 1, 12, 60, 3600, True)); no(lambda: home.create(name=name), 'name_taken')
    with cf.ThreadPoolExecutor(5) as p: all_ = list(p.map(lambda _: attempt(lambda: home.create(name=name + '-1', cpu=1, memory=1)), range(5))); [keep(x) for x in all_ if isinstance(x, Hut)]; is_(sorted(x if isinstance(x, str) else 'made' for x in all_), ['made'] + ['name_taken'] * 4)
    is_(h.name, name); is_(keep(h.fork(name=name + '-2')).name, name + '-2')
    h.update(env={'A': None, 'B': '2'}, internet=False, sleep_after=0); is_((h.sleep_after, h.internet), (0, False)); is_(h.run('echo "[$A$B]"; curl -s -m 2 https://example.com > /dev/null || echo closed').out, '[2]\nclosed\n')
    h.write('index.html', 'hello'); h.start('python3 -m http.server 8000'); url = h.open(8000); is_(h.refresh().ports, [{'port': 8000, 'url': url}])
    for _ in range(60):
        if h.run('python3 -c \'import urllib.request as u; u.urlopen("http://localhost:8000")\' 2> /dev/null').code == 0: break
        time.sleep(0.1)
    if home.url.startswith('http:'): is_(urllib.request.urlopen(urllib.request.Request(home.url, headers={'Host': url.split('//')[1]})).read(), b'hello')
    h.close(8000); is_(h.refresh().ports, []); h.restart(); is_(h.run('cat index.html').out, 'hello')


@test('templates from an image, a folder and a hut', 'server')
def _():
    name = 'p-' + uuid.uuid4().hex[:8]; log = []
    with tempfile.TemporaryDirectory() as t:
        pathlib.Path(t, 'Dockerfile').write_text('FROM python:3.13-alpine\nWORKDIR /app\nCOPY hi.py .\nCMD ["python", "-u", "-c", "print(\'I am here\'); import time; time.sleep(1000)"]\n'); pathlib.Path(t, 'hi.py').write_text("print('hi')\n")
        x = home.add_template(name, folder=t, description='é', on_log=log.append); is_((x.name, x.yours, x.version, x.description, 'hi.py' in ''.join(log)), (name, True, 1, 'é', True))
    h = hut('pwd; python hi.py', template=name); is_(h.first.out, '/app\nhi\n'); p = h.start('sleep 500'); is_(p.running(), True, 'without bash'); p.stop(); time.sleep(0.15); is_(p.running(), False)
    for _ in range(40):
        if 'I am here' in h.logs(): break
        time.sleep(0.1)
    is_('I am here' in h.logs(), True); is_(h.save(name + '-s').name, name + '-s'); is_(hut('ls', template=name + '-s').first.out, 'hi.py\n')
    is_({name, name + '-s'} <= {x.name for x in home.templates()}, True); home.delete_template(name); home.delete_template(name + '-s'); no(lambda: home.delete_template(name), 'no_such_template'); no(lambda: home.add_template('Bad Name', image='x:1'), 'invalid_request')


def go(t):
    name, f = t; s = time.time(); LOCAL.mine = []; why = ''
    try: f()
    except Exception: why = traceback.format_exc()
    for h in LOCAL.mine: h.__exit__()
    print(f'{"FAILED" if why else "ok    "} {name:72} {time.time() - s:.1f} s' + ('\n       ' + why.replace('\n', '\n       ') if why else ''), flush=True); return bool(why)


t0 = time.time()
with cf.ThreadPoolExecutor(4) as pool: bad = sum(pool.map(go, TESTS))
print(f'{f"{bad} went wrong" if bad else "all ok"}, in {time.time() - t0:.1f} s, with Bloodhut on a {"Mac" if MAC else "server"}'); sys.exit(bad > 0)
