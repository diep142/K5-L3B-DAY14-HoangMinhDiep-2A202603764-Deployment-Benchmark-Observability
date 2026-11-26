# Day 14 Lab - Mission Answers

> Môi trường chạy Part 1–5: Windows 11, Python 3.12.3 (Windows native), Docker Desktop 29.9.3, Docker Compose v5.7.0.
> Mọi output bên dưới là output thật của lệnh đã chạy trên máy này (ngày 2026-11-26).

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found (`01-localhost-vs-production/develop/app.py`)

1. **Hardcode secret trong code** — dòng 17–18:
   `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` và `DATABASE_URL = "postgresql://admin:password123@localhost:5432/mydb"`.
   Push lên GitHub là lộ key + mật khẩu DB, và secret nằm mãi trong lịch sử git.
2. **Log ra secret** — dòng 34: `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Khi chạy thật, log server in ra:
   `[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this` (xem output Exercise 1.2). Ai đọc được log là có key.
3. **Không có config management** — dòng 21–22: `DEBUG = True`, `MAX_TOKENS = 500` cố định trong code, muốn đổi phải sửa code và deploy lại.
4. **`print()` thay vì logging có cấu trúc** — dòng 33, 38: không có level, timestamp, không parse được bằng log aggregator, và in cả nội dung response.
5. **Không có health check** — không có `/health`, `/ready`. Khi gọi thử `GET /health` → `404 Not Found`. Platform không biết agent còn sống để restart.
6. **Bind `host="localhost"`** — dòng 51: chỉ nhận kết nối từ chính máy đó; chạy trong container thì bên ngoài không gọi vào được (cần `0.0.0.0`).
7. **Port cố định 8000** — dòng 52: Railway/Render inject `PORT` qua biến môi trường, app không đọc nên không nhận traffic.
8. **`reload=True` trong code chạy chính** — dòng 53: chế độ dev (file watcher, process reloader) chạy cả ở production, tốn tài nguyên, không ổn định.
9. **Không xử lý SIGTERM / graceful shutdown** — không có lifespan hay signal handler; khi platform tắt container, request đang chạy có thể bị cắt ngang.
10. **Không validate input** — `question: str` nhận qua query string, không giới hạn độ dài; chuỗi rỗng vẫn được chấp nhận.

### Exercise 1.2: Chạy basic version

Lưu ý K5: bản develop nhận `question` qua **query**, không nhận JSON.

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}

$ curl -i http://localhost:8000/health
HTTP/1.1 404 Not Found
{"detail":"Not Found"}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}
```

Log phía server (trích):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [20440] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Đây là câu trả lời từ AI agent (mock). ...
```

**Quan sát:** app "chạy được" nhưng không production-ready: lộ secret trong log, chỉ nghe `localhost`, bật reloader, không có health check.

### Exercise 1.3: So sánh với advanced version (`production/`)

Chạy: `PORT=8000 ENVIRONMENT=development python app.py` (truyền env trực tiếp; `config.py` đọc `os.getenv`, không tự nạp file `.env`).

```text
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":2.1,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T07:25:23.794800+00:00"}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","model":"gpt-4o-mini"}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": ""}'
HTTP/1.1 422 Unprocessable Entity
{"detail":"question field is required"}
```

Log khởi động: `Uvicorn running on http://0.0.0.0:8000` (bind mọi interface), `WARNING:root:OPENAI_API_KEY not set — using mock LLM` (không crash khi thiếu key tuỳ chọn).

| Feature | Basic (develop) | Advanced (production) | Tại sao quan trọng? |
|---------|-----------------|-----------------------|---------------------|
| Config | Hardcode trong code (`DEBUG = True`, `MAX_TOKENS = 500`) | `config.py` đọc env bằng `os.getenv` (`PORT`, `DEBUG`, `LLM_MODEL`...) | Cùng một image chạy được ở dev/staging/prod chỉ bằng đổi env, không sửa code (12-Factor: Config) |
| Secrets | `OPENAI_API_KEY = "sk-..."` trong code, còn in ra log | `os.getenv("OPENAI_API_KEY")`, `.env.example` không chứa giá trị thật; log không ghi secret | Secret trong code/log = lộ qua git và log; phải thu hồi key |
| Host / Port | `localhost:8000` cố định | `HOST=0.0.0.0`, `PORT` từ env | Container và cloud cần bind `0.0.0.0` và nghe đúng `PORT` platform cấp |
| Health check | Không có (`/health` → 404) | `/health` (liveness, 200 + uptime) và `/ready` (readiness, 503 khi chưa sẵn sàng) | Platform/LB biết khi nào restart container, khi nào được gửi traffic |
| Logging | `print()` | `logging` với format JSON (`{"time":..,"level":..,"msg":..}`), log `question_length` thay vì nội dung | Log aggregator (Loki, Datadog) parse/lọc được; không lộ dữ liệu nhạy cảm |
| Shutdown | Đột ngột, không có hook | `lifespan` (startup/shutdown) + handler `SIGTERM` | Hoàn thành request đang chạy, đóng kết nối trước khi container bị tắt |
| Reload / debug | `reload=True` luôn bật | `reload=settings.debug` (mặc định `false`) | Production không chạy file watcher |
| Validation | Không kiểm tra input | `question` rỗng → 422 có thông báo rõ | Trả lỗi rõ ràng thay vì xử lý dữ liệu xấu |
| Fail fast | Không | `validate()` raise lỗi nếu `ENVIRONMENT=production` mà thiếu `AGENT_API_KEY` | Phát hiện cấu hình thiếu ngay khi khởi động |

**Quan sát thêm khi chạy thật:** log JSON của bản production (`"event": "startup"`, `"event": "agent_request"`) **không xuất hiện**. Nguyên nhân: `config.py` gọi `logging.warning(...)` lúc import (trong `validate()`), lệnh này tự cấu hình root logger với level `WARNING`, nên `logging.basicConfig(format=..., level=INFO)` trong `app.py` không còn tác dụng và mọi log INFO bị bỏ. Kiểm tra bằng `python -c "import logging, config; print(logging.getLogger().level)"` → `WARNING`. Bài học cho Part 6: cấu hình logging trước mọi lệnh log, hoặc gắn handler/formatter riêng cho logger của app.

**Chưa kiểm tra được trên Windows:** gửi SIGTERM vào process đang có request (Windows không có SIGTERM như POSIX). Phần graceful shutdown sẽ kiểm tra thật ở Part 5/Part 6 bằng Docker/WSL.

### Checkpoint 1 — tự trả lời

- **Vì sao hardcode secret nguy hiểm?** Code được copy, push, fork, log lại; secret đi theo mọi bản sao và ở mãi trong lịch sử git. Xoá file sau đó không đủ, phải thu hồi key. Đặt secret trong env/secret manager thì code public được mà key vẫn an toàn và đổi key không cần deploy lại code.
- **Vì sao cần health check?** Platform (Railway, Render, Kubernetes, Docker `HEALTHCHECK`) gọi định kỳ để biết process còn sống (liveness → restart nếu chết) và đã sẵn sàng nhận traffic chưa (readiness → load balancer chỉ gửi request khi ready).
- **Vì sao cần graceful shutdown?** Khi deploy bản mới hoặc scale down, platform gửi SIGTERM. Nếu tắt ngay, request đang xử lý (gọi LLM mất vài giây) bị cắt, user nhận lỗi. Graceful shutdown ngừng nhận request mới, xử lý xong request đang chạy, đóng kết nối rồi mới thoát.

## Part 2: Docker

### Exercise 2.1: Dockerfile questions (`02-docker/develop/Dockerfile`)

