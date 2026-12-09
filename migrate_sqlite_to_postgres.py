import sqlite3
from pathlib import Path

from flask import Flask

from config import Config
from database import get_db_connection, initialize_database


TABLES = (
    "users",
    "documents",
    "document_chunks",
    "reminders",
    "chat_sessions",
    "chat_history",
)
APPLICATION_TABLES = TABLES


def migrate():
    app = Flask(__name__)
    app.config.from_object(Config)
    if not app.config.get("DATABASE_URL"):
        raise RuntimeError("Set DATABASE_URL in .env to the Neon pooled connection string.")
    if not app.config.get("DATABASE_URL_UNPOOLED"):
        raise RuntimeError(
            "Set DATABASE_URL_UNPOOLED in .env to the Neon direct connection string for migration."
        )

    source_path = Path(app.config["DATABASE_PATH"])
    if not source_path.is_file():
        raise FileNotFoundError(f"Local SQLite database not found: {source_path}")

    local_app = Flask(__name__)
    local_app.config.from_object(Config)
    local_app.config["DATABASE_URL"] = None
    local_app.config["DATABASE_URL_UNPOOLED"] = None
    initialize_database(local_app)
    initialize_database(app)
    source = sqlite3.connect(
        source_path,
        detect_types=sqlite3.PARSE_DECLTYPES,
    )
    source.row_factory = sqlite3.Row
    try:
        with app.app_context(), get_db_connection(direct=True) as target:
            with target.cursor() as cursor:
                for table in APPLICATION_TABLES:
                    cursor.execute(f"SELECT COUNT(*) AS count FROM {table}")
                    if cursor.fetchone()["count"]:
                        raise RuntimeError(
                            f"Neon table {table!r} is not empty; migration stopped without copying data."
                        )

                source_categories = source.execute(
                    "SELECT id, slug, name FROM categories ORDER BY id"
                ).fetchall()
                cursor.execute("SELECT id, slug, name FROM categories ORDER BY id")
                target_categories = cursor.fetchall()
                if [
                    (row["id"], row["slug"], row["name"]) for row in source_categories
                ] != [
                    (row["id"], row["slug"], row["name"]) for row in target_categories
                ]:
                    raise RuntimeError(
                        "SQLite and Neon categories differ; migration stopped to avoid mismatching document categories."
                    )

                for table in TABLES:
                    rows = source.execute(f"SELECT * FROM {table}").fetchall()
                    if not rows:
                        continue
                    columns = rows[0].keys()
                    column_names = ", ".join(columns)
                    placeholders = ", ".join("?" for _ in columns)
                    cursor.executemany(
                        f"INSERT INTO {table} ({column_names}) VALUES ({placeholders})",
                        [tuple(row) for row in rows],
                    )

                for table in ("users", "documents", "document_chunks", "reminders", "chat_sessions", "chat_history"):
                    cursor.execute(
                        f"""
                        SELECT setval(
                            pg_get_serial_sequence('{table}', 'id'),
                            COALESCE(MAX(id), 1),
                            COUNT(*) > 0
                        )
                        FROM {table}
                        """
                    )
            target.commit()
    finally:
        source.close()

    print("SQLite application data copied to Neon successfully.")


if __name__ == "__main__":
    migrate()
