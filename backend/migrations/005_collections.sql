CREATE EXTENSION IF NOT EXISTS pg_trgm;
ALTER TABLE users ADD COLUMN target_count int NOT NULL DEFAULT 0 CHECK (target_count>=0),
                  ADD COLUMN is_eval boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX one_eval_user ON users(is_eval) WHERE is_eval;
UPDATE users SET target_count=(SELECT value::text::int FROM settings WHERE key='target_count');

CREATE TABLE user_articles (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
    added_at timestamptz NOT NULL DEFAULT now(),
    added_by text NOT NULL,
    removed_at timestamptz,
    removed_reason text,
    PRIMARY KEY (user_id, article_id)
);
INSERT INTO user_articles(user_id, article_id, added_at, added_by)
SELECT u.id, a.id, a.created_at, a.added_by FROM users u CROSS JOIN articles a;
CREATE INDEX active_collection ON user_articles(user_id, article_id DESC) WHERE removed_at IS NULL;
CREATE INDEX collection_article ON user_articles(article_id);
ALTER TABLE reactions ADD COLUMN comment text, ADD COLUMN comment_embedding vector(384);
ALTER TABLE articles ADD COLUMN paywalled boolean NOT NULL DEFAULT false;
CREATE TABLE article_url_aliases (
    url text PRIMARY KEY,
    article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE
);