1. **Base image:** `python:3.11` — bản Python đầy đủ (Debian + build tools), dễ dùng nhưng rất nặng.
2. **Working directory:** `/app` (`WORKDIR /app`); mọi lệnh `COPY`, `RUN`, `CMD` sau đó chạy trong thư mục này.
3. **Vì sao COPY requirements.txt trước?** Docker cache theo từng layer. `requirements.txt` ít đổi, nên layer `RUN pip install` được dùng lại từ cache; sửa `app.py` chỉ làm build lại từ lệnh `COPY app.py` trở đi. Nếu `COPY . .` trước, mỗi lần sửa code đều phải cài lại toàn bộ dependencies.
4. **CMD vs ENTRYPOINT:** `ENTRYPOINT` là chương trình cố định của container; `CMD` là lệnh/tham số mặc định, bị thay thế khi gõ `docker run image <lệnh khác>`. Dùng cùng nhau thì `CMD` trở thành tham số mặc định cho `ENTRYPOINT`. Dockerfile này chỉ có `CMD ["python", "app.py"]` (exec form → python là PID 1, nhận được SIGTERM).

### Exercise 2.2: Build và run

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .     # build từ gốc repo
real    1m46.533s

$ docker run -d --name p2-dev -p 8000:8000 my-agent:develop

$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "What is Docker?"}'
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}

$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"     # bản develop nhận query (lưu ý K5 số 3)
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":1.1,"container":true}

$ docker exec p2-dev whoami
root
```

Image develop chạy bằng **root** (không có lệnh `USER`).

### Exercise 2.3: Multi-stage build (`02-docker/production/Dockerfile`)

- **Stage 1 (`builder`)**: từ `python:3.11-slim`, cài `gcc`, `libpq-dev`, rồi `pip install --user` vào `/root/.local`. Stage này có compiler/build tools và **không** được deploy.
- **Stage 2 (`runtime`)**: lại từ `python:3.11-slim`, tạo user `appuser`, chỉ `COPY --from=builder /root/.local` (package đã cài) + `main.py` + `utils/mock_llm.py`, chạy bằng `USER appuser`, có `HEALTHCHECK`, `CMD uvicorn ... --workers 2`.
- **Vì sao nhỏ hơn?** (1) base `slim` thay vì bản đầy đủ; (2) `gcc`, header, apt cache, pip cache nằm ở stage builder và bị bỏ lại; (3) image cuối chỉ chứa layer của stage cuối.

```text
$ docker build --progress=plain -f 02-docker/production/Dockerfile -t my-agent:advanced .
real    1m36.815s

$ docker images my-agent
IMAGE               ID             DISK USAGE   CONTENT SIZE
my-agent:advanced   1e7009903282        240MB         57.4MB
my-agent:develop    64c413d873eb       1.67GB          426MB

$ docker run -d --name p2-adv -p 8000:8000 my-agent:advanced
$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "What is Docker?"}'
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.6,"version":"2.0.0","timestamp":"2026-11-26T07:57:16.099824"}
$ docker exec p2-adv whoami
appuser
$ docker ps --filter name=p2-adv --format '{{.Status}}'
Up 8 seconds (healthy)
```

Kích thước đo được (Docker Desktop dùng containerd image store nên in 2 cột; `DISK USAGE` là dung lượng đã giải nén trên đĩa, `CONTENT SIZE` là dung lượng nén của các layer):

| Image | DISK USAGE | CONTENT SIZE |
|-------|-----------:|-------------:|
| `my-agent:develop` (`python:3.11`, single-stage) | 1.67 GB | 426 MB |
| `my-agent:advanced` (`python:3.11-slim`, multi-stage) | 240 MB | 57.4 MB |
| **Giảm** | **(1670 − 240) / 1670 = 85.6 %** | **(426 − 57.4) / 426 = 86.5 %** |

- Develop: 1.67 GB · Production: 240 MB · Chênh lệch: **giảm 85.6 %** (≈ 7 lần nhỏ hơn).
- Image production còn chạy bằng user non-root `appuser` và có `HEALTHCHECK` (Docker báo `healthy`).

Quan sát: log JSON của `main.py` dạng `{"time":...,"msg":"{"event": "request", "q_len": 15}"}` — chuỗi JSON lồng vào trường `msg` bằng format string nên dấu `"` không được escape, **dòng log không phải JSON hợp lệ**. Part 6 phải dựng JSON bằng `json.dumps` cho cả dòng.

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

Chạy (theo lưu ý K5 số 5 và 7): `touch .env.local` (file trống, nằm trong `.gitignore`) rồi `docker compose -p k5-day14-docker up -d --build`.

```text
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 15 seconds (healthy)   8000/tcp
nginx     nginx:alpine            Up 15 seconds             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 26 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 26 seconds (healthy)   6379/tcp
```

**Sơ đồ kiến trúc:**

```text
                 Host :80 / :443
                        │
                        ▼
              ┌───────────────────┐
              │  nginx:alpine     │  reverse proxy + LB, rate limit 10 r/s/IP,
              │  (172.19.0.5)     │  security headers, /health không rate limit
              └─────────┬─────────┘
                        │ proxy_pass http://agent:8000   (network "internal", bridge)
                        ▼
              ┌───────────────────┐
              │  agent (FastAPI)  │  build từ 02-docker/production/Dockerfile, target runtime
              │  (172.19.0.4)     │  KHÔNG publish port ra host
              └────┬─────────┬────┘
   REDIS_URL=redis://redis:6379/0   QDRANT_URL=http://qdrant:6333
                   ▼         ▼
     ┌────────────────┐ ┌────────────────────┐
     │ redis:7-alpine │ │ qdrant:v1.9.0      │
     │ (172.19.0.2)   │ │ (172.19.0.3)       │
     │ volume redis_data│ volume qdrant_data │
     └────────────────┘ └────────────────────┘
```

- **Service được start:** `redis`, `qdrant` trước; `agent` chờ cả hai `service_healthy` (`depends_on.condition`); `nginx` start sau `agent`.
- **Giao tiếp:** cả 4 container chung network `internal`; gọi nhau bằng **tên service** qua DNS nội bộ của Docker (`agent:8000`, `redis:6379`, `qdrant:6333`). Chỉ `nginx` publish port ra host; agent, redis, qdrant chỉ truy cập được từ trong network.

Test:

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block
{"status":"ok","uptime_seconds":27.4,"version":"2.0.0","timestamp":"2026-11-26T07:59:05.555680"}

