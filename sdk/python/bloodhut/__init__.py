"""Bloodhut for Python: huts for agents, on your Mac or on a server of your own. Needs nothing but Python itself.

    from bloodhut import Bloodhut

    with Bloodhut().create() as hut:
        print(hut.run("python3 -V").out)
"""
from __future__ import annotations

import http.client
import json
import os
import pathlib
import select
import shlex
import shutil
import ssl
import tarfile
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from typing import IO, Any, Callable, Dict, Generator, Iterator, List, Optional, Union
from urllib.parse import quote, urlsplit

__version__ = "0.3.1"
__all__ = ["Background", "Bloodhut", "BloodhutError", "FileInfo", "Hut", "Result", "Template"]

HERE = "http://localhost:7474"
Data = Union[str, bytes, bytearray, memoryview]


class BloodhutError(Exception):
    """Something that Bloodhut said no to. `code` is a word for programs, and `status` that of HTTP."""

    def __init__(self, message: str, *, status: int = 0, code: str = "", result: Optional[Result] = None):
        super().__init__(message)
        self.status, self.code, self.result = status, code, result


@dataclass
class Result:
    """What a command did. `cwd` is the folder in which the next one begins."""

    code: int
    out: str
    err: str
    cwd: str
    ms: float
    timed_out: bool = False
    #: It said so much that not all of it is here.
    cut: bool = False
    #: It didn't need real Linux. Only on a Mac.
    simulated: bool = False

    @classmethod
    def _of(cls, m: dict, out: Optional[str] = None, err: Optional[str] = None) -> Result:
        return cls(m["code"], m.get("out", "") if out is None else out, m.get("err", "") if err is None else err, m.get("cwd", ""), m.get("us", 0) / 1000, m.get("timed_out", False), m.get("cut", False), m.get("ran") == "simulated")


@dataclass
class FileInfo:
    name: str
    #: file, folder, link or other
    kind: str
    size: int
    mode: str
    #: Milliseconds since 1970.
    changed: int


@dataclass
class Template:
    name: str
    description: Optional[str] = None
    #: False for those that come with the server.
    yours: bool = True
    version: Optional[int] = None
    created: Optional[int] = None
    memory: bool = False


def _some(kind: Any, m: dict) -> Any:
    """Only what we know of it. A newer server may say more."""
    return kind(**{k: v for k, v in m.items() if k in kind.__dataclass_fields__})


