import pytest
from sqlalchemy import select

from db.auth_models import User
from db.session_models import WorkspaceMember
from services.auth import ensure_demo_users
from services.auth.setup import provision


def test_demo_seed_is_optional_and_initial_admin_is_one_time(db, monkeypatch):
    import settings
    monkeypatch.setattr(settings, "DEMO_USERS_ENABLED", False)
    ensure_demo_users(db)
    assert db.scalar(select(User.user_id)) is None
    result = provision(db, email="OWNER@example.org", name="Owner")
    db.commit()
    assert result["email"] == "owner@example.org"
    member = db.scalar(select(WorkspaceMember).where(WorkspaceMember.user_id == result["user_id"]))
    assert member.role == "admin" and member.workspace_id == "frontier"
    with pytest.raises(ValueError, match="administrator already exists"):
        provision(db, email="second@example.org", name="Second")
