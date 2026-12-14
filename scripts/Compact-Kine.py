#!/usr/bin/env python3
"""Compact the K3s kine SQLite datastore from a separate connection.

Run as root on the K3s server while K3s keeps running. It takes a consistent
backup, then executes the statements of kine's sqlite driver (CompactSQL and
UpdateCompactSQL, with the arguments of generic.Compact) in short batches.
Kine notices the new compact revision and continues from it.
See docs/runbooks.md, "Datastore compaction (kine)".
"""
import argparse
import os
import sqlite3
import sys
import time

DEFAULT_DB = "/var/lib/rancher/k3s/server/db/state.db"

COMPACT_SQL = """
DELETE FROM kine WHERE id IN (
    SELECT kp.prev_revision FROM kine AS kp
    WHERE kp.name != 'compact_rev_key' AND kp.prev_revision != 0
      AND kp.id > ? AND kp.id <= ?
    UNION ALL
    SELECT kd.id FROM kine AS kd
    WHERE kd.deleted != 0 AND kd.id > ? AND kd.id <= ?)
"""
COMPACT_REV_SQL = "SELECT prev_revision FROM kine WHERE name = 'compact_rev_key'"
UPDATE_COMPACT_SQL = "UPDATE kine SET prev_revision = ? WHERE name = 'compact_rev_key'"


def backup(db, dest):
    src = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=60)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    # The datastore holds every Secret of the cluster.
    os.chmod(dest, 0o600)
    check = sqlite3.connect(f"file:{dest}?mode=ro", uri=True)
    try:
        result = check.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        sys.exit(f"backup {dest} failed PRAGMA quick_check: {result}")


def compact(conn, batch, keep, pause=0.3, max_errors=10, log=print):
    """Compact in batches up to MAX(id) - keep; return (compact_rev, deleted rows)."""
    total = 0
    batches = 0
    errors = 0
    while True:
        current = conn.execute(COMPACT_REV_SQL).fetchone()[0]
        newest = conn.execute("SELECT MAX(id) FROM kine").fetchone()[0]
        target = min(current + batch, newest - keep)
        if target <= current:
            return current, total
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute(COMPACT_REV_SQL).fetchone()[0] != current:
                # Kine compacted in the meantime; continue from its revision.
                conn.execute("ROLLBACK")
                continue
            deleted = conn.execute(
                COMPACT_SQL, (current, target, current, target - 1)
            ).rowcount
            conn.execute(UPDATE_COMPACT_SQL, (target,))
            conn.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            errors += 1
            if errors >= max_errors:
                raise
            log(f"retrying after error: {exc}")
            time.sleep(5)
            continue
        errors = 0
        total += deleted
        batches += 1
        if batches % 20 == 0:
            log(f"compacted to {target}, deleted {total} rows so far")
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        time.sleep(pause)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default=DEFAULT_DB)
    parser.add_argument("--backup", help="backup file to write first")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--batch", type=int, default=250, help="revisions per transaction")
    parser.add_argument("--keep", type=int, default=5000, help="newest revisions to keep")
    args = parser.parse_args()
    if args.batch < 1 or args.keep < 1:
        parser.error("--batch and --keep must be positive")
    if not args.backup and not args.no_backup:
        parser.error("pass --backup FILE (or --no-backup)")
    if args.backup:
        backup(args.db, args.backup)
        print(f"backup written to {args.backup}", flush=True)

    conn = sqlite3.connect(args.db, timeout=30, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    before = conn.execute("SELECT COUNT(*) FROM kine").fetchone()[0]
    log = lambda msg: print(msg, flush=True)
    rev, deleted = compact(conn, args.batch, args.keep, log=log)
    after = conn.execute("SELECT COUNT(*) FROM kine").fetchone()[0]
    conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
    conn.close()
    print(f"done: compact revision {rev}, deleted {deleted} rows, {before} -> {after} rows", flush=True)


if __name__ == "__main__":
    main()
