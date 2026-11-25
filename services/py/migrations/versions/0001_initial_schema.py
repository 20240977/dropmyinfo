"""초기 스키마 (구현설계서 9.1~9.2)

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

PROCESSING_STATES = (
    "RECEIVED", "VALIDATING", "STORED", "EXTRACTING", "OCR_RUNNING", "NORMALIZING", "INDEXING_TEXT",
    "EMBEDDING", "SEARCHABLE", "READY", "PARTIAL_READY", "UNSUPPORTED", "NEEDS_PASSWORD",
    "RETRYABLE_FAILED", "PERMANENT_FAILED", "QUARANTINED",
)  # fmt: skip
AI_STATES = ("AI_NOT_REQUESTED", "AI_PENDING", "AI_RUNNING", "AI_READY", "AI_LIMITED", "AI_FAILED")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


UPGRADE = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;

CREATE TABLE installation (
  id UUID PRIMARY KEY,
  created_at TIMESTAMPTZ NOT NULL,
  confirmed_at TIMESTAMPTZ
);

CREATE TABLE sources (
  id UUID PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('directory','files','note','url')),
  display_name TEXT NOT NULL,
  last_scanned_at TIMESTAMPTZ,
  file_count INT NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE blobs (
  sha256 CHAR(64) PRIMARY KEY,
  size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
  mime TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  integrity TEXT NOT NULL DEFAULT 'ok' CHECK (integrity IN ('ok','missing','corrupt')),
  verified_at TIMESTAMPTZ
);

CREATE TABLE items (
  id UUID PRIMARY KEY,
  item_kind TEXT NOT NULL CHECK (item_kind IN ('file','markdown','note','url')),
  format_cluster TEXT NOT NULL CHECK (format_cluster IN ('documents','sheets','images','notes','other')),
  ext TEXT NOT NULL,
  system_title TEXT NOT NULL,
  ai_title TEXT,
  user_title TEXT,
  display_title TEXT GENERATED ALWAYS AS (COALESCE(user_title, ai_title, system_title)) STORED,
  current_version_id UUID,
  processing_state TEXT NOT NULL CHECK (processing_state IN ({_in(PROCESSING_STATES)})),
  ai_state TEXT NOT NULL DEFAULT 'AI_NOT_REQUESTED' CHECK (ai_state IN ({_in(AI_STATES)})),
  sensitivity TEXT NOT NULL DEFAULT 'unknown'
    CHECK (sensitivity IN ('unknown','none','sensitive','user_allowed')),
  local_summary TEXT,
  domain_label TEXT,
  saved_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL,
  deleted_at TIMESTAMPTZ
);
CREATE INDEX items_saved ON items (saved_at DESC, id DESC) WHERE deleted_at IS NULL;
CREATE INDEX items_updated ON items (updated_at DESC, id DESC) WHERE deleted_at IS NULL;
CREATE INDEX items_state ON items (processing_state) WHERE deleted_at IS NULL;

CREATE TABLE item_versions (
  id UUID PRIMARY KEY,
  item_id UUID NOT NULL REFERENCES items(id),
  version_no INT NOT NULL CHECK (version_no >= 1),
  blob_sha256 CHAR(64) REFERENCES blobs(sha256),
  original_name TEXT NOT NULL,
  relative_path TEXT,
  source_modified_at TIMESTAMPTZ,
  created_by TEXT NOT NULL CHECK (created_by IN ('user','system')),
  created_at TIMESTAMPTZ NOT NULL,
  UNIQUE (item_id, version_no)
);
ALTER TABLE items ADD CONSTRAINT items_current_version_fk
  FOREIGN KEY (current_version_id) REFERENCES item_versions(id) DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE item_sources (
  item_id UUID NOT NULL REFERENCES items(id),
  source_id UUID NOT NULL REFERENCES sources(id),
  relative_path TEXT NOT NULL,
  url TEXT,
  first_seen_at TIMESTAMPTZ NOT NULL,
  missing_at TIMESTAMPTZ,
  PRIMARY KEY (item_id, source_id, relative_path)
);

CREATE TABLE content_blocks (
  id UUID PRIMARY KEY,
  version_id UUID NOT NULL REFERENCES item_versions(id),
  processor_version TEXT NOT NULL,
  ordinal INT NOT NULL,
  block_type TEXT NOT NULL,
  location JSONB NOT NULL,
  text TEXT NOT NULL,
  extra JSONB
);
CREATE INDEX content_blocks_version ON content_blocks (version_id, ordinal);

CREATE TABLE chunks (
  id UUID PRIMARY KEY,
  item_id UUID NOT NULL REFERENCES items(id),
  version_id UUID NOT NULL REFERENCES item_versions(id),
  block_ids UUID[] NOT NULL,
  location JSONB NOT NULL,
  ordinal INT NOT NULL DEFAULT 0,
  heading_path TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  text_norm TEXT NOT NULL,
  text_compact TEXT NOT NULL,
  tsv tsvector NOT NULL,
  is_current BOOLEAN NOT NULL DEFAULT true
);
CREATE INDEX chunks_tsv_gin ON chunks USING GIN (tsv) WHERE is_current;
CREATE INDEX chunks_trgm_gin ON chunks USING GIN (text_norm gin_trgm_ops) WHERE is_current;
CREATE INDEX chunks_item ON chunks (item_id) WHERE is_current;

CREATE TABLE chunk_embeddings (
  chunk_id UUID NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
  model_version TEXT NOT NULL,
  embedding vector(768) NOT NULL,
  PRIMARY KEY (chunk_id, model_version)
);
CREATE INDEX chunk_emb_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops);

CREATE TABLE item_search_fields (
  item_id UUID PRIMARY KEY REFERENCES items(id),
  title_norm TEXT NOT NULL,
  filename_norm TEXT NOT NULL,
  path_norm TEXT NOT NULL,
  tags_norm TEXT NOT NULL,
  notes_norm TEXT NOT NULL,
  tsv tsvector NOT NULL
);
CREATE INDEX isf_trgm ON item_search_fields
  USING GIN ((title_norm || ' ' || filename_norm || ' ' || path_norm) gin_trgm_ops);
CREATE INDEX isf_tsv ON item_search_fields USING GIN (tsv);

CREATE TABLE analyses (
  id UUID PRIMARY KEY,
  item_id UUID NOT NULL REFERENCES items(id),
  version_id UUID NOT NULL REFERENCES item_versions(id),
  kind TEXT NOT NULL
    CHECK (kind IN ('title','summary_short','summary_long','classification','entities','image_caption')),
  result JSONB NOT NULL,
  model_display_name TEXT,
  prompt_version TEXT NOT NULL,
  confidence REAL,
  evidence_chunk_ids UUID[],
  created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX analyses_item ON analyses (item_id, kind, created_at DESC);

CREATE TABLE tags (id UUID PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE item_tags (
  item_id UUID REFERENCES items(id),
  tag_id UUID REFERENCES tags(id),
  origin TEXT NOT NULL CHECK (origin IN ('user','ai','system')),
  PRIMARY KEY (item_id, tag_id, origin)
);

CREATE TABLE user_annotations (
  item_id UUID PRIMARY KEY REFERENCES items(id),
  body TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE revisions (
  id UUID PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id UUID NOT NULL,
  field TEXT NOT NULL,
  before_value JSONB,
  after_value JSONB,
  actor TEXT NOT NULL CHECK (actor IN ('user','system','ai')),
  created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX revisions_entity ON revisions (entity_type, entity_id, created_at DESC);

CREATE TABLE relations (
  source_id UUID NOT NULL,
  target_id UUID NOT NULL,
  type TEXT NOT NULL,
  weight REAL NOT NULL DEFAULT 1,
  reason TEXT,
  provenance TEXT NOT NULL CHECK (provenance IN ('ai','user','system')),
  created_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (source_id, target_id, type)
);

CREATE TABLE jobs (
  id UUID PRIMARY KEY,
  item_id UUID REFERENCES items(id),
  version_id UUID REFERENCES item_versions(id),
  kind TEXT NOT NULL CHECK (kind IN ('ingest','reprocess','ai_analyze','export','backup','restore_validate',
                                     'reindex','integrity_check')),
  state TEXT NOT NULL CHECK (state IN ('queued','running','succeeded','partial','failed','cancelled')),
  current_step TEXT NOT NULL,
  failed_step TEXT,
  progress_current INT,
  progress_total INT,
  progress_unit TEXT,
  error_code TEXT,
  user_error_message TEXT,
  retryable BOOLEAN NOT NULL DEFAULT false,
  attempt_count INT NOT NULL DEFAULT 0,
  idempotency_key TEXT UNIQUE,
  options JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  result JSONB,
  heartbeat_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL,
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ
);
CREATE INDEX jobs_state ON jobs (state, created_at DESC);
CREATE INDEX jobs_item ON jobs (item_id, created_at DESC);

CREATE TABLE job_step_outputs (
  version_id UUID NOT NULL,
  step TEXT NOT NULL,
  processor_version TEXT NOT NULL,
  output_ref JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (version_id, step, processor_version)
);

CREATE TABLE uploads (
  id UUID PRIMARY KEY,
  sha256 CHAR(64) NOT NULL,
  size_bytes BIGINT NOT NULL,
  filename TEXT NOT NULL,
  relative_path TEXT,
  source_id UUID REFERENCES sources(id),
  source_modified_at TIMESTAMPTZ,
  part_size INT NOT NULL,
  received_parts INT[] NOT NULL DEFAULT '{{}}',
  state TEXT NOT NULL CHECK (state IN ('open','completed','failed','expired')),
  created_at TIMESTAMPTZ NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE answers (
  id UUID PRIMARY KEY,
  query_hash CHAR(64) NOT NULL,
  scope JSONB NOT NULL,
  state TEXT NOT NULL,
  evidence_chunk_ids UUID[] NOT NULL,
  answer_markdown TEXT,
  citations JSONB,
  model_display_name TEXT,
  created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE assistant_plans (
  id UUID PRIMARY KEY,
  intent TEXT NOT NULL,
  topic TEXT NOT NULL,
  target_item_ids UUID[] NOT NULL,
  target_version_ids UUID[] NOT NULL,
  plan_hash CHAR(64) NOT NULL,
  state TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE assistant_runs (
  id UUID PRIMARY KEY,
  plan_id UUID NOT NULL REFERENCES assistant_plans(id),
  run_key TEXT UNIQUE NOT NULL,
  destination_label TEXT NOT NULL,
  output_folder TEXT,
  state TEXT NOT NULL,
  approved_at TIMESTAMPTZ NOT NULL,
  finished_at TIMESTAMPTZ
);
CREATE TABLE assistant_run_items (
  run_id UUID REFERENCES assistant_runs(id),
  item_id UUID REFERENCES items(id),
  status TEXT NOT NULL CHECK (status IN ('copied','skipped_same','failed')),
  written_name TEXT,
  sha256 CHAR(64),
  error_code TEXT,
  PRIMARY KEY (run_id, item_id)
);

CREATE TABLE ai_transmissions (
  id UUID PRIMARY KEY,
  purpose TEXT NOT NULL,
  item_ids UUID[] NOT NULL,
  chunk_count INT NOT NULL,
  char_count INT NOT NULL,
  model_display_name TEXT,
  outcome TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE settings (key TEXT PRIMARY KEY, value JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL);

CREATE TABLE events (
  seq BIGSERIAL PRIMARY KEY,
  type TEXT NOT NULL,
  payload JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE usage_events (
  id BIGSERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  props JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);
"""

TABLES = (
    "usage_events", "events", "settings", "ai_transmissions", "assistant_run_items", "assistant_runs",
    "assistant_plans", "answers", "uploads", "job_step_outputs", "jobs", "relations", "revisions",
    "user_annotations", "item_tags", "tags", "analyses", "item_search_fields", "chunk_embeddings", "chunks",
    "content_blocks", "item_sources",
)  # fmt: skip


def _statements(sql: str) -> list[str]:
    return [s.strip() for s in sql.split(";" + chr(10)) if s.strip()]


def upgrade() -> None:
    for stmt in _statements(UPGRADE):
        op.execute(stmt)


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("ALTER TABLE items DROP CONSTRAINT IF EXISTS items_current_version_fk")
    for t in ("item_versions", "items", "blobs", "sources", "installation"):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
