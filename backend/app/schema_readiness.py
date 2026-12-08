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
            return {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT version_num FROM alembic_version"
                )
            }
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


if __name__ == "__main__":
    require_schema_ready()