$ curl -i http://localhost/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
X-Frame-Options: DENY
{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -s -o /dev/null -w '%{http_code}\n' --max-time 3 http://localhost:8000/health   # gọi thẳng agent
000        # không kết nối được: agent không mở port ra host, chỉ đi qua Nginx
```

Header `Server: nginx` (không có version, do `server_tokens off`) và các security header cho thấy request đã đi qua Nginx. Dọn: `docker compose -p k5-day14-docker down`.

### Checkpoint 2 — debug container

- `docker logs <container>` xem stdout/stderr (đã dùng để xem log uvicorn của `p2-dev`, `p2-adv`).
- `docker exec -it <container> sh` vào trong container (đã dùng `docker exec ... whoami` để kiểm tra user).
- `docker compose -p <project> ps` / `logs <service>` cho cả stack.

## Part 3: Cloud Deployment

> Theo CHECKPOINTS (CP6), lớp K5 deploy **agent Part 6** (`06-lab-complete/`) sau khi Part 6 đạt `PASS 12/12`, không deploy app mẫu `03-cloud-deployment/`. Chi tiết đầy đủ: [DEPLOYMENT.md](DEPLOYMENT.md).

### Exercise 3.1: Deploy Railway (nền tảng chính)

- Platform chính: **Railway** (Trial), project `day14-agent`, service `agent` + database `Redis`
- URL: **https://agent-production-7cc9ea47.up.railway.app**
- Screenshot: [dashboard](screenshots/dashboard.png) · [running](screenshots/running.png) · [test](screenshots/test.png)

Các bước đã chạy (Railway CLI 5.75.0, trong `06-lab-complete/`; thay `railway variables set` cũ bằng cú pháp mới `railway variable set`):

```bash
railway init --name day14-agent
railway add --database redis
railway add --service agent
python -c "import secrets,sys; sys.stdout.write(secrets.token_urlsafe(32))" | railway variable set AGENT_API_KEY --stdin --service agent --skip-deploys
railway variable set 'REDIS_URL=${{Redis.REDIS_URL}}' ENVIRONMENT=production RATE_LIMIT_PER_MINUTE=10 \
  DAILY_BUDGET_USD=1.0 MONTHLY_BUDGET_USD=10.0 LOG_LEVEL=INFO --service agent --skip-deploys
railway up --service agent --ci        # build Dockerfile trên Railway → "Deploy complete"
railway domain --service agent         # → https://agent-production-7cc9ea47.up.railway.app
```

`REDIS_URL` trỏ tới `redis.railway.internal:6379` (private network), Redis không mở ra internet.

**4 lệnh tự kiểm CP6** (`BASE` = URL trên, `AGENT_API_KEY` lấy từ Railway, không in ra):

```text
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     → 200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      → 200
$ curl ... -X POST "$BASE/ask" (không key)                     → 401
$ curl ... -X POST "$BASE/ask" -H "X-API-Key: $AGENT_API_KEY"  → 200
```

Thêm: sai key → 401; rate limit trên cloud: 10 request thành công trong 60s rồi `429` kèm `retry-after: 26`. `python check_production_ready.py --public-url <URL>` → `✅ Public URL: GET .../health → 200`.

Log trên Railway (`railway logs --service agent`) — Railway tự parse log JSON của app thành field:

```text
[INFO]  ts="2026-11-26T10:01:32.027+00:00" logger="agent" event="request" method="POST" path="/ask" status=429 ms=10.7
```

**Cách xem log / đặt env trên cloud (Checkpoint 3):** `railway logs --service agent` (hoặc tab Deployments → View logs); biến môi trường ở tab Variables của service hoặc `railway variable list/set --service agent`; đổi biến thì Railway tự redeploy.

### Exercise 3.2: Render (nền tảng còn lại)

Không deploy thêm lên Render; lấy điểm mục "nền tảng còn lại" bằng **so sánh `railway.toml` với `render.yaml`** (2 bảng dưới). `06-lab-complete/render.yaml` vẫn được viết đúng chuẩn (script chấm kiểm tra ✅) để có thể deploy Render bằng Blueprint nếu cần.

### So sánh `railway.toml` với `render.yaml` của chính agent Part 6 (`06-lab-complete/`)

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|-----------|----------------|---------------|-------------|
| Phạm vi | Cấu hình build/deploy cho **1 service** (`agent`) | Blueprint khai báo **2 service**: `web` (agent) + `keyvalue` (Redis) | Render tạo cả hạ tầng từ file; trên Railway Redis tạo bằng `railway add --database redis` rồi nối bằng biến tham chiếu |
| Build | `builder = "DOCKERFILE"`, `dockerfilePath = "Dockerfile"` | `runtime: docker`, `dockerfilePath: ./Dockerfile`, `dockerContext: .`, `rootDir: 06-lab-complete` | Render đọc Blueprint từ repo GitHub nên phải chỉ ra thư mục con; Railway `railway up` upload thẳng thư mục hiện tại |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout = 30` | `healthCheckPath: /health` | Cùng ý nghĩa, khác tên khoá |
| Restart | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries = 3` | (không có, Render tự quản lý) | |
| Secret `AGENT_API_KEY` | Không ghi trong file; đặt bằng `railway variable set --stdin` | `generateValue: true` (Render tự sinh, không ghi giá trị) | Cả hai đều không để secret trong repo |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` đặt trên dashboard/CLI | `fromService: {type: keyvalue, name: day14-redis, property: connectionString}` | Cả hai dùng tham chiếu, không chép connection string |
| Biến thường | Đặt bằng CLI | Ghi thẳng `value:` trong `envVars` | Render muốn file mô tả đủ cấu hình |
| Plan / region / auto deploy | Chọn trên dashboard | `plan: free`, `region: singapore`, `autoDeploy: true` | |
| `PORT` | Railway cấp, Dockerfile nghe `${PORT:-8000}` | Render cấp, cùng Dockerfile | Dùng chung một Dockerfile cho cả hai nền tảng |

### So sánh `railway.toml` với `render.yaml` (bản mẫu trong `03-cloud-deployment/`, Exercise 3.2)

| Khía cạnh | `railway/railway.toml` | `render/render.yaml` | Vì sao khác |
|-----------|------------------------|----------------------|-------------|
| Định dạng | TOML, chỉ mô tả **1 service** | YAML Blueprint, mô tả **nhiều service** trong 1 file (`web` + `redis`) | Render dùng Blueprint làm Infrastructure-as-Code cho cả hệ thống; Railway tạo DB/Redis bằng dashboard/CLI rồi nối bằng biến |
| Build | `builder = "NIXPACKS"` (tự nhận diện Python) | `runtime: python` + `buildCommand: pip install -r requirements.txt` | Railway tự đoán cách build; Render yêu cầu khai báo rõ |
| Start | `startCommand = "uvicorn app:app --host 0.0.0.0 --port $PORT"` | `startCommand: uvicorn app:app --host 0.0.0.0 --port $PORT` | Giống nhau: cả hai inject `PORT` |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout = 30` | `healthCheckPath: /health` | Cùng khái niệm, khác tên khoá (`healthcheckPath` vs `healthCheckPath`) |
| Restart | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries = 3` | Không khai báo (Render tự quản lý) | Railway cho cấu hình restart policy trong file |
| Biến môi trường / secret | Không ghi trong file; đặt bằng `railway variables set ...` | Ghi **tên** biến trong `envVars`; secret dùng `sync: false` (nhập tay trên dashboard) hoặc `generateValue: true` (Render tự sinh) | Render muốn file mô tả đủ hạ tầng nhưng vẫn không chứa giá trị secret |
| Region / plan | Không có trong file | `region: singapore`, `plan: free` | Render khai báo trong Blueprint; Railway chọn trên dashboard |
| Auto deploy | Theo cấu hình project trên Railway | `autoDeploy: true` (deploy khi push GitHub) | |
| Redis | Không có | `- type: redis` (`name: agent-cache`, `maxmemoryPolicy: allkeys-lru`) | Xem dòng "Định dạng" |

### Exercise 3.3: Pipeline CI/CD Cloud Run (`cloudbuild.yaml` + `service.yaml`)

1. **test**: Cloud Build chạy container `python:3.11-slim`, cài `requirements.txt` + `pytest` và chạy `pytest tests/`; test fail thì pipeline dừng, không build.
2. **build**: `docker build` gắn 2 tag `gcr.io/$PROJECT_ID/ai-agent:$COMMIT_SHA` và `:latest`, dùng `--cache-from ...:latest` để tận dụng layer cache (`waitFor: [test]`).
3. **push**: đẩy cả 2 tag lên Container Registry (`waitFor: [build]`).
4. **deploy**: `gcloud run deploy ai-agent` với image theo `$COMMIT_SHA` (truy vết được bản nào đang chạy), region `asia-southeast1`, `min-instances=1` (tránh cold start), `max-instances=10`, 512Mi / 1 CPU, timeout 60s; `ENVIRONMENT=production` qua `--set-env-vars`, `OPENAI_API_KEY` lấy từ **Secret Manager** qua `--set-secrets`.
5. `service.yaml` là bản khai báo (IaC) của chính service đó: autoscale 1–10 instance, `containerConcurrency: 80`, secret `OPENAI_API_KEY`/`AGENT_API_KEY` đọc bằng `secretKeyRef`, `livenessProbe` gọi `/health` mỗi 30s và `startupProbe` gọi `/ready` (tối đa 10 lần × 3s) trước khi nhận traffic.

## Part 4: API Security

Ghi chú: token JWT trong mọi output dưới đây đã được che (`<TOKEN_REDACTED>`).

### Exercise 4.1: API Key authentication (`04-api-gateway/develop/app.py`)

- **Key được check ở đâu?** Hàm dependency `verify_api_key` (dòng 39–54), dùng `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36) và gắn vào endpoint bằng `_key: str = Depends(verify_api_key)` (dòng 70). Giá trị đúng đọc từ env `AGENT_API_KEY` (dòng 35).
- **Sai key thì sao?** Thiếu header → `401 Missing API key`; có header nhưng sai → `403 Invalid API key` (dòng 49–53). Lưu ý: hợp đồng của Part 6 yêu cầu **cả thiếu và sai đều trả 401**.
- **Rotate key thế nào?** Đổi giá trị biến môi trường `AGENT_API_KEY` trên platform rồi restart/redeploy; code không đổi. Muốn rotate không downtime thì cho phép đồng thời 2 key (key cũ + key mới) trong thời gian chuyển tiếp, báo client đổi sang key mới, sau đó gỡ key cũ.
- Điểm yếu: nếu không đặt env thì app dùng giá trị mặc định `"demo-key-change-in-production"` (dòng 35), và khi chạy `python app.py` còn in key ra console (dòng 91) — không nên làm ở production.

Chạy: `AGENT_API_KEY=secret-key-123` + uvicorn, cổng 8000.

```text
### Không có key
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

### Sai key
$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

### Đúng key
$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}

