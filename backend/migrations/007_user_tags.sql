-- Personal (user-owned) tags and per-user tag associations.
-- owner_user_id NULL = shared/canonical tag (every pre-existing tag). Non-NULL = visible only to that user.
ALTER TABLE tags ADD COLUMN IF NOT EXISTS owner_user_id bigint REFERENCES users ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS tags_owner ON tags(owner_user_id) WHERE owner_user_id IS NOT NULL;
-- A user's own tag applications. Articles are shared across users, so these never go into the
-- global article_tags table.
CREATE TABLE IF NOT EXISTS user_article_tags (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    article_id bigint NOT NULL REFERENCES articles ON DELETE CASCADE,
    tag_id bigint NOT NULL REFERENCES tags ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, article_id, tag_id)
);
CREATE INDEX IF NOT EXISTS user_article_tags_by_tag ON user_article_tags(user_id, tag_id);
