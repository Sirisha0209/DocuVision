import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

from services.ai_service import (
    AIServiceError,
    _create_embeddings,
    _rank_chunk,
    generate_document_metadata,
    split_text_into_chunks,
)


class AIServiceTests(unittest.TestCase):
    def test_text_chunks_respect_context_limit_and_retain_overlap(self):
        chunks = split_text_into_chunks("passport renewal details " * 250)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 1600 for chunk in chunks))
        self.assertTrue(chunks[0][-100:] in chunks[1])

    def test_metadata_extraction_returns_only_validated_fields(self):
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"summary":"Renewal record","document_type":"Passport","key_dates":["2030-01-15"],"extra":"ignored"}'
                    )
                )
            ]
        )
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kwargs: response)
            )
        )
        app = Flask(__name__)
        app.config["GEMINI_CHAT_MODEL"] = "test-model"

        with app.app_context(), patch("services.ai_service._client", return_value=client):
            metadata = generate_document_metadata("A passport renewal record.")

        self.assertEqual(
            metadata,
            {
                "summary": "Renewal record",
                "document_type": "Passport",
                "key_dates": ["2030-01-15"],
            },
        )

    def test_metadata_extraction_reports_invalid_provider_json(self):
        response = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="not JSON"))]
        )
        client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=lambda **kwargs: response)
            )
        )
        app = Flask(__name__)
        app.config["GEMINI_CHAT_MODEL"] = "test-model"

        with app.app_context(), patch("services.ai_service._client", return_value=client):
            with self.assertRaisesRegex(AIServiceError, "invalid metadata"):
                generate_document_metadata("Document text.")

    def test_gemini_embeddings_are_normalized_to_schema_dimensions(self):
        values = [3.0, 4.0] + [0.0] * 1534
        embedding_client = SimpleNamespace(
            models=SimpleNamespace(
                embed_content=lambda **kwargs: SimpleNamespace(
                    embeddings=[SimpleNamespace(values=values)]
                )
            )
        )
        app = Flask(__name__)
        app.config["GEMINI_EMBEDDING_MODEL"] = "test-embedding-model"

        with app.app_context():
            embeddings = _create_embeddings(
                ["passport details"],
                "RETRIEVAL_DOCUMENT",
                client=embedding_client,
            )

        self.assertEqual(len(embeddings[0]), 1536)
        self.assertAlmostEqual(embeddings[0][0], 0.6)
        self.assertAlmostEqual(embeddings[0][1], 0.8)

    def test_local_vector_ranking_uses_cosine_distance(self):
        aligned = _rank_chunk(
            {"document_id": 1, "embedding": json.dumps([1.0] + [0.0] * 1535)},
            [1.0] + [0.0] * 1535,
        )
        orthogonal = _rank_chunk(
            {"document_id": 2, "embedding": json.dumps([0.0, 1.0] + [0.0] * 1534)},
            [1.0] + [0.0] * 1535,
        )

        self.assertAlmostEqual(aligned["distance"], 0)
        self.assertAlmostEqual(orthogonal["distance"], 1)


if __name__ == "__main__":
    unittest.main()
