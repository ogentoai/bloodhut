#!/usr/bin/env python3
"""Boots one machine by hand and talks to its agent, without the server. For work on the kernel and the agent, on a Linux with KVM.
   lab.py KERNEL AGENT TOOLS ROOTDISK [DATADISK]"""
import json, os, socket, struct, subprocess, sys, tempfile, time, http.client

class Unix(http.client.HTTPConnection):
    def __init__(s, path): super().__init__('localhost'); s.path = path
    def connect(s): s.sock = socket.socket(socket.AF_UNIX); s.sock.connect(s.path)

class Machine:
    def __init__(m, fc='/root/fc/firecracker'):
        m.dir = tempfile.mkdtemp(prefix='lab-', dir='/huts'); m.api_ = f'{m.dir}/api'; m.v = f'{m.dir}/v'
        m.p = subprocess.Popen([fc, '--api-sock', m.api_, '--level', 'Warn'], cwd=m.dir, stdin=subprocess.DEVNULL, stdout=open(f'{m.dir}/console', 'w'), stderr=subprocess.STDOUT)
        while not os.path.exists(m.api_): time.sleep(.001)
    def api(m, method, path, body):
        c = Unix(m.api_); c.request(method, path, json.dumps(body), {'content-type': 'application/json'}); r = c.getresponse(); t = r.read().decode()
        if r.status >= 300: raise SystemExit(f'{method} {path}: {r.status} {t}\n{open(m.dir + "/console").read()[-3000:]}')
        return t
    def boot(m, kernel, initrd, tools, root, data, cpus=2, mem=1024, tap=None, args=''):
        m.api('PUT', '/boot-source', {'kernel_image_path': kernel, 'initrd_path': initrd, 'boot_args': f'console=ttyS0 reboot=k panic=1 quiet loglevel=4 {args}'})
        m.api('PUT', '/machine-config', {'vcpu_count': cpus, 'mem_size_mib': mem})
        for i, (d, ro) in enumerate([(tools, True), (root, False), (data, False)]): m.api('PUT', f'/drives/d{i}', {'drive_id': f'd{i}', 'path_on_host': d, 'is_root_device': False, 'is_read_only': ro})
        m.api('PUT', '/vsock', {'guest_cid': 3, 'uds_path': m.v}); m.api('PUT', '/entropy', {})
        m.api('PUT', '/balloon', {'amount_mib': 0, 'deflate_on_oom': True, 'free_page_reporting': True})
        if tap: m.api('PUT', '/network-interfaces/eth0', {'iface_id': 'eth0', 'host_dev_name': tap, 'guest_mac': '06:00:ac:1e:00:02'})
        m.api('PUT', '/actions', {'action_type': 'InstanceStart'})
    def open(m, wait=10):
        end = time.time() + wait
        while True:
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(m.v); s.sendall(b'CONNECT 1024\n'); b = b''
                while not b.endswith(b'\n'):
                    x = s.recv(1)
                    if not x: raise OSError('closed')
                    b += x
                return s
            except OSError:
                s.close()
                if time.time() > end or m.p.poll() is not None: raise SystemExit('no agent\n' + open(m.dir + '/console').read()[-3000:])
                time.sleep(.005)
    def ask(m, kind, body=b'', more=(), until='dnx'):
        s = m.open(); send(s, kind, body)
        for k, b in more: send(s, k, b)
        out = []
        while True:
            f = recv(s)
            if f is None: break
            out.append(f)
            if f[0] in until: break
        s.close(); return out
    def sh(m, cmd, **k):
        t = time.time(); r = m.ask('x', {'argv': ['sh', '-c', cmd], **k}); d = {'p': b'', 'o': b'', 'e': b'', 'x': b'', 'n': b''}
        for a, b in r: d[a] = d.get(a, b'') + b
        return d['o'].decode(errors='replace'), d['e'].decode(errors='replace'), d['x'].decode() or d['n'].decode(), round((time.time() - t) * 1000, 1)
    def end(m): m.p.kill(); m.p.wait()

def send(s, kind, body=b''):
    if isinstance(body, dict): body = json.dumps(body).encode()
    s.sendall(struct.pack('<I', len(body)) + kind.encode() + body)
def recv(s):
    h = b''
    while len(h) < 5:
        x = s.recv(5 - len(h))
        if not x: return None
        h += x
    n = struct.unpack('<I', h[:4])[0]; b = b''
    while len(b) < n:
        x = s.recv(n - len(b))
        if not x: return None
        b += x
    return chr(h[4]), b
