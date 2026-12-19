import hashlib
import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3


WORK = Path("/work")
BACKUP = Path("/backup")
BACKUP_NAME = re.compile(r"^snapshot-(\d{8}T\d{6}Z)\.tar\.gz$")
STARTUP_RETRY_TIMEOUT = 600
STARTUP_RETRY_INTERVAL = 10


def wait_until_ready(operation, description):
    # After a host reboot the CronJob can start while MinIO or PostgreSQL is still
    # coming up; boto3 does not retry connection errors on its own.
    deadline = time.monotonic() + STARTUP_RETRY_TIMEOUT
    while True:
        try:
            return operation()
        except Exception as error:
            if time.monotonic() >= deadline:
                raise
            print(
                "%s not ready yet, retrying in %ds: %s" % (description, STARTUP_RETRY_INTERVAL, error),
                flush=True,
            )
            time.sleep(STARTUP_RETRY_INTERVAL)


def objects(s3):
    paginator = s3.get_paginator("list_objects_v2")
    entries = []
    for page in paginator.paginate(Bucket="terrakube"):
        for item in page.get("Contents", []):
            entries.append((item["Key"], item["ETag"], item["Size"]))
    return sorted(entries)


def digest_stream(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def digest_file(path):
    with path.open("rb") as stream:
        return digest_stream(stream)


def verify_archive(path):
    with tarfile.open(path, "r:gz") as archive:
        manifest_file = archive.extractfile("manifest.json")
        if manifest_file is None:
            raise RuntimeError("Backup manifest missing")
        manifest = json.load(manifest_file)
        expected = [("database.dump", manifest["database_sha256"])]
        expected.extend((entry["file"], entry["sha256"]) for entry in manifest["objects"])
        for name, checksum in expected:
            content = archive.extractfile(name)
            if content is None or digest_stream(content) != checksum:
                raise RuntimeError("Backup checksum mismatch: " + name)


def main():
    s3 = boto3.client(
        "s3",
        endpoint_url="http://terrakube-minio:9000",
        region_name="us-east-1",
        aws_access_key_id=os.environ["MINIO_ACCESS_KEY"],
        aws_secret_access_key=os.environ["MINIO_SECRET_KEY"],
    )
    before = wait_until_ready(lambda: objects(s3), "MinIO")
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=BACKUP) as temporary:
        database = WORK / "database.dump"
        wait_until_ready(
            lambda: subprocess.run(
                ["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file", str(database)],
                check=True,
            ),
            "pg_dump",
        )
        archive_path = Path(temporary) / "backup.tar.gz"
        manifest = {"database_sha256": digest_file(database), "objects": []}
        with tarfile.open(archive_path, "w:gz") as archive:
            archive.add(database, arcname="database.dump")
            database.unlink()
            for key, etag, size in before:
                object_name = hashlib.sha256(key.encode("utf-8")).hexdigest()
                local = WORK / object_name
                s3.download_file("terrakube", key, str(local))
                if local.stat().st_size != size:
                    raise RuntimeError("Object size changed during backup: " + key)
                manifest["objects"].append(
                    {"key": key, "file": "objects/" + object_name, "sha256": digest_file(local)}
                )
                archive.add(local, arcname="objects/" + object_name)
                local.unlink()
            if objects(s3) != before:
                raise RuntimeError("MinIO objects changed during backup")
            manifest_path = WORK / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            archive.add(manifest_path, arcname="manifest.json")
            manifest_path.unlink()

        verify_archive(archive_path)
        with archive_path.open("rb+") as stream:
            os.fsync(stream.fileno())
        now = datetime.now(timezone.utc)
        name = "snapshot-" + now.strftime("%Y%m%dT%H%M%SZ") + ".tar.gz"
        os.link(archive_path, BACKUP / name)
        print("Verified backup:", name, flush=True)

    cutoff = now - timedelta(days=14)
    for old in BACKUP.iterdir():
        match = BACKUP_NAME.fullmatch(old.name)
        if match and datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc) < cutoff:
            old.unlink()
            print("Deleted expired backup:", old.name, flush=True)


if __name__ == "__main__":
    main()
