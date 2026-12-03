"""Smoke test for AC-001.3: read-only list through the base URL (runs in every environment)."""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.smoke
def test_smoke_list_tasks(smoke_base_url: str) -> None:  # AC-001.3
    response = httpx.get(smoke_base_url + "/tasks", timeout=10)
    assert response.status_code == 200
    assert isinstance(response.json(), list)