def _saved() -> dict:
    """What `bloodhut login` wrote down."""
    try:
        home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
        with open(os.path.join(home, "bloodhut", "config.json"), encoding="utf8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class _Answer:
    """An answer of which the body is still to be read. Its connection can be used again when all of it was."""

    def __init__(self, home: Bloodhut, c: http.client.HTTPConnection, r: http.client.HTTPResponse):
        self._home, self._c, self.r, self.status, self.kind = home, c, r, r.status, r.headers.get("content-type", "")

    def pieces(self) -> Iterator[bytes]:
        try:
            while True:
                data = self.r.read(1 << 20)
                if not data:
                    # Python says nothing if there was less than what was promised.
                    if self.r.length:
                        raise http.client.IncompleteRead(b"", self.r.length)
                    self._home._give_back(self._c, self.r)
                    return
                yield data
        except (OSError, http.client.HTTPException) as e:
            raise BloodhutError(f"The connection broke before the end ({e or type(e).__name__}).", code="cut_off") from e
        finally:
            if not self.r.isclosed():
                self.close()

    def read(self) -> bytes:
        return b"".join(self.pieces())

    def lines(self) -> Generator[dict, None, None]:
        """What comes in, line by line, each of them JSON. Empty ones are only signs of life."""
        try:
            for line in self.r:
                if line.strip():
                    yield json.loads(line)
            self._home._give_back(self._c, self.r)
        except (OSError, http.client.HTTPException, ValueError) as e:
            raise BloodhutError(f"The connection broke before the end ({e or type(e).__name__}).", code="cut_off") from e
        finally:
            if not self.r.isclosed():
                self.close()

    def close(self) -> None:
        self._c.close()


class Bloodhut:
    """The Bloodhut on this Mac, or one on a server.

    Where that is, in this order: what you say here, BLOODHUT_URL and BLOODHUT_KEY, what `bloodhut login` wrote down, and otherwise
    http://localhost:7474. It can be used by many threads at once.
    """

    def __init__(self, url: Optional[str] = None, key: Optional[str] = None):
        url = url or os.environ.get("BLOODHUT_URL")
        key = key if key is not None else os.environ.get("BLOODHUT_KEY")
        if not url:
            saved = _saved()
            url = saved.get("url") or HERE
            key = key if key is not None else saved.get("key")
        self.url, self.key = url.rstrip("/"), key
        self._at = urlsplit(self.url)
        self._ready: List[http.client.HTTPConnection] = []
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"Bloodhut({self.url!r})"

    # Connections are used again, because making one takes longer than most answers.

    def _take(self) -> http.client.HTTPConnection:
        while True:
            with self._lock:
                c = self._ready.pop() if self._ready else None
            if c is None:
                if self._at.scheme == "https":
                    return http.client.HTTPSConnection(self._at.netloc, context=_tls())
                return http.client.HTTPConnection(self._at.netloc)
            # One that says something without being asked was closed by the other side.
            if c.sock is not None and not _says(c.sock):
                return c
            c.close()

    def _give_back(self, c: http.client.HTTPConnection, r: http.client.HTTPResponse) -> None:
        if r.will_close or c.sock is None:
            c.close()
            return
        with self._lock:
            if len(self._ready) < 32:
                self._ready.append(c)
                return
        c.close()

    def ask(self, method: str, path: str, body: Any = None, headers: Optional[Dict[str, str]] = None) -> _Answer:
        """One request, as the API has it. Raises what Bloodhut said if the answer is no. `body` is JSON, bytes, or an open file."""
        h = dict(headers or {})
        if self.key:
            h["authorization"] = f"Bearer {self.key}"
        if hasattr(body, "read"):
            h["content-length"] = str(os.fstat(body.fileno()).st_size - body.tell())
        elif body is not None and not isinstance(body, (bytes, bytearray, memoryview)):
            body = json.dumps(body).encode()
            h["content-type"] = "application/json"
        c = self._take()
        again = method == "GET" and c.sock is not None
        try:
            try:
                c.request(method, self._at.path + path, body=body if body is not None or method == "GET" else b"", headers=h)
            except (BrokenPipeError, ConnectionResetError):
                # It may have said why before it stopped listening.
                if body is None:
                    raise
            r = c.getresponse()
        except (OSError, http.client.HTTPException) as e:
            c.close()
            # It was closed at the very moment in which we used it again. Asking once more for something changes nothing.
            if again and isinstance(e, (http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError)):
                return self.ask(method, path, body, headers)
            more = ". Start one on your Mac with ./run.sh, or say where your server is: bloodhut login" if self.url == HERE else ""
            raise BloodhutError(f"There is no Bloodhut at {self.url}{more} ({e or type(e).__name__})", code="unreachable") from e
        except BaseException:
            c.close()
            raise
        a = _Answer(self, c, r)
        if r.status < 300:
            return a
        try:
            text = a.read().decode("utf8", "replace")
        except BloodhutError:
            # It hung up right after that.
            text = ""
        try:
            no = json.loads(text)
            raise BloodhutError(no["error"], status=r.status, code=no.get("code", ""))
        except (ValueError, KeyError, TypeError):
            raise BloodhutError(f"Bloodhut answered with {r.status}{': ' + text[:300] if text else ''}", status=r.status) from None

    def json(self, method: str, path: str, body: Any = None) -> Any:
        """The same, for an answer in JSON."""
        data = self.ask(method, path, body).read()
        return json.loads(data) if data else None

    def create(
        self,
        cmd: Optional[str] = None,
        *,
        template: Optional[str] = None,
        name: Optional[str] = None,
        cpu: Optional[int] = None,
        memory: Optional[int] = None,
        disk: Optional[int] = None,
        env: Optional[Dict[str, str]] = None,
        files: Optional[Dict[str, Data]] = None,
        internet: Union[bool, List[str], None] = None,
        ports: Optional[List[int]] = None,
        sleep_after: Optional[int] = None,
        delete_after: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> Hut:
        """Makes a hut. What its first command said is in `first`.

        `memory` and `disk` are in GB, and everything about time is in seconds. `internet` is True, False, or a list of the sites that it may
        reach. A Mac has one kind of hut, so there only cmd, env, files, internet (True or False) and timeout can be said.
        """
        files = files or {}
        text = {k: v for k, v in files.items() if isinstance(v, str)}
        want = {"template": template, "name": name, "cpu": cpu, "memory": memory, "disk": disk, "env": env, "files": text or None, "internet": internet, "ports": ports, "sleep_after": sleep_after, "delete_after": delete_after}
        hut = Hut(self, self.json("POST", "/huts", {k: v for k, v in want.items() if v is not None}))
        try:
            # What isn't text goes in afterwards, and then comes the command. It can take long, and only by itself it says that it still goes on.
            for path, data in files.items():
                if not isinstance(data, str):
                    hut.write(path, data)
            if cmd is not None:
                hut.first = hut.run(cmd, timeout=timeout)
        except BaseException:
            hut._go_quietly()
            raise
        return hut

    def get(self, id: str) -> Hut:
        return Hut(self, self.json("GET", f"/huts/{quote(id, safe='')}"))

    def list(self) -> List[Hut]:
        return [Hut(self, h) for h in self.json("GET", "/huts")["huts"]]

    def templates(self) -> List[Template]:
        """What huts can begin from. Only on a server, like the next two."""
        return [_some(Template, t) for t in self.json("GET", "/templates")["templates"]]

    def add_template(self, name: str, *, image: Optional[str] = None, folder: Union[str, os.PathLike, None] = None, description: Optional[str] = None, on_log: Optional[Callable[[str], Any]] = None) -> Template:
        """Makes a template from an image like "python:3.13", or from a folder with a Dockerfile in it."""
        if (image is None) == (folder is None):
            raise ValueError("Say which image, or which folder with a Dockerfile.")
        path = f"/templates/{quote(name, safe='')}" + (f"?description={quote(description)}" if description else "")
        if image is not None:
            a = self.ask("PUT", path, {"image": image})
        else:
            if not os.path.isfile(os.path.join(os.fspath(folder or "."), "Dockerfile")):
                raise BloodhutError(f"There is no Dockerfile in {folder}.")
            with _packed(folder, (".git",)) as f:
                a = self.ask("PUT", path, f, {"content-type": "application/gzip"})
        last = None
        for m in a.lines():
            if "log" in m:
                if on_log:
                    on_log(m["log"])
            else:
                last = m
        return _some(Template, _ended(last))

    def delete_template(self, name: str) -> None:
        self.json("DELETE", f"/templates/{quote(name, safe='')}")


_TLS: Optional[ssl.SSLContext] = None


def _tls() -> ssl.SSLContext:
    global _TLS
    if _TLS is None:
        _TLS = ssl.create_default_context()
    return _TLS


def _ended(last: Optional[dict]) -> dict:
    """The last line of an answer that comes in lines."""
    if last is None:
        raise BloodhutError("The connection broke before the end.", code="cut_off")
    if "error" in last:
        raise BloodhutError(last["error"], code=last.get("code", ""))
    return last


def _says(sock: Any) -> bool:
    """Is there something to read, or nobody there any more?"""
    if hasattr(select, "poll"):
        # select itself only knows the first thousand or so of what a program has open.
        p = select.poll()
        p.register(sock, select.POLLIN)
        return bool(p.poll(0))
    return bool(select.select([sock], [], [], 0)[0])


def _packed(folder: Any, without: Any = ()) -> IO[bytes]:
    """What is in a folder, as an open tar file. The files belong to nobody in particular, and the folder there keeps its own rights."""
    def nobody(m: tarfile.TarInfo) -> tarfile.TarInfo:
        m.uid = m.gid = 0
        m.uname = m.gname = ""
        return m

    f = tempfile.TemporaryFile()
    try:
        with tarfile.open(fileobj=f, mode="w:gz") as t:
            for n in sorted(os.listdir(folder)):
                if n not in without:
                    t.add(os.path.join(folder, n), arcname=n, filter=nobody)
        f.seek(0)
        return f
    except BaseException:
        f.close()
        raise


def _unpack(f: IO[bytes], here: Union[str, os.PathLike]) -> None:
    """Unpacks what a hut gave. Links come last, so nothing is ever written through one, and everything ends up in this folder."""
    os.makedirs(here, exist_ok=True)
    root = os.path.realpath(here)
    links, folders = [], []
    with tarfile.open(fileobj=f, mode="r:gz") as t:
        for m in t:
            name = os.path.normpath(m.name)
            to = os.path.join(root, name)
            # Somebody may also have links in this folder from before.
            if os.path.isabs(name) or name.split(os.sep)[0] == ".." or os.path.realpath(os.path.dirname(to)) != os.path.dirname(to) and name != ".":
                raise BloodhutError(f"{m.name} in this folder leads out of it. Nothing after it was unpacked.", code="leads_out")
            if m.isdir():
                if os.path.islink(to):
                    os.unlink(to)
                os.makedirs(to, exist_ok=True)
                folders.append((to, m))
            elif m.issym():
                links.append((to, m.linkname))
            elif m.isfile() or m.islnk():
                os.makedirs(os.path.dirname(to), exist_ok=True)
                if os.path.lexists(to):
                    os.unlink(to)
                data = t.extractfile(m)
                if data is None:
                    continue
                with data, open(to, "wb") as out:
                    shutil.copyfileobj(data, out, 1 << 20)
                os.chmod(to, m.mode & 0o777)
                os.utime(to, (m.mtime, m.mtime))
    for to, goal in links:
        if os.path.isdir(to) and not os.path.islink(to):
            continue
        os.makedirs(os.path.dirname(to), exist_ok=True)
        if os.path.lexists(to):
            os.unlink(to)
        os.symlink(goal, to)
    for to, m in reversed(folders):
        os.chmod(to, m.mode & 0o777 | 0o700)


@dataclass
class Background:
    """Something that runs by itself in a hut. `log` is the file with what it says."""

    hut: Hut = field(repr=False)
    pid: int
    log: str
    #: Only who started it may end it.
    user: Optional[str] = None

    def output(self) -> str:
        """What it said until now."""
        return self.hut.read(self.log)

    def running(self) -> bool:
        return self.hut.run(f"kill -0 {self.pid} 2> /dev/null", cwd="/", user=self.user).code == 0

    def stop(self) -> None:
        """Ends it, with everything that it started."""
        self.hut.run(f"kill -- -{self.pid} 2> /dev/null || kill {self.pid} 2> /dev/null; true", cwd="/", user=self.user)


class Hut:
    """A small Linux machine. With `with` it goes away at the end.

    `lives` says how it is: linux, asleep, starting, stopped, broken, and on a Mac also simulated. On a server it also has a name, template,
    cpu, memory, disk, internet, sleep_after, delete_after and ports.
    """

    id: str
    lives: str
    #: Where the next command begins.
    cwd: str
    #: The hut's own folder. A path without a slash in front lies below it, wherever the last command ended.
    folder: str

    def __init__(self, home: Bloodhut, now: dict):
        self._home = home
        self.name: Optional[str] = None
        self.ports: List[dict] = []
        self.first: Optional[Result] = None
        self._take(now)

    def _take(self, now: dict) -> Hut:
        for k, v in now.items():
            setattr(self, k, Result._of(v) if k == "first" else v)
        return self

    def __repr__(self) -> str:
        return f"<Hut {self.name or self.id}: {self.lives}>"

    def __enter__(self) -> Hut:
        return self

    def __exit__(self, *_: Any) -> None:
        self._go_quietly()

    def _go_quietly(self) -> None:
        try:
            self.delete()
        except BloodhutError:
            pass

    def _at(self, rest: str = "") -> str:
        return f"/huts/{self.id}{rest}"

    def _file(self, path: Union[str, os.PathLike]) -> str:
        return self._at(f"/files?path={quote(os.fspath(path), safe='')}")

    def run(
        self,
        cmd: str,
        *,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        stdin: Optional[Data] = None,
        user: Optional[str] = None,
        timeout: Optional[float] = None,
        check: bool = False,
        keep: bool = True,
        on_out: Optional[Callable[[str], Any]] = None,
        on_err: Optional[Callable[[str], Any]] = None,
    ) -> Result:
        """Runs a command, as `bash -c` does. The next one begins in the folder where this one ended.

        cwd: where only this one begins. timeout: in seconds, and then it ends with 124. check: raise an error if it ends with anything but 0.
        on_out and on_err get what it says as it says it. Whoever raises something in there ends the command (on a Mac it goes on in the hut).
        With keep=False what it says only goes there, and not into the result: for what would be too much.
        """
        file = None
        if stdin is not None and not isinstance(stdin, str):
            file = f"/tmp/.hut-in-{uuid.uuid4().hex[:12]}"
            self.write(file, stdin)
            # A command of its own, so that everything in it reads the same file.
            cmd, stdin = f"{{ {cmd}\n}} < {file}", None
        want = {"cmd": cmd, "cwd": cwd, "env": env, "stdin": stdin, "user": user, "timeout_ms": None if timeout is None else int(timeout * 1000), "stream": True}
        out: List[str] = []
        err: List[str] = []
        last = None
        try:
            lines = self._home.ask("POST", self._at("/run"), {k: v for k, v in want.items() if v is not None}).lines()
            try:
                for m in lines:
                    if "error" in m:
                        _ended(m)
                    if "code" in m:
                        last = m
                    # A Mac says everything at once, at the end.
                    for key, all_, tell in (("out", out, on_out), ("err", err, on_err)):
                        if m.get(key):
                            if keep:
                                all_.append(m[key])
                            if tell:
                                tell(m[key])
            finally:
                # Whoever stops listening also hangs up.
                lines.close()
        finally:
            if file:
                try:
                    self.remove(file)
                except BloodhutError:
                    pass
        r = Result._of(_ended(last), "".join(out), "".join(err))
        self.cwd = r.cwd
        if check and r.code != 0:
            first = cmd.split("\n")[0][:100]
            raise BloodhutError(f"{first} ended with {r.code}{', because it took too long' if r.timed_out else ''}{': ' + r.err.strip()[-500:] if r.err.strip() else ''}", code="command_failed", result=r)
        return r

    def start(self, cmd: str, *, cwd: Optional[str] = None, env: Optional[Dict[str, str]] = None, user: Optional[str] = None) -> Background:
        """Starts something that goes on by itself, like a web server."""
        log = f"/tmp/hut-{uuid.uuid4().hex[:8]}.log"
        # In a group of its own, so that it can be ended with everything that it started.
        r = self.run(f'setsid "$(command -v bash || echo sh)" -c {shlex.quote(cmd)} > {log} 2>&1 < /dev/null & echo $!', cwd=cwd, env=env, user=user, check=True)
        return Background(self, int(r.out), log, user)

    def read(self, path: Union[str, os.PathLike]) -> str:
        return self.read_bytes(path).decode("utf8", "replace")

    def read_bytes(self, path: Union[str, os.PathLike]) -> bytes:
        return self._get(path, False).read()

    def files(self, path: Union[str, os.PathLike] = ".") -> List[FileInfo]:
        """What is in a folder."""
        return [_some(FileInfo, f) for f in json.loads(self._get(path, True).read())["files"]]

    def _get(self, path: Union[str, os.PathLike], folder: bool) -> _Answer:
        # The same address gives a file as it is, and says of a folder what is in it.
        a = self._home.ask("GET", self._file(path))
        if a.kind.startswith("application/json") is not folder:
            a.close()
            raise BloodhutError(f"{path} is a file, and not a folder." if folder else f"{path} is a folder.", status=400, code="not_a_folder" if folder else "is_a_folder")
        return a

    def write(self, path: Union[str, os.PathLike], data: Union[Data, IO[bytes]], *, mode: Optional[int] = None) -> None:
        """Writes a file, and the folders above it. `data` is text, bytes, or a file that was opened with "rb"."""
        raw = data.encode() if isinstance(data, str) else data if hasattr(data, "read") else bytes(data)  # type: ignore[arg-type]
        self._home.json("PUT", self._file(path) + ("" if mode is None else f"&mode={mode:o}"), raw)

    def _whole(self, path: Union[str, os.PathLike]) -> str:
        """For a command, which may begin in any folder."""
        p = os.fspath(path)
        return shlex.quote(p if p.startswith("/") else f"{self.folder}/{p}")

    def upload(self, here: Union[str, os.PathLike], there: Union[str, os.PathLike]) -> None:
        """Brings a file of this computer into the hut, or a folder with everything in it, under that name."""
        p = pathlib.Path(here)
        if not p.is_dir():
            with open(p, "rb") as f:
                self.write(there, f, mode=p.stat().st_mode & 0o777)
            return
        file = f"/tmp/.hut-{uuid.uuid4().hex[:12]}.tar.gz"
        with _packed(p) as f:
            self.write(file, f)
        to = self._whole(there)
        # The files belong to who works in the hut, whatever number their owner has here.
        self.run(f"mkdir -p {to} && tar -xzof {file} -C {to}; c=$?; rm -f {file}; exit $c", cwd="/", check=True)

    def download(self, there: Union[str, os.PathLike], here: Union[str, os.PathLike]) -> None:
        """Brings a file of the hut to this computer, or a folder with everything in it, under that name."""
        try:
            a = self._get(there, False)
        except BloodhutError as e:
            if e.code != "is_a_folder":
                raise
        else:
            # Half a file must not look like a whole one. Something like /dev/stdout stays what it is.
            plain = not os.path.exists(here) or os.path.isfile(here)
            part = f"{os.fspath(here)}.part-{uuid.uuid4().hex[:8]}" if plain else here
            try:
                with open(part, "wb") as f:
                    for data in a.pieces():
                        f.write(data)
                if plain:
                    mode = self.run(f"stat -Lc %a {self._whole(there)} 2> /dev/null", cwd="/").out.strip()
                    if mode:
                        os.chmod(part, int(mode, 8) & 0o777)
                    os.replace(part, here)
            except BaseException:
                if plain and os.path.exists(part):
                    os.unlink(part)
                raise
            return
        file = f"/tmp/.hut-{uuid.uuid4().hex[:12]}.tar.gz"
        try:
            self.run(f"tar -czf {file} -C {self._whole(there)} .", cwd="/", check=True)
            with tempfile.TemporaryFile() as f:
                for data in self._get(file, False).pieces():
                    f.write(data)
                f.seek(0)
                _unpack(f, here)
        finally:
            try:
                self.remove(file)
            except BloodhutError:
                pass

    def remove(self, path: Union[str, os.PathLike]) -> None:
        """Takes a file away, or a folder with everything in it."""
        self._home.json("DELETE", self._file(path))

    def open(self, port: int) -> str:
        """Gives a port an address on the internet, for everybody who knows it. Only on a server."""
        return self._home.json("POST", self._at("/ports"), {"port": port})["url"]

    def close(self, port: int) -> None:
        self._home.json("DELETE", self._at(f"/ports/{port}"))

    def fork(self, count: Optional[int] = None, *, name: Optional[str] = None) -> Any:
        """A copy of this hut as it is now, with its memory and the programs that run in it. With a count a list of them."""
        want = {"count": 1 if count is None else count, **({} if name is None else {"name": name})}
        all_ = [Hut(self._home, h) for h in self._home.json("POST", self._at("/fork"), want)["huts"]]
        return all_[0] if count is None else all_

    def sleep(self) -> Hut:
        """Saves it with its memory, and lets go of that. It wakes up by itself when somebody needs it."""
        return self._take(self._home.json("POST", self._at("/sleep")))

    def wake(self) -> Hut:
        return self._take(self._home.json("POST", self._at("/wake")))

    def restart(self) -> Hut:
        return self._take(self._home.json("POST", self._at("/restart")))

    def refresh(self) -> Hut:
        """How it is now."""
        return self._take(self._home.json("GET", self._at()))

    def update(self, **changes: Any) -> Hut:
        """Changes its name, env (None takes a variable away), internet, sleep_after or delete_after. Only on a server."""
        return self._take(self._home.json("PATCH", self._at(), changes))

    def save(self, name: str, *, description: Optional[str] = None, memory: bool = False) -> Template:
        """Keeps it as a template, for others to begin from. With `memory` also what runs in it."""
        return _some(Template, self._home.json("POST", self._at("/save"), {"name": name, "memory": memory, **({} if description is None else {"description": description})}))

    def logs(self, lines: int = 500) -> str:
        """What the program of its template says."""
        return self._home.ask("GET", self._at(f"/logs?lines={lines}")).read().decode("utf8", "replace")

    def delete(self) -> None:
        self._home.json("DELETE", self._at())
