#!/usr/bin/env python3
"""Gathers the sources that go with a kit, for whoever hands the kit out: Linux, busybox, git and others in it have licences that ask for that.

    sources.py FOLDER      the folder that pack.sh made the kit in

Gives bloodhut-server-sources.tar next to the kit. It wants debugfs, from e2fsprogs."""
import concurrent.futures as cf, hashlib, io, os, re, subprocess, sys, tarfile, time, urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__)); OUT = os.path.abspath(sys.argv[1]); PARTS = OUT + '/parts'; NAME = 'bloodhut-server-sources'
ABOUT = """The sources of what others made and is in bloodhut-server-x86_64.tar.zst, as far as their licences ask for them (GPL, LGPL and MPL).

linux          the kernel, our change to it, its settings, and the script that builds it
openssh        what the SSH server in every sandbox is made of
alpine         packages of Alpine Linux in the disk of the builder, each with the recipe and the changes it was built with. The busybox in
               every sandbox is the same one
packages.txt   everything in the disk of the builder, with its version, its licence and where it comes from
licences       of the programs that are in the kit the way they were published, and of Bloodhut. The others have theirs in their sources
"""


def read(path):
    with open(f'{HERE}/{path}', 'rb') as f: return f.read()


def get(url, want=None):
    """What is at an address, if it is what it should be."""
    for left in (4, 3, 2, 1, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'bloodhut'}), timeout=60) as r: data = r.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if not left: raise
        except OSError:
            if not left: raise
        time.sleep(2)
    if want and hashlib.new('sha512' if len(want) == 128 else 'sha256', data).hexdigest() != want: raise SystemExit(f"{url} isn't what it should be.")
    return data


def asks(licence):
    """Whether the sources have to go along, whichever of its licences one takes."""
    return all(any(re.match('[AL]?GPL|MPL', x) for x in way.split(' AND ')) for way in licence.split(' OR '))


def recipe(p):
    """The folder of a package in Alpine's own repository, as it was when it was built."""
    for part in ('main', 'community'):
        data = get(f"https://gitlab.alpinelinux.org/alpine/aports/-/archive/{p['c']}/aports-{p['c']}.tar.gz?path={part}/{p['o']}")
        if not data: continue
        with tarfile.open(fileobj=io.BytesIO(data)) as t: files = {m.name.split(f"/{part}/{p['o']}/", 1)[1]: t.extractfile(m).read() for m in t if m.isfile()}
        if 'APKBUILD' in files: return files
    raise SystemExit(f"Alpine doesn't know {p['o']} any more.")


shell = lambda path, name: re.search(rf'\b{name}=(\S+)', read(path).decode()).group(1)
alpine = re.search(r'alpine/(v[0-9.]+)', read('builder/build.sh').decode()).group(1)
list_ = subprocess.run(['debugfs', '-R', 'cat /lib/apk/db/installed', PARTS + '/builder/builder.disk'], capture_output=True, check=True).stdout.decode()
packages = [dict(l.split(':', 1) for l in p.split('\n') if l[1:2] == ':') for p in list_.strip().split('\n\n')]
if not packages[0]: raise SystemExit("There is no list of packages in the builder.")
todo = {p['o']: p for p in packages if asks(p['L'])}

files = {'README': ABOUT.encode(), 'packages.txt': ''.join(f"{p['P']} {p['V']} | {p['L']} | {p['U']}\n" for p in sorted(packages, key=lambda p: p['P'])).encode(), 'licences/bloodhut': read('../LICENSE')}
for f in ('copies.patch', 'hut.config', 'build.sh'): files['linux/' + f] = read('kernel/' + f)
with tarfile.open(PARTS + '/firecracker.tgz') as t:
    for m in t:
        if os.path.basename(m.name) in ('LICENSE', 'NOTICE', 'THIRD-PARTY'): files[f'licences/firecracker-{os.path.basename(m.name)}'] = t.extractfile(m).read()
with tarfile.open(PARTS + '/caddy.tgz') as t: files['licences/caddy'] = t.extractfile('LICENSE').read()

with cf.ThreadPoolExecutor(12) as pool:
    linux, ssh = f"linux-{shell('kernel/build.sh', 'VERSION')}.tar.xz", shell('tools/build.sh', 'SSH') + '.tar.gz'
    sums = get('https://cdn.kernel.org/pub/linux/kernel/v6.x/sha256sums.asc').decode()
    jobs = {'linux/' + linux: pool.submit(get, 'https://cdn.kernel.org/pub/linux/kernel/v6.x/' + linux, re.search(rf'([0-9a-f]{{64}})\s+{re.escape(linux)}', sums).group(1)),
        'linux/base.config': pool.submit(get, shell('kernel/build.sh', 'BASE')),
        'openssh/' + ssh: pool.submit(get, 'https://cdn.openbsd.org/pub/OpenBSD/OpenSSH/portable/' + ssh, shell('tools/build.sh', 'SUM'))}
    for o, found in zip(todo, pool.map(recipe, todo.values())):
        for f, data in found.items(): files[f'alpine/{o}/{f}'] = data
        sums = re.search(r'sha512sums="(.*?)"', found['APKBUILD'].decode(), re.S)
        for want, f in re.findall(r'([0-9a-f]{128})\s+(\S+)', sums.group(1) if sums else ''):
            if f not in found: jobs[f'alpine/{o}/{f}'] = pool.submit(get, f'https://distfiles.alpinelinux.org/distfiles/{alpine}/{f}', want)
    for f, job in jobs.items():
        files[f] = job.result()
        if files[f] is None: raise SystemExit(f"{f} isn't where it should be.")

with tarfile.open(f'{OUT}/{NAME}.tar', 'w') as t:
    for f in sorted(files):
        m = tarfile.TarInfo(f'{NAME}/{f}'); m.size = len(files[f]); m.mode = 0o644; t.addfile(m, io.BytesIO(files[f]))
print(f"{OUT}/{NAME}.tar: {os.path.getsize(f'{OUT}/{NAME}.tar') // 1_000_000} MB, {len(files)} files. Alpine's: {' '.join(sorted(todo))}")
