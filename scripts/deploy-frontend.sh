#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="${REPO_ROOT}/frontend"
NEXT_DIR="${FRONTEND_DIR}/.next"
BACKUP_DIR="${FRONTEND_DIR}/.next.bak"
LOCK_FILE="/tmp/booth-ai-frontend-deploy.lock"
SERVICE_NAME="booth-ai-frontend.service"
LOCAL_URL="http://127.0.0.1:5050"
PUBLIC_URL="${PUBLIC_URL:-https://imaging.apologets.com}"
HEALTH_TIMEOUT_SEC=30

BUILD_IN_PROGRESS=0

log() {
  printf '[deploy-frontend %s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"
}

die() {
  log "ERROR: $*" >&2
  exit 1
}

restore_backup() {
  if [[ -d "$BACKUP_DIR" ]]; then
    log "Restoring ${BACKUP_DIR} -> ${NEXT_DIR}..."
    rm -rf "$NEXT_DIR"
    mv "$BACKUP_DIR" "$NEXT_DIR"
  else
    log "WARNING: No backup found at ${BACKUP_DIR}; cannot restore."
  fi
}

on_signal() {
  trap - INT TERM HUP
  log "Received interrupt signal; checking if rollback is needed..."
  if [[ "${BUILD_IN_PROGRESS:-0}" == "1" ]]; then
    BUILD_IN_PROGRESS=0
    restore_backup
  fi
  exit 130
}

trap on_signal INT TERM HUP

get_service_start_epoch() {
  local raw main_pid epoch=""
  raw="$(systemctl show "$SERVICE_NAME" -p ExecMainStartTimestamp --value --timestamp=unix 2>/dev/null || true)"
  raw="${raw#@}"
  if [[ "$raw" =~ ^[0-9]+$ ]] && (( raw > 0 )); then
    printf '%s\n' "$raw"
    return 0
  fi

  main_pid="$(systemctl show "$SERVICE_NAME" -p MainPID --value 2>/dev/null || true)"
  if [[ "$main_pid" =~ ^[0-9]+$ ]] && (( main_pid > 0 )) && [[ -d "/proc/${main_pid}" ]]; then
    epoch="$(stat -c '%Y' "/proc/${main_pid}" 2>/dev/null || true)"
    if [[ "$epoch" =~ ^[0-9]+$ ]] && (( epoch > 0 )); then
      printf '%s\n' "$epoch"
      return 0
    fi
  fi

  return 1
}

