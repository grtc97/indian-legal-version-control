"""Create and manage LexDiff accounts. Only the operator runs this: the web app cannot create accounts.

Usage (from backend/):
    python -m scripts.manage_accounts set <username> --role user|lawyer|admin --name "Full Name"    (asks for the password)
    python -m scripts.manage_accounts list | unlock <username> | remove <username>

It edits accounts.json in LEXDIFF_STORE_DIR. For the live site, download that file from the storage bucket, edit it, upload it again
(steps in the lexdiff-gcp-deploy skill). Running `set` again for the same username resets the password and ends old sessions.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import datetime

from app import auth, store, watch
from app.export_docx import IST


def _ask_password() -> str:
    first = getpass.getpass(f"Password (at least {auth.MIN_PASSWORD_CHARS} characters): ")
    if first != getpass.getpass("Again: "):
        raise ValueError("The two passwords are different")
    return first


def _list() -> None:
    accounts = store.read(auth.ACCOUNTS)
    for username, a in sorted(accounts.items()):
        until = datetime.fromtimestamp(a["locked_until"], IST)
        locked = f"  locked until {until:%H:%M}" if until > datetime.now(IST) else ""
        print(f"{username:<20} {a['role']:<8} {a['name']}{locked}")
    print(f"{len(accounts)} account(s) in {store.path_of(auth.ACCOUNTS)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage LexDiff accounts")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("set", help="create an account, or reset its password, role and name")
    new.add_argument("username")
    new.add_argument("--role", choices=auth.ROLES, required=True)
    new.add_argument("--name", required=True, help="shown on what they sign off")
    commands.add_parser("list")
    for name in ("unlock", "remove"):
        commands.add_parser(name).add_argument("username")
    args = parser.parse_args()
    try:
        if args.command == "list":
            _list()
            return 0
        if args.command == "set":
            user = auth.set_account(args.username, _ask_password(), args.role, args.name)
            print(f"Saved {user.username} ({user.role})")
            return 0
        done = auth.unlock(args.username) if args.command == "unlock" else auth.remove_account(args.username)
        if done and args.command == "remove":
            watch.remove_all(args.username.strip().lower())
        print("Done" if done else "No such account")
        return 0 if done else 1
    except (ValueError, store.StoreError) as err:
        print(err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
