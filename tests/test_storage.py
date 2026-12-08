"""Reading a case and writing a result: local paths, and s3:// against a stubbed S3 client."""

import io
import json

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from underwriting import storage

CASE = {"case_id": "APP-1003", "intake": {"age": 21}, "enrichment": {"record_found": True}}


@pytest.fixture
def s3():
    client = boto3.client(
        "s3", region_name="us-east-1", aws_access_key_id="testing", aws_secret_access_key="testing"
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def _body(data):
    raw = json.dumps(data).encode()
    return StreamingBody(io.BytesIO(raw), len(raw))


# ---------- local files ----------
def test_local_json_round_trips(tmp_path):
    path = str(tmp_path / "APP-1003.json")

    storage.write_json(path, CASE)

    assert storage.read_json(path) == CASE


def test_write_json_creates_missing_local_folders(tmp_path):
    path = tmp_path / "output" / "APP-1003.json"

    storage.write_json(str(path), CASE)

    assert path.exists()


# ---------- S3 ----------
def test_read_json_from_s3_gets_the_object_at_bucket_and_key(s3):
    client, stubber = s3
    stubber.add_response(
        "get_object", {"Body": _body(CASE)}, {"Bucket": "cases", "Key": "input/APP-1003.json"}
    )

    assert storage.read_json("s3://cases/input/APP-1003.json", s3=client) == CASE


def test_write_json_to_s3_puts_json_at_bucket_and_key(s3):
    client, stubber = s3
    expected = {
        "Bucket": "cases",
        "Key": "output/APP-1003.json",
        "Body": ANY,
        "ContentType": "application/json",
    }
    stubber.add_response("put_object", {}, expected)

    storage.write_json("s3://cases/output/APP-1003.json", CASE, s3=client)


def test_write_json_to_s3_sends_the_data_as_json(s3):
    client, stubber = s3
    sent = {}
    client.meta.events.register(
        "before-parameter-build.s3.PutObject", lambda params, **_: sent.update(body=params["Body"])
    )
    stubber.add_response("put_object", {})

    storage.write_json("s3://cases/output/APP-1003.json", CASE, s3=client)

    assert json.loads(sent["body"]) == CASE


@pytest.mark.parametrize("uri", ["s3://cases", "s3://cases/", "s3:///key.json"])
def test_s3_uri_without_bucket_or_key_raises_value_error(uri):
    with pytest.raises(ValueError, match="s3://bucket/key"):
        storage.read_json(uri, s3=object())
