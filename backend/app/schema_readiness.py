"""Reject an unreviewed database revision without running Alembic env.py."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

from app.core.db import engine

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def code_heads() -> set[str]:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "app" / "alembic"))
    heads = set(ScriptDirectory.from_config(config).get_heads())
    if len(heads) != 1:
        raise RuntimeError("Expected exactly one reviewed Alembic head")
    return heads


def database_heads(db_engine: Engine) -> set[str]:
    with db_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL search_path TO pg_catalog")
            return {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT version_num FROM public.alembic_version"
                )
            }
        finally:
            transaction.rollback()


def runtime_role_boundary_ready(db_engine: Engine) -> bool:
    """Check the hosted role's non-administrative boundary without changing grants."""
    with db_engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL search_path TO pg_catalog")
            result = connection.exec_driver_sql(
                """
                SELECT current_user = session_user
                    AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
                             OR r.rolreplication OR r.rolbypassrls)
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_auth_members m
                        WHERE m.member = r.oid
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_database d
                        WHERE d.datname = current_database() AND d.datdba = r.oid
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_namespace n
                        WHERE n.nspname = 'public' AND n.nspowner = r.oid
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_class c
                        JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
                        WHERE n.nspname = 'public' AND c.relowner = r.oid
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_proc p
                        JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
                        WHERE n.nspname = 'public' AND p.proowner = r.oid
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM pg_catalog.pg_type t
                        JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace
                        WHERE n.nspname = 'public' AND t.typowner = r.oid
                    )
                    AND NOT pg_catalog.has_database_privilege(
                        r.oid, current_database(), 'CREATE'
                    )
                    AND NOT pg_catalog.has_schema_privilege(r.oid, 'public', 'CREATE')
                    AND pg_catalog.has_schema_privilege(r.oid, 'public', 'USAGE')
                FROM pg_catalog.pg_roles r
                WHERE r.rolname = current_user
                """
            ).scalar_one_or_none()
            return result is True
        finally:
            transaction.rollback()


def require_schema_ready(db_engine: Engine = engine) -> None:
    expected = code_heads()
    actual = database_heads(db_engine)
    if actual != expected:
        raise RuntimeError(
            "Database revision does not match the reviewed code head; "
            "complete the separately approved migration before starting services"
        )
    from app.core.config import settings

    if settings.ENVIRONMENT != "local" and not runtime_role_boundary_ready(db_engine):
        raise RuntimeError(
            "Hosted runtime database role exceeds the reviewed non-admin boundary; "
            "complete the separate grant and ownership review before starting services"
        )


if __name__ == "__main__":
    require_schema_ready()
