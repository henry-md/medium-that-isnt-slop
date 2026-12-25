CREATE TABLE users (
 id bigserial PRIMARY KEY, display_name text NOT NULL DEFAULT 'Henry', is_admin boolean NOT NULL DEFAULT false,
 device_token_hash text UNIQUE NOT NULL, preferences_text text NOT NULL DEFAULT '',
 preferences_embedding vector(384),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE paired_devices (
 token_hash text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
 created_at timestamptz DEFAULT now()
);
CREATE TABLE pairing_codes (
 code_hash text PRIMARY KEY, user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
 expires_at timestamptz NOT NULL
);
CREATE TABLE articles (
 id bigserial PRIMARY KEY, url text UNIQUE NOT NULL, source_domain text NOT NULL,
 title text NOT NULL, author text, published_at timestamptz, image_url text, excerpt text NOT NULL,
 content_html text NOT NULL, content_text text NOT NULL, word_count int NOT NULL, reading_minutes int NOT NULL,
 embedding vector(384) NOT NULL, status text NOT NULL DEFAULT 'ready',
 scraped_at timestamptz DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now(),
 added_by text NOT NULL CHECK (added_by IN ('seed','agent','admin')),
 tag_status text NOT NULL DEFAULT 'untagged' CHECK (tag_status IN ('untagged','tagged','needs_review'))
);
CREATE INDEX article_embeddings ON articles USING hnsw (embedding vector_cosine_ops);
CREATE TABLE tags (
 id bigserial PRIMARY KEY, slug text UNIQUE NOT NULL, name text NOT NULL, description text NOT NULL,
 embedding vector(384) NOT NULL, created_at timestamptz DEFAULT now()
);
CREATE TABLE article_tags (
 article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
 tag_id bigint NOT NULL REFERENCES tags ON DELETE CASCADE, confidence real,
 source text NOT NULL CHECK (source IN ('embedding','agent','admin')), PRIMARY KEY(article_id,tag_id)
);
CREATE INDEX by_tag ON article_tags(tag_id,article_id);
CREATE TABLE tag_backfill_queue (
 id bigserial PRIMARY KEY, tag_id bigint NOT NULL REFERENCES tags ON DELETE CASCADE,
 article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE, similarity real NOT NULL,
 status text DEFAULT 'pending' CHECK (status IN ('pending','done','skipped')),
 created_at timestamptz DEFAULT now(), resolved_at timestamptz, UNIQUE(tag_id,article_id)
);
CREATE INDEX pending_reviews ON tag_backfill_queue (article_id) WHERE status='pending';
CREATE TABLE reactions (
 user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE, article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
 value smallint NOT NULL CHECK (value IN (-1,1)), updated_at timestamptz DEFAULT now(), PRIMARY KEY(user_id,article_id)
);
CREATE TABLE highlights (
 id bigserial PRIMARY KEY, user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
 article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
 quote text NOT NULL, prefix text NOT NULL, suffix text NOT NULL, start_offset int NOT NULL,
 end_offset int NOT NULL, note text, created_at timestamptz DEFAULT now(),
 UNIQUE(user_id,article_id,start_offset,end_offset)
);
CREATE TABLE views (
 user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE, article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
 first_viewed_at timestamptz DEFAULT now(), last_viewed_at timestamptz DEFAULT now(),
 view_count int NOT NULL DEFAULT 1, max_scroll_pct real NOT NULL CHECK(max_scroll_pct BETWEEN 0 AND 100),
 PRIMARY KEY(user_id,article_id)
);
CREATE INDEX recent ON views(user_id,last_viewed_at DESC,article_id DESC);
CREATE TABLE user_liked_tags (
 user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE, tag_id bigint NOT NULL REFERENCES tags ON DELETE CASCADE,
 weight real NOT NULL, reason text NOT NULL, updated_at timestamptz DEFAULT now(), PRIMARY KEY(user_id,tag_id)
);
CREATE TABLE recommendations (
 id bigserial PRIMARY KEY, user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
 article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE, position int NOT NULL, reason text NOT NULL,
 batch_id uuid NOT NULL, created_at timestamptz DEFAULT now(), consumed_at timestamptz
);
CREATE UNIQUE INDEX waiting ON recommendations(user_id,article_id) WHERE consumed_at IS NULL;
CREATE TABLE settings (key text PRIMARY KEY, value jsonb NOT NULL);
INSERT INTO settings VALUES ('target_count','0');
CREATE TABLE webhook_deliveries (
 id bigserial PRIMARY KEY, event text NOT NULL, payload jsonb NOT NULL, status_code int,
 ok boolean NOT NULL, error text, created_at timestamptz DEFAULT now()
);
