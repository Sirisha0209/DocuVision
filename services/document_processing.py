from io import BytesIO
from pathlib import Path

import pymupdf
import pytesseract
from flask import current_app, has_app_context
from PIL import Image, UnidentifiedImageError
from werkzeug.utils import secure_filename


MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_IMAGE_PIXELS = 40_000_000
SUPPORTED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}


class DocumentProcessingError(ValueError):
    pass


class OCRUnavailableError(DocumentProcessingError):
    pass


def validate_upload(filename, content):
    safe_name = secure_filename(filename or "")
    extension = Path(safe_name).suffix.lower()

    if not safe_name or extension not in SUPPORTED_EXTENSIONS:
        raise DocumentProcessingError("Upload a PDF, PNG, or JPEG document.")
    if not content:
        raise DocumentProcessingError("The selected file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise DocumentProcessingError("Files must be 15 MB or smaller.")

    if extension == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise DocumentProcessingError("The file does not contain a valid PDF.")
    else:
        try:
            with Image.open(BytesIO(content)) as image:
                actual_format = image.format
                dimensions = image.width * image.height
                image.verify()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise DocumentProcessingError("The image file is invalid or damaged.") from error

        expected_format = "PNG" if extension == ".png" else "JPEG"
        if actual_format != expected_format:
            raise DocumentProcessingError("The file extension does not match its image format.")
        if dimensions > MAX_IMAGE_PIXELS:
            raise DocumentProcessingError("The image dimensions are too large to process.")

    return safe_name, extension


def create_pdf_from_images(images):
    if not images:
        raise DocumentProcessingError("Capture at least one page before saving.")
    if len(images) > MAX_PDF_PAGES:
        raise DocumentProcessingError(f"Scanned documents must contain {MAX_PDF_PAGES} pages or fewer.")
    if sum(len(content) for content in images) > MAX_UPLOAD_BYTES:
        raise DocumentProcessingError("Scanned documents must be 15 MB or smaller.")

    pdf = pymupdf.open()
    try:
        for index, content in enumerate(images, start=1):
            try:
                with Image.open(BytesIO(content)) as image:
                    width, height = image.size
                    extension = {
                        "PNG": ".png",
                        "JPEG": ".jpg",
                    }.get(image.format)
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
                raise DocumentProcessingError("A scanned page is invalid or damaged.") from error
            if extension is None:
                raise DocumentProcessingError("Scanned pages must be PNG or JPEG images.")
            validate_upload(f"scan-{index}{extension}", content)

            scale = min(72 / 150, 2000 / max(width, height))
            page = pdf.new_page(width=width * scale, height=height * scale)
            page.insert_image(page.rect, stream=content)

        content = pdf.tobytes()
    finally:
        pdf.close()

    validate_upload("scanned-document.pdf", content)
    return content


def extract_text(extension, content):
    if has_app_context() and current_app.config.get("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = current_app.config["TESSERACT_CMD"]
    try:
        if extension == ".pdf":
            return _extract_pdf_text(content)
        return _extract_image_text(content)
    except pytesseract.TesseractNotFoundError as error:
        raise OCRUnavailableError(
            "Tesseract OCR is not installed. Install Tesseract and try again."
        ) from error
    except pytesseract.TesseractError as error:
        raise DocumentProcessingError("OCR could not read this file. Check the file and try again.") from error


def _extract_pdf_text(content):
    try:
        pdf = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError) as error:
        raise DocumentProcessingError("The PDF is invalid or damaged.") from error

    with pdf:
        if pdf.is_encrypted:
            raise DocumentProcessingError("Password-protected PDFs are not supported.")
        if pdf.page_count > MAX_PDF_PAGES:
            raise DocumentProcessingError(f"PDFs must contain {MAX_PDF_PAGES} pages or fewer.")

        pages = []
        for page in pdf:
            page_text = page.get_text("text").strip()
            if not page_text:
                pixmap = page.get_pixmap(dpi=180, alpha=False)
                if pixmap.width * pixmap.height > MAX_IMAGE_PIXELS:
                    raise DocumentProcessingError("A PDF page is too large to process.")
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                page_text = pytesseract.image_to_string(image, lang="eng").strip()
            if page_text:
                pages.append(page_text)

    return "\n\n".join(pages)


def _extract_image_text(content):
    with Image.open(BytesIO(content)) as image:
        image = image.convert("RGB")
        return pytesseract.image_to_string(image, lang="eng").strip()
