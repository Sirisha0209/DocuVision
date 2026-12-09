from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, url_for

from database import get_db_connection
from security import login_required
from services.reminder_service import create_missing_reminders, get_upcoming_reminders


reminders_bp = Blueprint("reminders", __name__, url_prefix="/reminders")


@reminders_bp.get("/")
@login_required
def index():
    with get_db_connection() as connection:
        create_missing_reminders(g.current_user["id"], connection)
        reminders = get_upcoming_reminders(g.current_user["id"], connection)
        connection.commit()
    return render_template("reminders.html", reminders=reminders, today=date.today())


@reminders_bp.get("/notifications")
@login_required
def notifications():
    with get_db_connection() as connection:
        create_missing_reminders(g.current_user["id"], connection)
        reminders = get_upcoming_reminders(g.current_user["id"], connection)
        connection.commit()

    notifications_by_document = {}
    today = date.today()
    for reminder in reminders:
        document_id = reminder["document_id"]
        if document_id in notifications_by_document:
            continue
        expiry_date = reminder["expiry_date"]
        notifications_by_document[document_id] = {
            "document_id": document_id,
            "name": reminder["original_filename"],
            "expiry_date": expiry_date.isoformat(),
            "days_until": (expiry_date - today).days,
            "url": url_for("documents.detail", document_id=document_id),
        }

    notifications = sorted(
        notifications_by_document.values(),
        key=lambda item: item["expiry_date"],
    )
    return jsonify({"count": len(notifications), "notifications": notifications})


@reminders_bp.post("/<int:reminder_id>/dismiss")
@login_required
def dismiss(reminder_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE reminders
                SET status = 'dismissed', snoozed_until = NULL
                WHERE id = ? AND user_id = ? AND status = 'pending'
                """,
                (reminder_id, g.current_user["id"]),
            )
            updated = cursor.rowcount
        connection.commit()
    if not updated:
        abort(404)
    flash("Reminder dismissed.", "success")
    return redirect(url_for("reminders.index"))


@reminders_bp.post("/<int:reminder_id>/snooze")
@login_required
def snooze(reminder_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(snoozed_until, reminder_date) AS due_date
                FROM reminders
                WHERE id = ? AND user_id = ? AND status = 'pending'
                """,
                (reminder_id, g.current_user["id"]),
            )
            reminder = cursor.fetchone()
            if reminder is None:
                abort(404)
            snoozed_until = max(date.today(), reminder["due_date"]) + timedelta(days=1)
            cursor.execute(
                """
                UPDATE reminders
                SET snoozed_until = ?
                WHERE id = ? AND user_id = ? AND status = 'pending'
                """,
                (snoozed_until, reminder_id, g.current_user["id"]),
            )
            updated = cursor.rowcount
        connection.commit()
    if not updated:
        abort(404)
    flash("Reminder snoozed for one day.", "success")
    return redirect(url_for("reminders.index"))
