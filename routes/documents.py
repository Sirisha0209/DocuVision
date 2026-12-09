import json
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from constants import DOCUMENT_CATEGORIES
from database import DATABASE_ERRORS, get_db_connection
from services.classification_service import classify_document
from services.ai_service import AIServiceError, generate_document_metadata
from services.document_processing import DocumentProcessingError, extract_text, validate_upload
from services.document_storage import (
    FileStorageUnavailableError,
    delete_upload,
    make_storage_key,
    open_upload,
    save_upload,
)
from services.reminder_service import schedule_document_reminders
from security import login_required


documents_bp = Blueprint("documents", __name__)


def _document_or_404(document_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT d.id, d.original_filename, c.name AS category, d.category_id,
                       d.upload_date, d.expiry_date, d.processing_status, d.mime_type,
                       d.extracted_text, d.storage_key, d.ai_metadata,
                       d.category_source, d.classification_confidence
                FROM documents AS d
                JOIN categories AS c ON c.id = d.category_id
                WHERE d.id = ? AND d.user_id = ?
                """,
                (document_id, g.current_user["id"]),
            )
            document = cursor.fetchone()
    if document is not None:
        document = dict(document)
        document["ai_metadata"] = json.loads(document["ai_metadata"] or "{}")
    if document is None:
        abort(404)
    return document


def _validate_document_form():
    name = request.form.get("original_filename", "").strip()
    category = request.form.get("category", "")
    expiry_value = request.form.get("expiry_date", "").strip()
    expiry_date = None

    if not name or len(name) > 255:
        flash("Enter a document name (up to 255 characters).", "error")
    if category != "__auto__" and category not in DOCUMENT_CATEGORIES:
        flash("Choose a valid document category.", "error")
    if expiry_value:
        try:
            expiry_date = datetime.strptime(expiry_value, "%Y-%m-%d").date()
        except ValueError:
            flash("Enter a valid expiry date.", "error")

    if (
        not name
        or len(name) > 255
        or (category != "__auto__" and category not in DOCUMENT_CATEGORIES)
        or (expiry_value and expiry_date is None)
    ):
        return None
    return name, category, expiry_date


@documents_bp.get("/documents")
@login_required
def index():
    category = request.args.get("category", "")
    search = request.args.get("q", "").strip()
    if len(search) > 120:
        abort(400, description="Search text must be 120 characters or fewer.")
    if category and category not in DOCUMENT_CATEGORIES:
        abort(400, description="Unknown document category.")

    where = ["d.user_id = ?"]
    values = [g.current_user["id"]]
    if category:
        where.append("c.name = ?")
        values.append(category)
    if search:
        where.append(
            "(LOWER(d.original_filename) LIKE LOWER(?) OR "
            "LOWER(d.extracted_text) LIKE LOWER(?))"
        )
        values.append(f"%{search}%")
        values.append(f"%{search}%")

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                SELECT d.id, d.original_filename, c.name AS category,
                       d.upload_date, d.expiry_date, d.processing_status
                FROM documents AS d
                JOIN categories AS c ON c.id = d.category_id
                WHERE {' AND '.join(where)}
                ORDER BY d.upload_date DESC, d.id DESC
                """,
                values,
            )
            documents = cursor.fetchall()

    return render_template(
        "documents.html",
        documents=documents,
        categories=DOCUMENT_CATEGORIES,
        selected_category=category,
        search=search,
    )


