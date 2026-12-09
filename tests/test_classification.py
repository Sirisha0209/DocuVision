import unittest

from services.classification_service import classify_document


class ClassificationServiceTests(unittest.TestCase):
    def test_classifies_identity_document_from_extracted_text(self):
        category, confidence, metadata = classify_document(
            "PASSPORT - Republic of India. Passport number 12345."
        )

        self.assertEqual(category, "Identity Documents")
        self.assertGreater(confidence, 0)
        self.assertIn("passport", metadata["matched_terms"])

    def test_unknown_text_uses_safe_other_category(self):
        category, confidence, metadata = classify_document("A page with no recognized document terms.")

        self.assertEqual(category, "Other Documents")
        self.assertEqual(confidence, 0)
        self.assertEqual(metadata["matched_terms"], [])


if __name__ == "__main__":
    unittest.main()
