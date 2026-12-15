import multiprocessing
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import boto3
import pytest


@pytest.fixture
def forkserver(request: pytest.FixtureRequest) -> Iterator[None]:
    if "forkserver" not in multiprocessing.get_all_start_methods():
        pytest.skip("forkserver is not available on this platform")
    # 자식은 테스트 모듈을 이름으로 import해 프로세스 클래스를 찾는다. importlib 모드는 테스트 폴더를 sys.path에 넣지 않는다.
    if request.config.getoption("importmode") == "importlib":
        pytest.skip("forkserver children cannot import test modules in importlib mode")

    previous = multiprocessing.get_start_method(allow_none=True)
    multiprocessing.set_start_method("forkserver", force=True)
    yield
    multiprocessing.set_start_method(previous, force=True)


@dataclass(frozen=True)
class S3TestLocation:
    bucket: str
    prefix: str

    def key(self, name: str) -> str:
        return f"{self.prefix}/{name}"

    def path(self, name: str = "") -> str:
        return f"/{self.bucket}/{self.prefix}/{name}"


@pytest.fixture
def s3_bucket() -> str:
    bucket = os.environ.get("PYTHON_LIBRARY_TEST_S3_BUCKET")
    if not bucket:
        pytest.skip("PYTHON_LIBRARY_TEST_S3_BUCKET is not set")
    return bucket


@pytest.fixture
def s3_client(s3_bucket):
    # client 생성 시점에 자격 증명을 조회해 실패할 수 있으므로 버킷 skip 판단 뒤에 만든다
    client = boto3.client("s3")
    yield client
    client.close()


@pytest.fixture
def s3_location(s3_bucket, s3_client) -> Iterator[S3TestLocation]:
    location = S3TestLocation(s3_bucket, f"python-library-test/{uuid.uuid4().hex}")
    yield location

    # VersionId 없이 지우므로 버전 관리 버킷에서는 이전 버전이 남는다 (README 테스트 실행 참고)
    paginator = s3_client.get_paginator("list_objects_v2")
    errors = []
    # 페이지당 최대 1000건이라 delete_objects 한도(1000건)와 맞는다
    for page in paginator.paginate(Bucket=s3_bucket, Prefix=f"{location.prefix}/"):
        objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        if not objects:
            continue
        response = s3_client.delete_objects(
            Bucket=s3_bucket, Delete={"Objects": objects}
        )
        errors.extend(response.get("Errors", []))
    # 한 페이지가 실패해도 나머지 페이지를 지우도록 끝에서 한 번만 확인한다
    assert not errors, errors
