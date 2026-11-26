"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

  • Đọc REDIS_URL từ config.
  • redis.from_url() chỉ tạo connection pool, KHÔNG kết nối lúc import
    → app vẫn khởi động được khi Redis chưa sẵn sàng.
  • Timeout ngắn để /ready (và /ask) trả lời nhanh khi Redis chết, thay vì treo.
  • redis_healthy() dùng cho GET /ready: Redis không kết nối được → False.
"""
import redis

from app.config import settings

r = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)


def redis_healthy() -> bool:
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False
