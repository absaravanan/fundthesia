"""Preferences routes must ship with the API and keep owner/write boundaries."""
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api import build_router
from services.auth import Principal, current_principal


class PreferencesApiTest(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(build_router(), prefix="/api")
        self.principal = Principal("alice", "analyst")
        self.app.dependency_overrides[current_principal] = lambda: self.principal
        self.client = TestClient(self.app)
        self.path = "/api/workspaces/frontier/intel/preferences"

    def test_empty_preferences_load_on_both_registered_paths(self):
        with patch("services.agents_v2.memory.get_prefs", return_value={}) as get:
            for path in (self.path, "/api/intel/preferences"):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {})
            self.assertEqual(get.call_count, 2)
            get.assert_called_with("alice")

    def test_save_uses_authenticated_owner(self):
        values = {"language": "de", "research_preferences": "Explain assumptions"}
        with patch("services.agents_v2.memory.set_prefs", return_value=values) as save:
            response = self.client.put(self.path, json=values)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), values)
            save.assert_called_once_with("alice", **values)

    def test_readonly_cannot_save(self):
        self.principal = Principal("alice", "analyst", read_only=True)
        with patch("services.agents_v2.memory.set_prefs") as save:
            self.assertEqual(self.client.put(self.path, json={"language": "de"}).status_code, 403)
            save.assert_not_called()

    def test_oversized_preferences_are_rejected_before_storage(self):
        with patch("services.agents_v2.memory.set_prefs") as save:
            self.assertEqual(self.client.put(self.path, json={"research_preferences": "x" * 10001}).status_code, 422)
            save.assert_not_called()

    def test_authentication_is_required(self):
        def unauthenticated():
            raise HTTPException(401, "authentication required")
        self.app.dependency_overrides[current_principal] = unauthenticated
        with patch("services.agents_v2.memory.get_prefs") as get:
            self.assertEqual(self.client.get(self.path).status_code, 401)
            get.assert_not_called()
