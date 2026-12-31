"""Run async tests without a plugin (same hook as backend/tests/conftest.py)."""

from tests.conftest import pytest_pyfunc_call  # noqa: F401
