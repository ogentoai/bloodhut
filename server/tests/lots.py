#!/usr/bin/env python3
"""Is it still quick when a server has hundreds of sandboxes, of which most sleep or are stopped? KEY=… DOMAIN=… PORT=… python3 lots.py [400]"""
import concurrent.futures as cf, importlib, sys, time
A = importlib.import_module('all'); n = int(sys.argv[1]) if len(sys.argv) > 1 else 400; sys.argv = sys.argv[:1]; Q = importlib.import_module('quick')
def one(_):
    i = A.make(name='lots'); A.do(i, 'stop'); return i
t = time.time()
try:
    with cf.ThreadPoolExecutor(16) as pool: list(pool.map(one, range(n)))
    print(f'{n} sandboxes made and stopped in {time.time() - t:.0f} s'); Q.one(); Q.many()
finally:
    t = time.time(); all_ = [b['id'] for b in A.ok(A.ask('GET', '/v1/instances'))['data'] if b['name'] == 'lots']
    with cf.ThreadPoolExecutor(16) as pool: list(pool.map(lambda i: A.ask('DELETE', f'/v1/instances/{i}'), all_))
    print(f'{len(all_)} taken away in {time.time() - t:.0f} s')
