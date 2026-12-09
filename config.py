import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parent / ".env")


class Config:
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY")
    DEBUG = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(days=14)
    SESSION_REFRESH_EACH_REQUEST = False

    DATABASE_URL = os.environ.get("DATABASE_URL")
    DATABASE_URL_UNPOOLED = os.environ.get("DATABASE_URL_UNPOOLED")
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH",
        str(Path(__file__).resolve().parent / "instance" / "docuvision.sqlite3"),
    )
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    UPLOAD_FOLDER = os.environ.get(
        "UPLOAD_FOLDER",
        str(Path(__file__).resolve().parent / "uploads"),
    )
    FILE_STORAGE_BACKEND = os.environ.get("FILE_STORAGE_BACKEND", "local").lower()
    DOCUVISION_STORAGE_BUCKET = os.environ.get("DOCUVISION_STORAGE_BUCKET", "docuvision-documents")
    AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY = os.environ.get("AWS_SECRET_ACCESS_KEY")
    AWS_ENDPOINT_URL_S3 = os.environ.get("AWS_ENDPOINT_URL_S3")
    AWS_REGION = os.environ.get("AWS_REGION")
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
    GEMINI_API_BASE_URL = os.environ.get(
        "GEMINI_API_BASE_URL",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
    )
    GEMINI_CHAT_MODEL = os.environ.get("GEMINI_CHAT_MODEL", "gemini-3-flash-preview")
    GEMINI_EMBEDDING_MODEL = os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    TESSERACT_CMD = os.environ.get("TESSERACT_CMD")
