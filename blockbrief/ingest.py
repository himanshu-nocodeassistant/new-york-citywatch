"""Idempotent snapshot writer: upsert records + atomic manifest writes.

Backs the Day 6 eval-block ingestion script. Records merge into a JSONL
snapshot keyed by (dataset, row_id), so re-pulling an inclusive cutoff day
is idempotent. All writes go through a temp file in the target directory
followed by an atomic rename, so a failed run never leaves a half-written
snapshot or manifest (no partial state for the reader to observe).
"""

from __future__ import annotations

import json
import os
import pathlib
import tempfile


def upsert_records(path: str | os.PathLike, records: list[dict]) -> None:
    """Merge ``records`` into the JSONL snapshot at ``path``, keyed by (dataset, row_id)."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    merged = _load_records(target)
    for record in records:
        merged[(record["dataset"], record["row_id"])] = record
    lines = [
        json.dumps(record, sort_keys=True)
        for record in sorted(merged.values(), key=lambda r: (r["dataset"], r["row_id"]))
    ]
    text = "\n".join(lines) + ("\n" if lines else "")
    _atomic_write_text(target, text)


def write_manifest(path: str | os.PathLike, manifest: dict) -> None:
    """Write a snapshot manifest JSON atomically."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_text(target, json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def _load_records(path: pathlib.Path) -> dict:
    if not path.exists():
        return {}
    records = {}
    for line in path.read_text().splitlines():
        if line.strip():
            record = json.loads(line)
            records[(record["dataset"], record["row_id"])] = record
    return records


def _atomic_write_text(target: pathlib.Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