@documents_bp.route("/documents/new", methods=("GET", "POST"))
@login_required
def create():
    if request.method == "POST":
        document_data = _validate_document_form()
        if document_data:
            name, category, expiry_date = document_data
            uploaded_file = request.files.get("document_file")
            content = None
            storage_key = None
            file_type = None
            extracted_text = None
            status = "metadata_only"

            if uploaded_file and uploaded_file.filename:
                try:
                    content = uploaded_file.stream.read(15 * 1024 * 1024 + 1)
                    safe_name, extension = validate_upload(uploaded_file.filename, content)
                    extracted_text = extract_text(extension, content)
                except DocumentProcessingError as error:
                    flash(str(error), "error")
                    return _render_document_form(None, "Add a document record")

                name = request.form.get("original_filename", "").strip() or safe_name
                if len(name) > 255:
                    flash("Enter a document name (up to 255 characters).", "error")
                    return _render_document_form(None, "Add a document record")

                file_type = {
                    ".pdf": "application/pdf",
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                }[extension]
                status = "processed" if extracted_text else "no_text_found"

            category_source = "manual"
            classification_confidence = None
            metadata = {}
            if category == "__auto__":
                category, classification_confidence, classification = classify_document(extracted_text or "")
                category_source = "automatic"
                metadata["classification"] = classification

            with get_db_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT id FROM categories WHERE name = ?", (category,))
                    category_row = cursor.fetchone()
            if category_row is None:
                raise RuntimeError(f"Category {category!r} is missing from the database schema.")

            if content is not None:
                storage_key = make_storage_key(g.current_user["id"], Path(safe_name).suffix.lower())
                try:
                    save_upload(storage_key, content, file_type)
                except FileStorageUnavailableError as error:
                    flash(str(error), "error")
                    return _render_document_form(None, "Add a document record")

            try:
                with get_db_connection() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO documents
                                (user_id, category_id, category_source, original_filename,
                                 storage_key, mime_type, extracted_text, ai_metadata,
                                 classification_confidence, expiry_date, processing_status)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id
                            """,
                            (
                                g.current_user["id"],
                                category_row["id"],
                                category_source,
                                name,
                                storage_key,
                                file_type,
                                extracted_text,
                                json.dumps(metadata),
                                classification_confidence,
                                expiry_date,
                                status,
                            ),
                        )
                        schedule_document_reminders(
                            cursor,
                            g.current_user["id"],
                            cursor.fetchone()["id"],
                            expiry_date,
                        )
                    connection.commit()
            except DATABASE_ERRORS:
                if storage_key:
                    try:
                        delete_upload(storage_key)
                    except (FileStorageUnavailableError, OSError):
                        current_app.logger.exception("Failed to clean up an upload after a database error.")
                raise

            if storage_key:
                flash(
                    "Document uploaded and text extracted."
                    if extracted_text
                    else "Document uploaded, but no readable text was found.",
                    "success" if extracted_text else "error",
                )
            else:
                flash("Document record created.", "success")
            return redirect(url_for("documents.index"))

    return _render_document_form(None, "Add a document record")


def _render_document_form(document, page_heading):
    return render_template(
        "document_form.html",
        document=document,
        categories=DOCUMENT_CATEGORIES,
        page_heading=page_heading,
    )


@documents_bp.get("/documents/<int:document_id>")
@login_required
def detail(document_id):
    document = _document_or_404(document_id)
    return render_template(
        "document_detail.html",
        document=document,
        ai_enabled=bool((current_app.config.get("GEMINI_API_KEY") or "").strip()),
    )


@documents_bp.get("/documents/<int:document_id>/download")
@login_required
def download(document_id):
    document = _document_or_404(document_id)
    if not document["storage_key"]:
        abort(404)
    try:
        file_stream = open_upload(document["storage_key"])
    except FileNotFoundError:
        abort(404)
    return send_file(
        file_stream,
        as_attachment=True,
        download_name=secure_filename(document["original_filename"]) or "document",
        mimetype=document["mime_type"] or "application/octet-stream",
    )


@documents_bp.post("/documents/<int:document_id>/analyze")
@login_required
def analyze(document_id):
    document = _document_or_404(document_id)
    if not document["extracted_text"]:
        flash("Upload a document with readable text before analyzing it.", "error")
        return redirect(url_for("documents.detail", document_id=document_id))

    try:
        analysis = generate_document_metadata(document["extracted_text"])
    except AIServiceError as error:
        flash(str(error), "error")
        return redirect(url_for("documents.detail", document_id=document_id))

    metadata = {
        "analysis": analysis,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE documents
                SET ai_metadata = ?
                WHERE id = ? AND user_id = ?
                """,
                (
                    json.dumps({**(document.get("ai_metadata") or {}), **metadata}),
                    document_id,
                    g.current_user["id"],
                ),
            )
        connection.commit()
    flash("AI document metadata has been saved.", "success")
    return redirect(url_for("documents.detail", document_id=document_id))


@documents_bp.route("/documents/<int:document_id>/edit", methods=("GET", "POST"))
@login_required
def edit(document_id):
    document = _document_or_404(document_id)
    if request.method == "POST":
        document_data = _validate_document_form()
        if document_data:
            name, category, expiry_date = document_data
            with get_db_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT id FROM categories WHERE name = ?", (category,))
                    category_row = cursor.fetchone()
                    if category_row is None:
                        raise RuntimeError(f"Category {category!r} is missing from the database schema.")
                    cursor.execute(
                        """
                        UPDATE documents
                        SET original_filename = ?, category_id = ?, category_source = 'manual',
                            classification_confidence = NULL, expiry_date = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (name, category_row["id"], expiry_date, document_id, g.current_user["id"]),
                    )
                    if document["expiry_date"] != expiry_date:
                        schedule_document_reminders(
                            cursor,
                            g.current_user["id"],
                            document_id,
                            expiry_date,
                        )
                connection.commit()
            flash("Document details updated.", "success")
            return redirect(url_for("documents.detail", document_id=document_id))

    return render_template(
        "document_form.html",
        document=document,
        categories=DOCUMENT_CATEGORIES,
        page_heading="Edit document details",
    )


@documents_bp.post("/documents/<int:document_id>/delete")
@login_required
def delete(document_id):
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT storage_key FROM documents WHERE id = ? AND user_id = ?",
                (document_id, g.current_user["id"]),
            )
            document = cursor.fetchone()
            if document is None:
                abort(404)
            cursor.execute(
                "DELETE FROM documents WHERE id = ? AND user_id = ?",
                (document_id, g.current_user["id"]),
            )
        connection.commit()

    if document["storage_key"]:
        try:
            delete_upload(document["storage_key"])
        except (FileStorageUnavailableError, OSError):
            current_app.logger.exception("Failed to remove a deleted document's stored file.")
            flash("The record was deleted, but its stored file could not be removed.", "error")
            return redirect(url_for("documents.index"))
    flash("Document record deleted.", "success")
    return redirect(url_for("documents.index"))


@documents_bp.get("/categories")
@login_required
def categories():
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT c.name AS category, COUNT(*) AS document_count
                FROM documents AS d
                JOIN categories AS c ON c.id = d.category_id
                WHERE d.user_id = ?
                GROUP BY c.name
                """,
                (g.current_user["id"],),
            )
            counts = {row["category"]: row["document_count"] for row in cursor.fetchall()}

    category_rows = [
        {"name": category, "count": counts.get(category, 0)}
        for category in DOCUMENT_CATEGORIES
    ]
    return render_template("categories.html", categories=category_rows)
