"""Private checkpoint access shared by chat, legacy ask and the agent runtime."""
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from db.background_models import ThreadActivity
from db.chat_models import Conversation
from db.workspace_models import AgentThreadOwner


class ThreadAccessDenied(PermissionError):
    pass


def authorize_thread(db, thread_id, principal, *, create=False):
    chat = db.get(Conversation, thread_id)
    if chat is not None and (chat.workspace_id != principal.workspace_id or chat.user_id != principal.user_id
                             or chat.archived_at is not None):
        raise ThreadAccessDenied("thread not found")
    binding = db.get(AgentThreadOwner, thread_id)
    if binding is None:
        # An ownership lookup may inspect only binding metadata, including a
        # private legacy activity hidden from normal ORM content reads.
        activity = db.connection().execute(select(ThreadActivity.user_id).where(
            ThreadActivity.workspace_id == principal.workspace_id, ThreadActivity.thread_id == thread_id)).first()
        # Legacy threads with recorded owners retain that ownership. Unknown or
        # ownerless legacy thread IDs cannot be adopted through the resume API.
        if activity is not None and (activity.user_id != principal.user_id or principal.workspace_id != "frontier"):
            raise ThreadAccessDenied("thread not found")
        if not create and chat is None and activity is None:
            raise ThreadAccessDenied("thread not found")
        db.execute(insert(AgentThreadOwner).values(thread_id=thread_id, workspace_id=principal.workspace_id,
                                                   user_id=principal.user_id).on_conflict_do_nothing(index_elements=["thread_id"]))
        binding = db.scalar(select(AgentThreadOwner).where(AgentThreadOwner.thread_id == thread_id)
                            .with_for_update())
    if binding.workspace_id != principal.workspace_id or binding.user_id != principal.user_id:
        raise ThreadAccessDenied("thread not found")
    return binding
