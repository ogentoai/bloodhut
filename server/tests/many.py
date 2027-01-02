#!/usr/bin/env python3
"""Many sandboxes at once: how long each thing takes, and what one weighs when it does nothing. Runs on the server itself, which should be
started with more --memory than it has, because these hardly use any.

    KEY=sk_live_… DOMAIN=hut.test PORT=7474 python3 many.py 60 [how many at the same time]"""
import concurrent.futures as cf, sys, time
from all import ask, ok

N = int(sys.argv[1]) if len(sys.argv) > 1 else 50
AT_ONCE = int(sys.argv[2]) if len(sys.argv) > 2 else 16


def memory():
    """What is really in use, in MB, without what Linux only keeps because it is free."""
    m = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo')}
    return (m['MemTotal'] - m['MemAvailable']) / 1024


def each(what, title, things):
    took = []; t0 = time.time()

    def one(x):
        t = time.time(); r = what(x); took.append((time.time() - t) * 1000); return r
    with cf.ThreadPoolExecutor(AT_ONCE) as pool: out = list(pool.map(one, things))
    took.sort(); print(f'{title:28} {took[len(took) // 2]:6.0f} ms in the middle, {took[int(len(took) * .95) - 1]:6.0f} ms for 19 of 20, all in {time.time() - t0:5.1f} s', flush=True)
    return out


def make(_): return ok(ask('POST', '/v1/instances', {'template': 'node', 'resources': {'cpu': 1, 'memory': 1, 'disk': 4}, 'auto_sleep': False, 'name': 'many'}), 201)['id']


def run(i):
    r = ok(ask('POST', f'/v1/instances/{i}/exec', {'command': 'cat /proc/sys/kernel/random/boot_id'})); assert r['exit_code'] == 0, r
    return r['stdout']


before = memory(); ids = each(make, f'make {N}', range(N))
try:
    boots = each(run, 'a command in each', ids); assert len(set(boots)) == N, 'two are the same'
    each(run, 'and one more', ids); time.sleep(5); up = memory(); print(f'{(up - before) / N:.0f} MB for each that does nothing')
    each(lambda i: ok(ask('POST', f'/v1/instances/{i}/sleep')), 'sleep', ids); time.sleep(1); print(f'{(memory() - before) / N:.0f} MB for each that sleeps')
    assert each(run, 'wake up and a command', ids) == boots, 'one began again'
finally:
    each(lambda i: ask('DELETE', f'/v1/instances/{i}'), 'delete', ids)
