import importlib.util
import pathlib
import sqlite3
import unittest

spec = importlib.util.spec_from_file_location(
    "compact_kine", pathlib.Path(__file__).with_name("Compact-Kine.py")
)
compact_kine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compact_kine)

SCHEMA = """
CREATE TABLE kine (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name INTEGER, created INTEGER,
    deleted INTEGER, create_revision INTEGER, prev_revision INTEGER,
    lease INTEGER, value BLOB, old_value BLOB)
"""


class CompactKineTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.db.execute(SCHEMA)
        self.db.execute(
            "INSERT INTO kine (name, created, deleted, create_revision, prev_revision)"
            " VALUES ('compact_rev_key', 1, 0, 0, 0)"
        )
        self.latest = {}

    def write(self, name, value=None, deleted=0):
        prev = self.latest.get(name, 0)
        cur = self.db.execute(
            "INSERT INTO kine (name, created, deleted, create_revision, prev_revision, lease, value)"
            " VALUES (?, ?, ?, 0, ?, 0, ?)",
            (name, int(prev == 0), deleted, prev, value),
        )
        self.latest[name] = cur.lastrowid
        return cur.lastrowid

    def rows(self):
        return {r[0]: r[1:] for r in self.db.execute("SELECT id, name, deleted, value FROM kine")}

    def test_removes_superseded_and_deleted_revisions_below_target(self):
        a1 = self.write("/a", b"1")
        a2 = self.write("/a", b"2")
        b1 = self.write("/b", b"x")
        b2 = self.write("/b", deleted=1)
        c1 = self.write("/c", b"c")
        a3 = self.write("/a", b"3")
        newer = [self.write(f"/n{i}", b"n") for i in range(3)]

        rev, deleted = compact_kine.compact(self.db, batch=2, keep=3, pause=0, log=lambda _: None)

        self.assertEqual(rev, a3)
        rows = self.rows()
        for gone in (a1, a2, b1, b2):
            self.assertNotIn(gone, rows)
        self.assertEqual(deleted, 4)
        self.assertEqual(rows[a3], ("/a", 0, b"3"))
        self.assertEqual(rows[c1], ("/c", 0, b"c"))
        for rid in newer:
            self.assertIn(rid, rows)
        self.assertEqual(
            self.db.execute(compact_kine.COMPACT_REV_SQL).fetchone()[0], a3
        )

    def test_keeps_tombstone_at_target_and_all_newer_revisions(self):
        x1 = self.write("/x", b"1")
        x2 = self.write("/x", deleted=1)
        y1 = self.write("/y", b"1")
        y2 = self.write("/y", b"2")

        rev, _ = compact_kine.compact(self.db, batch=10, keep=2, pause=0, log=lambda _: None)

        self.assertEqual(rev, x2)
        rows = self.rows()
        self.assertNotIn(x1, rows)
        self.assertIn(x2, rows)
        self.assertIn(y1, rows)
        self.assertIn(y2, rows)

    def test_nothing_to_do_when_history_is_short(self):
        self.write("/a", b"1")
        self.write("/a", b"2")

        rev, deleted = compact_kine.compact(self.db, batch=10, keep=5, pause=0, log=lambda _: None)

        self.assertEqual((rev, deleted), (0, 0))
        self.assertEqual(len(self.rows()), 3)


if __name__ == "__main__":
    unittest.main()
