"""
Rate limiting (tiêu chí 7).

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây (sliding window)
  • Vượt giới hạn → HTTP 429 kèm header Retry-After
  • State lưu trong Redis (sorted set) để mọi worker / instance dùng chung và vẫn còn
    sau khi restart agent
"""
import hashlib
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60


def _bucket(key: str) -> str:
    # Không lưu API key dạng rõ trong Redis: dùng hash làm tên key.
    return "ratelimit:" + hashlib.sha256(key.encode()).hexdigest()[:32]


def check_rate_limit(key: str) -> None:
    bucket = _bucket(key)
    now = time.time()
    limit = settings.rate_limit_per_minute

    # Xoá request cũ ngoài cửa sổ 60s rồi đếm — gửi trong 1 round-trip.
    pipe = r.pipeline()
    pipe.zremrangebyscore(bucket, 0, now - WINDOW_SECONDS)
    pipe.zcard(bucket)
    _, count = pipe.execute()

    if count >= limit:
        oldest = r.zrange(bucket, 0, 0, withscores=True)
        retry_after = WINDOW_SECONDS
        if oldest:
            retry_after = max(1, int(oldest[0][1] + WINDOW_SECONDS - now) + 1)
        raise HTTPException(
            status_code=429,
            detail={"error": "Rate limit exceeded", "limit": limit, "window_seconds": WINDOW_SECONDS},
            headers={"Retry-After": str(retry_after)},
        )

    # Member duy nhất để 2 request cùng timestamp không ghi đè nhau.
    pipe = r.pipeline()
    pipe.zadd(bucket, {f"{now}:{uuid.uuid4().hex}": now})
    pipe.expire(bucket, WINDOW_SECONDS + 1)
    pipe.execute()
