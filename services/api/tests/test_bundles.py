"""Firestore quota behaviour, counted against an in-memory stand-in."""
import sys
import types
import unittest

from app import storage


class Doc:
    def __init__(self, db, collection, key):
        self.db, self.collection, self.id = db, collection, key

    def get(self):
        self.db.reads += 1
        data = self.db.data.get(self.collection, {}).get(self.id)
        return types.SimpleNamespace(exists=data is not None, id=self.id, to_dict=lambda: dict(data or {}))

    def set(self, value, merge=False):
        self.db.writes += 1
        table = self.db.data.setdefault(self.collection, {})
        table[self.id] = {**(table.get(self.id, {}) if merge else {}), **value}


class Query:
    def __init__(self, db, name, rows=None):
        self.db, self.name, self.rows = db, name, rows

    def document(self, key):
        return Doc(self.db, self.name, key)

    def where(self, field, operator, value):
        rows = [r for r in self.db.data.get(self.name, {}).values() if r.get(field) == value]
        return Query(self.db, self.name, rows)

    def stream(self):
        rows = list(self.db.data.get(self.name, {}).values()) if self.rows is None else self.rows
        self.db.reads += len(rows)
        return [types.SimpleNamespace(to_dict=lambda r=r: dict(r)) for r in rows]


class Batch:
    def __init__(self):
        self.ops = []

    def set(self, document, value):
        self.ops.append((document, value))

    def commit(self):
        for document, value in self.ops:
            document.set(value)


class FakeDb:
    def __init__(self):
        self.data, self.reads, self.writes = {}, 0, 0

    def collection(self, name):
        return Query(self, name)

    def batch(self):
        return Batch()


def match(index, hg=None):
    return {
        "match_id": str(index), "competition": "L", "season": "2026-27",
        "match_date": "2026-08-01", "kickoff_time": None, "home_team": f"H{index}",
        "away_team": f"A{index}", "home_goals": hg, "away_goals": hg,
        "source": "openfootball", "source_url": "u",
    }


class BundleQuotaTests(unittest.TestCase):
    def setUp(self):
        try:
            from google.cloud import firestore  # noqa: F401
        except ImportError:
            self.skipTest("google-cloud-firestore is not installed")

    def test_unchanged_source_writes_nothing_and_loads_in_one_read(self):
        db = FakeDb()
        rows = [match(i) for i in range(500)]
        storage.upsert_matches(db, rows, source_checksum="v1")
        db.writes = 0
        storage.upsert_matches(db, rows, source_checksum="v1")
        self.assertEqual(db.writes, 0)
        db.reads = 0
        self.assertEqual(len(storage.load_matches(db)), 500)
        self.assertEqual(db.reads, 1)

    def test_one_changed_score_writes_one_history_row_and_the_bundle(self):
        db = FakeDb()
        rows = [match(i) for i in range(500)]
        storage.upsert_matches(db, rows, source_checksum="v1")
        db.writes = 0
        rows[7] = match(7, hg=2)
        storage.upsert_matches(db, rows, source_checksum="v2")
        self.assertEqual(db.writes, 2)
        loaded = {r["match_id"]: r for r in storage.load_matches(db)}
        self.assertEqual(loaded["7"]["home_goals"], 2)


if __name__ == "__main__":
    unittest.main()
