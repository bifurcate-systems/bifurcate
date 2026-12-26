import pytest


@pytest.fixture
def write_credentials(monkeypatch):
    monkeypatch.setenv("BIFURCATE_WRITE_TOKEN", "local-test-token")
