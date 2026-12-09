from datetime import date, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from database import get_db_connection
from security import login_required


dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.get("/dashboard")
@login_required
def index():
    user_id = g.current_user["id"]
    today = date.today()
    thirty_days_from_today = today + timedelta(days=30)
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    COUNT(*) AS total_documents,
                    COALESCE(SUM(CASE WHEN processing_status = 'processed' THEN 1 ELSE 0 END), 0)
                        AS processed_documents,
                    COUNT(DISTINCT category_id) AS category_count,
                    COALESCE(SUM(CASE
                        WHEN expiry_date >= ? AND expiry_date <= ?
                        THEN 1 ELSE 0
                    END), 0) AS expiring_soon
                FROM documents
                WHERE user_id = ?
                """,
                (today, thirty_days_from_today, user_id),
            )
            stats = cursor.fetchone()
            cursor.execute(
                """
                SELECT d.id, d.original_filename, c.name AS category,
                       d.upload_date, d.expiry_date, d.processing_status
                FROM documents AS d
                JOIN categories AS c ON c.id = d.category_id
                WHERE d.user_id = ?
                ORDER BY d.upload_date DESC, d.id DESC
                LIMIT 6
                """,
                (user_id,),
            )
            recent_documents = cursor.fetchall()
            cursor.execute(
                """
                SELECT c.name AS category, COUNT(*) AS document_count
                FROM documents AS d
                JOIN categories AS c ON c.id = d.category_id
                WHERE d.user_id = ?
                GROUP BY c.name
                ORDER BY c.name
                """,
                (user_id,),
            )
            category_rows = cursor.fetchall()

    return render_template(
        "dashboard.html",
        stats=stats,
        recent_documents=recent_documents,
        category_rows=category_rows,
    )


@dashboard_bp.route("/settings", methods=("GET", "POST"))
@login_required
def settings():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        if not full_name or len(full_name) > 120:
            flash("Enter your name (up to 120 characters).", "error")
        else:
            with get_db_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE users SET full_name = ? WHERE id = ?",
                        (full_name, g.current_user["id"]),
                    )
                connection.commit()
            g.current_user["full_name"] = full_name
            flash("Your profile has been updated.", "success")
            return redirect(url_for("dashboard.settings"))

    return render_template("settings.html", page_heading="Profile")
