import importlib.util
import json
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("terrakube_backup", Path(__file__).with_name("backup.py"))
backup = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"boto3": types.ModuleType("boto3")}):
    spec.loader.exec_module(backup)


class FakeS3:
    def __init__(self, changed=False):
        self.changed = changed
        self.calls = 0

    def get_paginator(self, operation):
        return self

    def paginate(self, Bucket):
        self.calls += 1
        etag = "changed" if self.changed and self.calls > 1 else "initial"
        return [{"Contents": [{"Key": "state/data", "ETag": etag, "Size": 5}]}]

    def download_file(self, bucket, key, destination):
        Path(destination).write_bytes(b"state")


class BackupTest(unittest.TestCase):
    def run_backup(self, changed):
        s3 = FakeS3(changed)

        def dump(command, check):
            Path(command[-1]).write_bytes(b"database")

        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / "backups"
            target.mkdir()
            with patch.object(backup, "WORK", Path(work)), patch.object(backup, "BACKUP", target), patch.object(
                backup.boto3, "client", return_value=s3, create=True
            ), patch.object(backup.subprocess, "run", side_effect=dump), patch.dict(
                backup.os.environ, {"MINIO_ACCESS_KEY": "x", "MINIO_SECRET_KEY": "y"}
            ):
                if changed:
                    with self.assertRaisesRegex(RuntimeError, "changed during backup"):
                        backup.main()
                    self.assertEqual(list(target.iterdir()), [])
                else:
                    backup.main()
                    snapshots = list(target.glob("snapshot-*.tar.gz"))
                    self.assertEqual(len(snapshots), 1)
                    with tarfile.open(snapshots[0], mode="r:gz") as archive:
                        self.assertEqual(archive.extractfile("database.dump").read(), b"database")
                        manifest = json.load(archive.extractfile("manifest.json"))
                        self.assertEqual(manifest["objects"][0]["key"], "state/data")
                        self.assertEqual(archive.extractfile(manifest["objects"][0]["file"]).read(), b"state")

    def test_backup_archive_contains_database_and_objects(self):
        self.run_backup(False)

    def test_changed_object_aborts_before_publishing(self):
        self.run_backup(True)


if __name__ == "__main__":
    unittest.main()
