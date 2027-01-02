# Bloodhut for Python

Huts for agents: small Linux machines, on your Mac or on [a server of your own](https://github.com/ogentoai/bloodhut/blob/main/server/README.md). The same code works with both.

```sh
pip install https://github.com/ogentoai/bloodhut/releases/latest/download/bloodhut-python.tar.gz
```

```python
from bloodhut import Bloodhut

bloodhut = Bloodhut()                    # or Bloodhut("https://boxes.example.com", "hut_…")
with bloodhut.create(files={"sum.py": "print(1 + 1)"}) as hut:
    r = hut.run("python3 sum.py")
    print(r.code, r.out)                 # 0 2
```

It needs Python 3.9 and nothing else. Without an address it looks at `BLOODHUT_URL` and `BLOODHUT_KEY`, then at what [`bloodhut login`](https://github.com/ogentoai/bloodhut/blob/main/sdk/js/README.md) wrote down, and then at `http://localhost:7474`. With `with`, the hut goes away at the end. Without it, it stays until `hut.delete()`.

**Commands**

```python
hut.run("npm install", on_out=print)                                  # as it comes
hut.run("npm test", timeout=60, check=True)                           # an error if it doesn't end with 0
hut.run("psql", stdin="select 1", env={"PGUSER": "me"}, cwd="/tmp")   # only for this one

server = hut.start("python3 -m http.server 3000")                     # goes on by itself
print(server.output()); server.stop()
```

A command begins in the folder where the last one ended, like in a terminal. Everything else is new each time. What it says is text, and with `keep=False` it only goes to `on_out`, for what would be too much to keep.

**Files**

```python
hut.write("src/app.py", code)            # text or bytes. Folders are made
hut.read("src/app.py")                   # read_bytes for what isn't text
[f.name for f in hut.files("src")]
hut.upload("./data", "data"); hut.download("out", "./out")
```

**Copies, sleep and ports**

```python
copies = hut.fork(10)                    # as it is now, with its memory and what runs in it
hut.sleep()                              # lets go of its memory. Whatever you ask of it next wakes it up
url = hut.open(3000)                     # for everybody who knows it. Only on a server, like everything below
```

**Templates and sizes**

```python
bloodhut.add_template("my-stack", folder="./agent", on_log=print)     # or image="python:3.13"
big = bloodhut.create(template="my-stack", name="worker-1", cpu=4, memory=8, internet=["api.openai.com"], sleep_after=300)
big.save("warm-stack", memory=True)                                   # the next ones begin where this one is
```

**Many at once.** One `Bloodhut` can be used by many threads. In a program with `asyncio`: `await asyncio.to_thread(hut.run, "npm test")`.

**When something goes wrong** you get a `BloodhutError` with a sentence for people, and a word for programs in `code`, like `no_such_hut`, `name_taken` or `only_on_a_server`.

Everything that isn't here is in [the API](https://github.com/ogentoai/bloodhut/blob/main/sdk/API.md): `bloodhut.json("GET", "/huts")` asks it anything.

MIT
