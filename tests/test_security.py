import sqlite3
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from werkzeug.security import check_password_hash, generate_password_hash

from app import create_app


class FakeCursor:
    def __init__(self, response=None, responses=None):
        self.response = response
        self.responses = list(responses or [])
        self.statements = []
        self.batch_statements = []
        self.rowcount = 1
        self.lastrowid = 42

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, statement, values=None):
        self.statements.append((statement, values))

    def executemany(self, statement, values):
        self.batch_statements.append((statement, list(values)))

    def fetchone(self):
        if self.responses:
            return self.responses.pop(0)
        return self.response

    def fetchall(self):
        return []


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self):
        return self.fake_cursor

    def commit(self):
        self.committed = True


class SecurityRouteTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "WTF_CSRF_ENABLED": False,
            }
        )
        self.client = self.app.test_client()

    def test_registration_hashes_password_before_storage(self):
        cursor = FakeCursor(responses=[None, {"id": 41}])
        cursor.lastrowid = 41
        connection = FakeConnection(cursor)
        with patch("routes.auth.get_db_connection", return_value=connection):
            response = self.client.post(
                "/register",
                data={
                    "full_name": "Ari Example",
                    "email": "ARI@example.com",
                    "password": "long-enough-password",
                    "confirm_password": "long-enough-password",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/dashboard", response.headers["Location"])
        insert_statement, values = cursor.statements[-1]
        self.assertIn("INSERT INTO users", insert_statement)
        self.assertEqual(values[1], "ari@example.com")
        self.assertNotEqual(values[2], "long-enough-password")
        self.assertTrue(check_password_hash(values[2], "long-enough-password"))
        self.assertTrue(connection.committed)

    def test_login_rejects_external_redirect_target(self):
        cursor = FakeCursor(
            {
                "id": 8,
                "password_hash": generate_password_hash("long-enough-password"),
            }
        )
        with patch("routes.auth.get_db_connection", return_value=FakeConnection(cursor)):
            response = self.client.post(
                "/login",
                data={
                    "email": "member@example.com",
                    "password": "long-enough-password",
                    "next": "https://attacker.example/",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/dashboard"))

    def test_private_routes_redirect_when_signed_out(self):
        response = self.client.get("/documents")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_dashboard_uses_live_empty_state_without_seed_data(self):
        cursor = FakeCursor(
            {
                "total_documents": 0,
                "processed_documents": 0,
                "category_count": 0,
                "expiring_soon": 0,
            }
        )
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.dashboard.get_db_connection", return_value=FakeConnection(cursor)):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.get("/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Your document shelf is ready.", response.data)
        self.assertIn(b"0", response.data)

    def test_new_document_record_is_owned_by_current_user(self):
        cursor = FakeCursor(responses=[{"id": 3}, {"id": 42}])
        connection = FakeConnection(cursor)
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.documents.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.post(
                    "/documents/new",
                    data={
                        "original_filename": "Passport renewal",
                        "category": "Identity Documents",
                        "expiry_date": "2030-01-15",
                    },
                )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/documents", response.headers["Location"])
        statement, values = next(
            item for item in cursor.statements if "INSERT INTO documents" in item[0]
        )
        self.assertIn("INSERT INTO documents", statement)
        self.assertEqual(values[0], 17)
        self.assertEqual(values[3], "Passport renewal")
        self.assertTrue(connection.committed)

    def test_document_ai_analysis_is_saved_for_its_owner(self):
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        document = {"id": 42, "extracted_text": "Document text"}
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.documents._document_or_404", return_value=document):
                with patch(
                    "routes.documents.generate_document_metadata",
                    return_value={"summary": "Summary", "document_type": "Certificate", "key_dates": []},
                ):
                    with patch("routes.documents.get_db_connection", return_value=connection):
                        with self.client.session_transaction() as session:
                            session["user_id"] = 17
                        response = self.client.post("/documents/42/analyze")

        self.assertEqual(response.status_code, 302)
        statement, values = cursor.statements[0]
        self.assertIn("ai_metadata = ?", statement)
        self.assertIn("user_id = ?", statement)
        self.assertEqual(values[1:], (42, 17))
        self.assertTrue(connection.committed)

    def test_reminder_dismissal_is_scoped_to_current_user(self):
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.reminders.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.post("/reminders/9/dismiss")

        self.assertEqual(response.status_code, 302)
        statement, values = cursor.statements[0]
        self.assertIn("user_id = ?", statement)
        self.assertEqual(values, (9, 17))
        self.assertTrue(connection.committed)

    def test_assistant_page_loads_only_authenticated_history(self):
        self.app.config["GEMINI_API_KEY"] = None
        cursor = FakeCursor(response={"id": 7, "title": "New chat", "document_id": None})
        connection = FakeConnection(cursor)
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                    session["assistant_chat_id"] = 7
                response = self.client.get("/assistant/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Document assistant", response.data)
        self.assertIn(b"Gemini AI is not configured", response.data)
        self.assertIn(b"Text + voice", response.data)
        self.assertIn(b"Speak question", response.data)
        self.assertIn(b">End chat</button>", response.data)
        self.assertIn(b"Find the details that matter.", response.data)
        self.assertIn(b'href="/documents/new"', response.data)
        statement, values = next(
            item for item in cursor.statements if "FROM chat_history" in item[0]
        )
        self.assertIn("user_id = ? AND session_id = ?", statement)
        self.assertEqual(values, (17, 7))

    def test_assistant_questions_use_current_user_and_return_source_links(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        cursor = FakeCursor(
            responses=[
                {"id": 7, "document_id": None},
                {"id": 42},
            ]
        )
        connection = FakeConnection(cursor)
        result = {
            "answer": "Your passport expires in 2030.",
            "sources": [{"id": 42, "name": "passport.pdf"}],
        }
        with patch("app.get_user_by_id", return_value=user):
            with patch(
                "routes.assistant.answer_document_question",
                return_value=result,
            ) as answer_question:
                with patch("routes.assistant.get_db_connection", return_value=connection):
                    with self.client.session_transaction() as session:
                        session["user_id"] = 17
                        session["assistant_chat_id"] = 7
                    response = self.client.post(
                        "/assistant/ask",
                        data={
                            "question": "When does my passport expire?",
                            "document_id": "42",
                        },
                    )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            answer_question.call_args.args,
            (17, "When does my passport expire?", 42, 7),
        )
        self.assertEqual(
            response.get_json()["sources"][0]["url"],
            "/documents/42",
        )

    def test_assistant_rejects_a_document_not_available_to_the_user(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        connection = FakeConnection(
            FakeCursor(responses=[{"id": 7, "document_id": None}, None])
        )
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=connection):
                with patch("routes.assistant.answer_document_question") as answer_question:
                    with self.client.session_transaction() as session:
                        session["user_id"] = 17
                        session["assistant_chat_id"] = 7
                    response = self.client.post(
                        "/assistant/ask",
                        data={"question": "What is in this file?", "document_id": "42"},
                    )

        self.assertEqual(response.status_code, 404)
        answer_question.assert_not_called()

    def test_assistant_rejects_switching_documents_inside_a_chat(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        cursor = FakeCursor(
            responses=[
                {"id": 7, "document_id": 9},
                {"id": 42},
            ]
        )
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=FakeConnection(cursor)):
                with patch("routes.assistant.answer_document_question") as answer_question:
                    with self.client.session_transaction() as session:
                        session["user_id"] = 17
                        session["assistant_chat_id"] = 7
                    response = self.client.post(
                        "/assistant/ask",
                        data={"question": "What is in this file?", "document_id": "42"},
                    )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Start a new chat", response.get_json()["error"])
        answer_question.assert_not_called()

    def test_assistant_chat_cannot_be_opened_by_another_user(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        cursor = FakeCursor(response=None)
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=FakeConnection(cursor)):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.get("/assistant/chat/99")

        self.assertEqual(response.status_code, 404)
        statement, values = cursor.statements[0]
        self.assertIn("id = ? AND user_id = ?", statement)
        self.assertEqual(values, (99, 17))

    def test_assistant_reports_missing_ai_configuration(self):
        self.app.config["GEMINI_API_KEY"] = None
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        connection = FakeConnection(
            FakeCursor(
                responses=[
                    {"id": 7, "document_id": None},
                    {"id": 42},
                ]
            )
        )
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                    session["assistant_chat_id"] = 7
                response = self.client.post(
                    "/assistant/ask",
                    data={
                        "question": "What is in my archive?",
                        "document_id": "42",
                    },
                )

        self.assertEqual(response.status_code, 503)
        self.assertIn("GEMINI_API_KEY", response.get_json()["error"])

    def test_new_chat_creates_a_user_owned_session(self):
        cursor = FakeCursor({"id": 42})
        connection = FakeConnection(cursor)
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                    session["assistant_chat_id"] = 6
                response = self.client.post("/assistant/new")

        self.assertEqual(response.status_code, 302)
        self.assertIn("/assistant/", response.headers["Location"])
        self.assertIn("INSERT INTO chat_sessions", cursor.statements[0][0])
        self.assertEqual(cursor.statements[0][1], (17,))
        self.assertTrue(connection.committed)
        with self.client.session_transaction() as session:
            self.assertEqual(session["assistant_chat_id"], 42)

    def test_assistant_history_is_authenticated_and_lists_saved_chats(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        cursor = FakeCursor()
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.assistant.get_db_connection", return_value=FakeConnection(cursor)):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.get("/assistant/history")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Assistant history", response.data)
        statement, values = cursor.statements[0]
        self.assertIn("WHERE s.user_id = ?", statement)
        self.assertIn(
            "GROUP BY s.id, s.title, s.created_at, s.updated_at, d.original_filename",
            statement,
        )
        self.assertEqual(values, (17,))

    def test_settings_page_renders_profile_dashboard_and_editable_name(self):
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with self.client.session_transaction() as session:
                session["user_id"] = 17
            response = self.client.get("/settings")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"class=\"workspace-page profile-page\"", response.data)
        self.assertIn(b"Profile identity", response.data)
        self.assertIn(b"Identification bio-data", response.data)
        self.assertIn(b'name="full_name"', response.data)
        self.assertIn(b"settings.css", response.data)
        self.assertIn(b'data-notification-toggle', response.data)
        self.assertIn(b'role="dialog"', response.data)
        self.assertIn(b'data-notification-backdrop', response.data)
        self.assertIn(b'data-notification-nearest', response.data)
        self.assertIn(b">Notifications</a>", response.data)
        self.assertNotIn(b"Password help", response.data)

    def test_reminder_page_displays_owner_scoped_reminders(self):
        cursor = FakeCursor()
        connection = FakeConnection(cursor)
        user = {"id": 17, "full_name": "Ari Example", "email": "ari@example.com"}
        with patch("app.get_user_by_id", return_value=user):
            with patch("routes.reminders.get_db_connection", return_value=connection):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.get("/reminders/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"No upcoming expiry reminders", response.data)
        select_statement, values = cursor.statements[-1]
        self.assertIn("r.user_id = ?", select_statement)
        self.assertEqual(values, (17, date.today() + timedelta(days=30)))

    def test_document_detail_is_scoped_to_logged_in_user(self):
        cursor = FakeCursor(response=None)
        with patch("app.get_user_by_id", return_value={"id": 17, "full_name": "Ari", "email": "ari@example.com"}):
            with patch("routes.documents.get_db_connection", return_value=FakeConnection(cursor)):
                with self.client.session_transaction() as session:
                    session["user_id"] = 17
                response = self.client.get("/documents/999")

        self.assertEqual(response.status_code, 404)
        statement, values = cursor.statements[0]
        self.assertIn("user_id = ?", statement)
        self.assertEqual(values, (999, 17))

    def test_csrf_protects_post_routes(self):
        csrf_app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "WTF_CSRF_ENABLED": True,
            }
        )
        response = csrf_app.test_client().post("/logout")

        self.assertEqual(response.status_code, 400)

    def test_sqlite_connection_failure_explains_setup(self):
        error = sqlite3.OperationalError("database is locked")
        with patch("routes.auth.get_db_connection", side_effect=error):
            response = self.client.post(
                "/login",
                data={"email": "member@example.com", "password": "long-enough-password"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn(b"DATABASE_PATH", response.data)
        self.assertIn(b"Sign up", response.data)


if __name__ == "__main__":
    unittest.main()
