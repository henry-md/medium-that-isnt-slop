from contextlib import contextmanager

from pgvector.psycopg import register_vector
from psycopg import connect
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE, ROOT
from .embeddings import embed

TAGS = {
    "science": "Research, discoveries, physics, chemistry and biology",
    "computer-science": "Algorithms, computation, data structures and systems",
    "networking": "Internet protocols, DNS, TCP, routing and infrastructure",
    "economics": "Markets, incentives, money, trade and economic policy",
    "business": "Management, strategy and running a company",
    "technology": "Engineering, inventions, computing and hardware",
    "ai": "Artificial intelligence, neural networks and machine learning",
    "mathematics": "Numbers, geometry, probability, proofs and mathematical theory",
    "history": "People, events and societies of the past",
    "philosophy": "Ethics, knowledge, logic and existence",
    "psychology": "Human behavior, cognition, memory and emotion",
    "health": "Medicine, public health, sleep and nutrition",
    "politics": "Government, law, public affairs and power",
    "culture": "Society, art, books and everyday life",
    "design": "Visual design, interfaces, typography and user experience",
    "programming": "Software development, coding, testing and debugging",
    "startups": "Entrepreneurship, founders, venture capital and startup growth",
    "security": "Information security, privacy and defensive engineering",
}
_pool = None


def one(c, sql, args=()):
    return c.execute(sql, args).fetchone()


def all_rows(c, sql, args=()):
    return c.execute(sql, args).fetchall()


def db():
    if _pool is None:
        raise RuntimeError("Database is closed")
    return _pool.connection()


def migrate():
    with connect(DATABASE, autocommit=True) as c:
        with c.transaction():
            c.execute("SELECT pg_advisory_xact_lock(578787)")
            c.execute("CREATE EXTENSION IF NOT EXISTS vector")
            c.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations(name text primary key, applied_at timestamptz default now())"
            )
            for path in sorted((ROOT / "migrations").glob("*.sql")):
                if not one(c, "SELECT 1 FROM schema_migrations WHERE name=%s", (path.name,)):
                    c.execute(path.read_text())
                    c.execute("INSERT INTO schema_migrations(name) VALUES (%s)", (path.name,))


@contextmanager
def database():
    global _pool
    migrate()
    with ConnectionPool(
        DATABASE,
        kwargs={"row_factory": dict_row, "autocommit": False},
        configure=configure,
        min_size=1,
        max_size=12,
        open=False,
    ) as pool:
        _pool = pool
        try:
            with db() as c:
                existing = {r["slug"] for r in all_rows(c, "SELECT slug FROM tags")}
                for slug, desc in TAGS.items():
                    if slug not in existing:
                        name = "AI" if slug == "ai" else slug.replace("-", " ").title()
                        c.execute(
                            "INSERT INTO tags(slug,name,description,embedding) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                            (slug, name, desc, embed(f"{name}: {desc}")),
                        )
            # Load the embedding model once at startup so the first search/add is fast.
            embed("warmup")
            yield
        finally:
            _pool = None


def configure(c):
    register_vector(c)
    c.commit()
