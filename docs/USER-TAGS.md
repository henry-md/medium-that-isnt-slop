# Personal tags (chat-created)

The chat agent runs with a per-message user token, not the master bearer. These MCP tools are
allowed with that token and act only on the token's own user (a different `user_id` is refused
with "Chat credentials are restricted to their own user"):

- `create_tag(name, slug?, description?)`: creates a personal tag. The name has its whitespace collapsed
  and the slug is derived from it ("Sci Fi", " sci  fi ", "SCI-FI" all become `sci-fi`). The call is idempotent:
  an existing visible tag with the same normalized name or slug (including near-duplicates such
  as plurals) is returned with `already_exists: true`. Names must be 1-40 characters.
- `tag_article(article_id, tag)` / `untag_article(article_id, tag)`: apply or remove a tag on an
  article in the user's active library. Only associations the user added can be removed.
- `delete_my_tag(tag)`: deletes one of the user's own personal tags.

Every other master-only tool (set_article_tags, merge_tags, delete_articles, ...) stays master-only.

## Why this shape

`tags` and `article_tags` are global: articles are shared across users, so writing a chat
user's tag into them would change other users' libraries. Instead:

- `tags.owner_user_id` (migration 007): NULL = shared tag, otherwise visible only to that user.
  Slugs stay globally unique. If another user's private tag already holds the slug, the new tag
  gets a suffixed slug (sci-fi-2) with the same display name, and nothing about the other tag is revealed.
- `user_article_tags(user_id, article_id, tag_id)` holds a user's own tag applications.
- Read paths (/api/tags, list_tags, list/search/get article, `?tag=` filters) show shared tags
  plus the caller's own. Auto-tagging, backfill, merges and discovery signals use shared tags only.
