#!/usr/bin/env bash
# Build the bot and run it 24/7 under PM2.
#   First run : installs deps, creates the PM2 process, saves it and enables start-on-boot.
#   Later runs: pulls the latest code, reinstalls deps, restarts the PM2 process.
#
# Usage: ./run.sh            (optional: APP_NAME=mybot ./run.sh)
set -euo pipefail

APP_NAME="${APP_NAME:-discord-bot}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Reuse an existing virtualenv (.venv or venv); create .venv only if neither exists.
if [ -x "$ROOT/.venv/bin/python" ]; then
    VENV="$ROOT/.venv"
elif [ -x "$ROOT/venv/bin/python" ]; then
    VENV="$ROOT/venv"
else
    VENV="$ROOT/.venv"
fi
PY="$VENV/bin/python"

cd "$ROOT"

info() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[!]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[x]\033[0m %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- checks
[ -f "$ROOT/main.py" ] || fail "main.py not found in $ROOT"
[ -f "$ROOT/.env" ] || fail ".env not found. Create it in $ROOT with at least DISCORD_TOKEN=... and OWNER_IDS=... (all keys: README.md)."
grep -qE '^(DISCORD_TOKEN|TOKEN)=.+' "$ROOT/.env" || fail "DISCORD_TOKEN is empty in .env"

# ---------------------------------------------------------------- update code
if [ -d "$ROOT/.git" ] && git -C "$ROOT" rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
    info "Pulling latest code"
    git -C "$ROOT" pull --ff-only || warn "git pull failed (local changes?). Continuing with the current code."
fi

# ---------------------------------------------------------------- build
info "Building bot"
if [ ! -x "$PY" ]; then
    PYTHON_BIN="$(command -v python3.11 || command -v python3 || true)"
    [ -n "$PYTHON_BIN" ] || fail "Python 3 is not installed."
    info "Creating virtual environment with $($PYTHON_BIN --version)"
    "$PYTHON_BIN" -m venv "$VENV"
fi
"$PY" -m pip install --quiet --upgrade pip
"$PY" -m pip install --quiet -r "$ROOT/requirements.txt"
info "Checking code compiles"
"$PY" -m compileall -q -x '(^|/)\.?venv/' "$ROOT" >/dev/null || fail "Python syntax errors found. Fix them before deploying."
mkdir -p "$ROOT/db" "$ROOT/logs"

# ---------------------------------------------------------------- pm2
if ! command -v pm2 >/dev/null 2>&1; then
    command -v npm >/dev/null 2>&1 || fail "pm2 needs Node.js/npm. Install Node.js first (https://nodejs.org)."
    info "Installing pm2"
    npm install -g pm2 || sudo npm install -g pm2
fi

if pm2 describe "$APP_NAME" >/dev/null 2>&1; then
    info "Restarting $APP_NAME with updated code"
    pm2 restart "$APP_NAME" --update-env
else
    info "Creating PM2 process $APP_NAME"
    pm2 start "$ROOT/main.py" \
        --name "$APP_NAME" \
        --interpreter "$PY" \
        --cwd "$ROOT" \
        --time \
        --restart-delay 5000 \
        --max-restarts 50

    # Start PM2 (and the saved process list) automatically after a reboot.
    info "Enabling PM2 start-on-boot"
    STARTUP_CMD="$(pm2 startup 2>/dev/null | grep -E '^\s*sudo ' | tail -1 || true)"
    if [ -n "$STARTUP_CMD" ]; then
        eval "$STARTUP_CMD" || warn "Could not enable start-on-boot. Run this yourself: $STARTUP_CMD"
    fi
fi

pm2 save
info "Done. Status:"
pm2 describe "$APP_NAME" | grep -E 'status|restarts|uptime|script path' || true
echo
echo "  Logs:    pm2 logs $APP_NAME"
echo "  Stop:    pm2 stop $APP_NAME"
echo "  Monitor: pm2 monit"