### /health là public
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok"}
```

### Exercise 4.2: JWT authentication (`04-api-gateway/production/`)

**JWT flow (`auth.py`):**
1. Client `POST /auth/token` với `{"username","password"}` → `authenticate_user` so với `DEMO_USERS` (sai → 401).
2. `create_token` ký payload `{"sub": username, "role": role, "iat", "exp": now + 60 phút}` bằng HS256 với `JWT_SECRET` (env).
3. Client gửi `Authorization: Bearer <token>`; `verify_token` gọi `jwt.decode` để kiểm chữ ký + hạn: thiếu header → 401, hết hạn → 401, token không hợp lệ → 403. Server **không cần tra database** mỗi request vì thông tin user và role nằm trong token đã ký.

```text
### Sai mật khẩu
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"wrong"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

### Lấy token (student / demo123)
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
{"access_token":"<TOKEN_REDACTED>","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer <REDACTED>..."}

### Không có token
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

### Token giả
$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer abc.def.ghi" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

### Token hợp lệ
$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.","usage":{"requests_remaining":9,"budget_remaining_usd":1.9e-05}}
```

### Exercise 4.3: Rate limiting (`rate_limiter.py`)

- **Algorithm:** Sliding Window (log) — mỗi user có một `deque` timestamp; mỗi lần check xoá timestamp cũ hơn 60s, đếm số còn lại, đủ `max_requests` thì trả 429 kèm `Retry-After` (tính từ timestamp cũ nhất), chưa đủ thì thêm timestamp hiện tại.
- **Limit:** `rate_limiter_user = RateLimiter(max_requests=10, window_seconds=60)` → **10 request/phút** cho role `user`; `rate_limiter_admin` → 100 request/phút.
- **Bypass cho admin:** `app.py` dòng 141 chọn `rate_limiter_admin if role == "admin" else rate_limiter_user`; role lấy từ JWT. Tài khoản `teacher` có role `admin` nên dùng limit 100/phút. Thử thật: 15 request liên tiếp bằng token của `teacher` → `200 ×15`.
- **Hạn chế:** state nằm trong RAM của process → chạy nhiều worker/instance thì mỗi nơi đếm riêng, restart là mất. Production cần lưu trong Redis (đây là việc của Part 6).

Vòng lặp với token của `student` (request "Explain JWT" ở trên đã tính là request thứ 1):

```text
--- Request 1 → HTTP/1.1 200 OK   "requests_remaining":8
--- Request 2 → HTTP/1.1 200 OK   "requests_remaining":7
--- Request 3 → HTTP/1.1 200 OK   "requests_remaining":6
--- Request 4 → HTTP/1.1 200 OK   "requests_remaining":5
--- Request 5 → HTTP/1.1 200 OK   "requests_remaining":4
--- Request 6 → HTTP/1.1 200 OK   "requests_remaining":3
--- Request 7 → HTTP/1.1 200 OK   "requests_remaining":2
--- Request 8 → HTTP/1.1 200 OK   "requests_remaining":1
--- Request 9 → HTTP/1.1 200 OK   "requests_remaining":0
--- Request 10
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795678884
retry-after: 56
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":56}}
--- Request 11 → HTTP/1.1 429 Too Many Requests (retry-after: 56)
--- Request 12 → HTTP/1.1 429 Too Many Requests (retry-after: 55)
```

Tổng: 10 request thành công trong 60s rồi bị chặn, khớp limit 10/phút. `GET /me/usage` sau đó:
`{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":304,"cost_usd":0.000188,"budget_usd":1.0,"budget_remaining_usd":0.999812,"budget_used_pct":0.0}`

Quan sát: trường `budget_remaining_usd` trong response của `/ask` thực ra là **chi phí đã dùng** (`usage.total_cost_usd`, `app.py` dòng 160), tăng dần 1.9e-05 → 0.000188, không phải số tiền còn lại. Con số đúng xem ở `/me/usage`.

### Exercise 4.4: Cost guard

**Cách bản mẫu (`cost_guard.py`) làm:**
- Ước lượng token: `input = số từ câu hỏi × 2`, `output = số từ câu trả lời × 2` (`app.py` dòng 151–152); giá $0.15/1M input, $0.60/1M output (gpt-4o-mini).
- `check_budget(user)` chạy **trước** khi gọi LLM: tổng toàn hệ thống ≥ $10/ngày → 503; chi phí của user hôm nay ≥ $1 → **402 Payment Required**; ≥ 80% → log cảnh báo.
- `record_usage(user, in, out)` chạy **sau** khi gọi LLM: cộng token, cộng chi phí toàn cục. Record reset theo ngày (`day != today` → tạo record mới).
- Hạn chế: lưu trong dict của process (mất khi restart, không chia sẻ giữa instance).

Kiểm chứng nhánh 402 (budget thật $1/ngày quá lớn để chạm bằng curl): gọi trực tiếp class `CostGuard` của module này với budget nhỏ:

```text
$ python -c "from cost_guard import CostGuard; g = CostGuard(daily_budget_usd=0.0001) ..."
request 1: 200, cost tích luỹ = 2.5e-05
request 2: 200, cost tích luỹ = 5.1e-05
request 3: 200, cost tích luỹ = 7.6e-05
request 4: 200, cost tích luỹ = 0.000102
request 5: HTTP 402 {'error': 'Daily budget exceeded', 'used_usd': 0.000102, 'budget_usd': 0.0001, 'resets_at': 'midnight UTC'}
```

**Cách làm với Redis (theo yêu cầu đề: $10/tháng/user, reset đầu tháng):**

```python
from datetime import datetime, timezone
from fastapi import HTTPException

MONTHLY_BUDGET_USD = 10.0

def check_budget(r, user_id: str, estimated_cost: float) -> bool:
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    key = f"budget:{user_id}:{month}"          # key theo tháng → sang tháng mới tự thành key mới = reset
    current = float(r.get(key) or 0)
    if current + estimated_cost > MONTHLY_BUDGET_USD:
        return False                            # endpoint đổi thành HTTPException(402)
    r.incrbyfloat(key, estimated_cost)          # atomic, mọi instance cùng cộng vào 1 key
    r.expire(key, 32 * 24 * 3600)               # tự dọn sau ~1 tháng
    return True
```

- Key chứa tháng (`2026-11`) nên reset đầu tháng không cần cron.
- `INCRBYFLOAT` là atomic, nhiều worker/instance cộng đồng thời không bị mất số.
- Kiểm tra **trước** khi gọi LLM (chặn sớm), ghi chi phí thật **sau** khi có token thật.

**Vì sao cần cả rate limit và cost guard?** Rate limit chặn **tốc độ** (chống spam/DoS, chia đều tài nguyên); cost guard chặn **tổng tiền**. Một user gửi 10 request/phút vẫn hợp lệ với rate limit nhưng nếu mỗi request là prompt rất dài thì vẫn đốt hết ngân sách; ngược lại cost guard không ngăn được hàng nghìn request rẻ làm quá tải server.

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

Bản develop đã có sẵn 2 endpoint:
- `GET /health` (liveness, dòng 104–144): luôn trả 200 khi process còn chạy, kèm `uptime`, `version`, và check bộ nhớ bằng `psutil` (`degraded` nếu RAM dùng ≥ 90%).
- `GET /ready` (readiness, dòng 147–168): 503 khi `_is_ready = False` (đang khởi động hoặc đang shutdown), 200 kèm số request đang xử lý.

```text
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"degraded","uptime_seconds":2.2,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T07:41:36.429009+00:00","checks":{"memory":{"status":"degraded","used_percent":95.3}}}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}

$ curl -i -X POST "http://localhost:8000/ask?question=Long%20task"
HTTP/1.1 200 OK
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}
```

Quan sát:
- `/health` báo `degraded` vì RAM máy lúc test đang dùng 95.3%, nhưng **vẫn trả HTTP 200**: liveness chỉ trả lời "process còn sống không"; nếu trả non-200 vì RAM cao thì platform sẽ restart container vô ích.
- `in_flight_requests: 1` là chính request `/ready` đang được middleware `track_requests` đếm.

**Liveness khác readiness ở đâu?** Liveness (`/health`) fail → platform **restart** container. Readiness (`/ready`) fail → load balancer **ngừng gửi traffic** vào instance đó nhưng không restart (vd đang khởi động, đang shutdown, mất kết nối Redis/DB). Nếu gộp làm một, mất Redis tạm thời sẽ khiến mọi container bị restart liên tục dù process vẫn khoẻ.

### Exercise 5.2: Graceful shutdown

Bản develop đã có sẵn: `lifespan` (shutdown: đặt `_is_ready = False` → `/ready` trả 503, rồi chờ tối đa 30s cho `_in_flight_requests` về 0), middleware `track_requests` đếm request đang chạy, `uvicorn.run(..., timeout_graceful_shutdown=30)`, và `handle_sigterm` chỉ ghi log.

Signal handler hoàn chỉnh theo 4 bước của đề (cách bản develop và uvicorn đang làm):

```python
def shutdown_handler(signum, frame):
    # 1. Ngừng nhận request mới  → uvicorn đóng socket listen; _is_ready = False để /ready trả 503,
    #                               load balancer rút instance khỏi pool
    # 2. Hoàn thành request đang chạy → chờ _in_flight_requests == 0 (tối đa timeout_graceful_shutdown)
    # 3. Đóng kết nối              → lifespan shutdown: đóng Redis/DB client
    # 4. Thoát                     → process exit code 0
    logger.info(f"Received signal {signum}")
```

Windows không gửi được SIGTERM như POSIX, nên test chạy trong container Linux `python:3.11-slim` (mount thư mục `develop/`, chạy `python app.py`, gửi `POST /ask?question=Long task` — mock LLM ở bài này trễ 3s — rồi `kill -TERM` sau 0.5s):

```text
== app PID 10, gửi request rồi SIGTERM sau 0.5s
== request đang chạy: HTTP 200 sau 3.04s, body={"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
== process thoát với exit code 0 sau 2.99s kể từ SIGTERM
== log app:
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
INFO:     Shutting down
INFO:     127.0.0.1:46844 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 08:00:50,898 INFO 🔄 Graceful shutdown initiated...
2026-11-26 08:00:50,899 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [10]
2026-11-26 08:00:50,899 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

**Quan sát:** request có hoàn thành — trả 200 sau 3.04s dù SIGTERM đến ở giây 0.5; process chờ request xong (2.99s) rồi mới thoát với exit code 0. Thứ tự log: `Shutting down` (ngừng nhận request mới) → request 200 → lifespan shutdown → `Finished`.
Dòng `Received signal 15` của `handle_sigterm` xuất hiện **cuối cùng**: `uvicorn.run()` cài handler riêng đè lên handler đăng ký lúc import, xử lý shutdown, rồi mới khôi phục handler cũ và phát lại signal. Nghĩa là graceful shutdown thực sự do uvicorn làm; nếu tự viết handler mà không để uvicorn xử lý (hoặc không gọi lại handler của uvicorn) thì server sẽ không tắt êm.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

Bản production đã stateless: session/history lưu trong Redis bằng `save_session` → `SETEX session:<id>` TTL 3600s, đọc bằng `GET` (dòng 59–73); history giữ tối đa 20 message (dòng 86–87). Dict `_memory_store` chỉ là fallback khi không kết nối được Redis (và log `Storage: In-memory ⚠️`).

**Vì sao?** Mỗi instance là một process riêng với RAM riêng. Nếu history nằm trong dict của instance A thì request tiếp theo được LB gửi sang instance B sẽ không thấy history; instance restart/scale down thì mất hết. Đưa state ra Redis dùng chung thì instance nào cũng phục vụ được bất kỳ request nào, và thêm/bớt/restart instance không mất dữ liệu.

### Exercise 5.4: Load balancing

Chạy (lưu ý K5 số 7): `touch .env.local` rồi `docker compose -p k5-day14-scaling up -d --build --scale agent=3`.

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 13 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-2   Up 13 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-3   Up 12 seconds (healthy)   8000/tcp
k5-day14-scaling-nginx-1   Up 12 seconds             0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 24 seconds (healthy)   6379/tcp
```

10 request `POST http://localhost:8080/chat` (header `X-Served-By` do Nginx thêm + `served_by` trong body):

```text
Request 1: upstream=172.19.0.4:8000 "served_by":"instance-b499ea" "storage":"redis"
Request 2: upstream=172.19.0.3:8000 "served_by":"instance-3bffea" "storage":"redis"
Request 3: upstream=172.19.0.5:8000 "served_by":"instance-3e95ba" "storage":"redis"
Request 4: upstream=172.19.0.4:8000 "served_by":"instance-b499ea" "storage":"redis"
Request 5: upstream=172.19.0.3:8000 "served_by":"instance-3bffea" "storage":"redis"
Request 6: upstream=172.19.0.5:8000 "served_by":"instance-3e95ba" "storage":"redis"
Request 7: upstream=172.19.0.4:8000 "served_by":"instance-b499ea" "storage":"redis"
Request 8: upstream=172.19.0.3:8000 "served_by":"instance-3bffea" "storage":"redis"
Request 9: upstream=172.19.0.5:8000 "served_by":"instance-3e95ba" "storage":"redis"
Request 10: upstream=172.19.0.4:8000 "served_by":"instance-b499ea" "storage":"redis"
```

Nginx phân phối **round-robin** đều cho 3 instance (4/3/3 request). Docker DNS phân giải `agent` thành 3 IP, Nginx đưa cả 3 vào upstream `agent_cluster`.

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
============================================================
Stateless Scaling Demo
============================================================

Session ID: 245799dd-1a67-4895-bfa4-acd483f20331

Request 1: [instance-3bffea]
  Q: What is Docker?
Request 2: [instance-3e95ba]
  Q: Why do we need containers?
Request 3: [instance-b499ea]
  Q: What is Kubernetes?
Request 4: [instance-3bffea]
  Q: How does load balancing work?
Request 5: [instance-3e95ba]
  Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-3e95ba', 'instance-3bffea', 'instance-b499ea'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  [user]: Why do we need containers?...
  ... (đủ 5 cặp user/assistant)

✅ Session history preserved across all instances via Redis!
```

**Giải thích:** 5 câu trong **cùng một session** được 3 instance khác nhau xử lý (request 1 và 4 cùng `instance-3bffea`, ...), nhưng history đọc lại đủ **10 message** (5 câu hỏi + 5 trả lời) đúng thứ tự. Mỗi instance đọc/ghi history vào cùng key `session:<id>` trong Redis, nên không instance nào cần "nhớ" gì trong RAM.

**Thí nghiệm thêm — tắt 1 instance giữa session** (`test_stateless.py` không tự kill instance; đề CODE_LAB có yêu cầu nên tự làm):

```text
session=c4143f77-805e-4f18-b90e-11dc2fd5d447      # Turn 1 gửi trước khi tắt
$ docker stop k5-day14-scaling-agent-1
docker stop agent-1 mất 0.83s, exit code=0
Turn 2..6: HTTP 200 (cả 5)
Turn 7: instance-b499ea | HTTP 200 0.151723s
Turn 8: instance-3e95ba | HTTP 200 0.137272s
Turn 9: instance-b499ea | HTTP 200 0.169834s
Turn 10: instance-3e95ba | HTTP 200 0.127631s
Turn 11: instance-b499ea | HTTP 200 0.167105s
Turn 12: instance-3e95ba | HTTP 200 0.147205s
history count = 20
```

- Sau khi tắt `agent-1` (`instance-3bffea`), mọi request vẫn 200, chỉ còn 2 instance còn lại phục vụ; history không mất (Turn 1 ghi khi còn 3 instance vẫn có trong history — sau Turn 6: `['Turn 1', ..., 'Turn 6']`, 12 message). Sau Turn 12 còn 20 message vì code giữ tối đa 20 message (10 lượt gần nhất), không phải mất dữ liệu.
- `docker stop` nhận SIGTERM và tắt êm trong 0.83s với exit code 0 (log: `Instance instance-3bffea shutting down` → `Application shutdown complete`).
- Log Nginx có **1** dòng `upstream timed out ... upstream: "http://172.19.0.3:8000/chat"`: request đầu tiên tới instance đã chết bị timeout kết nối, Nginx tự chuyển sang instance khác (`proxy_next_upstream error timeout http_503`) nên client vẫn nhận 200. Hạn chế: Nginx OSS không chủ động health-check upstream, chỉ phát hiện instance chết khi request lỗi.

Dọn: `docker compose -p k5-day14-scaling down`.

### Checkpoint 5 — tự trả lời

- **Liveness vs readiness:** xem Exercise 5.1.
- **Vì sao state trong RAM hỏng khi nhiều instance?** Xem Exercise 5.3 — chứng minh thực tế ở 5.5: 5 request rơi vào 3 instance khác nhau mà history vẫn đủ chỉ vì nằm trong Redis.

## Part 6: Final Project — output `check_production_ready.py`

Môi trường chấm: **WSL2 Ubuntu**, Python 3.12.3 (`os.name = posix`), venv `~/day14-venv` cài đúng `06-lab-complete/requirements.txt` (fastapi 0.115.0, uvicorn 0.30.0, redis 5.1.0, pydantic 2.9.0), Docker 29.9.3 qua WSL integration.

Lệnh: `cd 06-lab-complete && python check_production_ready.py` (chế độ đầy đủ, không `--skip-docker`/`--static-only`). Script không bị sửa.

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Chi tiết đáng chú ý trong output đầy đủ:

```text
✅ Docker: build image thành công — 53s
✅ Docker: image < 500 MB — 273 MB
✅ Khi chạy: vượt giới hạn → 429 — 429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)
✅ Khi chạy: state nằm trong Redis — restart agent vẫn bị 429
✅ Khi chạy: hết budget → 402 — 402 ở request thứ 1
✅ Khi chạy: mọi dòng log của app là JSON hợp lệ — 17 dòng JSON
✅ Khi chạy: SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0
✅ Docker: `docker stop` tắt êm (exit code 0, < 10s) — exit code 0, 0.7s
```

### Thiết kế từng thành phần

| File | Làm gì | Tiêu chí |
|------|--------|----------|
| `app/config.py` | Dataclass `Settings`, mọi field đọc `os.getenv` (`PORT`, `ENVIRONMENT`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`). `AGENT_API_KEY` mặc định rỗng → không có secret trong code | 9 |
| `app/redis_client.py` | `redis.from_url(..., socket_connect_timeout=1, socket_timeout=1)` — chỉ tạo pool, không kết nối lúc import nên app khởi động được khi chưa có Redis; `redis_healthy()` ping, lỗi → `False` | 5 |
| `app/auth.py` | `APIKeyHeader(name="X-API-Key", auto_error=False)`; thiếu, sai, hoặc server chưa đặt key → **401** (không để FastAPI trả 403/422); so sánh bằng `secrets.compare_digest` | 6 |
| `app/rate_limiter.py` | Sliding window 60s bằng Redis sorted set theo từng API key: `ZREMRANGEBYSCORE` → `ZCARD` → vượt thì **429** + `Retry-After` → `ZADD` + `EXPIRE`. Tên key là hash SHA-256 của API key (không lưu key rõ trong Redis) | 7 |
| `app/cost_guard.py` | `check_budget()` đọc `cost:daily:<YYYY-MM-DD>` và `cost:monthly:<YYYY-MM>` (UTC), đạt `DAILY_BUDGET_USD` hoặc `MONTHLY_BUDGET_USD` → **402**. `record_cost()` tính theo `PRICE_*_PER_1K` và `INCRBYFLOAT` (atomic) + `EXPIRE` | 8 |
| `app/main.py` | `JsonFormatter` (`json.dumps` cả dòng) gắn handler riêng cho logger `agent` (không dùng `basicConfig` — tránh lỗi đã gặp ở Part 1); middleware log mỗi request (method, path, status, ms); `/health` luôn 200; `/ready` 503 khi Redis chết; `/ask`: `Depends(verify_api_key)` → `check_rate_limit` → `check_budget` → LLM → `record_cost`; exception handler: `RedisError` → 503 JSON, lỗi khác → 500 JSON, **không trả stack trace**; `lifespan` đóng Redis pool khi shutdown | 4, 5, 6, 7, 8, 10, 11 |
| `Dockerfile` | 2 stage `python:3.11-slim`: builder cài vào venv `/opt/venv`, runtime chỉ copy venv + `app/` + `utils/`; user `app` (non-root); `HEALTHCHECK` bằng `urllib`; `CMD ["sh","-c","exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 2"]` — `exec` để uvicorn là PID 1 nhận SIGTERM | 1, 11, 12 |
| `.dockerignore` | `.env`, `.env.*` (giữ `.env.example`), `__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.git/`, tài liệu, script chấm, `benchmark-observability/` | 3 |
| `docker-compose.yml` | `agent` (build `.`, port 8000, `env_file: .env` `required: false`, `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: service_healthy`) + `redis:7-alpine` (healthcheck `redis-cli ping`, volume AOF) | 2 |
| `.env.example` | Liệt kê đủ biến, `AGENT_API_KEY=` để trống | 9 |
| `railway.toml` | `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`, restart `ON_FAILURE` | 12 |
| `render.yaml` | `type: web`, `runtime: docker`, `rootDir: 06-lab-complete`, `healthCheckPath: /health`, `AGENT_API_KEY` dùng `generateValue: true`, `REDIS_URL` lấy từ service `keyvalue` cùng Blueprint | 12 |

