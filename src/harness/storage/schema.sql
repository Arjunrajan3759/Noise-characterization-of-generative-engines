CREATE TABLE experiments (
  config_hash   TEXT PRIMARY KEY,
  spec_version  TEXT NOT NULL,
  git_commit    TEXT NOT NULL,
  config_json   TEXT NOT NULL,
  hardware_json TEXT,
  created_utc   TEXT NOT NULL
);

CREATE TABLE models (
  model_id        TEXT PRIMARY KEY,   -- e.g. local/qwen3-14b-q4_k_m, hosted/<provider-model>
  arm             TEXT NOT NULL CHECK (arm IN ('local','hosted')),
  provider_model  TEXT,
  file_sha256     TEXT,               -- local models
  quant           TEXT,
  runtime         TEXT,
  runtime_version TEXT,
  endpoint        TEXT,
  verified_json   TEXT                -- which fields were verified vs taken from config
);

CREATE TABLE runs (
  run_key           TEXT PRIMARY KEY, -- sha256(config_hash|model_id|condition|query_id|run_idx|retry_round)
  config_hash       TEXT NOT NULL REFERENCES experiments(config_hash),
  model_id          TEXT NOT NULL REFERENCES models(model_id),
  condition         TEXT NOT NULL,
  query_id          TEXT NOT NULL,
  run_idx           INTEGER NOT NULL,
  retry_round       INTEGER NOT NULL DEFAULT 0, -- 0 = first execution; +1 each time an infra_fail run is re-attempted
  seed              INTEGER NOT NULL,           -- same seed across retry rounds of one logical run
  temperature       REAL, top_p REAL, top_k INTEGER, min_p REAL, max_tokens INTEGER,
  num_ctx           INTEGER, prompt_cache INTEGER, thinking_setting TEXT,
  template_hash     TEXT NOT NULL,
  prompt_hash       TEXT NOT NULL,
  transport_status  TEXT NOT NULL CHECK (transport_status IN ('completed','infra_fail')),
  raw_response      TEXT,             -- verbatim text before any parsing
  raw_reasoning     TEXT,
  finish_reason     TEXT,
  prompt_tokens     INTEGER, completion_tokens INTEGER, reasoning_tokens INTEGER,
  latency_ms        INTEGER,
  attempts          INTEGER NOT NULL,
  started_utc       TEXT NOT NULL,
  ended_utc         TEXT NOT NULL,
  error             TEXT
);

CREATE TABLE attempts (               -- every try, including retried failures
  run_key     TEXT NOT NULL REFERENCES runs(run_key),
  attempt_idx INTEGER NOT NULL,
  outcome     TEXT NOT NULL,          -- ok | timeout | http_429 | http_5xx | conn_error | other
  detail      TEXT,
  started_utc TEXT NOT NULL,
  PRIMARY KEY (run_key, attempt_idx)
);

CREATE TABLE parsed (                 -- derived, versioned; re-parsing appends rows
  run_key        TEXT NOT NULL REFERENCES runs(run_key),
  parser_version TEXT NOT NULL,
  parse_level    INTEGER,             -- 1, 2, or NULL
  status         TEXT NOT NULL CHECK (status IN ('ok','format_fail','invalid_doc_id','infra_fail')),
  answer         TEXT,
  cited_json     TEXT,                -- JSON list, in model order
  truncated      INTEGER NOT NULL DEFAULT 0,
  created_utc    TEXT NOT NULL,
  PRIMARY KEY (run_key, parser_version)
);

CREATE TABLE canaries (               -- model-level gate before each batch (SPEC 5.4)
  model_id     TEXT NOT NULL REFERENCES models(model_id),
  config_hash  TEXT NOT NULL REFERENCES experiments(config_hash),
  canary_kind  TEXT NOT NULL CHECK (canary_kind IN ('head','tail')),
  passed       INTEGER NOT NULL,
  raw_response TEXT,
  prompt_tokens INTEGER,
  created_utc  TEXT NOT NULL,
  PRIMARY KEY (model_id, config_hash, canary_kind, created_utc)
);

CREATE TRIGGER no_update_experiments BEFORE UPDATE ON experiments BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_experiments BEFORE DELETE ON experiments BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_update_models BEFORE UPDATE ON models BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_models BEFORE DELETE ON models BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_update_runs BEFORE UPDATE ON runs BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_runs BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_update_attempts BEFORE UPDATE ON attempts BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_attempts BEFORE DELETE ON attempts BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_update_parsed BEFORE UPDATE ON parsed BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_parsed BEFORE DELETE ON parsed BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_update_canaries BEFORE UPDATE ON canaries BEGIN SELECT RAISE(ABORT,'append-only'); END;
CREATE TRIGGER no_delete_canaries BEFORE DELETE ON canaries BEGIN SELECT RAISE(ABORT,'append-only'); END;
