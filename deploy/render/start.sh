#!/bin/bash
set -euo pipefail
# Only the provider-assigned HTTPS origin is accepted by this profile.
[[ ${RENDER_EXTERNAL_URL:-} =~ ^https://[a-z0-9-]+\.onrender\.com$ ]] || exit 64
case "${AI_SPENDING_KILL_SWITCH:-}" in
    true) unset GEMINI_API_KEY GEMINI_FREE_TIER_PIN ;;
    false) [[ -n "${GEMINI_API_KEY:-}" && -n "${GEMINI_FREE_TIER_PIN:-}" ]] || exit 64 ;;
    *) exit 64 ;;
esac
[[ ${DATABASE_URL:-} == postgresql+asyncpg://codebase_app_role:* && -z ${MIGRATION_DATABASE_URL:-} ]] || exit 64
export ENVIRONMENT=production POSTGRES_SSL_MODE=verify-full DEV_AUTO_VERIFY_USERS=false
export CORS_ORIGINS="$RENDER_EXTERNAL_URL" FRONTEND_URL="$RENDER_EXTERNAL_URL"
export GITHUB_REDIRECT_URI="$FRONTEND_URL/api/auth/github/callback" TRUSTED_PROXIES=""
cd /srv/backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log &
api=$!
env -i PATH="$PATH" NODE_ENV=production PORT="${PORT:-10000}" HOSTNAME=0.0.0.0 \
    NEXT_TELEMETRY_DISABLED=1 node /srv/web/server.js &
web=$!
cleanup() {
    kill -TERM "$api" "$web" 2>/dev/null || true
    wait "$api" "$web" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' TERM INT
wait -n "$api" "$web"
exit 1
