"""Where a case is read from and its result written to: ``s3://bucket/key`` or a local path."""

import json
from pathlib import Path

import boto3

_S3_SCHEME = "s3://"


def read_json(uri: str, *, s3=None) -> dict:
    if uri.startswith(_S3_SCHEME):
        bucket, key = _bucket_and_key(uri)
        body = (s3 or boto3.client("s3")).get_object(Bucket=bucket, Key=key)["Body"]
        return json.loads(body.read())
    return json.loads(Path(uri).read_text())


def write_json(uri: str, data: dict, *, s3=None) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if uri.startswith(_S3_SCHEME):
        bucket, key = _bucket_and_key(uri)
        (s3 or boto3.client("s3")).put_object(
            Bucket=bucket, Key=key, Body=text.encode(), ContentType="application/json"
        )
        return
    path = Path(uri)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _bucket_and_key(uri: str) -> tuple[str, str]:
    bucket, _, key = uri.removeprefix(_S3_SCHEME).partition("/")
    if not bucket or not key:
        raise ValueError(f"{uri!r} is not an s3://bucket/key URI")
    return bucket, key
