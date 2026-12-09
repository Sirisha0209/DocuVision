PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  full_name TEXT NOT NULL CHECK (length(full_name) <= 120),
  email TEXT NOT NULL COLLATE NOCASE UNIQUE,
  password_hash TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL UNIQUE
);

INSERT OR IGNORE INTO categories (slug, name) VALUES
  ('personal-documents', 'Personal Documents'),
  ('identity-documents', 'Identity Documents'),
  ('educational-certificates', 'Educational Certificates'),
  ('financial-documents', 'Financial Documents'),
  ('legal-documents', 'Legal Documents'),
  ('medical-documents', 'Medical Documents'),
  ('other-documents', 'Other Documents');

CREATE TABLE IF NOT EXISTS documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  category_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE RESTRICT,
  category_source TEXT NOT NULL DEFAULT 'manual'
    CHECK (category_source IN ('manual', 'automatic')),
  original_filename TEXT NOT NULL CHECK (length(original_filename) <= 255),
  storage_key TEXT UNIQUE,
  mime_type TEXT,
  extracted_text TEXT,
  ai_metadata TEXT NOT NULL DEFAULT '{}',
  classification_confidence REAL,
  upload_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  expiry_date DATE,
  processing_status TEXT NOT NULL DEFAULT 'metadata_only'
    CHECK (processing_status IN ('metadata_only', 'processed', 'no_text_found')),
  UNIQUE (id, user_id)
);

CREATE INDEX IF NOT EXISTS ix_documents_user_upload
  ON documents (user_id, upload_date DESC);
CREATE INDEX IF NOT EXISTS ix_documents_user_category
  ON documents (user_id, category_id);
CREATE INDEX IF NOT EXISTS ix_documents_user_expiry
  ON documents (user_id, expiry_date);

CREATE TABLE IF NOT EXISTS document_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  chunk_index INTEGER NOT NULL,
  chunk_text TEXT NOT NULL,
  embedding TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (document_id, user_id)
    REFERENCES documents (id, user_id) ON DELETE CASCADE,
  UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS ix_document_chunks_user
  ON document_chunks (user_id, document_id);

CREATE TABLE IF NOT EXISTS reminders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  document_id INTEGER NOT NULL,
  reminder_date DATE NOT NULL,
  reminder_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'dismissed')),
  snoozed_until DATE,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (document_id, user_id)
    REFERENCES documents (id, user_id) ON DELETE CASCADE,
  UNIQUE (document_id, reminder_date, reminder_type)
);

CREATE INDEX IF NOT EXISTS ix_reminders_user_due
  ON reminders (user_id, status, reminder_date, snoozed_until);

CREATE TABLE IF NOT EXISTS chat_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  title TEXT NOT NULL DEFAULT 'New chat',
  document_id INTEGER REFERENCES documents (id) ON DELETE SET NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (id, user_id)
);

CREATE INDEX IF NOT EXISTS ix_chat_sessions_user_updated
  ON chat_sessions (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS chat_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  session_id INTEGER REFERENCES chat_sessions (id) ON DELETE CASCADE,
  question TEXT NOT NULL,
  answer TEXT NOT NULL,
  source_document_ids TEXT NOT NULL DEFAULT '[]',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_chat_history_user_created
  ON chat_history (user_id, created_at DESC);
