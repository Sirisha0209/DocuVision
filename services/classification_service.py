import re


_CLASSIFICATION_TERMS = {
    "Identity Documents": (
        "passport",
        "driver license",
        "driving licence",
        "national identity",
        "aadhaar",
        "voter id",
        "identity card",
    ),
    "Educational Certificates": (
        "transcript",
        "university",
        "degree certificate",
        "school certificate",
        "diploma",
        "academic record",
    ),
    "Financial Documents": (
        "bank statement",
        "account statement",
        "tax return",
        "invoice",
        "salary slip",
        "payslip",
        "loan account",
    ),
    "Legal Documents": (
        "agreement",
        "contract",
        "court order",
        "affidavit",
        "deed",
        "legal notice",
    ),
    "Medical Documents": (
        "prescription",
        "medical report",
        "diagnosis",
        "laboratory result",
        "hospital",
        "patient record",
    ),
    "Personal Documents": (
        "birth certificate",
        "marriage certificate",
        "address proof",
        "utility bill",
        "personal record",
    ),
}


def classify_document(text):
    normalized_text = re.sub(r"\s+", " ", (text or "").lower())
    scores = {
        category: sum(1 for term in terms if term in normalized_text)
        for category, terms in _CLASSIFICATION_TERMS.items()
    }
    best_category = max(scores, key=scores.get)
    best_score = scores[best_category]

    if best_score == 0:
        return "Other Documents", 0.0, {
            "classifier": "keyword_rules",
            "matched_terms": [],
        }

    matched_terms = [
        term
        for term in _CLASSIFICATION_TERMS[best_category]
        if term in normalized_text
    ]
    next_score = max((score for category, score in scores.items() if category != best_category), default=0)
    confidence = min(0.95, 0.5 + 0.1 * (best_score - next_score))
    return best_category, confidence, {
        "classifier": "keyword_rules",
        "matched_terms": matched_terms,
    }
