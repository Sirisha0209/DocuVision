import json
import sqlite3
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pymupdf
from PIL import Image

from app import create_app
from database import PostgresCursor, get_db_connection, initialize_database
from services.ai_service import answer_document_question, index_document_text
from services.document_processing import OCRUnavailableError
from services.document_storage import open_upload


class LocalDatabaseIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        database_path = Path(self.temp_dir.name) / "docuvision.sqlite3"
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "WTF_CSRF_ENABLED": False,
                "DATABASE_PATH": str(database_path),
                "GEMINI_API_KEY": None,
            }
        )
        self.app.config["UPLOAD_FOLDER"] = str(Path(self.temp_dir.name) / "uploads")
        initialize_database(self.app)
        self.client = self.app.test_client()

    def test_local_database_supports_account_documents_dashboard_and_reminders(self):
        response = self.client.post(
            "/register",
            data={
                "full_name": "Ari Example",
                "email": "ari@example.com",
                "password": "long-enough-password",
                "confirm_password": "long-enough-password",
            },
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.post(
            "/documents/new",
            data={
                "original_filename": "Passport renewal",
                "category": "Identity Documents",
                "expiry_date": "2030-01-15",
            },
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Passport renewal", response.data)

        response = self.client.get("/reminders/")
        self.assertEqual(response.status_code, 200)

        response = self.client.get("/documents?q=passport")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Passport renewal", response.data)

        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE documents SET extracted_text = ?, processing_status = 'processed' WHERE id = ?",
                    ("Passport text", 1),
                )
            connection.commit()

        response = self.client.get("/documents/1")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Gemini is not configured", response.data)
        self.assertNotIn(b"Analyze with AI", response.data)

        response = self.client.get("/assistant/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="document_id"', response.data)
        self.assertIn(b'<label for="assistant-document">Choose a document</label>', response.data)
        self.assertIn(b'value="1" >Passport renewal', response.data)

        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) AS count FROM reminders")
                reminder_count = cursor.fetchone()["count"]
                cursor.execute("SELECT expiry_date FROM documents")
                expiry_date = cursor.fetchone()["expiry_date"]

        self.assertEqual(reminder_count, 4)
        self.assertEqual(expiry_date.isoformat(), "2030-01-15")

    def test_application_startup_creates_local_database_and_categories(self):
        database_path = Path(self.temp_dir.name) / "startup.sqlite3"
        app = create_app(
            {
                "SECRET_KEY": "test-key-not-for-production",
                "DATABASE_PATH": str(database_path),
            }
        )

        self.assertTrue(database_path.exists())
        with app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) AS count FROM categories")
                category_count = cursor.fetchone()["count"]
        self.assertEqual(category_count, 7)

    def test_scanned_document_uses_existing_upload_processing_and_storage(self):
        response = self.client.post(
            "/register",
            data={
                "full_name": "Ari Example",
                "email": "ari@example.com",
                "password": "long-enough-password",
                "confirm_password": "long-enough-password",
            },
        )
        self.assertEqual(response.status_code, 302)

        response = self.client.get("/documents/scan")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Back camera", response.data)
        self.assertIn(b"Front camera", response.data)

        image = Image.new("RGB", (240, 320), "white")
        image_bytes = BytesIO()
        image.save(image_bytes, format="JPEG")
        image_bytes.seek(0)
        with patch("routes.documents.extract_text", return_value="Scanned passport text"):
            response = self.client.post(
                "/documents/scan",
                data={
                    "original_filename": "Scanned passport",
                    "category": "Identity Documents",
                    "pages": (image_bytes, "page-1.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/documents", response.headers["Location"])
        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT d.id, d.storage_key, d.mime_type, d.extracted_text,
                           d.processing_status, c.name AS category
                    FROM documents AS d
                    JOIN categories AS c ON c.id = d.category_id
                    WHERE d.original_filename = ?
                    """,
                    ("Scanned passport",),
                )
                document = cursor.fetchone()
        self.assertEqual(document["category"], "Identity Documents")
        self.assertEqual(document["mime_type"], "application/pdf")
        self.assertEqual(document["extracted_text"], "Scanned passport text")
        self.assertEqual(document["processing_status"], "processed")
        response = self.client.get(f"/documents/{document['id']}/download")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Scanned_passport.pdf", response.headers["Content-Disposition"])
        response.close()
        response = self.client.get("/documents?category=Identity%20Documents")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Scanned passport", response.data)
        response = self.client.get("/assistant/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Scanned passport", response.data)
        with self.app.app_context(), open_upload(document["storage_key"]) as stored_file:
            pdf = pymupdf.open(stream=stored_file.read(), filetype="pdf")
            try:
                self.assertEqual(pdf.page_count, 1)
            finally:
                pdf.close()

    def test_scanned_pdf_is_saved_without_ocr_and_can_be_reprocessed(self):
        response = self.client.post(
            "/register",
            data={
                "full_name": "Ari Example",
                "email": "ocr-retry@example.com",
                "password": "long-enough-password",
                "confirm_password": "long-enough-password",
            },
        )
        self.assertEqual(response.status_code, 302)

        image = Image.new("RGB", (240, 320), "white")
        image_bytes = BytesIO()
        image.save(image_bytes, format="JPEG")
        image_bytes.seek(0)
        with patch(
            "routes.documents.extract_text",
            side_effect=OCRUnavailableError("Tesseract is unavailable."),
        ):
            response = self.client.post(
                "/documents/scan",
                data={
                    "original_filename": "Scanned fallback",
                    "category": "Medical Documents",
                    "pages": (image_bytes, "page-1.jpg"),
                },
                content_type="multipart/form-data",
            )

        self.assertEqual(response.status_code, 302)
        response = self.client.get(response.headers["Location"])
        self.assertIn(b"Scanned PDF saved under its selected category", response.data)
        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, storage_key, processing_status
                    FROM documents WHERE original_filename = ?
                    """,
                    ("Scanned fallback",),
                )
                document = cursor.fetchone()
        self.assertEqual(document["processing_status"], "no_text_found")
        with self.app.app_context(), open_upload(document["storage_key"]) as stored_file:
            self.assertTrue(stored_file.read().startswith(b"%PDF-"))

        with patch("routes.documents.extract_text", return_value="Recovered OCR text"):
            response = self.client.post(f"/documents/{document['id']}/extract-text")
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/assistant/")
        self.assertIn(b"Scanned fallback", response.data)

    def test_local_database_stores_and_retrieves_ai_embeddings(self):
        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)",
                    ("Ari Example", "ari@example.com", "test-hash"),
                )
                user_id = cursor.lastrowid
                cursor.execute(
                    "SELECT id FROM categories WHERE name = ?",
                    ("Identity Documents",),
                )
                category_id = cursor.fetchone()["id"]
                cursor.execute(
                    """
                    INSERT INTO documents (user_id, category_id, original_filename, extracted_text)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, category_id, "passport.pdf", "Passport expiry details"),
                )
                document_id = cursor.lastrowid
                cursor.execute(
                    """
                    INSERT INTO documents (user_id, category_id, original_filename, extracted_text)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, category_id, "other.pdf", "Other unrelated details"),
                )
                other_document_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO chat_sessions (user_id) VALUES (?)",
                    (user_id,),
                )
                chat_id = cursor.lastrowid
            connection.commit()

        embedding = [1.0] + [0.0] * 1535
        with self.app.app_context(), patch(
            "services.ai_service._create_embeddings",
            return_value=[embedding],
        ):
            index_document_text(user_id, document_id, "Passport expiry details")
            index_document_text(user_id, other_document_id, "Other unrelated details")

        ai_client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                message=SimpleNamespace(content="The passport details are available.")
                            )
                        ]
                    )
                )
            )
        )
        self.app.config["GEMINI_CHAT_MODEL"] = "test-model"
        with self.app.app_context(), patch(
            "services.ai_service._client",
            return_value=ai_client,
        ), patch("services.ai_service._embedding_client"), patch(
            "services.ai_service._create_embeddings",
            return_value=[embedding],
        ):
            result = answer_document_question(
                user_id,
                "When does the passport expire?",
                document_id,
                chat_id,
            )

        self.assertEqual(result["sources"], [{"id": document_id, "name": "passport.pdf"}])
        self.assertEqual(result["answer"], "The passport details are available.")
        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT source_document_ids FROM chat_history")
                saved_sources = json.loads(cursor.fetchone()["source_document_ids"])
                cursor.execute(
                    "SELECT document_id, title FROM chat_sessions WHERE id = ?",
                    (chat_id,),
                )
                saved_chat = cursor.fetchone()
        self.assertEqual(saved_sources, [document_id])
        self.assertEqual(saved_chat["document_id"], document_id)
        self.assertEqual(saved_chat["title"], "When does the passport expire?")

        with self.client.session_transaction() as session:
            session["user_id"] = user_id
        response = self.client.post("/assistant/new")
        self.assertEqual(response.status_code, 302)
        history_response = self.client.get("/assistant/history")
        self.assertEqual(history_response.status_code, 200)
        self.assertIn(b"When does the passport expire?", history_response.data)
        self.assertIn(b"passport.pdf", history_response.data)

        response = self.client.get(f"/assistant/chat/{chat_id}")
        self.assertEqual(response.status_code, 302)
        response = self.client.get("/assistant/")
        self.assertIn(b"The passport details are available.", response.data)

    def test_startup_migrates_legacy_chat_messages_into_a_session(self):
        database_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        connection = sqlite3.connect(database_path)
        connection.executescript(
            """
            CREATE TABLE users (
              id INTEGER PRIMARY KEY,
              full_name TEXT NOT NULL,
              email TEXT NOT NULL UNIQUE,
              password_hash TEXT NOT NULL
            );
            INSERT INTO users VALUES (1, 'Ari Example', 'ari@example.com', 'test-hash');
            CREATE TABLE chat_history (
              id INTEGER PRIMARY KEY,
              user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
              question TEXT NOT NULL,
              answer TEXT NOT NULL,
              source_document_ids TEXT NOT NULL DEFAULT '[]',
              created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO chat_history (user_id, question, answer)
            VALUES (1, 'First old question', 'First old answer'),
                   (1, 'Second old question', 'Second old answer');
            """
        )
        connection.commit()
        connection.close()

        app = create_app(
            {
                "SECRET_KEY": "test-key-not-for-production",
                "DATABASE_PATH": str(database_path),
            }
        )
        initialize_database(app)

        with app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id, title FROM chat_sessions WHERE user_id = ?", (1,))
                chat = cursor.fetchone()
                cursor.execute(
                    "SELECT COUNT(*) AS count, COUNT(DISTINCT session_id) AS sessions FROM chat_history"
                )
                migrated_rows = cursor.fetchone()
        self.assertEqual(chat["title"], "First old question")
        self.assertEqual(migrated_rows["count"], 2)
        self.assertEqual(migrated_rows["sessions"], 1)


class PostgresCursorCompatibilityTests(unittest.TestCase):
    def test_sqlite_style_placeholders_are_translated_for_postgres(self):
        class Cursor:
            def execute(self, query, params):
                self.query = query
                self.params = params

        raw_cursor = Cursor()
        PostgresCursor(raw_cursor).execute(
            "SELECT id FROM users WHERE email = ? AND id = ?",
            ("ari@example.com", 3),
        )

        self.assertEqual(
            raw_cursor.query,
            "SELECT id FROM users WHERE email = %s AND id = %s",
        )
        self.assertEqual(raw_cursor.params, ("ari@example.com", 3))


if __name__ == "__main__":
    unittest.main()
