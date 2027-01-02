#!/usr/bin/env python3
"""Three small proxies for the tests: one that speaks HTTP, one that wants TLS, and a SOCKS one. Each wants the login me:se/cret and writes
down where it is asked to go. They listen on addresses that count as the world, which only this computer has. The one that wants TLS is at
a fourth address as well, and its certificate isn't for that one. At the fifth is a receiver of webhooks, called hooks.test,
and at the sixth a server with large files:

    for a in 11 12 13 14 15 16; do ip addr add 11.11.11.$a/32 dev lo; done; echo 11.11.11.15 hooks.test >> /etc/hosts
    python3 proxies.py FOLDER        the certificate is made in the folder, and the log and the letters are there as well
"""
import asyncio, base64, json, os, ssl, subprocess, sys

W = sys.argv[1]
LOGIN = ('me', 'se/cret')


def log(*a):
    with open(f'{W}/log', 'a') as f: print(*a, file=f)


async def carry(r, w):
    try:
        while d := await r.read(65536):
            w.write(d); await w.drain()
        if w.can_write_eof(): w.write_eof()
    except (OSError, asyncio.IncompleteReadError): pass


async def join(r, w, host, port):
    r2, w2 = await asyncio.open_connection(host, port)
    return r2, w2


async def both(r, w, r2, w2):
    await asyncio.gather(carry(r, w2), carry(r2, w))
    for x in (w, w2): x.close()


def http(kind):
    async def go(r, w):
        try:
            head = (await r.readuntil(b'\r\n\r\n')).decode()
            want = 'proxy-authorization: basic ' + base64.b64encode(':'.join(LOGIN).encode()).decode().lower()
            if want not in head.lower():
                log(kind, 'no login'); w.write(b'HTTP/1.1 407 No\r\n\r\n'); await w.drain(); w.close(); return
            m, to, _ = head.split('\r\n')[0].split(' '); log(kind, m, to)
            host, port = to.rsplit(':', 1); r2, w2 = await join(r, w, host, int(port))
            w.write(b'HTTP/1.1 200 OK\r\n\r\n'); await both(r, w, r2, w2)
        except Exception as e: log(kind, 'failed', repr(e)); w.close()
    return go


async def socks(r, w):
    try:
        v, n = await r.readexactly(2); ways = await r.readexactly(n)
        if 2 not in ways: log('socks5', 'no login'); w.write(b'\x05\xff'); await w.drain(); w.close(); return
        w.write(b'\x05\x02'); _, n = await r.readexactly(2); u = await r.readexactly(n); n = (await r.readexactly(1))[0]; p = await r.readexactly(n)
        if (u.decode(), p.decode()) != LOGIN: log('socks5', 'wrong login'); w.write(b'\x01\x01'); await w.drain(); w.close(); return
        w.write(b'\x01\x00'); _, _, _, k = await r.readexactly(4)
        host = '.'.join(map(str, await r.readexactly(4))) if k == 1 else (await r.readexactly((await r.readexactly(1))[0])).decode()
        port = int.from_bytes(await r.readexactly(2), 'big'); log('socks5', 'CONNECT', f'{host}:{port}')
        r2, w2 = await join(r, w, host, port); w.write(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00'); await both(r, w, r2, w2)
    except Exception as e: log('socks5', 'failed', repr(e)); w.close()


SEEN = {}


async def hooks(r, w):
    """Takes letters, and writes them down with their heads. /flaky says no the first time, and /bad always."""
    try:
        head = (await r.readuntil(b'\r\n\r\n')).decode().split('\r\n'); heads = {k.lower(): v.strip() for k, _, v in (x.partition(':') for x in head[1:] if x)}
        body = (await r.readexactly(int(heads['content-length']))).decode(); path = head[0].split(' ')[1]
        key = (path, heads.get('webhook-id') or heads.get('x-ascii-delivery')); SEEN[key] = SEEN.get(key, 0) + 1
        status = 500 if path.startswith('/bad') or path.startswith('/flaky') and SEEN[key] == 1 else 200
        with open(f'{W}/letters', 'a') as f: f.write(json.dumps({'path': path, 'heads': heads, 'body': body, 'turn': SEEN[key], 'status': status}) + '\n')
        w.write(f'HTTP/1.1 {status} X\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'.encode()); await w.drain()
    except Exception as e: log('hooks', 'failed', repr(e))
    w.close()


async def big(r, w):
    """So many megabytes as the path says, as fast as somebody takes them."""
    try:
        n = int((await r.readuntil(b'\r\n\r\n')).split(b' ')[1][1:]); piece = bytes(1 << 20); w.write(f'HTTP/1.1 200 OK\r\nContent-Length: {n << 20}\r\nConnection: close\r\n\r\n'.encode())
        for _ in range(n): w.write(piece); await w.drain()
    except Exception as e: log('big', 'failed', repr(e))
    w.close()


async def main():
    os.makedirs(W, exist_ok=True)
    if not os.path.exists(f'{W}/crt'):
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', f'{W}/key', '-out', f'{W}/crt', '-days', '30', '-subj', '/CN=test proxy', '-addext', 'subjectAltName=IP:11.11.11.12,DNS:hooks.test'], check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); tls.load_cert_chain(f'{W}/crt', f'{W}/key')
    await asyncio.start_server(http('http'), '11.11.11.11', 80); await asyncio.start_server(http('https'), ['11.11.11.12', '11.11.11.14'], 443, ssl=tls); await asyncio.start_server(socks, '11.11.11.13', 80)
    await asyncio.start_server(hooks, '11.11.11.15', 443, ssl=tls); await asyncio.start_server(big, '11.11.11.16', 443, ssl=tls)
    log('ready'); await asyncio.Event().wait()


asyncio.run(main())
