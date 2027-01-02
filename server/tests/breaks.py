#!/usr/bin/env python3
"""Breaks a server in every way that it may break, and looks if anything of anybody got lost. Only for a server that nobody uses, as root on that
server itself, with the service `bloodhut` on it and nothing in front.

    KEY=… DATA=/var/lib/bloodhut DOMAIN=hut.test PORT=7474 python3 breaks.py [kill] [hand] [power] [race] [torn]

kill: the program ends in the middle of everything. hand: a newer one takes over. power: the power goes, and only what was really on the disk
is there afterwards. race: many people want something else from the same sandbox at the same moment. torn: a file that makes no sense."""
import concurrent.futures as cf, http.client, importlib, json, os, random, re, subprocess, sys, threading, time
A = importlib.import_module('all'); ask, ok, is_, has, Bad = A.ask, A.ok, A.is_, A.has, A.Bad
DATA = os.environ['DATA']; BOAT = {'Authorization': 'Bearer ' + A.KEY.replace('sk_live_', 'boat_')}


def run(c, check=True):
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    if check and r.returncode: raise Bad(f'{c}: {r.stderr or r.stdout}')
    return r.stdout


def healthy(wait=20):
    until = time.time() + wait
    while True:
        try:
            if ask('GET', '/health', wait=3)[0] == 200: return
        except (OSError, http.client.HTTPException): pass
        if time.time() > until: raise Bad('The server doesn\'t come back: ' + run('journalctl -u bloodhut -n 12 --no-pager -o cat', False))
        time.sleep(0.05)


def patient(method, path, body=None, heads=None, wait=25):
    """Asks like a program behind the front: who finds nobody tries again."""
    until = time.time() + wait
    while True:
        try: r = ask(method, path, body, heads, wait=60)
        except ConnectionRefusedError: r = None
        except (OSError, http.client.HTTPException) as e: r = (0, f'{type(e).__name__}: {e}')
        if r is not None and not (r[0] == 503 and 'server_restarting' in str(r[1])) or time.time() > until: return r or (0, 'nobody there')
        time.sleep(0.05)


# Keeps a number in its memory and writes it down again and again. What is on the disk afterwards says if something of it was lost, and the
# mark says if it is still the same process.
WRITER = """const fs=require('fs');let n=0;const me=Math.random().toString(36).slice(2);fs.writeFileSync('/root/me',me);const f=fs.openSync('/root/n','w');
setInterval(()=>{n++;fs.writeSync(f,n+'\\n');if(n%10==0)fs.fsyncSync(f)},5);require('http').createServer((q,r)=>r.end(me+' '+n)).listen(3000,'0.0.0.0')"""


def begin(i):
    A.out(i, 'rm -f /root/me /root/n'); A.sh(i, f"cat > /root/w.js <<'END'\n{WRITER}\nEND\nexec node /root/w.js", background=True)
    for _ in range(200):
        if A.sh(i, "node -e \"require('http').get('http://127.0.0.1:3000/',r=>process.exit(0)).on('error',()=>process.exit(1))\"")['exit_code'] == 0: return
        time.sleep(0.02)
    raise Bad(f'{i}: the writer doesn\'t begin')


# Every line is the next number. Of what wasn't really written down yet when a machine ended, ext4 may leave empty bytes at the end.
READER = """const b=require('fs').readFileSync('/root/n'),l=b.toString('latin1').split('\\n');let i=0;while(i<l.length-1&&l[i]===String(i+1))i++;
const rest=l.slice(i).join('');console.log(i,/^[\\0]*$/.test(rest)?'well':'broken: '+JSON.stringify(rest.slice(0,40)))"""


def look(i, lives=None):
    """Nothing is missing in what it wrote, its disk is well, and it is the same process as before, if it should be. Gives who it is."""
    said = A.out(i, f"cat > /tmp/r.js <<'END'\n{READER}\nEND\nnode /tmp/r.js; cat /root/me; echo; dmesg 2>/dev/null | grep -ic 'ext4-fs error\\|i/o error'; node -e \"require('http').get('http://127.0.0.1:3000/',r=>r.on('data',d=>console.log(String(d)))).on('error',()=>console.log('gone'))\"").split('\n')
    if 'well' not in said[0]: raise Bad(f'{i}: what it wrote is {said[0]}')
    is_(said[2], '0', f'{i}: errors of its disk'); alive = said[3].split(' ')[0] == said[1]
    if lives and not alive: raise Bad(f'{i}: its memory is gone: {said}')
    return said[1] if alive else None