**Graceful shutdown:** không tự đăng ký signal handler (để không đè handler của uvicorn). uvicorn nhận SIGTERM → ngừng nhận kết nối mới → chờ request đang chạy xong → chạy phần shutdown của `lifespan` (đóng Redis pool, log `shutdown`) → thoát với exit code 0.

### Test thủ công bằng `docker compose` (agent + redis)

Chạy trong WSL: `docker compose -p k5-day14-part6 up -d --build`, `AGENT_API_KEY` ngẫu nhiên đặt trong file `.env` tạm (đã gitignore, xoá ngay sau test). Key đã che.

```text
### compose ps
SERVICE   STATUS                            PORTS
agent     Up 2 seconds (health: starting)   0.0.0.0:8000->8000/tcp
redis     Up 8 seconds (healthy)            6379/tcp
### GET /health        → HTTP/1.1 200 OK  {"status":"ok"}
### GET /ready         → HTTP/1.1 200 OK  {"status":"ready"}
### POST /ask không key → HTTP/1.1 401 Unauthorized {"detail":"Missing or invalid API key. Include header: X-API-Key: <key>"}
### POST /ask sai key   → HTTP/1.1 401 Unauthorized {"detail":"Missing or invalid API key. Include header: X-API-Key: <key>"}
### POST /ask đúng key  → HTTP/1.1 200 OK
{"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được."}
```

