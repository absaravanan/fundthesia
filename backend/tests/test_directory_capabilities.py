"""The generic Directory is one independently gated capability."""
import pytest
from fastapi import HTTPException
from services.workspaces.capabilities import archived_read, path_capability, require_path


def test_directory_gates_list_details_and_research_together():
    for path in ("/api/workspaces/example/intel/entities", "/intel/entities/person:alice", "/intel/entities/company:acme/research"):
        assert path_capability(path) == "entities"
        require_path({"views": [{"capability": "entities", "enabled": True}]}, path)
        for views in ([], [{"capability": "entities", "enabled": False}]):
            with pytest.raises(HTTPException) as error:
                require_path({"views": views}, path)
            assert error.value.status_code == 404
        assert archived_read(path, "GET")
        assert not archived_read(path, "POST")


def test_directory_does_not_enable_portfolio_or_monitoring():
    for path in ("/intel/book", "/intel/watch", "/intel/radar"):
        with pytest.raises(HTTPException):
            require_path({"views": [{"capability": "entities", "enabled": True}]}, path)
