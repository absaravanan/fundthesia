"""One-time local operator setup: python -m services.auth.setup --email EMAIL --name NAME."""
import argparse

from pydantic import BaseModel, Field
from sqlalchemy import select, text

from db.auth_models import User
from db.session_models import WorkspaceMember
from db.types import new_id


class InitialAdmin(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    name: str = Field(min_length=1, max_length=160)


def provision(db, *, email: str, name: str):
    from services import audit
    from services.auth import create_user
    from services.workspaces import active_config, ensure_frontier
    body = InitialAdmin(email=email.strip().lower(), name=name.strip())
    db.execute(text("select pg_advisory_xact_lock(hashtext('initial-admin-setup'))"))
    if db.scalar(select(WorkspaceMember.id).join(User, User.user_id == WorkspaceMember.user_id)
                 .where(WorkspaceMember.role == "admin", WorkspaceMember.read_only.is_(False),
                        User.read_only.is_(False)).limit(1)):
        raise ValueError("An administrator already exists; use Users & access to manage accounts.")
    # Setup is only for a fresh installation, never a way to elevate an existing account.
    if db.scalar(select(User.user_id).limit(1)):
        raise ValueError("Accounts already exist; initial administrator setup requires an empty installation.")
    workspace = ensure_frontier(db)
    audiences = [a["id"] for a in active_config(db, workspace).body["audiences"]]
    user = create_user(db, user_id=new_id("user"), email=body.email, name=body.name,
                       role="admin", audiences=audiences)
    audit.record(db, actor="operator:initial-setup", action="user.bootstrap_admin", target=user.user_id,
                 detail={"workspace_id": "frontier"})
    return {"user_id": user.user_id, "email": user.email}


def main():
    from db.base import SessionLocal
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    with SessionLocal() as db:
        try:
            user = provision(db, email=args.email, name=args.name)
            db.commit()
        except ValueError as exc:
            parser.error(str(exc))
    print(f"Administrator created: {user['email']}. Sign in using configured email or Google sign-in.")


if __name__ == "__main__":
    main()
