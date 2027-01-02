#!/bin/sh
# Makes what people install from: bloodhut.tgz for npm, bloodhut-python.tar.gz for pip, and in pypi/ that one and a wheel under the
# names that PyPI wants. Needs npm and uv. .github/workflows/publish.yml puts them on npm and PyPI.
#   pack.sh FOLDER
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$(mkdir -p "$1" && cd "$1" && pwd); w=$(mktemp -d); trap 'rm -rf "$w"' EXIT
js=$(sed -n 's/^  "version": "\(.*\)",$/\1/p' "$here/js/package.json"); py=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$here/python/pyproject.toml"); in=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$here/python/bloodhut/__init__.py")
[ "$js" = "$py" ] && [ "$py" = "$in" ] || { echo "They say that they are $js, $py and $in." >&2; exit 1; }
(cd "$here/js" && npm pack --silent --pack-destination "$w" > /dev/null); mv "$w/bloodhut-$js.tgz" "$out/bloodhut.tgz"
cp -R "$here/python" "$w/python"; rm -rf "$w/python/test.py" "$w/python"/*.egg-info "$w/python/bloodhut/__pycache__"; uv build --quiet --out-dir "$w/dist" "$w/python"
mkdir -p "$out/pypi"; cp "$w/dist/bloodhut-$py.tar.gz" "$w/dist/bloodhut-$py-py3-none-any.whl" "$out/pypi"; mv "$w/dist/bloodhut-$py.tar.gz" "$out/bloodhut-python.tar.gz"
ls -l "$out/bloodhut.tgz" "$out/bloodhut-python.tar.gz" "$out/pypi"
