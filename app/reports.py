"""The three Task 1 reporting queries, read from queries.sql.

The API runs the exact SQL that is in queries.sql, so the web page and the
terminal (psql < queries.sql) always show the same results. There is only
one copy of each query to keep correct.
"""

from pathlib import Path

QUERIES_FILE = Path(__file__).resolve().parent.parent / "queries.sql"


def _is_only_comments(text: str) -> bool:
    return all(not line.strip() or line.strip().startswith("--") for line in text.splitlines())


def load_queries(path: Path = QUERIES_FILE) -> list[str]:
    """Splits queries.sql into its statements. Each one ends with ";"."""
    statements = [part.strip() for part in path.read_text().split(";")]
    queries = [s for s in statements if not _is_only_comments(s)]
    if len(queries) != 3:
        # Fail when the app starts, not halfway through a demo.
        raise RuntimeError(f"{path.name} should hold 3 queries, found {len(queries)}")
    return queries


PENDING_OVER_ONE_HOUR, MONTHLY_TOTALS, NEVER_SENT = load_queries()