**Xử lý lỗi (input sai → mã lỗi rõ ràng, không lộ stack trace):**

```text
### question rỗng
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"string_too_short","loc":["body","question"],"msg":"String should have at least 1 character","input":"","ctx":{"min_length":1}}]}
### thiếu field question
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"missing","loc":["body","question"],"msg":"Field required","input":{"q":"x"}}]}
### JSON hỏng
HTTP/1.1 422 Unprocessable Entity
{"detail":[{"type":"json_invalid","loc":["body",1],"msg":"JSON decode error","input":{},"ctx":{"error":"Expecting property name enclosed in double quotes"}}]}
### question 2100 ký tự (> 2000)
HTTP 422
### GET /ask (sai method)
HTTP/1.1 405 Method Not Allowed
{"detail":"Method Not Allowed"}
```

**Rate limit 10/phút** (1 request thành công ở trên + 10 request): `200 200 200 200 200 200 200 200 200 429` → request thứ 11 bị chặn.

**Redis chết (`docker compose stop redis`):**

```text
GET /health → HTTP/1.1 200 OK               {"status":"ok"}
GET /ready  → HTTP/1.1 503 Service Unavailable {"detail":"Not ready: Redis unavailable"}
POST /ask   → HTTP/1.1 503 Service Unavailable {"detail":"Service temporarily unavailable (storage)"}
(start lại redis) GET /ready → HTTP/1.1 200 OK {"status":"ready"}
```

