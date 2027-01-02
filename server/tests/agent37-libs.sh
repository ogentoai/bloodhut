#!/bin/bash
# Agent37's own libraries with our server: the one-file ones for Node.js and Python, taken from their documentation as it is now together
# with the examples there, and the one for LangChain's Deep Agents. Only the two addresses in them are changed.
#   KEY=sk_live_… AT=http://127.0.0.1:7474 bash agent37-libs.sh
set -uo pipefail
AT=${AT:-http://127.0.0.1:7474}; W=$(mktemp -d); export AGENT37_API_KEY=$KEY; cd "$W"; bad=0
say() { if [ "$2" = 0 ]; then printf '%-30s ok: %s\n' "$1" "$(tail -n 1 <<< "$3")"; else bad=1; printf '%-30s FAILED\n%s\n' "$1" "$(tail -n 12 <<< "$3")"; fi; }
# The blocks of code of a page, one after the other, as files.
blocks() { curl -fsSL "https://www.agent37.com/docs/$1.md" | python3 -c "
import re, sys
for i, b in enumerate(re.findall(r'\`\`\`[a-z]+[^\n]*\n(.*?)\`\`\`', sys.stdin.read(), re.S)): open(f'$1.{i}', 'w').write(b.replace('https://api.agent37.com', '$AT').replace('https://sandbox.agent37.app', '$AT'))"; }
find_() { grep -l -- "$1" $2.* | head -1; }

blocks node-sdk; mkdir node; cp "$(find_ 'export class Sandbox' node-sdk)" node/agent37.ts; cp "$(find_ 'from "./agent37.ts"' node-sdk)" node/main.ts; echo '{"type":"module"}' > node/package.json
# Some builds of Node.js can not read TypeScript by themselves.
node --help | grep -q -- "^ *--no-strip-types\|--no-experimental-strip-types" && run=node || run="docker run --rm --network host -v $W/node:/w -w /w -e AGENT37_API_KEY node:24-trixie-slim node"; r=$(cd node && timeout 90 $run main.ts 2>&1); c=$?; [ "$(tail -n 1 <<< "$r")" = true ] || [ "$(tail -n 2 <<< "$r" | head -n 1)" = true ] || c=1; say "node-sdk, its own example" $c "$r"

blocks python-sdk; mkdir python; cp "$(find_ 'class Sandbox' python-sdk)" python/agent37.py; cp "$(find_ 'from agent37 import' python-sdk)" python/main.py
python3 -c 'import requests' 2> /dev/null || { python3 -m venv v > /dev/null && v/bin/pip -q install requests 2>&1 | grep -v notice; }
P=$([ -x v/bin/python ] && echo "$W/v/bin/python" || echo python3); r=$(cd python && timeout 90 "$P" main.py 2>&1); c=$?; grep -qE '^[0-9]+\.[0-9]+' <<< "$r" || c=1; say "python-sdk, its own example" $c "$r"

python3 -m venv lc > /dev/null && lc/bin/pip -q install langchain-agent37 2>&1 | grep -v notice
cat > lc.py <<END
from langchain_agent37 import Agent37Sandbox
with Agent37Sandbox(base_url='$AT', exec_url='$AT') as s:
    r = s.execute('echo hello; exit 3'); assert (r.output.strip().split('\n')[0], r.exit_code) == ('hello', 3), r
    assert all(x.error is None for x in s.upload_files([(f'{s.workdir}/a.txt', b'one\n'), (f'{s.workdir}/deep/b.bin', bytes(range(256)) * 400)]))
    d = s.download_files([f'{s.workdir}/a.txt', f'{s.workdir}/deep/b.bin', f'{s.workdir}/none']); assert (d[0].content, d[1].content) == (b'one\n', bytes(range(256)) * 400) and d[2].error, d
    print('run, upload and download in', s.id)
END
r=$(timeout 90 lc/bin/python lc.py 2>&1); say "langchain-agent37" $? "$r"
exit $bad
