"""Bloodhut for Python: huts for agents, on your Mac or on a server of your own. Needs nothing but Python itself.

    from bloodhut import Bloodhut

    with Bloodhut().create() as hut:
        print(hut.run("python3 -V").out)
"""
from __future__ import annotations

import http.client
import io
import json
import os
import pathlib
import select
import shlex
import ssl
import tarfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterator, List, Optional, Union
from urllib.parse import quote, urlsplit

__version__ = "0.3.0"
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


def _some(kind: type, m: dict) -> Any:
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

    def read(self) -> bytes:
        try:
            data = self.r.read()
        except (OSError, http.client.HTTPException) as e:
            self.close()
            raise BloodhutError(f"The connection broke before the end ({e or type(e).__name__}).", code="cut_off") from e
        self._home._give_back(self._c, self.r)
        return data

    def lines(self) -> Iterator[dict]:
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
            if c.sock is not None and not select.select([c.sock], [], [], 0)[0]:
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
        """One request, as the API has it. Raises what Bloodhut said if the answer is no."""
        h = dict(headers or {})
        if self.key:
            h["authorization"] = f"Bearer {self.key}"
        if body is not None and not isinstance(body, (bytes, bytearray, memoryview)):
            body = json.dumps(body).encode()
            h["content-type"] = "application/json"
        c = self._take()
        again = method == "GET" and c.sock is not None
        try:
            c.request(method, self._at.path + path, body=body if body is not None or method == "GET" else b"", headers=h)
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
        text = a.read().decode("utf8", "replace")
        try:
            e = json.loads(text)
            raise BloodhutError(e["error"], status=r.status, code=e.get("code", ""))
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
        other = {k: bytes(v) for k, v in files.items() if not isinstance(v, str)}
        # What isn't text goes in afterwards, and the command comes after that.
        late = bool(other) and cmd is not None
        want = {
            "template": template, "name": name, "cpu": cpu, "memory": memory, "disk": disk, "env": env, "files": text or None, "internet": internet, "ports": ports,
            "sleep_after": sleep_after, "delete_after": delete_after, "cmd": None if late else cmd, "timeout_ms": None if late or timeout is None else int(timeout * 1000),
        }
        hut = Hut(self, self.json("POST", "/huts", {k: v for k, v in want.items() if v is not None}))
        try:
            for path, data in other.items():
                hut.write(path, data)
            if late:
                hut.first = hut.run(cmd or "", timeout=timeout)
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
        a = self.ask("PUT", path, {"image": image}) if image is not None else self.ask("PUT", path, _packed(folder), {"content-type": "application/gzip"})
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


def _packed(folder: Any) -> bytes:
    """A folder as a tar file, without the history of git."""
    if not os.path.isfile(os.path.join(folder, "Dockerfile")):
        raise BloodhutError(f"There is no Dockerfile in {folder}.")
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        t.add(folder, arcname=".", filter=lambda m: None if m.name in (".git", "./.git") else m)
    return out.getvalue()


def _unpack(data: bytes, here: Union[str, os.PathLike]) -> None:
    """Unpacks what a hut gave. Nothing in there may end up anywhere else than in this folder."""
    os.makedirs(here, exist_ok=True)
    root = os.path.realpath(here)

    def inside(*path: str) -> bool:
        return os.path.commonpath([root, os.path.realpath(os.path.join(root, *path))]) == root

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        if hasattr(tarfile, "data_filter"):
            t.extractall(here, filter="data")
            return
        # Older versions of Python look at nothing. One after the other, because one can be a link that the next one goes through.
        for m in t:
            ok = inside(m.name) and (m.isfile() or m.isdir() or m.issym() and inside(os.path.dirname(m.name), m.linkname) or m.islnk() and inside(m.linkname))
            if not ok:
                raise BloodhutError(f"{m.name} in this folder leads out of it, so it stays where it is.", code="leads_out")
            m.mode &= 0o755
            t.extract(m, root, set_attrs=not m.issym())


