#!/usr/bin/env bash
# Post one build to a running container and keep the .cia. On failure, print the app's error
# message and the container's log, so CI shows why instead of a bare HTTP code.
# Usage: scripts/ci_build.sh CONTAINER OUT.cia [-F field=value ...]
set -u
container=$1 out=$2
shift 2
code=$(curl -sS "$@" -o "$out" -w "%{http_code}" "${RETRO_URL:-http://127.0.0.1:8080}/build")
if [ "$code" = 200 ]; then
  exit 0
fi
echo "::error::Build failed with HTTP $code ($*)"
python3 - "$out" <<'PY'
import html, re, sys
page = open(sys.argv[1], encoding="utf-8", errors="replace").read()
found = re.findall(r'(?s)class="[^"]*(?:error|alert)[^"]*"[^>]*>(.*?)</(?:p|div|pre)>', page)
text = "\n---\n".join(html.unescape(re.sub(r"<[^>]+>", "", f)).strip() for f in found)
print(text[:6000] or page[:3000])
PY
echo "--- container log ---"
docker logs "$container" 2>&1 | tail -80
exit 1
