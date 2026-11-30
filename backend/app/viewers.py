"""Viewer accounts: a login that sees one investor's screens and can change nothing.

    ./run.sh python -m app.viewers add claude --owner hyun
    ./run.sh python -m app.viewers list
    ./run.sh python -m app.viewers remove claude

`add` makes a random password and writes it to a file only root can read. It is never printed. Give the file's
content to whoever is to log in, or let a tool on this server read it. `remove` ends the viewer's sessions at once.
"""
import argparse
import os
import secrets

from sqlalchemy import delete, select

from . import audit
from .config import settings
from .db import session_factory
from .models import LoginSession, User
from .routers.users import NAME
from .security import hash_password


def add(db, name: str, owner_name: str, path: str) -> str:
    owner = db.scalar(select(User).where(User.login_name == owner_name, User.role == "owner"))
    if not owner:
        raise SystemExit(f"no owner named {owner_name}")
    if not NAME.fullmatch(name):
        raise SystemExit("the name must be 3 to 32 lower-case letters, digits, dots, underscores or hyphens")
    if db.scalar(select(User).where(User.login_name == name)):
        raise SystemExit(f"{name} already exists")
    password = secrets.token_urlsafe(24)
    viewer = User(login_name=name, password_hash=hash_password(password), role="viewer", views_user_id=owner.user_id)
    db.add(viewer)
    db.flush()
    audit.record(db, action="viewer.add", outcome="succeeded", user_id=owner.user_id, target_type="user", target_id=str(viewer.user_id), changes={"viewer": [None, name]})
    # The file exists before the account does, so a password is never lost between the two.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        file.write(password + "\n")
    db.commit()
    return path


def remove(db, name: str) -> None:
    viewer = db.scalar(select(User).where(User.login_name == name, User.role == "viewer"))
    if not viewer:
        raise SystemExit(f"no viewer named {name}")
    db.execute(delete(LoginSession).where(LoginSession.user_id == viewer.user_id))
    audit.record(db, action="viewer.remove", outcome="succeeded", user_id=viewer.views_user_id, target_type="user", target_id=str(viewer.user_id), changes={"viewer": [name, None]})
    db.delete(viewer)
    db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    adding = commands.add_parser("add")
    adding.add_argument("name")
    adding.add_argument("--owner", required=True)
    adding.add_argument("--password-file", help="where the password is written (default: beside the server's settings)")
    commands.add_parser("list")
    commands.add_parser("remove").add_argument("name")
    args = parser.parse_args()
    settings()
    with session_factory()() as db:
        if args.command == "add":
            print("password written to", add(db, args.name, args.owner, args.password_file or f"/srv/stockpilot-infra/viewer-{args.name}.password"))
        elif args.command == "remove":
            remove(db, args.name)
            print("removed", args.name)
        else:
            for viewer in db.scalars(select(User).where(User.role == "viewer").order_by(User.login_name)):
                print(viewer.login_name, "sees", db.get(User, viewer.views_user_id).login_name, "since", viewer.created_at.date())


if __name__ == "__main__":
    main()
