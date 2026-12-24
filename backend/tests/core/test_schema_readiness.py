import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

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


@pytest.mark.usefixtures("db")
def test_hosted_role_boundary_and_public_revision_resist_search_path(monkeypatch):
    role = f"vireal_runtime_{uuid.uuid4().hex[:12]}"
    role_password = uuid.uuid4().hex
    with engine.begin() as connection:
        database = connection.exec_driver_sql("SELECT current_database()").scalar_one()
        quoted_database = connection.dialect.identifier_preparer.quote(database)
        connection.exec_driver_sql(
            f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{role_password}'"
        )
        connection.exec_driver_sql(
            f'GRANT CONNECT ON DATABASE {quoted_database} TO "{role}"'
        )
        connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA public TO "{role}"')
        connection.exec_driver_sql(
            f'GRANT SELECT ON public.alembic_version TO "{role}"'
        )
    role_url = make_url(str(settings.DATABASE_URL)).set(
        username=role, password=role_password
    )
    role_engine = create_engine(role_url, pool_size=1, max_overflow=0)
    try:
        monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
        assert not schema_readiness.runtime_role_boundary_ready(engine)
        assert schema_readiness.runtime_role_boundary_ready(role_engine)
        with role_engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TEMP TABLE alembic_version (version_num text)"
            )
            connection.exec_driver_sql(
                "INSERT INTO alembic_version VALUES ('spoofed-revision')"
            )
        assert (
            schema_readiness.database_heads(role_engine)
            == schema_readiness.code_heads()
        )
        schema_readiness.require_schema_ready(role_engine)

        with engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT CREATE ON SCHEMA public TO "{role}"')
        with pytest.raises(RuntimeError, match="non-admin boundary"):
            schema_readiness.require_schema_ready(role_engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(f'REVOKE CREATE ON SCHEMA public FROM "{role}"')
            connection.exec_driver_sql(
                f"CREATE TABLE public.runtime_boundary_{role} (id integer)"
            )
            connection.exec_driver_sql(
                f'ALTER TABLE public.runtime_boundary_{role} OWNER TO "{role}"'
            )
        with pytest.raises(RuntimeError, match="non-admin boundary"):
            schema_readiness.require_schema_ready(role_engine)
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP TABLE public.runtime_boundary_{role}")
            connection.exec_driver_sql(f'GRANT pg_read_all_data TO "{role}"')
        with pytest.raises(RuntimeError, match="non-admin boundary"):
            schema_readiness.require_schema_ready(role_engine)
    finally:
        role_engine.dispose()
        with engine.begin() as connection:
            connection.exec_driver_sql(f'DROP OWNED BY "{role}"')
            connection.exec_driver_sql(f'DROP ROLE "{role}"')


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
