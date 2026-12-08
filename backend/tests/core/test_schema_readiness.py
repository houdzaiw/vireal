import threading

import pytest
from fastapi.testclient import TestClient

from app import schema_readiness
from app.core.config import settings
from app.core.db import engine
from app.main import app
from app.workers import video_tasks


def schema_mismatch():
    raise RuntimeError("schema mismatch")


@pytest.mark.usefixtures("db")
def test_schema_gate_reads_local_postgres_without_changing_revision(monkeypatch):
    before = schema_readiness.database_heads(engine)
    assert before == schema_readiness.code_heads()
    schema_readiness.require_schema_ready(engine)

    monkeypatch.setattr(schema_readiness, "code_heads", lambda: {"unreviewed-head"})
    with pytest.raises(RuntimeError, match="separately approved migration"):
        schema_readiness.require_schema_ready(engine)
    assert schema_readiness.database_heads(engine) == before


def test_hosted_api_refuses_to_start_on_unreviewed_schema(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr("app.main.require_schema_ready", schema_mismatch)
    with pytest.raises(RuntimeError, match="schema mismatch"), TestClient(app):
        pass


def test_hosted_worker_refuses_to_start_on_unreviewed_schema(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(video_tasks, "require_schema_ready", schema_mismatch)
    with pytest.raises(RuntimeError, match="schema mismatch"):
        video_tasks.run_worker(stop=threading.Event())
