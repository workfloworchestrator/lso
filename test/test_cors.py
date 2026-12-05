from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from lso.app import create_app
from lso.config import settings

ORCHESTRATOR_ORIGIN = "https://orchestrator.example.com"
OTHER_ORIGIN = "https://elsewhere.example.com"


@contextmanager
def cors_origins(origins: list[str]) -> Iterator[TestClient]:
    original = settings.CORS_ALLOW_ORIGINS
    settings.CORS_ALLOW_ORIGINS = origins
    try:
        yield TestClient(create_app())
    finally:
        settings.CORS_ALLOW_ORIGINS = original


@pytest.mark.parametrize(
    ("allowed", "origin", "expected_allow_origin"),
    [
        pytest.param(["*"], OTHER_ORIGIN, "*", id="default-any-origin"),
        pytest.param([ORCHESTRATOR_ORIGIN], ORCHESTRATOR_ORIGIN, ORCHESTRATOR_ORIGIN, id="listed-origin"),
        pytest.param([ORCHESTRATOR_ORIGIN], OTHER_ORIGIN, None, id="unlisted-origin"),
    ],
)
@pytest.mark.parametrize("preflight", [True, False], ids=["preflight", "simple"])
def test_cors_never_allows_credentials(
    allowed: list[str], origin: str, expected_allow_origin: str | None, *, preflight: bool
) -> None:
    """Cross-origin requests are allowed from the configured origins only, and never carry credentials.

    Allowing credentials alongside any origin would make Starlette echo back whichever origin asked, letting any
    website read responses with the visitor's ambient credentials.
    """
    with cors_origins(allowed) as client:
        if preflight:
            rv = client.options("/api/version", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})
        else:
            rv = client.get("/api/version", headers={"Origin": origin})

    assert rv.headers.get("access-control-allow-origin") == expected_allow_origin
    assert "access-control-allow-credentials" not in rv.headers
