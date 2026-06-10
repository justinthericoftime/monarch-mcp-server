#!/usr/bin/env bash
# run-with-op.sh
#
# Launches the Monarch Money MCP server with MONARCH_EMAIL and MONARCH_PASSWORD
# resolved from 1Password at process-launch time. Secrets live only in the child
# process's memory for the lifetime of the server — never on disk, never in
# shell history, never in this script's own environment.
#
# Primary auth path is the macOS Keychain session (populated by bootstrap_login.py).
# The env vars injected here act as a fallback when that session expires: the
# server's get_monarch_client() will re-login using them and refresh the keyring.
# (MFA is not handled in the env-var path — if the keyring session expires AND
# the password-only login triggers an MFA challenge, you'll need to re-run
# bootstrap_login.py to refresh the session.)
#
# Invoked by Claude Desktop via claude_desktop_config.json.

set -euo pipefail

# Source the 1Password Service Account token from the macOS Keychain.
# (Same mechanism used by ~/.claude/scripts/op-run.sh.)
OP_SERVICE_ACCOUNT_TOKEN="$(security find-generic-password \
    -s "com.rc.op-sa-token" \
    -a "op-service-account" \
    -w 2>/dev/null)" || {
    echo "ERROR: Could not retrieve 1Password SA token from Keychain." >&2
    echo "Expected: service=com.rc.op-sa-token account=op-service-account" >&2
    exit 1
}
export OP_SERVICE_ACCOUNT_TOKEN

REPO_DIR="$HOME/dev/mcp-servers/monarch-mcp-server"
cd "$REPO_DIR"

# Set env vars to 1Password secret references. `op run` resolves them and
# injects the resolved values only into the child process (uv run ...).
export MONARCH_EMAIL="op://Dev_Secrets/Monarch/username"
export MONARCH_PASSWORD="op://Dev_Secrets/Monarch/password"

# Use an absolute path to uv so Claude Desktop's PATH doesn't matter.
UV_BIN="$HOME/.local/bin/uv"
if [[ ! -x "$UV_BIN" ]]; then
    UV_BIN="$(command -v uv || true)"
fi
if [[ -z "${UV_BIN:-}" || ! -x "$UV_BIN" ]]; then
    echo "ERROR: uv not found at ~/.local/bin/uv or on PATH." >&2
    exit 1
fi

# `op run --no-masking` disables op's output masking — important for MCP because
# the server communicates over stdio with Claude Desktop and op's masking would
# mangle any protocol bytes that happen to match a secret substring.
exec op run --no-masking -- "$UV_BIN" run monarch-mcp-server
