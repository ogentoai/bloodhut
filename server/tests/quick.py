#!/usr/bin/env python3
"""How long a visitor of a port waits, alone and with many at once. KEY=… DOMAIN=… PORT=… python3 quick.py"""
import base64, concurrent.futures as cf, importlib, time
A = importlib.import_module('all'); i = A.make(name='quick'); code = base64.b64encode(A.SHORT.encode()).decode()
try:
    A.sh(i, f'echo {code} | base64 -d > /tmp/s.js; exec node /tmp/s.js', background=True); h = f'{i}-3000.{A.DOMAIN}'; x = {'X-Agent37-Key': A.KEY}
    def one(_):
        t = time.time(); r = A.ask('GET', '/hi', heads=x, host=h); return r[0], time.time() - t
    while one(0)[0] != 200: time.sleep(0.05)
    for many, n in ((1, 200), (8, 400), (32, 800), (100, 1000)):
        t = time.time()
        with cf.ThreadPoolExecutor(many) as q: got = list(q.map(one, range(n)))
        took = time.time() - t; w = sorted(g[1] for g in got)
        print(f'{many:4} at once: {n / took:6.0f} a second, half within {w[n // 2] * 1000:6.1f} ms, the slowest {w[-1] * 1000:6.0f} ms, {sum(g[0] != 200 for g in got)} refused')
finally: A.ask('DELETE', f'/v1/instances/{i}')