`/health` vẫn 200 nên platform **không restart** container vô ích; `/ready` 503 nên load balancer **ngừng gửi traffic**; `/ask` trả 503 JSON gọn thay vì 500 kèm traceback; Redis chạy lại là agent tự hồi phục, không cần restart.

**Log JSON** (trích, mỗi dòng của app là 1 JSON object; dòng `INFO: ...` là access log của uvicorn, không tính):

```text
{"ts": "2026-11-26T09:14:35.128+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "GET", "path": "/ready", "status": 503, "ms": 4003.2}
{"ts": "2026-11-26T09:14:39.146+00:00", "lvl": "ERROR", "logger": "agent", "event": "redis_error", "path": "/ask", "error": "ConnectionError"}
{"ts": "2026-11-26T09:14:39.147+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "POST", "path": "/ask", "status": 503, "ms": 4005.6}
{"ts": "2026-11-26T09:14:39.570+00:00", "lvl": "INFO", "logger": "agent", "event": "request", "method": "GET", "path": "/ready", "status": 200, "ms": 2.1}
```

**Non-root và shutdown trong container:**

```text
$ docker compose exec agent whoami
app
$ docker compose stop agent
stop mất 1.09 s
exit code 0
INFO:     Finished server process [8]
INFO:     Finished server process [9]
INFO:     Waiting for child process [9]
INFO:     Stopping parent process [1]
```

### Câu hỏi "Cần hiểu" của CP5

- **Vì sao `/health` phải 200 khi Redis chết còn `/ready` phải 503?** `/health` là liveness: platform dùng để quyết định **restart**. Process vẫn khoẻ, restart không sửa được Redis mà chỉ gây restart liên tục. `/ready` là readiness: báo instance chưa phục vụ được (thiếu Redis thì không rate limit / cost guard được) để LB **tạm ngừng gửi traffic**; Redis lên lại thì instance tự nhận traffic tiếp.
- **Vì sao state rate limit phải ở Redis?** Dockerfile chạy 2 worker, production chạy nhiều instance; mỗi process có RAM riêng nên đếm trong dict sẽ cho mỗi worker một giới hạn riêng và mất khi restart. Script chấm kiểm tra đúng điều này: restart agent vẫn bị 429.

### Deployment (nhóm Deployment của rubric Part 6)

