CREATE TABLE chat_threads (
    id uuid PRIMARY KEY,
    user_id bigint UNIQUE NOT NULL REFERENCES users ON DELETE CASCADE
);
CREATE TABLE chat_messages (
    id uuid PRIMARY KEY,
    chat_id uuid NOT NULL REFERENCES chat_threads ON DELETE CASCADE,
    delivery_id uuid NOT NULL UNIQUE,
    request_id uuid,
    token_hash text NOT NULL UNIQUE,
    token_expires_at timestamptz NOT NULL,
    text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    received_at timestamptz,
    awake_at timestamptz,
    first_mcp_at timestamptz,
    replied_at timestamptz,
    reply_visible_at timestamptz,
    reply text,
    cards jsonb NOT NULL DEFAULT '[]',
    delivery_attempts jsonb NOT NULL DEFAULT '[]',
    delivery_error text,
    superseded_at timestamptz,
    UNIQUE(chat_id, request_id)
);
CREATE INDEX chat_history ON chat_messages(chat_id, created_at DESC, id);
CREATE TABLE chat_progress (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id uuid NOT NULL REFERENCES chat_messages ON DELETE CASCADE,
    text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chat_progress_message ON chat_progress(message_id, id);
