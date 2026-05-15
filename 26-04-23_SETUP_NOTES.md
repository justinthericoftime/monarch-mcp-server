# Monarch Money MCP Server — Setup Notes

**Installed:** 2026-04-23
**Host:** Mac Studio M4 Max, macOS 25.2
**User:** riccaporale

## Architecture at a glance

```
Claude Desktop
   │  launches (from claude_desktop_config.json)
   ▼
run-with-op.sh
   │  sources OP_SERVICE_ACCOUNT_TOKEN from macOS Keychain
   │  sets MONARCH_EMAIL/MONARCH_PASSWORD to op:// references
   ▼
op run --no-masking --
   │  resolves op:// refs, injects resolved values into child env only
   ▼
uv run monarch-mcp-server
   │  primary auth: reads session from macOS Keychain
   │    (service=com.mcp.monarch-mcp-server, account=monarch-token)
   │  fallback: logs in with env MONARCH_EMAIL/MONARCH_PASSWORD
   │    (MFA cannot be handled in fallback — must re-bootstrap)
```

## Where things live

| Thing | Location |
|---|---|
| Repo | `~/dev/mcp-servers/monarch-mcp-server/` (cloned from `robcerda/monarch-mcp-server`) |
| Virtualenv | `.venv/` inside the repo (managed by `uv sync`) |
| 1Password item | vault `Dev_Secrets`, item `Monarch` (fields: `username`, `password`, `one-time password`) |
| Session token | macOS Keychain — service `com.mcp.monarch-mcp-server`, account `monarch-token` |
| Wrapper script | `~/dev/mcp-servers/monarch-mcp-server/run-with-op.sh` |
| Bootstrap script | `~/dev/mcp-servers/monarch-mcp-server/bootstrap_login.py` |
| Claude Desktop config | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Config backup | `~/Library/Application Support/Claude/claude_desktop_config.json.bak.26-04-23` |

## 1Password item layout

Vault **Dev_Secrets**, item **Monarch**:
- `username` (STRING, purpose=USERNAME) — Monarch email
- `password` (CONCEALED, purpose=PASSWORD) — Monarch password
- `one-time password` (OTP) — TOTP seed; 1Password generates live codes

Secret references used:
- `op://Dev_Secrets/Monarch/username`
- `op://Dev_Secrets/Monarch/password`
- Live OTP code: `op item get Monarch --vault Dev_Secrets --otp`

## Claude Desktop config entry

Added under `mcpServers`:

```json
"monarch-money": {
  "command": "/Users/riccaporale/dev/mcp-servers/monarch-mcp-server/run-with-op.sh"
}
```

Path is absolute — Claude Desktop does not expand `$HOME` or `~`.

## Local patch: secure_session.py

Upstream `_keyring_available()` has a class-name collision bug: both
`keyring.backends.macOS.Keyring` (the real macOS backend) and
`keyring.backends.fail.Keyring` (the no-op failure backend) have class name
`Keyring`. The upstream code filters by name, which on macOS incorrectly
disables Keychain storage and falls back to a plaintext file at
`~/.monarch-mcp-server/token`.

Patched `src/monarch_mcp_server/secure_session.py::_keyring_available()` to
use a module-path filter plus a write/read probe. See the `LOCAL PATCH`
comment at the top of the function.

**Upstream follow-up:** consider filing a PR against `robcerda/monarch-mcp-server`.

**Merge conflict risk:** low — single function. If `git pull` conflicts,
prefer upstream only if upstream's fix is probe-based.

## How to rotate credentials

**Case 1 — Monarch password changes:**
1. Update the `password` field in 1Password (vault `Dev_Secrets`, item `Monarch`).
2. Run: `cd ~/dev/mcp-servers/monarch-mcp-server && uv run python bootstrap_login.py`
   (re-fetches from 1Password, re-authenticates, refreshes Keychain session)
3. Nothing in the repo or config needs to change.

**Case 2 — MFA re-enrolled (new TOTP seed):**
1. Update the `one-time password` field in 1Password with the new QR code.
2. Re-run `bootstrap_login.py` as above.

