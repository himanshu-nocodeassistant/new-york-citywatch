"""SQLite FTS5 corpus indexer (Day 6 retrieval upgrade).

Records are normalized into an FTS5-backed SQLite database: full-text over
label and description, structured columns (dataset, record_type, zip,
community district, created_date) for filters. ``search`` returns the same
canonical record dicts the Evidence Retriever returns, so downstream modules
never know which backend produced the evidence. Relevance is FTS5 bm25
ranking, with recency as the tiebreaker — a deterministic upgrade over the
in-memory token matching that Days 4-5 shipped with.
"""

from __future__ import annotations

import sqlite3

from blockbrief.brief import PlaceKey

COLUMNS = (
    "dataset",
    "row_id",
    "url",
    "zip_code",
    "community_district",
    "record_type",
    "label",
    "description",
    "created_date",
)

_CREATE = """
CREATE VIRTUAL TABLE IF NOT EXISTS records_fts USING fts5(
    description,
    label,
    dataset UNINDEXED,
    row_id UNINDEXED,
    url UNINDEXED,
    zip_code UNINDEXED,
    community_district UNINDEXED,
    record_type UNINDEXED,
    created_date UNINDEXED
);
"""


def build_corpus(db_path: str, records: list[dict]) -> int:
    """Create (or rebuild incrementally) the FTS5 corpus from canonical records."""
    conn = sqlite3.connect(db_path)
    try:
        if not _fts5_available(conn):
            raise RuntimeError("SQLite was built without FTS5; the corpus indexer needs it (see README).")
        conn.execute(_CREATE)
        with conn:
            for record in records:
                _upsert(conn, record)
        return conn.total_changes
    finally:
        conn.close()


def search(
    db_path: str,
    topic: str | None = None,
    k: int = 20,
    place_key: PlaceKey | None = None,
    dataset: str | None = None,
    record_type: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """FTS5 full-text + structured filter search; returns canonical record dicts."""
    clauses: list[str] = []
    params: list = []
    if topic:
        clauses.append("records_fts MATCH ?")
        params.append(_match_query(topic))
    if place_key is not None:
        clauses.append("zip_code = ? AND community_district = ?")
        params.extend([place_key.zip_code, place_key.community_district])
    if dataset:
        clauses.append("dataset = ?")
        params.append(dataset)
    if record_type:
        clauses.append("record_type = ?")
        params.append(record_type)
    if since:
        clauses.append("created_date != '' AND created_date >= ?")
        params.append(since)
    if until:
        clauses.append("created_date != '' AND created_date < ?")
        params.append(until)

    sql = f"SELECT {', '.join(COLUMNS)} FROM records_fts"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    # bm25 relevance first (FTS5 rank), then recency; deterministic tiebreak on row_id.
    sql += " ORDER BY rank, created_date DESC, row_id LIMIT ?"
    params.append(k)

    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [dict(zip(COLUMNS, row)) for row in rows]


def count(db_path: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM records_fts").fetchone()[0]
    finally:
        conn.close()


def load_records(db_path: str) -> list[dict]:
    """Full corpus as canonical record dicts (for eval and manifest reuse)."""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(f"SELECT {', '.join(COLUMNS)} FROM records_fts").fetchall()
    finally:
        conn.close()
    return [dict(zip(COLUMNS, row)) for row in rows]


def _upsert(conn: sqlite3.Connection, record: dict) -> None:
    """FTS5 has no natural upsert key; delete by (dataset, row_id) then insert."""
    conn.execute("DELETE FROM records_fts WHERE dataset = ? AND row_id = ?", (record["dataset"], record["row_id"]))
    conn.execute(
        f"INSERT INTO records_fts ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})",
        [record[column] for column in COLUMNS],
    )


def _match_query(topic: str) -> str:
    """AND of quoted prefix tokens — every token must match, and plurals match
    their stems ("rat" also finds "rats"), mirroring the retriever's substring
    semantics with FTS5 index speed."""
    tokens = [token for token in topic.lower().split() if token]
    if not tokens:
        return ""
    return " AND ".join(f'"{token.replace(chr(34), chr(34) * 2)}"*' for token in tokens)


def _fts5_available(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("CREATE VIRTUAL TABLE _probe_fts USING fts5(_probe)")
        conn.execute("DROP TABLE _probe_fts")
        return True
    except sqlite3.OperationalError:
        return False