@dataclass
class Background:
    """Something that runs by itself in a hut. `log` is the file with what it says."""

    hut: Hut = field(repr=False)
    pid: int
    log: str

    def output(self) -> str:
        """What it said until now."""
        return self.hut.read(self.log)

    def running(self) -> bool:
        return self.hut.run(f"kill -0 {self.pid} 2> /dev/null", cwd="/").code == 0

    def stop(self) -> None:
        """Ends it, with everything that it started."""
        self.hut.run(f"kill -- -{self.pid} 2> /dev/null || kill {self.pid} 2> /dev/null; true", cwd="/")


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
        on_out: Optional[Callable[[str], Any]] = None,
        on_err: Optional[Callable[[str], Any]] = None,
    ) -> Result:
        """Runs a command, as `bash -c` does. The next one begins in the folder where this one ended.

        cwd: where only this one begins. timeout: in seconds, and then it ends with 124. check: raise an error if it ends with anything but 0.
        on_out and on_err get what it says as it says it. Whoever raises something in there ends the command.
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
        r = self.run(f"setsid bash -c {shlex.quote(cmd)} > {log} 2>&1 < /dev/null & echo $!", cwd=cwd, env=env, user=user, check=True)
        return Background(self, int(r.out), log)

    def read(self, path: Union[str, os.PathLike]) -> str:
        return self.read_bytes(path).decode("utf8", "replace")

    def read_bytes(self, path: Union[str, os.PathLike]) -> bytes:
        return self._get(path, False)

    def files(self, path: Union[str, os.PathLike] = ".") -> List[FileInfo]:
        """What is in a folder."""
        return [_some(FileInfo, f) for f in json.loads(self._get(path, True))["files"]]

    def _get(self, path: Union[str, os.PathLike], folder: bool) -> bytes:
        # The same address gives a file as it is, and says of a folder what is in it.
        a = self._home.ask("GET", self._file(path))
        if a.kind.startswith("application/json") is not folder:
            a.close()
            raise BloodhutError(f"{path} is a file, and not a folder." if folder else f"{path} is a folder.", status=400, code="not_a_folder" if folder else "is_a_folder")
        return a.read()

    def write(self, path: Union[str, os.PathLike], data: Data, *, mode: Optional[int] = None) -> None:
        """Writes a file, and the folders above it."""
        self._home.json("PUT", self._file(path) + ("" if mode is None else f"&mode={mode:o}"), data.encode() if isinstance(data, str) else bytes(data))

    def _whole(self, path: Union[str, os.PathLike]) -> str:
        """For a command, which may begin in any folder."""
        p = os.fspath(path)
        return shlex.quote(p if p.startswith("/") else f"{self.folder}/{p}")

    def upload(self, here: Union[str, os.PathLike], there: Union[str, os.PathLike]) -> None:
        """Brings a file of this computer into the hut, or a folder with everything in it, under that name."""
        p = pathlib.Path(here)
        if not p.is_dir():
            self.write(there, p.read_bytes(), mode=p.stat().st_mode & 0o777)
            return
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            t.add(p, arcname=".")
        file = f"/tmp/.hut-{uuid.uuid4().hex[:12]}.tar.gz"
        self.write(file, out.getvalue())
        to = self._whole(there)
        self.run(f"mkdir -p {to} && tar -xzf {file} -C {to}; c=$?; rm -f {file}; exit $c", cwd="/", check=True)

    def download(self, there: Union[str, os.PathLike], here: Union[str, os.PathLike]) -> None:
        """Brings a file of the hut to this computer, or a folder with everything in it, under that name."""
        try:
            data = self.read_bytes(there)
        except BloodhutError as e:
            if e.code != "is_a_folder":
                raise
        else:
            pathlib.Path(here).write_bytes(data)
            return
        file = f"/tmp/.hut-{uuid.uuid4().hex[:12]}.tar.gz"
        self.run(f"tar -czf {file} -C {self._whole(there)} .", cwd="/", check=True)
        try:
            _unpack(self.read_bytes(file), here)
        finally:
            self.remove(file)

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
