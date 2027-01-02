#!/usr/bin/env python3
"""How long each thing takes for somebody who is alone, and how quickly visitors of a port are helped, alone and with many at once.

    KEY=… DOMAIN=… PORT=… python3 quick.py [one] [many]"""
import base64, concurrent.futures as cf, importlib, sys, time
A = importlib.import_module('all'); want = sys.argv[1:] or ['one', 'many']


def one():
    took = {}
    def clock(what, f):
        t = time.time(); r = f(); took.setdefault(what, []).append(time.time() - t); return r
    for _ in range(40):
        i = clock('a new sandbox, with its program running', lambda: A.make(name='quick'))
        try:
            A.out(i, 'true'); clock('a command', lambda: A.out(i, 'echo hi')); time.sleep(0.3)
            clock('go to sleep, with its memory', lambda: A.do(i, 'sleep')); clock('wake up, and a command', lambda: A.out(i, 'echo hi')); time.sleep(0.2)
            clock('go to sleep again', lambda: A.do(i, 'sleep')); clock('delete', lambda: A.ok(A.ask('DELETE', f'/v1/instances/{i}')))
        except BaseException: A.ask('DELETE', f'/v1/instances/{i}'); raise
    for what, ts in took.items(): ts.sort(); print(f'{what:42} {ts[len(ts) // 2] * 1000:5.0f} ms in the middle, {ts[len(ts) * 19 // 20] * 1000:5.0f} ms for 19 of 20')


def many():
    i = A.make(name='quick'); code = base64.b64encode(A.SHORT.encode()).decode()
    try:
        A.sh(i, f'echo {code} | base64 -d > /tmp/s.js; exec node /tmp/s.js', background=True); h = f'{i}-3000.{A.DOMAIN}'; x = {'X-Agent37-Key': A.KEY}
        def ask(_):
            t = time.time(); r = A.ask('GET', '/hi', heads=x, host=h); return r[0], time.time() - t
        while ask(0)[0] != 200: time.sleep(0.05)
        for at_once, n in ((1, 200), (8, 400), (32, 800), (100, 1000)):
            t = time.time()
            with cf.ThreadPoolExecutor(at_once) as q: got = list(q.map(ask, range(n)))
            took = time.time() - t; w = sorted(g[1] for g in got)
            print(f'{at_once:4} at once: {n / took:6.0f} a second, half within {w[n // 2] * 1000:6.1f} ms, 19 of 20 within {w[n * 19 // 20] * 1000:6.1f} ms, the slowest {w[-1] * 1000:6.0f} ms, {sum(g[0] != 200 for g in got)} refused')
    finally: A.ask('DELETE', f'/v1/instances/{i}')


if __name__ == '__main__':
    for w in want: globals()[w]()