**Case 3 — 1Password SA token rotated:**
1. Update the token in macOS Keychain under service `com.luca.op-sa-token`,
   account `luca-knowledge-mcp` (this is the token shared with `~/.claude/scripts/op-run.sh`).
2. No restart needed — wrapper reads the token fresh on each launch.

## How to pull upstream changes

```bash
cd ~/dev/mcp-servers/monarch-mcp-server
git pull
# If conflict in src/monarch_mcp_server/secure_session.py, resolve
# in favor of a probe-based keyring check (see Local patch above).
uv sync
```

If upstream adds new required env vars, update `run-with-op.sh` accordingly
and extend the 1Password item with the new fields.

## Installing dev dependencies

`uv sync` alone installs runtime deps but skips `pytest` / `black` / `isort` / `mypy` / `pre-commit`. To run the test suite, you need:

```bash
cd ~/dev/mcp-servers/monarch-mcp-server
uv sync --extra dev   # pytest + black + isort + mypy + pre-commit
uv run pytest -q       # expect: 59 passed
```

## Verification checklist (run after any change)

```bash
# 1. Session is in Keychain, not in plaintext file
cd ~/dev/mcp-servers/monarch-mcp-server
uv run python -c "import keyring; print(bool(keyring.get_password('com.mcp.monarch-mcp-server', 'monarch-token')))"
# Expected: True
ls ~/.monarch-mcp-server/token 2>&1
# Expected: No such file or directory

# 2. Wrapper boots the server
( ~/dev/mcp-servers/monarch-mcp-server/run-with-op.sh 2>&1 & ) ; P=$!; sleep 3; kill $P
# Expected: "INFO:monarch_mcp_server.server:Starting Monarch Money MCP Server..."

# 3. op run resolves the refs without leaking
export OP_SERVICE_ACCOUNT_TOKEN="$(security find-generic-password -s com.luca.op-sa-token -a luca-knowledge-mcp -w)"
MONARCH_EMAIL='op://Dev_Secrets/Monarch/username' op run -- bash -c 'echo len=${#MONARCH_EMAIL}'
# Expected: a plausible email length, not the literal "op://..." string
```

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Claude Desktop shows MCP server as disconnected | Wrapper failed to start | Check `~/Library/Logs/Claude/mcp*.log`; try `~/dev/mcp-servers/monarch-mcp-server/run-with-op.sh` in a terminal |
| "Could not retrieve 1Password SA token from Keychain" | SA token missing or renamed | `security find-generic-password -s com.luca.op-sa-token -a luca-knowledge-mcp` should return a match |
| Server starts but tool calls fail with auth error | Keychain session expired and env fallback hit MFA wall | Re-run `bootstrap_login.py` |
| After `uv sync`, keyring suddenly falls back to file | venv got rebuilt but code patch intact — probe may have failed | Run the probe manually: `uv run python -c "import keyring; keyring.set_password('test','__probe__','1'); print(keyring.get_password('test','__probe__'))"` and inspect macOS Keychain Access dialog |
| `op run` says "no valid account found" | `OP_SERVICE_ACCOUNT_TOKEN` not exported into the op child | Ensure it's `export`ed in the wrapper before `op run` line |

## Gotchas worth remembering

- **Claude Desktop launches with its own env, not your shell's.** It inherits the user's launch env from launchd, not your `.zshrc`. Anything the wrapper needs has to be sourced explicitly (that's why we pull the SA token from Keychain in the wrapper).
- **`op run --no-masking` is deliberate.** MCP uses stdio for protocol; `op`'s output masking can corrupt protocol bytes that happen to substring-match a secret. The tradeoff is theoretical log leakage, but logs go through the server, not through `op`.
- **Sessions aren't refreshed automatically on expiry.** When the Keychain token expires, the server falls back to env vars. If that attempt hits MFA (which it will for any MFA-enabled Monarch account), the server will raise and Claude Desktop will show the tool as broken. Re-run the bootstrap.
