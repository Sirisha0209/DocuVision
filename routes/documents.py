import json
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from constants import DOCUMENT_CATEGORIES
from database import DATABASE_ERRORS, get_db_connection
from services.classification_service import classify_document
from services.ai_service import AIServiceError, generate_document_metadata
from services.document_processing import (
    DocumentProcessingError,
    MAX_UPLOAD_BYTES,
    OCRUnavailableError,
    MAX_PDF_PAGES,
    create_pdf_from_images,
    extract_text,
    validate_upload,
)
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
            if uploaded_file and uploaded_file.filename:
                try:
                    content = uploaded_file.stream.read(15 * 1024 * 1024 + 1)
                except DocumentProcessingError as error:
                    flash(str(error), "error")
                    return _render_document_form(None, "Add a document record")
                response = _save_document_upload(
                    name,
                    category,
                    expiry_date,
                    uploaded_file.filename,
                    content,
                )
            else:
                response = _save_document_upload(name, category, expiry_date, None, None)
            if response is not None:
                return response

    return _render_document_form(None, "Add a document record")


@documents_bp.route("/documents/scan", methods=("GET", "POST"))
@login_required
def scan():
    if request.method == "GET":
        return render_template("document_scanner.html", categories=DOCUMENT_CATEGORIES)

    document_data = _validate_document_form()
    if document_data is None:
        return redirect(url_for("documents.scan"))
    name, category, expiry_date = document_data

    pages = request.files.getlist("pages")
    if len(pages) > MAX_PDF_PAGES:
        flash(f"Scanned documents must contain {MAX_PDF_PAGES} pages or fewer.", "error")
        return redirect(url_for("documents.scan"))
    try:
        page_contents = [page.stream.read() for page in pages]
        content = create_pdf_from_images(page_contents)
    except DocumentProcessingError as error:
        flash(str(error), "error")
        return redirect(url_for("documents.scan"))

    response = _save_document_upload(
        name,
        category,
        expiry_date,
        "scanned-document.pdf",
        content,
        allow_ocr_unavailable=True,
    )
    return response or redirect(url_for("documents.scan"))


def _save_document_upload(name, category, expiry_date, filename, content, allow_ocr_unavailable=False):
    safe_name = None
    extension = None
    extracted_text = None
    ocr_unavailable = False
    if content is not None:
        try:
            safe_name, extension = validate_upload(filename, content)
            extracted_text = extract_text(extension, content)
        except OCRUnavailableError as error:
            if not allow_ocr_unavailable:
                flash(str(error), "error")
                return None
            ocr_unavailable = True
            current_app.logger.warning("OCR is unavailable; saving the scanned PDF without extracted text.")
        except DocumentProcessingError as error:
            flash(str(error), "error")
            return None

    name = name or safe_name
    if not name or len(name) > 255:
        flash("Enter a document name (up to 255 characters).", "error")
        return None

    file_type = (
        {
            ".pdf": "application/pdf",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
        }[extension]
        if extension
        else None
    )
    if content is None:
        status = "metadata_only"
    else:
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

    storage_key = None
    if content is not None:
        storage_key = make_storage_key(g.current_user["id"], Path(safe_name).suffix.lower())
        try:
            save_upload(storage_key, content, file_type)
        except FileStorageUnavailableError as error:
            flash(str(error), "error")
            return None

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

    if ocr_unavailable:
        flash(
            "Scanned PDF saved under its selected category, but OCR is unavailable. "
            "Install Tesseract, then retry text extraction from the document details page.",
            "warning",
        )
    elif content is None:
        flash("Document record created.", "success")
    else:
        flash(
            "Document uploaded and text extracted."
            if extracted_text
            else "Document uploaded, but no readable text was found.",
            "success" if extracted_text else "error",
        )
    return redirect(url_for("documents.index"))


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


@documents_bp.post("/documents/<int:document_id>/extract-text")
@login_required
def retry_text_extraction(document_id):
    document = _document_or_404(document_id)
    if not document["storage_key"]:
        abort(404)

    extension_by_mime = {
        "application/pdf": ".pdf",
        "image/png": ".png",
        "image/jpeg": ".jpg",
    }
    extension = extension_by_mime.get(document["mime_type"])
    if extension is None:
        abort(404)

    try:
        with open_upload(document["storage_key"]) as stored_file:
            content = stored_file.read(MAX_UPLOAD_BYTES + 1)
        _, extension = validate_upload(f"document{extension}", content)
        extracted_text = extract_text(extension, content)
    except FileNotFoundError:
        abort(404)
    except DocumentProcessingError as error:
        flash(str(error), "error")
        return redirect(url_for("documents.detail", document_id=document_id))

    status = "processed" if extracted_text else "no_text_found"
    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE documents
                SET extracted_text = ?, processing_status = ?
                WHERE id = ? AND user_id = ?
                """,
                (extracted_text, status, document_id, g.current_user["id"]),
            )
        connection.commit()

    if extracted_text:
        flash("Text extracted. This document is ready for search and assistant questions.", "success")
    else:
        flash("No readable text was found in this document.", "error")
    return redirect(url_for("documents.detail", document_id=document_id))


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
    download_name = secure_filename(document["original_filename"]) or "document"
    expected_suffixes = {
        "application/pdf": (".pdf",),
        "image/png": (".png",),
        "image/jpeg": (".jpg", ".jpeg"),
    }
    suffixes = expected_suffixes.get(document["mime_type"])
    if suffixes and Path(download_name).suffix.lower() not in suffixes:
        stem = Path(download_name).stem if Path(download_name).suffix else download_name
        download_name = f"{stem}{suffixes[0].lower()}"
    return send_file(
        file_stream,
        as_attachment=True,
        download_name=download_name,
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
