from collections.abc import Iterator
from unittest.mock import patch

import boto3
import pytest
from botocore.stub import Stubber

from python_library.storage.s3.s3_storage_client import S3StorageClient
from python_library.storage.s3.s3_storage_factory import S3StorageFactory
from python_library.storage.s3.s3_storage_info_factory import S3StorageInfoFactory


@patch("python_library.storage.s3.s3_storage_client.boto3")
def test_connect_without_credentials(mock_boto3):
    client = S3StorageClient()
    client.connect()

    call_kwargs = mock_boto3.client.call_args.kwargs
    assert "aws_access_key_id" not in call_kwargs
    assert "aws_secret_access_key" not in call_kwargs
    assert "aws_session_token" not in call_kwargs


@patch("python_library.storage.s3.s3_storage_client.boto3")
def test_connect_with_sts_credentials(mock_boto3):
    client = S3StorageClient(
        access_key="ASIA_TEST_KEY",
        secret_key="test_secret",
        session_token="test_token",
    )
    client.connect()

    call_kwargs = mock_boto3.client.call_args.kwargs
    assert call_kwargs["aws_access_key_id"] == "ASIA_TEST_KEY"
    assert call_kwargs["aws_secret_access_key"] == "test_secret"
    assert call_kwargs["aws_session_token"] == "test_token"


@patch("python_library.storage.s3.s3_storage_client.boto3")
def test_factory_creates_client_with_sts_credentials(mock_boto3):
    factory = S3StorageFactory(
        S3StorageInfoFactory(
            access_key="ASIA_TEST_KEY",
            secret_key="test_secret",
            session_token="test_token",
        )
    )
    storage = factory.create_storage()
    storage.connect()

    call_kwargs = mock_boto3.client.call_args.kwargs
    assert call_kwargs["aws_access_key_id"] == "ASIA_TEST_KEY"
    assert call_kwargs["aws_secret_access_key"] == "test_secret"
    assert call_kwargs["aws_session_token"] == "test_token"


@pytest.fixture
def stubbed() -> Iterator[tuple[S3StorageClient, Stubber]]:
    # 실제 버킷 없이 S3 응답을 흉내 내, 환경 변수가 없는 곳에서도 조회 분기를 확인한다
    s3 = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with patch("python_library.storage.s3.s3_storage_client.boto3") as mock_boto3:
        mock_boto3.client.return_value = s3
        client = S3StorageClient()
        client.connect()
    try:
        with Stubber(s3) as stubber:
            yield client, stubber
            stubber.assert_no_pending_responses()
    finally:
        s3.close()


def test_get_file_list_returns_empty_without_contents(stubbed):
    client, stubber = stubbed
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": 0, "IsTruncated": False},
        {"Bucket": "b", "Prefix": "empty-prefix/"},
    )

    assert client.get_file_list("/b/empty-prefix/") == []


@pytest.mark.parametrize(
    ("path", "prefix", "key_count", "expected"),
    [
        ("/b/data/report.csv", "data/report.csv/", 0, False),
        ("/b/dir/", "dir/", 1, True),
        ("/b/a//", "a//", 0, False),
    ],
)
def test_is_exists_checks_folder_with_slash_boundary(
    stubbed, path, prefix, key_count, expected
):
    client, stubber = stubbed
    _, key = path.lstrip("/").split("/", 1)
    stubber.add_client_error(
        "head_object",
        "404",
        http_status_code=404,
        expected_params={"Bucket": "b", "Key": key},
    )
    stubber.add_response(
        "list_objects_v2",
        {"KeyCount": key_count},
        {"Bucket": "b", "Prefix": prefix, "MaxKeys": 1},
    )

    assert client.is_exists(path) is expected


@pytest.mark.parametrize("path", ["/b", "/b/"])
def test_is_exists_bucket_root(stubbed, path):
    client, stubber = stubbed
    stubber.add_response("head_bucket", {}, {"Bucket": "b"})

    assert client.is_exists(path)


def test_is_exists_missing_bucket(stubbed):
    client, stubber = stubbed
    stubber.add_client_error(
        "head_bucket", "404", http_status_code=404, expected_params={"Bucket": "nope"}
    )
    stubber.add_client_error(
        "head_object",
        "404",
        http_status_code=404,
        expected_params={"Bucket": "nope", "Key": "a.txt"},
    )
    stubber.add_client_error(
        "list_objects_v2",
        "NoSuchBucket",
        http_status_code=404,
        expected_params={"Bucket": "nope", "Prefix": "a.txt/", "MaxKeys": 1},
    )

    assert not client.is_exists("/nope/")
    assert not client.is_exists("/nope/a.txt")
