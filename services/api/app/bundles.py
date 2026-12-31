"""Compact per-source match bundles for Firestore.

One compressed document per source replaces tens of thousands of per-fixture
reads and writes. A bundle is rewritten only when its source content changes.
"""
from __future__ import annotations

import gzip
import json
from hashlib import sha256
from typing import Any

COLLECTION = "match_bundles"
ROW_FIELDS = (
    "match_id", "competition", "season", "match_date", "kickoff_time",
    "home_team", "away_team", "home_goals", "away_goals", "source",
    "source_url",
)


def document_id(source_url: str) -> str:
    return sha256(source_url.encode("utf-8")).hexdigest()


def pack(rows: list[dict[str, Any]]) -> bytes:
    compact = [[row.get(field) for field in ROW_FIELDS] for row in rows]
    return gzip.compress(
        json.dumps(compact, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
        mtime=0,
    )


def unpack(document: dict[str, Any]) -> list[dict[str, Any]]:
    values = json.loads(gzip.decompress(bytes(document["rows_gzip"])).decode("utf-8"))
    checksum = document.get("checksum", "")
    return [
        {**dict(zip(ROW_FIELDS, value)), "source_checksum": checksum}
        for value in values
    ]
