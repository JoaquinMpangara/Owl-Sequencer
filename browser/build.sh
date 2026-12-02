#!/usr/bin/env bash
# From an Owl checkout, generate the static app with its pinned, self-hosted codec.
set -euo pipefail
cd "$(dirname "$0")"
rev=215bb9cd43f22e917297d000c653ebdf20d6bcc9
git fetch --depth=1 origin "$rev"
mkdir -p dist/vendor
cp index.html style.css app.js convert-worker.js codec-io.js dist/
for file in core.js SOURCE.txt COPYING; do git show "$rev:$file" > "dist/vendor/$file"; done
git ls-tree --full-tree --name-only "$rev" | sed -n '/^part-[0-9][0-9][0-9]\.b64$/p' | LC_ALL=C sort | while read -r part; do
  git show "$rev:$part" | base64 --decode
done > dist/vendor/codec.gz.bin
actual=$(gzip -dc dist/vendor/codec.gz.bin | sha256sum | cut -d' ' -f1)
test "$actual" = "$(git show "$rev:wasm.sha256")"