def sane():
    """No sandbox has two machines, no network has two owners, and nothing was put aside."""
    boxes = {}
    for f in os.listdir(f'{DATA}/state/boxes'):
        if f.endswith('.json'): b = json.load(open(f'{DATA}/state/boxes/{f}')); boxes[b['id']] = b
    seen = {}
    for g in os.listdir('/sys/fs/cgroup/bloodhut'):
        m = re.fullmatch(r'(.+)-\d+', g)
        if not m or g.startswith(('egress-', 'seed-')): continue
        procs = open(f'/sys/fs/cgroup/bloodhut/{g}/cgroup.procs').read().split()
        if procs: seen.setdefault(m[1], []).append(g)
    for i, gs in seen.items():
        if len(gs) > 1: raise Bad(f'{i} has {len(gs)} machines: {gs}')
        if i not in boxes: raise Bad(f'{gs} belongs to nobody')
    slots = [b['slot'] for b in boxes.values() if b.get('pid', 0) > 0]; is_(len(slots), len(set(slots)), 'every machine has a network of its own')
    # A copy that was complete and not written down yet may be there. The disks of a sandbox never.
    lost = [x for x in (os.listdir(f'{DATA}/lost') if os.path.isdir(f'{DATA}/lost') else []) if not re.match(r'\d+-(backup|template)-', x)]; is_(lost, [], 'nothing was put aside')
    bad = [f for d in os.listdir(f'{DATA}/state') for f in os.listdir(f'{DATA}/state/{d}') if f.endswith('.unread')]; is_(bad, [], 'everything can be read')


def settled(i, wait=60):
    """Waits until nothing is going on with it any more."""
    until = time.time() + wait
    while True:
        b = ask('GET', f'/v1/instances/{i}')
        if b[0] == 404: return None
        if b[1]['status'] in ('running', 'sleeping', 'stopped', 'failed'):
            return b[1]
        if time.time() > until: raise Bad(f'{i} hangs in {b[1]["status"]}')
        time.sleep(0.05)


def up(i):
    """Runs again, whatever it was."""
    b = settled(i); why = b.get('status_reason')
    if b['status'] == 'failed': raise Bad(f'{i} failed: {why}')
    if b['status'] in ('stopped', 'sleeping'):
        for _ in range(200):
            # The server may still be putting it right.
            r = ask('POST', f'/v1/instances/{i}/start')
            if r[0] != 409: break
            time.sleep(0.1)
        if r[0] != 200: raise Bad(f'{i}: {r[1]}')
    return b


def hit(i, n):
    """Somebody wants something from it, and doesn't wait for the end."""
    deed = random.choice(['sleep', 'sleep', 'sleep', 'wake', 'wake', 'restart', 'stop', 'start', 'fork', 'backups', 'full', 'snapshot'])
    try:
        if deed == 'wake': return ask('POST', f'/v1/instances/{i}/exec', {'command': 'true'}, wait=30)
        if deed in ('fork', 'full'):
            r = ask('POST', f'/v1/instances/{i}/fork', {'name': 'break', 'mode': 'full' if deed == 'full' else 'filesystem'}, wait=30); return r
        if deed == 'snapshot': return ask('POST', f'/v1/instances/{i}/snapshot', {'name': f'break-{n}', 'mode': 'filesystem'}, wait=30)
        return ask('POST', f'/v1/instances/{i}/{deed}', wait=30)
    except (OSError, http.client.HTTPException): return None


def clear():
    for b in ok(ask('GET', '/v1/instances'))['data']:
        if b.get('name') == 'break': ask('DELETE', f'/v1/instances/{b["id"]}')
    for t in ok(ask('GET', '/v1/templates'))['data']:
        if t['name'].startswith('break-'): ask('DELETE', f'/v1/templates/{t["name"]}')


def some(n):
    with cf.ThreadPoolExecutor(n) as pool: all_ = list(pool.map(lambda _: A.make(name='break'), range(n))); list(pool.map(begin, all_))
    return all_


def kill():
    """The program of the server ends in the middle of everything, again and again. Blood ends it for a mistake, Linux for memory."""
    all_ = some(6); rounds = int(os.environ.get('ROUNDS', '12')); woken = 0
    for n in range(rounds):
        with cf.ThreadPoolExecutor(8) as pool:
            fs = [pool.submit(hit, random.choice(all_), n) for _ in range(8)]; time.sleep(random.uniform(0.01, 0.35)); run('systemctl kill -s KILL bloodhut'); [f.result() for f in fs]
        healthy()
        for b in ok(ask('GET', '/v1/instances'))['data']: settled(b['id'])
        sane()
        with cf.ThreadPoolExecutor(6) as pool: list(pool.map(up, all_)); alive = list(pool.map(look, all_)); [begin(i) for i, a in zip(all_, alive) if not a]
        woken += sum(a is not None for a in alive)
        # What was made meanwhile is either whole or not there.
        for b in ok(ask('GET', '/v1/instances'))['data']:
            if b['id'] not in all_ and b.get('name') == 'break':
                if b['status'] == 'running':
                    look(b['id'])
                ok(ask('DELETE', f'/v1/instances/{b["id"]}'))
    print(f'       {rounds} times, and {woken} of {rounds * 6} went on with everything in their memory')


