"""
미디어 파일 읽기 (S3) — 배치 서비스가 S3 에 올린 파일을 /api/media/{id} 로 내보낼 때

  버킷은 비공개 그대로. 앞단 gateway 가 디스크 캐시하므로 같은 파일을 S3 에서 다시 읽는 일은 드물다.
  자격 증명: AWS 표준 순서 (환경변수 AWS_ACCESS_KEY_ID · AWS_SECRET_ACCESS_KEY → 인스턴스 역할)
  게임 서버에는 GetObject 권한만 있으면 된다 (README 의 IAM 정책 참고)
"""
import asyncio
from typing import Optional


# S3 연결 묶음 크기 — 기본 10 이면 사진이 몰릴 때 묶음이 넘쳐 'Connection pool is full, discarding connection' 경고 +
#   버린 만큼 TLS 를 새로 맺는다 (운영 11/24 23:43 KST). asyncio.to_thread 기본 스레드 수(최대 32)와 맞춘다
S3_POOL = 32


class S3Reader:
    def __init__(self, bucket: str, *, region: str = "", endpoint_url: str = ""):
        import boto3
        from botocore.config import Config
        self.bucket = bucket
        self.client = boto3.client("s3", region_name=region or None, endpoint_url=endpoint_url or None,
                                   config=Config(retries={"max_attempts": 3, "mode": "standard"},
                                                 connect_timeout=3, read_timeout=15, max_pool_connections=S3_POOL))

    def _read(self, key: str) -> bytes:
        # 받기 · 본문 읽기를 한 스레드에서 — 예전처럼 둘로 나누면 연결을 쥔 채 다음 스레드 자리를 기다려 묶음이 더 빨리 찼다
        res = self.client.get_object(Bucket=self.bucket, Key=key)
        body = res["Body"]
        try:
            return body.read()
        finally:
            body.close()

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._read, key)


def create_reader(bucket: str, region: str, endpoint: str) -> Optional[S3Reader]:
    return S3Reader(bucket, region=region, endpoint_url=endpoint) if bucket else None
