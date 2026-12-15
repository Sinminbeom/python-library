import io
import json

import pyarrow as pa
import pyarrow.parquet as pq


def test_copy(s3_client, s3_location):
    bucket = s3_location.bucket
    s3_client.put_object(Bucket=bucket, Key=s3_location.key("test.txt"), Body=b"hello")

    s3_client.copy_object(
        CopySource={"Bucket": bucket, "Key": s3_location.key("test.txt")},
        Bucket=bucket,
        Key=s3_location.key("copied/test.txt"),
    )

    obj = s3_client.get_object(Bucket=bucket, Key=s3_location.key("copied/test.txt"))
    assert obj["Body"].read() == b"hello"


def test_list_objects(s3_client, s3_location):
    bucket = s3_location.bucket
    s3_client.put_object(Bucket=bucket, Key=s3_location.key("a.txt"), Body=b"a")
    s3_client.put_object(Bucket=bucket, Key=s3_location.key("b.txt"), Body=b"b")

    response = s3_client.list_objects_v2(Bucket=bucket, Prefix=f"{s3_location.prefix}/")

    keys = sorted(obj["Key"] for obj in response["Contents"])
    assert keys == [s3_location.key("a.txt"), s3_location.key("b.txt")]


def test_write_json_as_parquet(s3_client, s3_location):
    bucket = s3_location.bucket
    meta = {"project": "test", "samples": [{"id": 1}, {"id": 2}]}
    s3_client.put_object(
        Bucket=bucket, Key=s3_location.key("meta.json"), Body=json.dumps(meta)
    )

    obj = s3_client.get_object(Bucket=bucket, Key=s3_location.key("meta.json"))
    data = json.loads(obj["Body"].read().decode("utf-8"))
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_pylist([data]), buffer)
    s3_client.put_object(
        Bucket=bucket, Key=s3_location.key("output.parquet"), Body=buffer.getvalue()
    )

    written = s3_client.get_object(Bucket=bucket, Key=s3_location.key("output.parquet"))
    assert pq.read_table(io.BytesIO(written["Body"].read())).to_pylist() == [meta]


def test_read_parquet(s3_client, s3_location):
    bucket = s3_location.bucket
    table = pa.Table.from_pylist([{"id": 1, "name": "a"}, {"id": 2, "name": "b"}])
    buffer = io.BytesIO()
    pq.write_table(table, buffer)
    s3_client.put_object(
        Bucket=bucket, Key=s3_location.key("input.parquet"), Body=buffer.getvalue()
    )

    obj = s3_client.get_object(Bucket=bucket, Key=s3_location.key("input.parquet"))

    assert pq.read_table(io.BytesIO(obj["Body"].read())).equals(table)
