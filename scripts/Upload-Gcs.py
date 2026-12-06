import argparse
from pathlib import Path

from google.cloud import storage


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--credentials", required=True, type=Path)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--prefix", default="")
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()

    if not args.credentials.is_file():
        raise FileNotFoundError(f"Credentials file not found: {args.credentials}")

    client = storage.Client.from_service_account_json(str(args.credentials))
    bucket = client.bucket(args.bucket)
    prefix = args.prefix.strip("/")

    for path in args.files:
        if not path.is_file():
            raise FileNotFoundError(f"Upload file not found: {path}")

        name = f"{prefix}/{path.name}" if prefix else path.name
        blob = bucket.blob(name)
        blob.chunk_size = 8 * 1024 * 1024
        size = path.stat().st_size
        blob.upload_from_filename(
            str(path),
            content_type="application/gzip",
            checksum="auto",
            if_generation_match=0,
        )
        if blob.size != size:
            raise RuntimeError(
                f"Uploaded object {name!r} has {blob.size} bytes instead of {size}."
            )
        print(f"Uploaded {path.name} ({size} bytes) to gs://{args.bucket}/{name}")


if __name__ == "__main__":
    main()
