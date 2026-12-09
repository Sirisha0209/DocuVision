import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from flask import current_app
import psycopg
from psycopg.rows import dict_row


DATABASE_ERRORS = (sqlite3.Error, psycopg.Error)
DATABASE_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)


sqlite3.register_converter("DATE", lambda value: date.fromisoformat(value.decode("utf-8")))
sqlite3.register_converter(
    "TIMESTAMP",
    lambda value: datetime.fromisoformat(value.decode("utf-8")),
)


class SQLiteCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self._cursor.close()

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class SQLiteConnection:
    def __init__(self, connection):
        self._connection = connection

    def cursor(self):
        return SQLiteCursor(self._connection.cursor())

    def __getattr__(self, name):
        return getattr(self._connection, name)


class PostgresCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self._cursor.close()

    def execute(self, query, params=None):
        query = query.replace("?", "%s")
        if params is None:
            return self._cursor.execute(query)
        return self._cursor.execute(query, params)

    def executemany(self, query, params):
        return self._cursor.executemany(query.replace("?", "%s"), params)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class PostgresConnection:
    def __init__(self, connection):
        self._connection = connection

    def cursor(self):
        return PostgresCursor(self._connection.cursor())

    def __getattr__(self, name):
        return getattr(self._connection, name)


@contextmanager
def get_db_connection(direct=False):
    database_url = current_app.config.get("DATABASE_URL")
    if database_url:
        if direct:
            database_url = current_app.config.get("DATABASE_URL_UNPOOLED")
            if not database_url:
                raise RuntimeError(
                    "Set DATABASE_URL_UNPOOLED to Neon's direct connection string for schema setup."
                )
        connection = psycopg.connect(database_url, row_factory=dict_row)
        try:
            yield PostgresConnection(connection)
        finally:
            connection.close()
        return

    database_path = Path(current_app.config["DATABASE_PATH"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        database_path,
        detect_types=sqlite3.PARSE_DECLTYPES,
        timeout=5,
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield SQLiteConnection(connection)
    finally:
        connection.close()


def initialize_database(app):
    is_postgres = bool(app.config.get("DATABASE_URL"))
    schema_name = "schema_postgres.sql" if is_postgres else "schema.sql"
    schema_path = Path(__file__).resolve().parent / schema_name
    with app.app_context(), get_db_connection(direct=True) as connection:
        with connection.cursor() as cursor:
            if is_postgres:
                for statement in schema_path.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        cursor.execute(statement)
                cursor.execute(
                    """
                    ALTER TABLE chat_history
                    ADD COLUMN IF NOT EXISTS session_id BIGINT
                    REFERENCES chat_sessions (id) ON DELETE CASCADE
                    """
                )
            else:
                cursor.executescript(schema_path.read_text(encoding="utf-8"))
                cursor.execute("PRAGMA table_info(chat_history)")
                history_columns = {row["name"] for row in cursor.fetchall()}
                if "session_id" not in history_columns:
                    cursor.execute(
                        """
                        ALTER TABLE chat_history
                        ADD COLUMN session_id INTEGER REFERENCES chat_sessions (id) ON DELETE CASCADE
                        """
                    )

            cursor.execute(
                """
                SELECT user_id, MIN(id) AS first_message_id
                FROM chat_history
                WHERE session_id IS NULL
                GROUP BY user_id
                """
            )
            legacy_chats = cursor.fetchall()
            for legacy_chat in legacy_chats:
                cursor.execute(
                    "SELECT question FROM chat_history WHERE id = ?",
                    (legacy_chat["first_message_id"],),
                )
                first_question = cursor.fetchone()["question"]
                cursor.execute(
                    "INSERT INTO chat_sessions (user_id, title) VALUES (?, ?) RETURNING id",
                    (legacy_chat["user_id"], first_question[:80] or "Previous chat"),
                )
                chat_id = cursor.fetchone()["id"]
                cursor.execute(
                    "UPDATE chat_history SET session_id = ? WHERE user_id = ? AND session_id IS NULL",
                    (chat_id, legacy_chat["user_id"]),
                )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS ix_chat_history_session_created
                ON chat_history (session_id, created_at, id)
                """
            )
        connection.commit()


def get_user_by_id(user_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, full_name, email FROM users WHERE id = ?",
                (user_id,),
            )
            return cursor.fetchone()