def hand():
    """A newer server takes over while everybody is at work. Nobody hears a no, and nothing begins anew."""
    all_ = some(5); marks = {i: look(i, True) for i in all_}; stop = threading.Event(); wrong = []; count = 0
    def busy(i):
        nonlocal count
        while not stop.is_set():
            for r in (patient('POST', f'/v1/instances/{i}/sleep'), patient('POST', f'/v1/instances/{i}/exec', {'command': 'echo hi'})):
                count += 1
                if r[0] != 200: wrong.append(f'{i}: {r}')
            b = patient('POST', f'/v1/instances/{i}/fork', {'name': 'break', 'mode': 'full'})
            if b[0] != 201: wrong.append(f'fork of {i}: {b}')
            else: patient('DELETE', f'/v1/instances/{b[1]["id"]}')
    with cf.ThreadPoolExecutor(5) as pool:
        fs = [pool.submit(busy, i) for i in all_]
        for _ in range(4): time.sleep(random.uniform(1, 1.6)); t = time.time(); run('systemctl restart bloodhut'); healthy(); print(f'       handed over in {time.time() - t:.2f} s')
        stop.set(); [f.result() for f in fs]
    is_(wrong[:3], [], f'{len(wrong)} of {count} went wrong'); sane()
    for i in all_: is_(look(i, True), marks[i], 'the same process'); is_((settled(i).get('status_reason') or {}).get('code'), None)


def power():
    """The power goes. What Linux hadn't brought to the disk yet is gone, and nothing else is."""
    a, b, c, e = some(4); marks = {i: look(i, True) for i in (a, b, c, e)}
    A.do(b, 'sleep'); time.sleep(6); A.do(c, 'sleep'); ok(ask('DELETE', f'/v1/instances/{e}')); made = A.make(name='break')
    kept = json.load(open(f'{DATA}/state/boxes/{b}.json'))['kept']; is_(kept, True, 'who slept for a while is on the disk')
    is_(run(f'findmnt -no FSTYPE {DATA}').strip(), 'xfs')
    run(f'xfs_io -x -c shutdown {DATA}'); run('systemctl kill -s KILL bloodhut; systemctl stop --no-block bloodhut', False)
    for g in os.listdir('/sys/fs/cgroup/bloodhut'):
        if os.path.isdir(f'/sys/fs/cgroup/bloodhut/{g}'): open(f'/sys/fs/cgroup/bloodhut/{g}/cgroup.kill', 'w').write('1')
    time.sleep(1); run('systemctl reset-failed bloodhut', False)
    for _ in range(50):
        if subprocess.run(f'umount {DATA}', shell=True, capture_output=True).returncode == 0: break
        time.sleep(0.1)
    else: raise Bad(run(f'umount {DATA}; fuser -vm {DATA}', False))
    for n in run("ip netns list | cut -d' ' -f1 | grep '^hut' || true").split(): run(f'ip netns del {n}; ip link del hv{n[3:]} 2>/dev/null', False)
    run(f'mount {DATA}')
    # Another start of Linux, as far as the server knows.
    open(f'{DATA}/state/marks/boot.json', 'w').write('another'); run('systemctl start bloodhut'); healthy(40)
    for i in (a, b, c, made): up(i)
    sane(); is_(ask('GET', f'/v1/instances/{e}')[0], 404, 'who was deleted stays away'); is_(A.out(made, 'echo hi'), 'hi\n')
    is_(look(b, True), marks[b], 'who slept for a while still knows everything')
    for i in (a, c): look(i)
    print('       ' + run('journalctl -u bloodhut -n 4 --no-pager -o cat', False).strip().replace('\n', '\n       ')[:600])


