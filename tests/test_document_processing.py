from io import BytesIO
import tempfile
import unittest
from pathlib import Path

import pymupdf
from flask import Flask
from PIL import Image

from services.document_processing import (
    DocumentProcessingError,
    create_pdf_from_images,
    extract_text,
    validate_upload,
)
from services.document_storage import delete_upload, make_storage_key, open_upload, save_upload


class DocumentProcessingTests(unittest.TestCase):
    def test_scanned_pages_are_combined_into_a_valid_pdf(self):
        pages = []
        for color, image_format in (("white", "JPEG"), ("gray", "PNG")):
            image = Image.new("RGB", (240, 320), color)
            content = BytesIO()
            image.save(content, format=image_format)
            pages.append(content.getvalue())

        pdf_content = create_pdf_from_images(pages)
        pdf = pymupdf.open(stream=pdf_content, filetype="pdf")
        try:
            self.assertEqual(pdf.page_count, 2)
            self.assertTrue(pdf[0].get_images())
        finally:
            pdf.close()

    def test_scanned_pdf_rejects_too_many_pages_before_building(self):
        with self.assertRaisesRegex(DocumentProcessingError, "30 pages or fewer"):
            create_pdf_from_images([b""] * 31)

    def test_extracts_text_from_searchable_pdf(self):
        pdf = pymupdf.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "Passport renewal date 2032")
        content = pdf.tobytes()
        pdf.close()

        filename, extension = validate_upload("passport.pdf", content)

        self.assertEqual(filename, "passport.pdf")
        self.assertEqual(extension, ".pdf")
        self.assertIn("Passport renewal date 2032", extract_text(extension, content))

    def test_rejects_file_extension_that_does_not_match_image(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.png"
            Image.new("RGB", (4, 4), "white").save(path, format="PNG")

            with self.assertRaisesRegex(DocumentProcessingError, "extension does not match"):
                validate_upload("scan.jpg", path.read_bytes())

    def test_rejects_invalid_pdf_content(self):
        with self.assertRaisesRegex(DocumentProcessingError, "valid PDF"):
            validate_upload("document.pdf", b"not a pdf")


class DocumentStorageTests(unittest.TestCase):
    def test_local_storage_round_trip_and_path_traversal_guard(self):
        app = Flask(__name__)
        with tempfile.TemporaryDirectory() as directory:
            app.config.update(FILE_STORAGE_BACKEND="local", UPLOAD_FOLDER=directory)
            with app.app_context():
                storage_key = make_storage_key(12, ".pdf")
                save_upload(storage_key, b"%PDF-1.7 data", "application/pdf")

                with open_upload(storage_key) as stored_file:
                    self.assertEqual(stored_file.read(), b"%PDF-1.7 data")

                with self.assertRaises(ValueError):
                    open_upload("../outside.pdf")

                delete_upload(storage_key)
                self.assertFalse((Path(directory) / storage_key).exists())


if __name__ == "__main__":
    unittest.main()
