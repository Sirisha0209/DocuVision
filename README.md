# DOCUVISION

**Your documents. Your knowledge. One intelligent platform.**

Docuvision is a Flask application for privately organizing documents. It supports accounts, document records and uploads, text extraction, automatic categories, document-grounded AI answers, browser voice interaction, and in-app expiry reminders.

## Requirements

- Python 3.11 or newer
- Tesseract OCR installed and on `PATH` for scanned PDFs and image uploads
- A Gemini API key for AI summaries, embeddings, and document questions (optional)

The app can run without Tesseract if uploads contain selectable PDF text. The assistant and AI document analysis need a Gemini API key; other app features remain available without one.

## Install and configure (Windows PowerShell)

From the project directory:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate a private Flask key:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Set `FLASK_SECRET_KEY` in `.env`. To enable Gemini, set `GEMINI_API_KEY` to your Google AI Studio API key in that same local file, then restart the app. Never paste keys or database URLs into chat or commit `.env`. Without `DATABASE_URL`, the app uses local SQLite at `instance/docuvision.sqlite3`. To use Neon, add Neon's **pooled** connection string as `DATABASE_URL` and its **direct** connection string as `DATABASE_URL_UNPOOLED`; the direct URL is used for schema setup and data migration.

Optional configuration:

| Variable | Purpose |
| --- | --- |
| `DATABASE_PATH` | Optional path for the local SQLite database; defaults to `instance/docuvision.sqlite3` |
| `DATABASE_URL` | Optional Neon pooled Postgres connection string for application traffic; when set, it replaces SQLite |
| `DATABASE_URL_UNPOOLED` | Optional Neon direct connection string for schema setup and the one-time data migration |
| `FILE_STORAGE_BACKEND` | `local` for development or `s3` for S3-compatible private object storage |
| `UPLOAD_FOLDER` | Local upload directory; defaults to `uploads/` |
| `DOCUVISION_STORAGE_BUCKET` | Bucket name used when `FILE_STORAGE_BACKEND=s3` |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`, `AWS_REGION` | Credentials and endpoint for S3-compatible storage |
| `GEMINI_API_KEY` | Gemini API key used for AI analysis, embeddings, and document questions |
| `GEMINI_API_BASE_URL` | Gemini OpenAI-compatible chat endpoint; defaults to Google's endpoint |
| `GEMINI_CHAT_MODEL` | Chat model; defaults to `gemini-3-flash-preview` |
| `GEMINI_EMBEDDING_MODEL` | Embedding model; defaults to `gemini-embedding-001`, configured to return 1,536 dimensions |
| `TESSERACT_CMD` | Optional full path to `tesseract.exe` if it is not on `PATH` |
| `SESSION_COOKIE_SECURE` | Set to `true` when the app is served over HTTPS |

For S3 storage, create a private bucket first and configure all four `AWS_*` values. Object storage must remain private; downloads are streamed through the authenticated Flask route. Local storage is intended for development and is not durable across many hosted platforms' redeploys.

If PowerShell blocks virtual-environment activation, allow it for the current terminal only:

```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
.\.venv\Scripts\Activate.ps1
```

## Database

On startup, the app initializes either local SQLite from `schema.sql` or Neon Postgres from `schema_postgres.sql`. Keep `DATABASE_URL` pooled for runtime and provide `DATABASE_URL_UNPOOLED` for schema setup. If you already have local records to move, configure both URLs and run this once from the project directory:

```powershell
python migrate_sqlite_to_postgres.py
```

The script copies account, category, document metadata/text, embeddings, reminders, and chat data while retaining IDs. It only runs when the Neon application tables are empty (the default categories are allowed); it will not merge into or overwrite populated tables. Back up `instance/docuvision.sqlite3` before migration.

The database stores document records and extracted text, not uploaded file bytes. Those stay in `uploads/` with local storage. For durable hosting or to access uploaded files from another machine, configure private S3-compatible storage with `FILE_STORAGE_BACKEND=s3` and the `AWS_*` settings before deploying; the SQLite-to-Neon migration does not upload existing files.

Passwords are stored only as hashes. AI vector similarity is calculated in the app, not by a database extension.

## Run

```powershell
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The server binds to localhost and debug mode is off by default. Change `HOST`, `PORT`, or `FLASK_DEBUG` through environment variables as needed.

## Features

- **Accounts and privacy:** Registration, login, password hashing, CSRF protection, secure session settings, and per-user document access.
- **Document library:** Create metadata-only records or upload PDF, PNG, and JPEG files (15 MB maximum). Files are checked, stored separately, and downloaded only through an authenticated, owner-scoped route.
- **Camera scanner:** Capture up to 30 pages from a phone camera or desktop webcam, preview and crop or rotate pages, retake pages, and save them as a PDF through the same classification, database, and storage pipeline as uploads. If OCR is unavailable, the PDF is still saved in its selected category; install Tesseract and retry text extraction to make it searchable and available to the assistant.
- **OCR and search:** Extract selectable PDF text; use Tesseract for scanned PDF pages and image OCR. Extracted text is searchable from the document library. PDFs are limited to 30 pages and images to 40 megapixels.
- **Automatic classification:** Choose a category manually or use the keyword-based classifier on extracted text. The UI shows the matched category and confidence.
- **AI document features:** Optional Gemini-generated summaries and metadata, plus a question-and-answer assistant grounded in one document selected by the signed-in user. Conversations are saved per user and available from the assistant's History tab. Gemini text embeddings (1,536 dimensions) are stored in the local database and compared for owner- and document-scoped retrieval. Assistant answers cite the selected filename.
- **Voice interaction:** Ask by typing or browser speech recognition, then choose text-only or text-plus-spoken answers. Replies also have a Read aloud control. Speech features depend on browser support; typed questions and text replies remain available.
- **Expiry reminders:** Setting an expiry date schedules in-app reminders 30, 7, and 1 day before expiry and on the expiry date. Overdue documents get an immediate reminder. Reminders can be snoozed one day or dismissed.
- **Dashboard:** Per-user document statistics, recent documents, category views, and profile settings.
- **Responsive workspace:** Mobile navigation, collapsible desktop sidebar, and layouts tuned for phones, tablets, and larger screens.

AI features send the relevant question and selected document text to Google Gemini using `GEMINI_API_KEY`. Keep the key in `.env` or your deployment's secret settings; never paste it into chat or commit it. Do not upload documents unless processing by Google is acceptable for your use case. No email or SMS reminders are configured.

## Tests

Run the unit and route tests:

```powershell
python -m unittest discover -s tests -v
```

The tests use temporary local databases and mocked external services; they do not require an online database, object storage, an AI provider, or a Tesseract installation. Test those external integrations separately after configuring them.

## Deployment notes

Before hosting, configure Neon URLs, a strong `FLASK_SECRET_KEY`, `SESSION_COOKIE_SECURE=true`, and durable private object storage. Add AI credentials only if enabling AI features. Tesseract must be installed on the host if scanned-document OCR is needed.

The browser scanner uses `getUserMedia`, which browsers allow only on HTTPS origins (localhost is permitted for development). Camera permission must also be granted by each user. Scanned page images are limited to 15 MB total and 30 pages per PDF.
