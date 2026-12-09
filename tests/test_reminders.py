import unittest
from datetime import date, timedelta
from pathlib import Path
import tempfile

from app import create_app
from database import get_db_connection, initialize_database
from services.reminder_service import schedule_document_reminders


class RecordingCursor:
    def __init__(self):
        self.statements = []
        self.batches = []

    def execute(self, statement, values=None):
        self.statements.append((statement, values))

    def executemany(self, statement, values):
        self.batches.append((statement, list(values)))


class ReminderSchedulingTests(unittest.TestCase):
    def test_schedules_due_dates_at_30_7_1_and_0_days(self):
        cursor = RecordingCursor()
        expiry_date = date.today() + timedelta(days=60)

        schedule_document_reminders(cursor, 17, 42, expiry_date)

        self.assertEqual(len(cursor.batches[0][1]), 4)
        self.assertEqual(
            [row[3] for row in cursor.batches[0][1]],
            ["30_days", "7_days", "1_day", "expiry_day"],
        )
        self.assertTrue(all(row[:2] == (42, 17) for row in cursor.batches[0][1]))

    def test_schedules_one_immediate_reminder_for_expired_document(self):
        cursor = RecordingCursor()

        schedule_document_reminders(cursor, 17, 42, date.today() - timedelta(days=2))

        self.assertEqual(cursor.batches[0][1], [(42, 17, date.today(), "expired")])

    def test_clears_old_schedules_when_expiry_is_removed(self):
        cursor = RecordingCursor()

        schedule_document_reminders(cursor, 17, 42, None)

        self.assertIn("DELETE FROM reminders", cursor.statements[0][0])
        self.assertEqual(cursor.statements[0][1], (42, 17))
        self.assertEqual(cursor.batches, [])


class ReminderNotificationRouteTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-key-not-for-production",
                "WTF_CSRF_ENABLED": False,
                "DATABASE_PATH": str(Path(self.temp_dir.name) / "notifications.sqlite3"),
            }
        )
        initialize_database(self.app)
        self.client = self.app.test_client()

    def test_expiry_notifications_are_deduplicated_and_user_scoped(self):
        with self.app.app_context(), get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM categories WHERE name = ?",
                    ("Identity Documents",),
                )
                category_id = cursor.fetchone()["id"]
                user_ids = []
                for name, email, filename in (
                    ("Ari Example", "ari@example.com", "passport.pdf"),
                    ("Other User", "other@example.com", "other.pdf"),
                ):
                    cursor.execute(
                        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?)",
                        (name, email, "test-hash"),
                    )
                    user_id = cursor.lastrowid
                    user_ids.append(user_id)
                    cursor.execute(
                        """
                        INSERT INTO documents (user_id, category_id, original_filename, expiry_date)
                        VALUES (?, ?, ?, ?)
                        """,
                        (user_id, category_id, filename, date.today() + timedelta(days=7)),
                    )
            connection.commit()

        with self.client.session_transaction() as session:
            session["user_id"] = user_ids[0]
        response = self.client.get("/reminders/notifications")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["count"], 1)
        self.assertEqual(len(payload["notifications"]), 1)
        self.assertEqual(payload["notifications"][0]["name"], "passport.pdf")
        self.assertEqual(payload["notifications"][0]["days_until"], 7)
        self.assertEqual(payload["notifications"][0]["url"], "/documents/1")


if __name__ == "__main__":
    unittest.main()
