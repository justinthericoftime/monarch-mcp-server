#!/usr/bin/env python3
"""
One-shot bootstrap: authenticate to Monarch Money using credentials sourced
from 1Password (Dev_Secrets vault, item "Monarch") and save the session to
the macOS Keychain so the MCP server can reuse it.

Run once after install, and again whenever the Keychain session expires OR
credentials rotate in 1Password.

Usage:
    uv run python bootstrap_login.py

Secrets never touch shell history, argv, or the parent process's env — they
flow: op CLI stdout -> Python str -> MonarchMoney API -> Keychain.
"""

import asyncio
import subprocess
import sys
from pathlib import Path

OP_WRAPPER = Path.home() / ".claude" / "scripts" / "op-run.sh"
VAULT = "Dev_Secrets"
ITEM = "Monarch"


def op(*args: str) -> str:
    result = subprocess.run(
        [str(OP_WRAPPER), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        sys.stderr.write(f"op failed: {' '.join(args)}\n{result.stderr}")
        sys.exit(1)
    return result.stdout.strip()


def fetch_credentials() -> tuple[str, str, str]:
    email = op("read", f"op://{VAULT}/{ITEM}/username")
    password = op("read", f"op://{VAULT}/{ITEM}/password")
    otp_code = op("item", "get", ITEM, "--vault", VAULT, "--otp")
    if not (email and password and otp_code):
        sys.stderr.write("Missing one or more credentials from 1Password.\n")
        sys.exit(1)
    return email, password, otp_code


async def main() -> int:
    src_path = Path(__file__).parent / "src"
    sys.path.insert(0, str(src_path))

    from monarchmoney import MonarchMoney, RequireMFAException
    from monarch_mcp_server.secure_session import secure_session

    print("Fetching credentials from 1Password...")
    email, password, otp_code = fetch_credentials()
    print(f"  email: {email[:3]}***{email[-10:] if '@' in email else ''}")
    print(f"  password: [{len(password)} chars]")
    print(f"  otp: {otp_code[:2]}****  (generated live)")

    secure_session.delete_token()
    print("Cleared any prior Keychain session.")

    mm = MonarchMoney()

    try:
        print("Attempting login without MFA...")
        await mm.login(email, password, use_saved_session=False, save_session=True)
        print("Logged in without MFA challenge.")
    except RequireMFAException:
        print("MFA challenge received. Submitting TOTP code from 1Password...")
        await mm.multi_factor_authenticate(email, password, otp_code)
        mm.save_session()
        print("MFA authentication succeeded.")

    print("Testing connection via get_accounts()...")
    accounts = await mm.get_accounts()
    if isinstance(accounts, dict):
        count = len(accounts.get("accounts", []))
        print(f"Connection OK: {count} accounts visible.")
    else:
        print(f"Unexpected get_accounts() response: {type(accounts).__name__}")
        return 1

    print("Persisting session to macOS Keychain...")
    secure_session.save_authenticated_session(mm)
    print("Done. Session stored under service 'com.mcp.monarch-mcp-server'.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
