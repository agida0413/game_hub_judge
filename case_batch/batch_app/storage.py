"""
미디어 파일 저장소 — MEDIA_STORAGE=db(기본, DB bytea) | s3(버킷 MEDIA_S3_BUCKET)

S3 는 비공개 버킷 그대로 쓴다: 배치 서비스가 올리고, 게임 서버가 읽어서 /api/media/{id} 로 내보낸다 (앞단 gateway 가 캐시)
자격 증명: 표준 AWS 순서 — 환경변수(AWS_ACCESS_KEY_ID · AWS_SECRET_ACCESS_KEY, k8s Secret makgan-aws) → 인스턴스 역할
boto3 는 동기 라이브러리라 스레드로 돌린다 (배치는 파일이 많지 않아 충분)
"""
import asyncio
import logging
from typing import Optional

logger = logging.getLogger(__name__)


class BlobStore:
    name = "base"
    location = ""

    async def put(self, key: str, data: bytes, mime: str) -> None:
        raise NotImplementedError

    async def get(self, key: str) -> bytes:
        raise NotImplementedError

    async def delete(self, key: str) -> None:
        raise NotImplementedError


class S3BlobStore(BlobStore):
    name = "s3"

    def __init__(self, bucket: str, *, region: str = "", endpoint_url: str = ""):
        import boto3
        from botocore.config import Config
        self.bucket = bucket
        self.location = f"s3://{bucket}"
        self.client = boto3.client("s3", region_name=region or None, endpoint_url=endpoint_url or None,
                                   config=Config(retries={"max_attempts": 5, "mode": "standard"},
                                                 connect_timeout=5, read_timeout=30))

    async def put(self, key: str, data: bytes, mime: str) -> None:
        await asyncio.to_thread(self.client.put_object, Bucket=self.bucket, Key=key, Body=data, ContentType=mime,
                                CacheControl="public, max-age=31536000, immutable")   # 키 = 내용 해시 → 바뀌지 않음
        logger.info(f"S3 업로드 bucket={self.bucket} key={key} bytes={len(data)}")

    async def get(self, key: str) -> bytes:
        res = await asyncio.to_thread(self.client.get_object, Bucket=self.bucket, Key=key)
        return await asyncio.to_thread(res["Body"].read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self.client.delete_object, Bucket=self.bucket, Key=key)

    async def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError
        try:
            await asyncio.to_thread(self.client.head_object, Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return False
            raise

    async def check(self) -> str:
        """버킷 접근 확인 (읽기만) → 리전"""
        await asyncio.to_thread(self.client.head_bucket, Bucket=self.bucket)
        loc = await asyncio.to_thread(self.client.get_bucket_location, Bucket=self.bucket)
        return loc.get("LocationConstraint") or "us-east-1"


def create_blob_store(cfg) -> Optional[BlobStore]:
    """None 이면 DB 에 저장"""
    if cfg.storage != "s3":
        return None
    if not cfg.s3_bucket:
        raise ValueError("MEDIA_STORAGE=s3 이지만 MEDIA_S3_BUCKET 이 비어 있습니다")
    return S3BlobStore(cfg.s3_bucket, region=cfg.s3_region, endpoint_url=cfg.s3_endpoint)
