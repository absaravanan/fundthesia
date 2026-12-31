"""Procrastinate tasks for background tasks (bg_spawn). Implemented in services.background.runner."""

# Workers must install executors and the wake handler before dequeuing tasks.
from services.agents_v2 import runner as agent_runtime  # noqa: F401
from services.background.runner import run_background_task  # noqa: F401
