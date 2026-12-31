-- The library already belongs to users.id. Bind an immutable Google subject
-- without rewriting any existing account, pairing, tag or article.
CREATE TABLE google_accounts (
    subject text PRIMARY KEY CHECK (length(subject) BETWEEN 1 AND 255),
    user_id bigint NOT NULL UNIQUE REFERENCES users ON DELETE CASCADE,
    linked_at timestamptz NOT NULL DEFAULT now()
);
