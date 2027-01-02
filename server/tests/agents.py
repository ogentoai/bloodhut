#!/usr/bin/env python3
"""Begins a sandbox from each of Agent37's own templates that this server has, and looks if it does what it does there.

    KEY=sk_live_… DOMAIN=hut.test PORT=7474 python3 agents.py

Without accounts for the agents, so their chat is only asked how it is, and what it says without one."""
import json, sys, time
from all import ask, do, go, has, is_, mine, ok, out, sh, Bad, DOMAIN, KEY


def begin(template, **more):
    t = time.time(); b = ok(ask('POST', '/v1/instances', {'template': template, 'resources': {'cpu': 2, 'memory': 4, 'disk': 12}, **more}), 201); mine().append(b['id'])
    return b['id'], time.time() - t


def port(i, n, path='/', method='GET', body=None, key=True):
    return ask(method, path, body, {'X-Agent37-Key': KEY} if key else {}, host=f'{i}-{n}.{DOMAIN}' if n else f'{i}.{DOMAIN}')


def until(what, seconds=60):
    """Asks again and again until the answer is something."""
    end = time.time() + seconds
    while True:
        try: r = what()
        except OSError as e: r = None; why = e
        if r: return r
        if time.time() > end: raise Bad(f'nothing after {seconds} s')
        time.sleep(0.3)


def agent(name):
    i, _ = begin(f'agent37-{name}'); r = until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 0, '/v1/health')))
    is_(r[1]['ok'], True); is_(r[1]['agent'], name); is_(port(i, 0, '/v1/version')[1]['name'], 'agent37-gateway')
    is_(port(i, 0, '/v1/health', key=False)[0], 401, 'without a key'); has(str(until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 7681)))[1]), 'ttyd')
    return i


def test_base():
    i, _ = begin('agent37-base'); has(str(until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 7681)))[1]), 'ttyd'); is_(out(i, 'whoami; pwd').split(), ['node', '/home/node']); has(out(i, 'pip --version; git --version; gcc --version'), 'gcc')


def test_ubuntu():
    i, _ = begin('agent37-ubuntu', type='vm'); until(lambda: sh(i, 'docker info')['exit_code'] == 0); has(out(i, 'docker run --rm hello-world'), 'Hello from Docker!')
    out(i, 'docker run -d -p 8088:80 nginx:alpine > /dev/null'); has(str(until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 8088)))[1]), 'nginx'); has(str(until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 6080, '/vnc.html')))[1]), 'noVNC')
    boot = out(i, 'cat /proc/sys/kernel/random/boot_id'); do(i, 'sleep'); is_(port(i, 8088)[0], 200, 'its container after a sleep'); is_(out(i, 'cat /proc/sys/kernel/random/boot_id'), boot)


def test_opencode(): agent('opencode')


def test_claude_code():
    i = agent('claude-code'); r = port(i, 0, '/v1/responses', 'POST', {'input': 'hello'}); is_(r[0], 200); is_((r[1]['status'], r[1]['error']['code']), ('failed', 'auth_error'), json.dumps(r[1])[:300])


def test_hermes(): agent('hermes')


def test_openclaw(): agent('openclaw')


def test_n8n():
    i, _ = begin('agent37-n8n'); has(str(until(lambda: (lambda r: r if r[0] == 200 else None)(port(i, 0)), 90)[1]), 'n8n')


if __name__ == '__main__':
    there = {t['name'] for t in ok(ask('GET', '/v1/templates'))['data']}; tests = {k[5:]: v for k, v in list(globals().items()) if k.startswith('test_')}
    sys.exit(go({k: v for k, v in tests.items() if 'agent37-' + k.replace('_', '-') in there}, sys.argv[1:], lambda i: ask('DELETE', f'/v1/instances/{i}'), 4) > 0)