verify_chunks_for_base() {
  local base_url="$1"
  local label="$2"
  local html_file
  html_file="$(mktemp)"

  local html_status
  if ! html_status="$(curl -sS --retry 2 --retry-delay 1 --max-time 10 -o "$html_file" -w '%{http_code}' "$base_url")"; then
    rm -f "$html_file"
    log "Failed to fetch HTML from ${base_url}"
    return 1
  fi
  if [[ "$html_status" != "200" ]]; then
    rm -f "$html_file"
    log "${label} returned HTTP ${html_status} (expected 200)"
    return 1
  fi

  local assets_output py_rc=0
  assets_output="$(python3 - "$html_file" <<'PY'
import sys
from html.parser import HTMLParser

class AssetParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.css = []
        self.js = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "link":
            rel = (attr_map.get("rel") or "").lower().split()
            href = attr_map.get("href") or ""
            if "stylesheet" in rel and "/_next/static/" in href:
                self.css.append(href)
        elif tag == "script":
            src = attr_map.get("src") or ""
            if "/_next/static/" in src:
                self.js.append(src)

with open(sys.argv[1], "r", encoding="utf-8", errors="replace") as f:
    parser = AssetParser()
    parser.feed(f.read())

css_unique = list(dict.fromkeys(parser.css))
js_unique = list(dict.fromkeys(parser.js))

if not css_unique or not js_unique:
    sys.stderr.write(f"Missing static chunks: css={len(css_unique)} js={len(js_unique)}\n")
    sys.exit(1)

for u in css_unique:
    print(f"CSS\t{u}")
for u in js_unique:
    print(f"JS\t{u}")
PY
)" || py_rc=$?
  rm -f "$html_file"

  if (( py_rc != 0 )); then
    log "Failed to parse static CSS/JS chunks from ${base_url}"
    return 1
  fi

  local css_count=0
  local js_count=0
  local first_css=""

  while IFS=$'\t' read -r kind asset_path; do
    local full_url
    if [[ "$asset_path" =~ ^https?:// ]]; then
      full_url="$asset_path"
    else
      full_url="${base_url%/}${asset_path}"
    fi

    local headers_file status ct
    headers_file="$(mktemp)"
    if ! status="$(curl -sS --retry 2 --retry-delay 1 --max-time 10 -D "$headers_file" -o /dev/null -w '%{http_code}' "$full_url")"; then
      rm -f "$headers_file"
      log "${label} failed to fetch ${full_url}"
      return 1
    fi
    ct="$(awk 'BEGIN{IGNORECASE=1} /^content-type:/ {sub(/^[^:]*:[ \t]*/, ""); sub(/\r$/, ""); print; exit}' "$headers_file")"
    rm -f "$headers_file"

    if [[ "$status" != "200" ]]; then
      log "${label} chunk HTTP ${status} != 200: ${asset_path}"
      return 1
    fi

    if [[ "$kind" == "CSS" ]]; then
      if [[ ! "${ct,,}" =~ ^text/css ]]; then
        log "${label} CSS chunk unexpected Content-Type '${ct}': ${asset_path}"
        return 1
      fi
      css_count=$((css_count + 1))
      [[ -z "$first_css" ]] && first_css="$asset_path"
    else
      if [[ ! "${ct,,}" =~ ^(application|text)/javascript ]]; then
        log "${label} JS chunk unexpected Content-Type '${ct}': ${asset_path}"
        return 1
      fi
      js_count=$((js_count + 1))
    fi
  done <<< "$assets_output"

  log "${label} verified: ${css_count} CSS + ${js_count} JS chunks OK (active CSS: ${first_css})"
  VERIFIED_CSS_URL="$first_css"
  VERIFIED_CHUNK_COUNT=$((css_count + js_count))
  return 0
}

wait_for_service_ready() {
  local deadline=$((SECONDS + HEALTH_TIMEOUT_SEC))
  while (( SECONDS < deadline )); do
    if systemctl is-active --quiet "$SERVICE_NAME"; then
      local code
      code="$(curl -sS --max-time 2 -o /dev/null -w '%{http_code}' "$LOCAL_URL" || true)"
      if [[ "$code" == "200" ]]; then
        return 0
      fi
    fi
    sleep 1
  done
  return 1
}

verify_post_restart() {
  if ! wait_for_service_ready; then
    log "Service ${SERVICE_NAME} did not return HTTP 200 on ${LOCAL_URL} within ${HEALTH_TIMEOUT_SEC}s"
    return 1
  fi

  local build_id_file="${NEXT_DIR}/BUILD_ID"
  [[ -f "$build_id_file" ]] || {
    log "Missing ${build_id_file}"
    return 1
  }

  local build_mtime svc_epoch
  build_mtime="$(stat -c '%Y' "$build_id_file")"
  if ! svc_epoch="$(get_service_start_epoch)"; then
    log "Failed to determine valid non-zero service start epoch for ${SERVICE_NAME}"
    return 1
  fi
  if ! [[ "$svc_epoch" =~ ^[0-9]+$ ]] || (( svc_epoch <= 0 )); then
    log "Invalid service start epoch: '${svc_epoch}'"
    return 1
  fi
  if (( svc_epoch + 1 < build_mtime )); then
    log "Stale service timestamp (epoch ${svc_epoch}) < BUILD_ID mtime (${build_mtime})"
    return 1
  fi

  verify_chunks_for_base "$LOCAL_URL" "Local (${LOCAL_URL})" || return 1

  if [[ -n "$PUBLIC_URL" ]]; then
    local local_css="$VERIFIED_CSS_URL"
    verify_chunks_for_base "$PUBLIC_URL" "Public (${PUBLIC_URL})" || return 1
    if [[ "$VERIFIED_CSS_URL" != "$local_css" ]]; then
      log "Mismatch between local CSS (${local_css}) and public CSS (${VERIFIED_CSS_URL})"
      return 1
    fi
  fi

  return 0
}

main() {
  for cmd in flock curl python3 systemctl npm sudo stat mktemp awk; do
    command -v "$cmd" >/dev/null 2>&1 || die "Missing required command: $cmd"
  done
  [[ -d "$FRONTEND_DIR" ]] || die "Frontend directory not found: $FRONTEND_DIR"
  sudo -n true 2>/dev/null || die "Non-interactive sudo is required for systemctl restart"

  exec 9>"$LOCK_FILE"
  flock -n 9 || die "Another frontend deploy is already in progress (${LOCK_FILE})"

  log "Starting frontend deploy in ${FRONTEND_DIR}"

  rm -rf "$BACKUP_DIR"
  if [[ -d "$NEXT_DIR" ]]; then
    log "Backing up ${NEXT_DIR} -> ${BACKUP_DIR}"
    cp -a "$NEXT_DIR" "$BACKUP_DIR"
  else
    log "No existing .next directory to back up"
  fi

  log "Running npm run build..."
  BUILD_IN_PROGRESS=1
  if ! (cd "$FRONTEND_DIR" && npm run build); then
    BUILD_IN_PROGRESS=0
    log "npm run build FAILED; rolling back .next without restarting service"
    restore_backup
    die "Build failed; previous .next restored on disk."
  fi
  BUILD_IN_PROGRESS=0

  [[ -f "${NEXT_DIR}/BUILD_ID" ]] || {
    log "Build completed without .next/BUILD_ID; rolling back"
    restore_backup
    die "Missing .next/BUILD_ID after build."
  }

  log "Restarting ${SERVICE_NAME}..."
  if ! sudo -n systemctl restart "$SERVICE_NAME"; then
    log "systemctl restart failed; rolling back .next and attempting restart"
    restore_backup
    sudo -n systemctl restart "$SERVICE_NAME" || true
    die "Service restart failed after build."
  fi

  VERIFIED_CSS_URL=""
  VERIFIED_CHUNK_COUNT=0
  if ! verify_post_restart; then
    log "Post-restart verification FAILED; rolling back to ${BACKUP_DIR} and restarting ${SERVICE_NAME}"
    restore_backup
    sudo -n systemctl restart "$SERVICE_NAME" || true
    wait_for_service_ready || log "WARNING: Rolled-back service did not become ready within ${HEALTH_TIMEOUT_SEC}s"
    die "Verification failed; rolled back to previous .next build."
  fi

  rm -rf "$BACKUP_DIR"

  local new_pid build_id svc_ts
  new_pid="$(systemctl show "$SERVICE_NAME" -p MainPID --value)"
  svc_ts="$(systemctl show "$SERVICE_NAME" -p ExecMainStartTimestamp --value)"
  build_id="$(cat "${NEXT_DIR}/BUILD_ID")"

  log "DEPLOY SUCCEEDED"
  printf '  Service:          %s (PID %s, started %s)\n' "$SERVICE_NAME" "$new_pid" "$svc_ts"
  printf '  BUILD_ID:         %s\n' "$build_id"
  printf '  Active CSS chunk: %s\n' "$VERIFIED_CSS_URL"
  printf '  Verified chunks:  %s (HTTP 200 + valid Content-Type)\n' "$VERIFIED_CHUNK_COUNT"
}

main "$@"
