import uuid

import pytest

from python_library.storage.s3.s3_storage_factory import S3StorageFactory
from python_library.storage.s3.s3_storage_info_factory import S3StorageInfoFactory
from python_library.storage.upload_options import UploadOptions


@pytest.fixture
def storage(s3_location):
    s = S3StorageFactory(S3StorageInfoFactory()).create_storage()
    s.connect()
    yield s
    s.disconnect()


def test_upload(storage, s3_location, tmp_path):
    src_path = tmp_path / "upload.txt"
    src_path.write_bytes(b"upload")

    storage.upload(str(src_path), s3_location.path("upload.txt"))

    assert storage.read(s3_location.path("upload.txt")) == b"upload"


def test_upload_metadata(storage, s3_client, s3_location, tmp_path):
    src_path = tmp_path / "upload.txt"
    src_path.write_bytes(b"upload")
    options = UploadOptions(metadata={"test": "test1"}, tagging={"test": "test2"})

    storage.upload(str(src_path), s3_location.path("upload.txt"), options)

    key = s3_location.key("upload.txt")
    head = s3_client.head_object(Bucket=s3_location.bucket, Key=key)
    tags = s3_client.get_object_tagging(Bucket=s3_location.bucket, Key=key)
    assert head["Metadata"] == {"test": "test1"}
    assert tags["TagSet"] == [{"Key": "test", "Value": "test2"}]


def test_write(storage, s3_location):
    options = UploadOptions(metadata={"test": "test1"}, tagging={"test": "test2"})

    storage.write(s3_location.path("write.txt"), b"hello world", options)

    assert storage.read(s3_location.path("write.txt")) == b"hello world"


def test_download(storage, s3_location, tmp_path):
    storage.write(s3_location.path("download.txt"), b"download")
    dst_path = tmp_path / "download.txt"

    storage.download(s3_location.path("download.txt"), str(dst_path))

    assert dst_path.read_bytes() == b"download"


def test_get_file_list(storage, s3_location):
    storage.write(s3_location.path("a.txt"), b"a")
    storage.write(s3_location.path("sub/b.txt"), b"b")

    file_list = storage.get_file_list(s3_location.path())

    assert sorted(f.get_file_path() for f in file_list) == [
        s3_location.path("a.txt"),
        s3_location.path("sub/b.txt"),
    ]


def test_get_file_list_empty_prefix(storage, s3_location):
    assert storage.get_file_list(s3_location.path("empty-prefix/")) == []


def test_read(storage, s3_location):
    storage.write(s3_location.path("meta.json"), '{"name": "테스트"}'.encode())

    data = storage.read(s3_location.path("meta.json"))

    assert data.decode("utf-8") == '{"name": "테스트"}'


def test_copy(storage, s3_location):
    storage.write(s3_location.path("test.txt"), b"copy")

    storage.copy(s3_location.path("test.txt"), s3_location.path("copied/test.txt"))

    assert storage.read(s3_location.path("copied/test.txt")) == b"copy"


def test_is_exists(storage, s3_location):
    storage.write(s3_location.path("dir/meta.json"), b"{}")

    assert storage.is_exists(s3_location.path("dir/meta.json"))
    assert storage.is_exists(s3_location.path("dir/"))
    assert not storage.is_exists(s3_location.path("missing.json"))


def test_is_exists_ignores_same_name_prefix(storage, s3_location):
    storage.write(s3_location.path("data/report.csv.bak"), b"bak")

    assert not storage.is_exists(s3_location.path("data/report.csv"))
    assert storage.is_exists(s3_location.path("data/"))


def test_is_exists_bucket_root(storage, s3_location):
    missing_bucket = f"python-library-missing-{uuid.uuid4().hex}"

    assert storage.is_exists(f"/{s3_location.bucket}")
    assert storage.is_exists(f"/{s3_location.bucket}/")
    assert not storage.is_exists(f"/{missing_bucket}/")
    assert not storage.is_exists(f"/{missing_bucket}/a.txt")
