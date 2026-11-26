# Deployment Information

## Public URL
https://agent-production-7cc9ea47.up.railway.app

## Platform
Railway (Trial plan) — project `day14-agent`, environment `production`.

| Service | Nguồn | Ghi chú |
|---------|-------|---------|
| `agent` | `railway up --service agent` từ thư mục `06-lab-complete/` (build bằng `Dockerfile`, theo `railway.toml`) | Public domain ở trên, healthcheck `/health` |
| `Redis` | Railway Redis database (`railway add --database redis`) | Chỉ truy cập qua private network `redis.railway.internal:6379`, không mở ra internet |

Deployment `d3ffffc0-6723-428f-9914-82533c14839f` — `SUCCESS` (2026-11-26 16:59 +07:00).

## Test Commands

Đặt biến trước khi chạy (lấy key trên Railway: service `agent` → Variables → `AGENT_API_KEY`; **không** ghi key vào repo):

```bash
export BASE=https://agent-production-7cc9ea47.up.railway.app
export AGENT_API_KEY=<key trên Railway>
```

### Health Check
```bash
curl $BASE/health
# Expected: {"status":"ok"}
```

### Readiness (Redis)
```bash
curl $BASE/ready
# Expected: {"status":"ready"}
```

### API Test (with authentication)
```bash
curl -X POST $BASE/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "Hello"}'
# Expected: 200 {"question":"Hello","answer":"..."}
```

### Self-check CP6 (chỉ in mã HTTP, chụp ảnh không lộ key)
```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả thật (2026-11-26, sau khi deploy):

```text
200
200
401
200
```

Body tương ứng:

```text
{"status":"ok"}
{"status":"ready"}
{"detail":"Missing or invalid API key. Include header: X-API-Key: <key>"}
{"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được."}
```

Kiểm tra thêm trên cloud:

```text
Sai key  → 401
Rate limit (RATE_LIMIT_PER_MINUTE=10, 2 request đã dùng ở trên + 12 request liên tiếp):
200 200 200 200 200 200 200 200 429 429 429 429
HTTP/1.1 429 Too Many Requests
retry-after: 26
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60}}
```

→ đúng 10 request thành công trong 60 giây rồi bị chặn, dù agent chạy 2 worker: bộ đếm nằm trong Redis của Railway.

Script chấm với URL đã deploy (chạy trong WSL):

```text
$ python check_production_ready.py --static-only --public-url https://agent-production-7cc9ea47.up.railway.app
     ✅ Public URL: GET https://agent-production-7cc9ea47.up.railway.app/health → 200
```

## Environment Variables Set

Đặt trên Railway (service `agent` → Variables) bằng `railway variable set`, **không** ghi trong code hay repo:

| Biến | Giá trị | Ghi chú |
|------|---------|---------|
| `AGENT_API_KEY` | _(secret, 43 ký tự, sinh ngẫu nhiên bằng `secrets.token_urlsafe(32)`)_ | truyền qua `--stdin`, không xuất hiện trong lệnh hay log |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` | biến tham chiếu của Railway → `redis://default:<password>@redis.railway.internal:6379` |
| `ENVIRONMENT` | `production` | |
| `RATE_LIMIT_PER_MINUTE` | `10` | |
| `DAILY_BUDGET_USD` | `1.0` | |
| `MONTHLY_BUDGET_USD` | `10.0` | |
| `LOG_LEVEL` | `INFO` | |
| `PORT` | _(Railway tự cấp)_ | `CMD` trong Dockerfile nghe `${PORT:-8000}` |

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)

## Ghi chú
- Railway CLI báo cấu hình dạng `railway.toml` (Config as Code) đã deprecated và chỉ được hỗ trợ tới **2026-12-01**. Deployment hiện tại không bị ảnh hưởng; nếu deploy lại sau ngày đó, cần chuyển sang `.railway/railway.ts` (`railway config migrate`) hoặc đặt builder/healthcheck trên dashboard.
- Chi phí: gói Trial ($5 credit), 1 agent + 1 Redis. Sau khi được chấm có thể xoá project (`railway delete`) để không tiêu credit.
