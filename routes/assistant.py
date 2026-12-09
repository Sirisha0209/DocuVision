import json

from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from database import get_db_connection
from security import login_required
from services.ai_service import AIServiceError, answer_document_question


assistant_bp = Blueprint("assistant", __name__, url_prefix="/assistant")


@assistant_bp.get("/")
@login_required
def index():
    chat_id = session.get("assistant_chat_id")
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            active_chat = None
            if type(chat_id) is int:
                cursor.execute(
                    "SELECT id, title, document_id FROM chat_sessions WHERE id = ? AND user_id = ?",
                    (chat_id, g.current_user["id"]),
                )
                active_chat = cursor.fetchone()
            if active_chat is None:
                cursor.execute(
                    "INSERT INTO chat_sessions (user_id) VALUES (?) RETURNING id",
                    (g.current_user["id"],),
                )
                chat_id = cursor.fetchone()["id"]
                session["assistant_chat_id"] = chat_id
                active_chat = {"id": chat_id, "title": "New chat", "document_id": None}

            cursor.execute(
                """
                SELECT question, answer, source_document_ids, created_at
                FROM chat_history
                WHERE user_id = ? AND session_id = ?
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (g.current_user["id"], chat_id),
            )
            history = [dict(row) for row in reversed(cursor.fetchall())]
            history_source_ids = []
            for item in history:
                raw_source_ids = item["source_document_ids"]
                if isinstance(raw_source_ids, str):
                    raw_source_ids = json.loads(raw_source_ids)
                item["source_ids"] = (
                    [source_id for source_id in raw_source_ids if type(source_id) is int]
                    if isinstance(raw_source_ids, list)
                    else []
                )
                history_source_ids.extend(item["source_ids"])
            source_by_id = {}
            if history_source_ids:
                placeholders = ", ".join("?" for _ in history_source_ids)
                cursor.execute(
                    f"""
                    SELECT id, original_filename
                    FROM documents
                    WHERE user_id = ? AND id IN ({placeholders})
                    """,
                    (g.current_user["id"], *history_source_ids),
                )
                source_by_id = {row["id"]: row for row in cursor.fetchall()}
            for item in history:
                item["sources"] = [
                    {
                        "id": source_id,
                        "name": source_by_id[source_id]["original_filename"],
                    }
                    for source_id in item["source_ids"]
                    if source_id in source_by_id
                ]
            cursor.execute(
                """
                SELECT id, original_filename
                FROM documents
                WHERE user_id = ? AND NULLIF(TRIM(extracted_text), '') IS NOT NULL
                ORDER BY upload_date DESC, id DESC
                """,
                (g.current_user["id"],),
            )
            documents = cursor.fetchall()
        connection.commit()
    return render_template(
        "assistant.html",
        history=history,
        documents=documents,
        active_chat=active_chat,
        selected_document_id=active_chat["document_id"],
        ai_enabled=bool((current_app.config.get("GEMINI_API_KEY") or "").strip()),
    )


@assistant_bp.post("/new")
@login_required
def new_chat():
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO chat_sessions (user_id) VALUES (?) RETURNING id",
                (g.current_user["id"],),
            )
            session["assistant_chat_id"] = cursor.fetchone()["id"]
        connection.commit()
    return redirect(url_for("assistant.index"))


@assistant_bp.get("/history")
@login_required
def history():
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT s.id, s.title, s.created_at, s.updated_at,
                       d.original_filename AS document_name, COUNT(h.id) AS turn_count
                FROM chat_sessions AS s
                JOIN chat_history AS h
                  ON h.session_id = s.id AND h.user_id = s.user_id
                LEFT JOIN documents AS d
                  ON d.id = s.document_id AND d.user_id = s.user_id
                WHERE s.user_id = ?
                GROUP BY s.id, s.title, s.created_at, s.updated_at, d.original_filename
                ORDER BY s.updated_at DESC, s.id DESC
                """,
                (g.current_user["id"],),
            )
            chats = cursor.fetchall()
    return render_template("assistant_history.html", chats=chats)


@assistant_bp.get("/chat/<int:chat_id>")
@login_required
def open_chat(chat_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM chat_sessions WHERE id = ? AND user_id = ?",
                (chat_id, g.current_user["id"]),
            )
            chat = cursor.fetchone()
    if chat is None:
        abort(404)
    session["assistant_chat_id"] = chat_id
    return redirect(url_for("assistant.index"))


@assistant_bp.post("/ask")
@login_required
def ask():
    question = request.form.get("question", "").strip()
    if not question or len(question) > 2000:
        return jsonify({"error": "Enter a question of 1–2,000 characters."}), 400
    try:
        document_id = int(request.form.get("document_id", ""))
    except ValueError:
        return jsonify({"error": "Select a document before asking a question."}), 400
    if not 1 <= document_id <= 9223372036854775807:
        return jsonify({"error": "Select a document before asking a question."}), 400

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            chat_id = session.get("assistant_chat_id")
            if type(chat_id) is not int:
                return jsonify({"error": "Start a new chat before asking a question."}), 409
            cursor.execute(
                """
                SELECT id, document_id
                FROM chat_sessions
                WHERE id = ? AND user_id = ?
                """,
                (chat_id, g.current_user["id"]),
            )
            active_chat = cursor.fetchone()
            if active_chat is None:
                return jsonify({"error": "This chat is unavailable. Start a new chat."}), 404
            cursor.execute(
                """
                SELECT id
                FROM documents
                WHERE id = ? AND user_id = ?
                  AND NULLIF(TRIM(extracted_text), '') IS NOT NULL
                """,
                (document_id, g.current_user["id"]),
            )
            selected_document = cursor.fetchone()
    if selected_document is None:
        return jsonify({"error": "That document is unavailable or has no readable text."}), 404
    if active_chat["document_id"] not in (None, document_id):
        return jsonify({"error": "Start a new chat to switch to a different document."}), 400

    try:
        result = answer_document_question(
            g.current_user["id"],
            question,
            document_id,
            chat_id,
        )
    except AIServiceError as error:
        return jsonify({"error": str(error)}), 503
    result["sources"] = [
        {
            **source,
            "url": url_for("documents.detail", document_id=source["id"]),
        }
        for source in result["sources"]
    ]
    return jsonify(result)
