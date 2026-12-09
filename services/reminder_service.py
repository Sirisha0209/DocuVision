from datetime import date, timedelta


_REMINDER_OFFSETS = (
    ("30_days", 30),
    ("7_days", 7),
    ("1_day", 1),
    ("expiry_day", 0),
)


def schedule_document_reminders(cursor, user_id, document_id, expiry_date):
    cursor.execute(
        "DELETE FROM reminders WHERE document_id = ? AND user_id = ?",
        (document_id, user_id),
    )
    if expiry_date is None:
        return

    today = date.today()
    if expiry_date < today:
        schedules = [(document_id, user_id, today, "expired")]
    else:
        schedules = [
            (document_id, user_id, expiry_date - timedelta(days=offset), reminder_type)
            for reminder_type, offset in _REMINDER_OFFSETS
            if expiry_date - timedelta(days=offset) >= today
        ]
    cursor.executemany(
        """
        INSERT INTO reminders (document_id, user_id, reminder_date, reminder_type)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (document_id, reminder_date, reminder_type) DO NOTHING
        """,
        schedules,
    )


def create_missing_reminders(user_id, connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT d.id, d.expiry_date
            FROM documents AS d
            WHERE d.user_id = ?
              AND d.expiry_date IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM reminders AS r
                  WHERE r.document_id = d.id AND r.user_id = d.user_id
              )
            """,
            (user_id,),
        )
        documents = cursor.fetchall()
        for document in documents:
            schedule_document_reminders(
                cursor,
                user_id,
                document["id"],
                document["expiry_date"],
            )


def get_upcoming_reminders(user_id, connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT r.id, r.reminder_date, r.reminder_type, r.snoozed_until,
                   d.id AS document_id, d.original_filename, d.expiry_date
            FROM reminders AS r
            JOIN documents AS d ON d.id = r.document_id AND d.user_id = r.user_id
            WHERE r.user_id = ?
              AND r.status = 'pending'
              AND COALESCE(r.snoozed_until, r.reminder_date) <= ?
            ORDER BY COALESCE(r.snoozed_until, r.reminder_date), d.original_filename
            """,
            (user_id, date.today() + timedelta(days=30)),
        )
        return cursor.fetchall()