def torn():
    """A file of state that makes no sense, and a disk of somebody unknown. Nothing of either is thrown away."""
    a, b = some(2); marks = {i: look(i, True) for i in (a, b)}; A.do(b, 'stop'); at = f'{DATA}/state/boxes/{b}.json'; whole = open(at).read()
    run('systemctl stop bloodhut'); open(at, 'w').write(whole[:200]); os.makedirs(f'{DATA}/disks/nobody1234'); open(f'{DATA}/disks/nobody1234/system', 'w').write('x')
    for _ in range(2):
        run('systemctl restart bloodhut'); healthy(); is_(ask('GET', f'/v1/instances/{b}')[0], 404); is_(os.path.exists(at + '.unread'), True); is_(os.path.exists(f'{DATA}/disks/{b}/system'), True, 'its disk'); is_(look(a, True), marks[a])
    is_([x.split('-', 1)[1] for x in os.listdir(f'{DATA}/lost') if 'nobody' in x], ['nobody1234'])
    # Somebody puts it right by hand.
    run('systemctl stop bloodhut'); os.remove(at + '.unread'); open(at, 'w').write(whole); run('systemctl start bloodhut; rm -rf ' + f'{DATA}/lost/*-nobody1234'); healthy(); up(b); is_(look(b), None); sane()


def race():
    """Ten people want something else from the same sandbox at once, in both APIs. It never has two machines, and it is well in the end."""
    all_ = some(3); bad = []; stop = threading.Event()
    r = ask('POST', '/api/v1/sandboxes', {'name': 'break', 'type': 'small'}, BOAT); x = r[1]['sandbox']['id'] if r[0] in (200, 201, 202) else None
    def watch():
        while not stop.is_set():
            seen = {}
            for g in os.listdir('/sys/fs/cgroup/bloodhut'):
                m = re.fullmatch(r'(.+)-\d+', g)
                if m and not g.startswith(('egress-', 'seed-')):
                    try:
                        if open(f'/sys/fs/cgroup/bloodhut/{g}/cgroup.procs').read().split(): seen.setdefault(m[1], []).append(g)
                    except OSError: pass
            for i, gs in seen.items():
                if len(gs) > 1: bad.append(f'{i} has {len(gs)} machines: {gs}')
            time.sleep(0.002)
    w = threading.Thread(target=watch); w.start(); said = {}
    def storm(n):
        until = time.time() + 12
        while time.time() < until:
            if x and n % 4 == 0:
                q = random.choice([('POST', f'/api/v1/sandboxes/{x}/stop', {'force': True}), ('POST', f'/api/v1/sandboxes/{x}/resume', {}), ('POST', f'/api/v1/sandboxes/{x}/resume', {'type': random.choice(['small', 'default'])}), ('POST', f'/api/v1/sandboxes/{x}/commands', {'command': 'true'})]); r = ask(*q, BOAT)
            else: r = hit(random.choice(all_), n)
            said[r[0]] = said.get(r[0], 0) + 1
            # A command ends with its machine, when somebody else stops that.
            if r[0] >= 500 and r[0] != 503 and 'hung up' not in str(r[1]) and 'hangs up' not in str(r[1]): bad.append(f'{r[0]} {str(r[1])[:200]}')
            if r[0] == 201 and isinstance(r[1], dict) and r[1].get('name') == 'break': ask('DELETE', f'/v1/instances/{r[1]["id"]}')
    with cf.ThreadPoolExecutor(12) as pool: list(pool.map(storm, range(12)))
    stop.set(); w.join(); print(f'       {dict(sorted(said.items()))}')
    is_(sorted(set(bad))[:4], [], 'one machine each'); [up(i) for i in all_]; [look(i) for i in all_]; sane()
    if x:
        for _ in range(200):
            s = ask('GET', f'/api/v1/sandboxes/{x}', None, BOAT)[1]['sandbox']['state']
            if s in ('ready', 'running', 'archived', 'stopped'): break
            time.sleep(0.1)
        ask('DELETE', f'/api/v1/sandboxes/{x}', None, {**BOAT, 'X-Ascii-Confirm-Delete': x})


if __name__ == '__main__':
    random.seed(int(os.environ.get('SEED', str(int(time.time()) % 1000)))); bad = 0; healthy(); clear()
    for name in sys.argv[1:] or ['race', 'hand', 'torn', 'kill', 'power']:
        t = time.time()
        try: globals()[name](); print(f'ok     {name:6} {time.time() - t:5.1f} s', flush=True)
        except Exception as e:
            import traceback
            line = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith('breaks.py')]
            bad += 1; print(f'FAILED {name:6} {time.time() - t:5.1f} s\n       line {line}: {type(e).__name__ if not isinstance(e, Bad) else ""} {e}', flush=True)
        try: healthy(); clear()
        except Exception as e: print('       and then: ' + str(e)[:300])
    sys.exit(bad > 0)
