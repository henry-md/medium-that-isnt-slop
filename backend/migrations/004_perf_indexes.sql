-- Hot-path indexes for queue consumption, ranking domain penalties, and reaction signals.
CREATE INDEX IF NOT EXISTS queue_order ON recommendations (user_id, position, id)
  WHERE consumed_at IS NULL;
CREATE INDEX IF NOT EXISTS articles_domain ON articles (source_domain);
CREATE INDEX IF NOT EXISTS reactions_by_user_value ON reactions (user_id, value, updated_at DESC);
CREATE INDEX IF NOT EXISTS highlights_by_article ON highlights (user_id, article_id, start_offset);
