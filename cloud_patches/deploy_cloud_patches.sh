#!/usr/bin/env bash
# ============================================================
# Deploy Kotori AstrBot Custom Patches into Docker Container:
#   1) astrbot_plugin_GPT_SoVITS/main.py : Bilingual CN text + Pure-Kana JA Kotori voice
#   2) astrbot_plugin_rvc_svc/main.py    : Send 48kHz stereo MP3 via QQ file upload (avoids 60s PTT timeout)
# Usage: bash deploy_cloud_patches.sh <astrbot_container_name>
# ============================================================
set -euo pipefail

CONTAINER="${1:-astrbot}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

deploy_one() {
  local rel="$1"
  local src="${SCRIPT_DIR}/${rel}"
  local dst="/AstrBot/data/plugins/${rel}"
  if [[ ! -f "$src" ]]; then
    echo "[SKIP] Missing local patch: $src"
    return
  fi
  if ! docker exec "$CONTAINER" test -f "$dst" 2>/dev/null; then
    echo "[SKIP] Plugin not installed in container: $dst"
    return
  fi
  echo "[PATCH] Backing up & deploying ${rel} ..."
  docker exec "$CONTAINER" sh -c "cp -n '$dst' '${dst}.bak'"
  docker cp "$src" "${CONTAINER}:${dst}"
  docker exec "$CONTAINER" python3 -m py_compile "$dst"
}

deploy_one "astrbot_plugin_GPT_SoVITS/main.py"
deploy_one "astrbot_plugin_rvc_svc/main.py"

echo "[DONE] Restarting container '$CONTAINER' ..."
docker restart "$CONTAINER"
echo "Verify logs with: docker logs --tail 30 $CONTAINER"
