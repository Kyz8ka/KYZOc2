from __future__ import annotations

import getpass
import sys

from .auth import USERNAME_PATTERN, set_admin_password
from .config import ensure_data


def main() -> None:
    ensure_data()
    args = sys.argv[1:]
    if len(args) > 1:
        print("usage: python -m server.passwd [admin-username]")
        sys.exit(1)
    username = args[0] if args else "admin"
    if not USERNAME_PATTERN.fullmatch(username):
        print("invalid username")
        sys.exit(1)
    password = getpass.getpass("New admin password: ")
    confirmation = getpass.getpass("Repeat password: ")
    if password != confirmation:
        print("passwords do not match")
        sys.exit(1)
    try:
        set_admin_password(username, password)
    except ValueError as error:
        print(error)
        sys.exit(1)
    print(f"admin account ready: {username}")


if __name__ == "__main__":
    main()