- URL public chạy được: **https://agent-production-7cc9ea47.up.railway.app** (ghi trong [DEPLOYMENT.md](DEPLOYMENT.md)); 4 lệnh CP6 → 200 / 200 / 401 / 200.
- File config nền tảng: `06-lab-complete/railway.toml` (Railway, đang dùng) và `06-lab-complete/render.yaml`.
- Biến môi trường đặt trên Railway (`AGENT_API_KEY`, `REDIS_URL`, `ENVIRONMENT`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`, `LOG_LEVEL`), không có trong code/repo.

### Ghi chú / hạn chế đã biết

- Khi Redis bị dừng trong compose, `/ready` và `/ask` mất khoảng **4 s** mới trả 503 (log `"ms": 4003.2`) dù `socket_connect_timeout=1`: thời gian chủ yếu nằm ở bước phân giải DNS tên `redis` khi container Redis đã dừng. Vẫn trả đúng mã lỗi, nhưng health probe của platform nên đặt timeout > 4s.
- Chi phí ước lượng ~2 token/từ vì mock LLM không trả `usage`; với LLM thật nên dùng số token trong response.

## Part 7: Benchmark & Observability

Báo cáo đầy đủ: [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md); bằng chứng JSON trong [reports/](reports/).
- Bước 1 (CP7, local): load test 4 mức concurrency + 3 mức `MOCK_SLOW_RATE`, eval v1 / v2 / v2 sau khi sửa KB (100 %, 0 regression), metric `agent_question_length_chars`, quality gate bằng exit code.
- Bước 2 (CP8, Docker stack `-p k5-day14-observability`): sửa lỗi `production/Dockerfile` (thiếu `ENV PYTHONUSERBASE` → agent crash `No module named 'uvicorn'`); `promtool test rules` → SUCCESS; Grafana dưới tải 30 user (p95 294 ms, 18.7 req/s); trace chậm 1719.9 ms (span LLM 98.3 %) + log cùng `trace_id`; trace lỗi có event `exception`; thí nghiệm A (error 20 % → `AgentHighErrorRate` firing sau 85 s), C (model lớn → cost ~10×), D (`docker pause` → `AgentInstanceDown` firing sau 42 s), E (v1 → không alert); scaling 1 → 3 instance: p95 940 → 250 ms, RPS ~58–59, p99 1700 ms (nút thắt: LLM). CSV trong [benchmark-results/](benchmark-results/), 4 ảnh trong [screenshots/](screenshots/).

## AI log

Công cụ: Claude Code (Claude Opus 5.5). Cột 3 ghi những gì AI đã làm, gồm cả việc **AI mở file gốc để đối chiếu số liệu** (kết quả ghi ngay trong cột). Cột 4 chỉ ghi những việc tôi trực tiếp làm.

| # | Part | AI đã hỗ trợ gì (gồm cả đối chiếu số liệu do AI thực hiện) | Tôi tự làm |
|---|------|-----------------|----------------------------------|
| 1 | Part 1 | Đọc `develop/app.py`, `production/app.py`, `config.py`; chạy 2 bản app và các lệnh curl; lập danh sách anti-pattern; phát hiện lỗi log JSON không in ra (kiểm bằng `python -c "import logging, config; ..."` → level `WARNING`); soạn bảng so sánh.| Giao nhiệm vụ từng Part, yêu cầu chạy lệnh thật, không bịa output và không sửa code mẫu. Tự đối chiếu các dòng 17–18, 34, 51–53 trong `develop/app.py` để kiểm tra hardcode secret, log secret, host, port và reload.|
| 2 | Part 2 | Đọc 2 Dockerfile và `docker-compose.yml`, trả lời 4 câu Exercise 2.1; build 2 image, chạy container + curl, kiểm tra `whoami`; chạy stack Compose, test qua Nginx, vẽ sơ đồ kiến trúc. | Giải phóng RAM và khởi động lại Docker Desktop khi Docker engine bị treo trong quá trình build. Tự đối chiếu kết quả docker images my-agent: develop 1.67 GB, advanced 240 MB; tính lại tỷ lệ giảm dung lượng (1670 − 240) / 1670 = 85.6%. Kiểm tra sự khác biệt giữa single-stage, multi-stage và quyền root/non-root.|
| 3 | Part 3 | Đọc `railway.toml`, `render.yaml`, `cloudbuild.yaml`, `service.yaml`; soạn 2 bảng so sánh và mô tả pipeline Cloud Run|Tự đọc và đối chiếu các file cấu hình với nội dung báo cáo, tập trung vào builder, health check, environment variables, secret management, waitFor, --set-secrets và startupProbe. Tìm hiểu sự khác biệt giữa Railway, Render và Cloud Run.|
| 4 | Part 4 | Chạy bản develop (API key) và production (JWT); chạy curl 401/403/200/429, vòng lặp rate limit, thử tài khoản admin; kiểm chứng nhánh 402 bằng cách gọi trực tiếp `CostGuard` với budget nhỏ; viết giải thích và code cost guard dùng Redis (theo solution trong CODE_LAB).| Tự đối chiếu output kiểm thử authentication và rate limiting. Kiểm tra request đầu tiên cùng 9 request tiếp theo trả 200, request thứ 11 trả 429, tương ứng giới hạn 10 request/phút. Kiểm tra kết quả cost guard trả 402 và xác minh không có JWT thật trong báo cáo. Đọc hiểu cơ chế API Key, JWT, sliding window và cost guard |
| 5 | Part 5 | Chạy bản develop (`/health`, `/ready`); viết và chạy test SIGTERM trong container Linux; chạy stack 3 agent + Nginx + Redis, gửi 10 request, chạy `test_stateless.py`, tắt 1 instance giữa session, đối chiếu log Nginx; viết giải thích.|Tự đối chiếu trường served_by của 10 request để kiểm tra phân phối 4/3/3 trên ba instance. Kiểm tra 5 request tạo đủ 10 message trong conversation history. Đối chiếu dòng 86–87 của `production/app.py` để giải thích giới hạn 20 message. Kiểm tra kết quả graceful shutdown và tìm hiểu vai trò của Redis trong stateless scaling.|
| 6 | Part 6 | Đọc hợp đồng trong `06-lab-complete/README.md` và code `check_production_ready.py` (không sửa); viết toàn bộ phần TODO (`app/*.py`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `.env.example`, `railway.toml`, `render.yaml`); chạy script chấm trong WSL tới `PASS 12/12 · 43/43`; test thủ công bằng `docker compose` (lỗi đầu vào, rate limit, Redis chết, shutdown).| Tự xử lý lỗi cài đặt WSL, cài Ubuntu trên ổ H, tạo tài khoản Linux và bật WSL Integration trong Docker Desktop. Tự chạy lại script chấm, đối chiếu kết quả 12/12 tiêu chí, 43/43 checks, image 273 MB và kiểm tra git diff để xác minh script chấm không bị sửa. Đọc hiểu code authentication, Redis rate limiter, cost guard và graceful shutdown.|
| 7 | Part 3 / CP6 | Kiểm tra Railway CLI và gói tài khoản; tạo project `day14-agent`, Redis, service `agent`; sinh `AGENT_API_KEY` ngẫu nhiên đặt qua `--stdin`; đặt `REDIS_URL` bằng biến tham chiếu; `railway up`, tạo domain; chạy 4 lệnh CP6 (200/200/401/200), test sai key + rate limit trên cloud, `--public-url`; quét repo không thấy key/password Redis; viết `DEPLOYMENT.md`. | Kiểm tra chi phí và duyệt việc tạo tài nguyên trên Railway Trial. Tự chụp dashboard.png, running.png và chạy các lệnh CP6 trong Git Bash để chụp `test.png`. Đối chiếu bốn HTTP status 200/200/401/200, kiểm tra public URL, cấu hình biến môi trường và nội dung `DEPLOYMENT.md`. |
| 8 | Part 7 / CP7 | Thêm metric agent_question_length_chars; viết script chạy `load_test.py` và `run_eval.py` trong WSL; bổ sung hai entry vào KNOWLEDGE_BASE theo CODE_LAB; chạy evaluation cuối; thu thập kết quả JSON và soạn mục 1–3 trong `BENCHMARK_REPORT.md`. | Tự mở các file JSON và đối chiếu số liệu benchmark với báo cáo. Kiểm tra load_v2_c100.json: RPS 67.12, p95 2566.4 ms; so sánh với c50 có RPS 104.76. Kiểm tra load_v2_slow_0.1.json: avg 353.6 ms, p95 1697.4 ms, p99 1715.6 ms. Đối chiếu eval_v2.json, tính lại cost/câu đúng 0.00076 / 21 = 0.00003619 USD. Kiểm tra các keyword còn thiếu của security-02 và kết quả evaluation sau khi bổ sung Knowledge Base.|
| 9 | Part 7 / CP8 |Khởi động stack observability; chẩn đoán và sửa lỗi ENV PYTHONUSERBASE trong Dockerfile; chạy promtool test rules; tạo tải Locust; thực hiện các thí nghiệm alert; thu thập trace từ Jaeger, log theo trace_id và kết quả scaling 1/3 instance; lưu CSV và soạn mục 4–6 trong `BENCHMARK_REPORT.md`. AI có lỗi thao tác docker compose run thiếu --no-deps, làm agent được tạo lại với cấu hình mặc định lúc 18:30; sự cố đã được ghi trong báo cáo.|Tự chụp bốn ảnh minh chứng trên Grafana, Jaeger và Prometheus. Quyết định giữ ảnh Alerts ở trạng thái PENDING và yêu cầu ghi rõ trong báo cáo. Tự đối chiếu dòng /ask trong scale_1_stats.csv và scale_3_stats.csv: p95 giảm từ 940 xuống 250 ms, p99 giữ nguyên 1700 ms, RPS tăng từ 57.76 lên 59.44. Kiểm tra số liệu trên dashboard, trace, log và trạng thái alert; phân tích ảnh hưởng của scaling và xác định nút thắt hiệu năng.|
