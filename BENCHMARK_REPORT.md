# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong `reports/` (load test, eval) và CSV trong `benchmark-results/` (Locust), không ước lượng.

**Họ tên:** Hoang Minh Diep
**Ngày chạy:** 2026-11-26
**Môi trường:** Laptop Intel Core i7-1260P (12 cores / 16 threads), RAM 15.7 GB, Windows 11 + WSL2 Ubuntu (Python 3.12.3). Bước 1 chạy local trong WSL (agent và load generator trên cùng máy); Bước 2 chạy Docker Desktop 29.9.3.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Mock LLM mất ~150–220 ms ở p50–p90 (`load_v2_slow_0.json`: p95 = 223 ms). 500 ms cho dư ~2 lần để chịu jitter và tải tăng, nhưng vẫn bắt được khi hàng đợi bị nghẽn (c=100: p95 = 2566 ms) hoặc tỉ lệ request chậm tăng (`MOCK_SLOW_RATE=0.1`: p95 = 1697 ms). Trùng mặc định `--slo-p95-ms` của `load_test.py`. |
| Error rate `/ask` | < 2 % | Mock có `MOCK_ERROR_RATE` mặc định 1 % lỗi upstream; error budget 2 % = gấp đôi mức nền, đủ để spike ngắn không vi phạm, còn lỗi tăng thật (vd 20 %) thì vi phạm ngay. Mọi lần chạy ở mặc định đều nằm trong 0.33–1.67 %. |
| Accuracy trên golden dataset | ≥ 80 % (gate CI) · mục tiêu 100 % | 80 % là ngưỡng mặc định `--min-accuracy` của `run_eval.py` để chặn merge; cộng thêm điều kiện **không có câu regression** so với baseline. Sau khi sửa KB, v2 đạt 100 % nên lần chạy cuối dùng `--min-accuracy 1.0`. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

Lệnh: `python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json` (`MOCK_SLOW_RATE` mặc định 0.03).

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.23 | 192.6 | 220.8 | 1696.0 | 0.33 % (1×503) | ✅ PASS |
| 10 | 35.48 | 191.2 | 224.8 | 1684.3 | 1.00 % (3×503) | ✅ PASS |
| 50 | 104.76 | 203.7 | 267.5 | 1697.3 | 0.67 % (2×503) | ✅ PASS |
| 100 | 67.12 | 300.7 | 2566.4 | 2956.3 | 1.67 % (5×503) | ❌ FAIL (p95) |

File: `reports/load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`.

**Nhận xét:** RPS **gần tuyến tính** khi concurrency còn thấp: c=1 → 4.23 RPS (đúng bằng 1 / ~0.24 s latency trung bình), c=10 → 35.48 RPS (≈ 8.4×). Lý do: mock LLM là `asyncio.sleep` (I/O-bound), một event loop phục vụ nhiều request chờ song song nên thêm concurrency là thêm throughput, latency gần như không đổi (p50 ~191–204 ms). Tới c=50 RPS chỉ tăng thêm ~3× (104.76) và p95 bắt đầu nhích lên (267.5 ms). Ở c=100 **RPS giảm** còn 67.12 và p50 tăng lên 300.7 ms, p95 vọt lên 2566 ms: agent chạy **1 process uvicorn / 1 event loop**, và load generator chạy chung CPU trên cùng máy; phần việc tốn CPU mỗi request (parse JSON, pydantic, ghi log JSON, cập nhật metrics) bắt đầu xếp hàng trên event loop, request phải chờ trước khi được xử lý. Đây là dấu hiệu **bão hoà (saturation)**: sau điểm này tăng concurrency chỉ làm tăng latency, không tăng throughput → muốn chịu tải hơn phải scale ngang (thêm worker/instance), xem mục 5.

### 2.2 Tail latency

Lệnh: khởi động lại v2 với `MOCK_SLOW_RATE=<rate>`, rồi `python load_test.py --url http://localhost:8002 --requests 300 --concurrency 20 --out reports/load_v2_slow_<rate>.json`.

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 193.9 | 223.0 | 243.6 |
| 0.03 (mặc định) | 213.9 | 223.0 | 1685.5 |
| 0.1 | 353.6 | 1697.4 | 1715.6 |

File: `reports/load_v2_slow_0.json`, `load_v2_slow_0.03.json`, `load_v2_slow_0.1.json`. (RPS tương ứng: 99.79 → 65.01 → 47.9; SLO: PASS → PASS → **FAIL** p95.)

**Nhận xét:** Chỉ số nhạy nhất là **p99** (và p95 khi tỉ lệ chậm vượt 5 %). Từ 0 → 3 % request chậm: avg chỉ tăng 193.9 → 213.9 ms (+10 %), p95 **không đổi** (223.0 ms), nhưng p99 tăng **gần 7 lần** 243.6 → 1685.5 ms — 3 % request chậm nằm hết trong 5 % đuôi nên chỉ p99 "thấy". Lên 10 %: số request chậm vượt quá 5 % nên p95 cũng nhảy lên 1697.4 ms, trong khi avg mới tăng tới 353.6 ms — vẫn trông "ổn" nếu chỉ nhìn trung bình. SLO không nên đặt theo average vì average bị số đông request nhanh kéo xuống, che mất nhóm người dùng phải chờ ~1.7 s; SLO theo p95/p99 đo đúng trải nghiệm của những người chậm nhất và phát hiện tail latency sớm.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Lệnh:
```bash
python eval/run_eval.py --url http://localhost:8001 --out reports/eval_v1.json
python eval/run_eval.py --url http://localhost:8002 --out reports/eval_v2.json --baseline reports/eval_v1.json
# sửa KNOWLEDGE_BASE, khởi động lại v2:
python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json
```

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3 % (1/23) | 91.3 % (21/23) | 100.0 % (23/23) |
| Avg tokens / câu | 56.9 | 109.0 | 113.8 |
| Tổng cost (USD) | 0.000401 | 0.000760 | 0.000792 |
| Cost / câu đúng (USD) | 0.00040095 | 0.00003619 | 0.00003442 |
| Latency p50 / p95 (ms) | 163.6 / 186.3 | 183.1 / 216.1 | 201.5 / 218.4 |
| Quality gate | ❌ FAIL (exit 1, accuracy < 80 %) | ✅ PASS (exit 0, ≥ 80 %, 0 regression) | ✅ PASS (exit 0, ≥ 100 %, 0 regression) |

File: `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json`.

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | KB không có tài liệu nào khớp nên v2 trả câu chung chung. Thêm entry `(["jwt"], "API key là chuỗi bí mật cố định, không tự hết hạn. JWT là token có chữ ký số, chứa thông tin user và thời điểm hết hạn; server xác minh chữ ký mà không cần tra database.")` vào `KNOWLEDGE_BASE` |
| `scaling-03` ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Thêm entry `(["hpa", "kubernetes", "autoscal"], "Kubernetes HPA (Horizontal Pod Autoscaler) tự tăng/giảm số pod dựa trên CPU, memory hoặc custom metrics như RPS hay độ dài hàng đợi.")` |

Kiểm tra không gây regression: từ khoá mới `jwt`, `hpa`, `kubernetes`, `autoscal` chỉ xuất hiện trong đúng 2 câu trên của golden dataset (grep), nên retrieval của 21 câu còn lại không đổi. Kết quả eval cuối: `✨ Câu được cải thiện : 2`, `⚠️ Câu bị regression : 0`, `Quality gate (accuracy ≥ 100%, không regression): ✅ PASS`. Không sửa `golden_dataset.jsonl`.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 (có retrieval) tăng accuracy từ 4.3 % lên 91.3 % (+87 điểm %), sau khi bổ sung KB lên 100 %.
- **Chi phí:** v2 đưa tài liệu vào prompt nên token/câu gần gấp đôi (56.9 → 109.0) và tổng cost tăng ~1.9× (0.000401 → 0.000760 USD). Nhưng **cost / câu đúng giảm ~11 lần** (0.00040095 → 0.00003619 USD) vì v1 gần như không trả lời đúng câu nào. Đây là lý do so sánh bằng cost/câu đúng chứ không phải cost/câu: v1 rẻ hơn mỗi request nhưng tiền đó gần như phí hoàn toàn.
- **Latency:** v2 chậm hơn một chút do thêm bước retrieval và prompt dài hơn: p50 163.6 → 183.1 ms, p95 186.3 → 216.1 ms (+~30 ms), vẫn dưới SLO 500 ms.
- Bổ sung 2 tài liệu chỉ tăng nhẹ token (109.0 → 113.8/câu) và cost, nhưng đưa accuracy lên 100 % và cost/câu đúng còn giảm thêm (0.00003442).
→ Đổi ~30 ms và ~2× token lấy +87–96 điểm accuracy là **đáng**.

**Quality gate trong CI (exit code):** `run_eval.py` trả **exit code 1** khi accuracy < `--min-accuracy` **hoặc** có câu regression so với `--baseline`, ngược lại exit 0. Đã kiểm chứng: chạy eval v1 với `--baseline reports/eval_v2.json` → `Câu bị regression : 20`, `Quality gate ... ❌ FAIL`, **exit code = 1**. Trong GitHub Actions, một step trả exit code ≠ 0 làm job fail; đặt job này là *required status check* trong branch protection thì PR không merge được:

```yaml
# .github/workflows/eval.yml
name: quality-gate
on: [pull_request]
jobs:
  eval:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: 06-lab-complete/benchmark-observability/develop
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - run: pip install -r requirements.txt
      - name: Start agent v2
        run: |
          AGENT_VERSION=v2 MOCK_ERROR_RATE=0 PORT=8000 python app.py &
          for i in $(seq 1 30); do curl -sf http://localhost:8000/health && break; sleep 1; done
      - name: Eval + quality gate (fail nếu accuracy < 85% hoặc có regression)
        run: python eval/run_eval.py --url http://localhost:8000 --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json
```

---

## 4. Observability stack (production)

Stack: `docker compose -p k5-day14-observability up -d --build` trong `production/` (agent ×2, Nginx, Prometheus, Grafana, Jaeger, Locust). Tải nền: Locust headless 30 user, spawn 5/s (`-u 30 -r 5`).

**Sửa lỗi trước khi chạy:** agent không khởi động được (`ModuleNotFoundError: No module named 'uvicorn'`, container restart liên tục, Nginx trả 502). Nguyên nhân: `production/Dockerfile` cài package bằng `pip install --user` rồi copy sang `/home/agent/.local`, nhưng user `agent` có HOME là `/app` (`useradd -d /app`) nên Python không tìm thấy. Sửa: thêm `ENV PYTHONUSERBASE=/home/agent/.local` (giống Dockerfile Part 5). Sau khi build lại, 2 agent `healthy`, Prometheus thấy 2 target `up`.

Kiểm tra stack:
- `POST /ask` qua Nginx :8080 với `X-API-Key: day14-lab-key` → 200, header `X-Trace-ID` + `X-Served-By` luân phiên `172.19.0.7:8000` / `172.19.0.6:8000`; không key → 401.
- `curl -i http://localhost:8080/metrics` → **404**: Nginx chặn `/metrics` từ bên ngoài, chỉ Prometheus trong mạng nội bộ mới scrape được (tránh lộ thông tin nội bộ ra internet).
- Unit test alert rules: `promtool test rules /p/alert_rules_test.yml` → `SUCCESS`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals) — [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png) (17:44, 30 user: Traffic 18.7 req/s, Error rate 0.29 %, p95 294.39 ms, In-flight 6, Instances 2, LLM cost 1h $0.1386)
- [x] Một trace chậm trong Jaeger — [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png) (trace `279f573…`, 1.7 s, span `chat mock-llm-small` chiếm gần hết — chi tiết ở 4.3)
- [x] Một trace lỗi trong Jaeger (có event `exception`) — [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png) (trace `ebd539f…`, `POST /ask` → 503, 236 ms; span `chat mock-llm-large` có `error.type = upstream_unavailable` và event `exception` với `exception.type = utils.mock_llm.LLMError`, `exception.message = Upstream LLM error: 503 Service Unavailable (mock)`)
- [x] Trang Alerts của Prometheus — [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png). **Lưu ý trung thực:** ảnh được chụp lúc ~18:24, khi 2 alert `LLMCostBurnRateHigh` (value 2.49, Active Since 1m20s) và `AgentHighErrorRate` (value 0.2006, Active Since 34s) **đang ở trạng thái PENDING**, chưa đủ thời gian `for`. Theo API Prometheus (`/api/v1/alerts`, ghi lại bằng script theo dõi), **cả 2 chuyển sang FIRING lúc 18:25:26** (`AgentHighErrorRate` value 0.2146, `LLMCostBurnRateHigh` value 12.90). Lần chạy đầu của cùng thí nghiệm, cả 2 cũng đã cùng firing từ 17:52:45 (xem 4.2).

**Exercise 7.4 — trả lời** (số liệu từ Prometheus lúc 17:41:28, ~1 phút sau khi bật tải 30 user, và ảnh Grafana lúc 17:44):
1. **p95 và avg:** p95 = 293.1 ms, avg = 230.6 ms (p50 = 176.2 ms, p99 = 1822 ms); Grafana lúc 17:44 hiện p95 = 294.39 ms. avg và p95 chỉ cách ~60 ms nhưng p99 gấp ~8 lần avg: ~3 % request chậm bất thường (`MOCK_SLOW_RATE=0.03`, +1.5 s) nằm hết ở đuôi phân phối. Khoảng cách avg ↔ p99 chính là **tail latency** mà average che mất.
2. **Nginx có chia đều không?** Có: `/ask` req/s theo instance là **7.639** (`172.19.0.7`) và **7.675** (`172.19.0.6`) — gần như bằng nhau (round-robin). Panel "Requests/s theo instance" cũng thấy 2 đường gần trùng.
3. **Vì sao input tokens/s > output tokens/s?** Lúc 17:41: input **1139** tokens/s, output **606** tokens/s. Input = system prompt + **tài liệu retrieval (RAG)** + câu hỏi, còn output chỉ là câu trả lời ngắn (mock trả nguyên văn 1 đoạn tài liệu). Agent v2 nhồi context vào prompt nên input luôn dài hơn output. (Panel Tokens/s trong Grafana vẽ dạng xếp chồng: đỉnh ~1.75K = 1139 + 606.)
4. **`curl http://localhost:8080/metrics` trả gì?** **404 Not Found** — `nginx.conf` chặn đường `/metrics` ở cổng public. Prometheus scrape trực tiếp từng agent qua mạng Docker nội bộ (`agent:8000`, DNS service discovery), không đi qua Nginx; nếu mở `/metrics` ra ngoài sẽ lộ thông tin nội bộ (số request, model, chi phí) và tạo thêm bề mặt tấn công.

### 4.2 Thí nghiệm "phá hệ thống"

Cách đo: đổi cấu hình bằng biến môi trường khi `up -d agent` (vd `MOCK_ERROR_RATE=0.2 LLM_MODEL=mock-llm-large docker compose -p k5-day14-observability up -d agent`), Locust nền 30 user chạy suốt; một script poll `GET /api/v1/alerts` mỗi 5 s và ghi giờ mỗi lần alert đổi trạng thái (T0 = lúc ra lệnh đổi cấu hình).

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` (chạy cùng lúc với C) | `AgentHighErrorRate` | T0 17:51:20 → **pending** 17:51:42 (+22 s, value 6.7 %) → **firing 17:52:45 (+85 s)**, value 19.9 % (= ~25 s để `rate[1m]` vượt 5 % + `for: 1m`) | Golden Signals → **Error rate** (đỏ); "LLM calls theo kết quả" (đường `error` tăng); "Requests/s theo status code" (503 tăng). Snapshot 17:52:54: error rate 20.44 % |
| B | `MOCK_SLOW_RATE=0.3` | _không làm_ | — | — |
| C | `LLM_MODEL=mock-llm-large` (cùng lúc với A) | `LLMCostBurnRateHigh` | **Không đo được thời gian:** alert này đã **firing sẵn trước T0** (`activeAt` 17:45:02) vì chỉ riêng tải nền 30 user với model nhỏ đã đốt ~$2.30/giờ > ngưỡng $2/giờ (≈ 18.7 req/s × ~$0.000035/req × 3600). Sau khi đổi model: cost burn rate $2.30/giờ → **$8.93/giờ** sau 1.5 phút (17:52:54, cửa sổ `rate[5m]` mới có 1.5 phút dữ liệu model lớn) → **$23.93/giờ** (18:27:27) ≈ **10×**; p95 /ask 293 → **692 ms**, avg 231 → 442 ms (model lớn chậm 2.5×) | LLM → **Cost burn rate (USD/giờ)** và Golden Signals → LLM cost; bảng "Phiên bản đang chạy" đổi sang `mock-llm-large` |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown[172.19.0.6:8000]` | T0 18:36:40 → `activeAt` 18:36:47 (+7 s, lần scrape đầu thất bại) → **firing 18:37:22 (+42 s)** (= ~7 s + `for: 30s` + chu kỳ đánh giá 5 s). Unpause 18:37:23 → hết firing 18:37:28 | Golden Signals → **Instances up** (2 → 1); `up{instance="172.19.0.6:8000"} = 0`. Error rate của agent vẫn **xanh (1.64 %)** trong khi Nginx ghi **62 dòng 504 / upstream timed out** trong 2 phút |
| E | `AGENT_VERSION=v1` | **Không có alert mới** (chỉ `LLMCostBurnRateHigh` vẫn firing từ trước do tải nền, không liên quan E) | — (quan sát 3 phút, 18:38:14 → 18:41:17) | Bảng "Phiên bản đang chạy" đổi sang `v1`; **Tokens/s giảm ~một nửa** (input 1370.6 → 685.3, output 723.0 → 374.3 tokens/s); **Retrieval hit ratio** mất dữ liệu (v1 không retrieval: 0.894 trước → không còn series `agent_retrieval_total` mới); error rate 0.67 %, p95 199 ms — mọi panel hạ tầng **xanh** |

Ghi chú quá trình:
- Thí nghiệm A+C được chạy 2 lần do máy bị sleep khoảng 18:00–18:23 (Prometheus mất dữ liệu, alert reset về pending). Lần 2: cả 2 alert lại **firing lúc 18:25:26** (`AgentHighErrorRate` 21.46 %, `LLMCostBurnRateHigh` $12.90/giờ). Ảnh `prometheus-alert-firing.png` chụp lúc ~18:24, trước thời điểm firing này (xem 4.1).
- Lúc 18:30:30, khi bật lại Locust bằng `docker compose run`, Compose tự tạo lại service phụ thuộc `agent` với cấu hình mặc định (shell không còn biến `MOCK_ERROR_RATE`/`LLM_MODEL`) → A+C kết thúc lúc đó (metric `agent_info` đổi từ `mock-llm-large` sang `mock-llm-small` lúc 18:30:45). Các mốc đo ở bảng trên đều nằm trước thời điểm này. Bài học: dùng `docker compose run --no-deps` cho load generator.

**Về thí nghiệm D — vì sao error rate của agent vẫn xanh?** Request bị kẹt ở instance bị pause không bao giờ được agent xử lý xong, nên không có trong `http_requests_total` của agent; lỗi chỉ thấy ở Nginx (504 sau `proxy_read_timeout`) và ở phía Locust. Metric chỉ phản ánh những gì *chính service đó* thấy → production cần thêm metric/alert ở tầng load balancer hoặc synthetic check từ bên ngoài. Dùng `pause` (không phải `stop`) vì container bị stop biến mất khỏi DNS → Prometheus bỏ target luôn (không thành `up == 0`) nên không có alert; container bị pause vẫn còn trong DNS nhưng không trả lời → `up == 0`.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đây là sự cố **chất lượng**, không phải sự cố hạ tầng: v1 vẫn trả 200 nhanh (p95 199 ms, error 0.67 %), chỉ là trả lời sai (eval ở mục 3: accuracy v1 = 4.3 % so với v2 = 91.3 %). Cách phát hiện:
1. **Chặn trước khi deploy:** chạy `run_eval.py` với `--baseline` trong CI; v1 so với baseline v2 cho exit code 1 (20 câu regression) → không merge/deploy được (mục 3).
2. **Metric chất lượng / hành vi** có alert riêng: retrieval hit ratio (`agent_retrieval_total{result="hit"}`) tụt từ ~0.89 về 0, tokens/s giảm ~50 %, `agent_info{version}` đổi bất thường → alert "hit ratio < 0.5 trong 5 phút" hoặc "version thay đổi ngoài lịch release".
3. **Eval online trên traffic thật:** lấy mẫu một phần câu hỏi/trả lời, chấm bằng LLM-as-judge hoặc keyword, theo dõi accuracy theo thời gian; thu thập **feedback người dùng** (👍/👎, tỉ lệ hỏi lại) làm SLI chất lượng.
4. **Canary / A-B:** đưa bản mới cho một phần nhỏ traffic, so sánh metric chất lượng với bản cũ trước khi rollout toàn bộ.

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được (Jaeger → Service `observable-agent` → Longest First, tải nền 30 user, model nhỏ):

- `trace_id`: `279f573a09d8825c64c74bdb8858f8cc`
- Tổng thời gian: **1719.9 ms** (span gốc `POST /ask`, HTTP 200; Jaeger hiển thị 1.7 s)
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small` (1691.0 ms, 98.3 %)** — `gen_ai.request.model = mock-llm-small`, `gen_ai.usage.input_tokens = 72`, `gen_ai.usage.output_tokens = 40`. Các span khác: `agent.run` 1716.8 ms (bao trùm), `agent.retrieve_context` chỉ **25.4 ms (1.5 %)**.
- Kết luận: request chậm vì **LLM upstream** (rơi vào ~3 % request "slow" của mock, +1.5 s), không phải do code của agent hay bước retrieval → tối ưu code agent không giúp; cần timeout/retry, chọn model/provider nhanh hơn, hoặc streaming.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 279f573a09d8825c64c74bdb8858f8cc`):

```json
{"ts": "2026-11-26T10:45:54.596251+00:00", "level": "INFO", "service": "observable-agent", "instance": "5022e0cfb52a", "event": "llm_call", "trace_id": "279f573a09d8825c64c74bdb8858f8cc", "span_id": "2c837a89d95cf996", "request_id": "95d32e14ee82", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 72, "output_tokens": 40, "cost_usd": 3.5e-05, "llm_ms": 1689.6}
{"ts": "2026-11-26T10:45:54.596877+00:00", "level": "INFO", "service": "observable-agent", "instance": "5022e0cfb52a", "event": "http_request", "trace_id": "279f573a09d8825c64c74bdb8858f8cc", "span_id": "2c837a89d95cf996", "request_id": "95d32e14ee82", "method": "POST", "route": "/ask", "status": 200, "ms": 1719.0}
```

Trace lỗi (ảnh `jaeger-error-trace.png`), log tương ứng (`grep llm_error`):

```json
{"ts": "2026-11-26T10:52:54.890307+00:00", "level": "INFO", "service": "observable-agent", "instance": "0410f59dff2f", "event": "llm_error", "trace_id": "ebd539f4f7739f42d7843996fe6413c8", "span_id": "ab6a483934b438f1", "request_id": "45571375bf2d", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Lệnh (cấu hình mặc định: v2, `mock-llm-small`, `MOCK_SLOW_RATE=0.03`, `MOCK_ERROR_RATE=0.01`; mỗi agent giới hạn `cpus: 0.5`, `memory: 256M`):

```bash
docker compose -p k5-day14-observability up -d --no-recreate --scale agent=<n> agent   # chờ 25 s, kiểm tra Prometheus thấy đủ <n> target "up"
docker compose -p k5-day14-observability run --rm --no-deps locust -f /mnt/locust/locustfile.py --host http://nginx \
  --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_<n>
```

Số liệu dòng `POST /ask` trong `benchmark-results/scale_1_stats.csv` và `scale_3_stats.csv`:

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 57.76 | 200 | 940 | 1700 | 71 / 6903 (1.03 %, đều là 503 lỗi upstream mock) |
| 3 | 59.44 | 200 | 250 | 1700 | 67 / 7104 (0.94 %, đều là 503 lỗi upstream mock) |

(Dòng `Aggregated` gồm cả `/health`: 1 instance 63.66 RPS, p95 890 ms; 3 instance 65.53 RPS, p95 240 ms. avg `/ask`: 299.5 → 238.7 ms; max: 2665 → 1784 ms.)

**Giải thích kết quả:**

- **p95 cải thiện rõ: 940 → 250 ms (giảm ~73 %).** Với 1 instance chỉ có 0.5 CPU, 100 user dồn vào 1 event loop; phần việc tốn CPU mỗi request (parse JSON, pydantic, ghi log JSON, cập nhật metrics, tạo span OpenTelemetry) xếp hàng → p90/p95 bị kéo lên (p90 = 520 ms, p95 = 940 ms), `/health` cũng chậm theo (p95 190 ms). Chia cho 3 instance (tổng 1.5 CPU) thì hết xếp hàng: p95 `/ask` về 250 ms, gần đúng latency của mock LLM; `/health` p95 về 17 ms.
- **RPS gần như không đổi (57.76 → 59.44).** Locust là tải **vòng kín**: mỗi user gửi request, chờ trả lời rồi nghỉ `between(0.5, 2)` s → trần ≈ 100 / (1.25 s nghỉ trung bình + ~0.25 s latency) ≈ 66 req/s tổng. Số user cố định nên thêm instance không tạo thêm request; lợi ích của scale thể hiện ở **latency**, không ở RPS. Muốn đo throughput tối đa phải tăng số user hoặc giảm thời gian nghỉ.
- **p99 không đổi (1700 ms) và p50 không đổi (200 ms).** Đuôi p99 do ~3 % request "slow" của **LLM upstream** (+1.5 s, `MOCK_SLOW_RATE`), p50 là latency cơ bản của LLM. Thêm instance agent không làm LLM nhanh hơn → **nút thắt còn lại là LLM upstream** (đúng với trace ở 4.3: span LLM chiếm 98.3 %). Muốn giảm p99 phải xử lý ở tầng LLM: timeout + retry/hedging, model/provider nhanh hơn, cache câu trả lời, hoặc streaming để giảm thời gian chờ cảm nhận.
- Failures ~1 % ở cả hai lần là `MOCK_ERROR_RATE=0.01` (lỗi 503 từ mock LLM), không phải do thiếu tài nguyên.

---

## 6. Kết luận

- 3 điều học được về benchmark & observability:
  1. **Nhìn percentile, không nhìn trung bình.** 3 % request chậm làm p99 tăng gần 7 lần (243.6 → 1685.5 ms) trong khi avg chỉ tăng 10 % và p95 không đổi; scale 1 → 3 instance giảm p95 từ 940 → 250 ms nhưng p99 vẫn 1700 ms. SLO và alert phải đặt theo p95/p99, và phải hiểu mỗi percentile đang "nhìn thấy" nhóm request nào.
  2. **Hạ tầng xanh ≠ agent đúng.** Đổi sang v1 (thí nghiệm E): error 0.67 %, p95 199 ms, không alert nào — nhưng accuracy tụt từ 91.3 % xuống 4.3 %. Chất lượng phải được bảo vệ bằng eval + quality gate trong CI (exit code 1 khi regression) và metric hành vi (retrieval hit ratio, tokens/s), không thể trông vào metric hạ tầng. Tương tự ở thí nghiệm D: Nginx ghi 62 lỗi 504 nhưng error rate của agent vẫn xanh — mỗi service chỉ thấy phần của nó.
  3. **Ba trụ cột phải nối được với nhau và alert phải được hiệu chỉnh.** Dashboard báo p95 tăng → Jaeger tìm trace chậm → span LLM chiếm 98.3 % → grep `trace_id` trong log JSON ra đúng request (`llm_ms: 1689.6`). Alert cần `for` để tránh báo giả (thấy rõ khi recreate container: `AgentInstanceDown` pending rồi tự hết sau 15 s) và ngưỡng phải khớp tải thật: `LLMCostBurnRateHigh` ($2/giờ) firing ngay với tải nền bình thường 30 user (~$2.30/giờ), tức ngưỡng đang quá thấp so với lưu lượng dự kiến.
- Nếu đưa agent này lên production thật, sẽ thêm:
  - **Alert ở tầng load balancer / synthetic check từ bên ngoài**: tỉ lệ 5xx/504 của Nginx, probe `/ask` định kỳ từ ngoài vào — bắt được lỗi mà metric của agent không thấy (thí nghiệm D).
  - **Metric & alert chất lượng**: retrieval hit ratio < ngưỡng trong 5 phút, eval online trên mẫu traffic thật (LLM-as-judge), tỉ lệ feedback 👎 của người dùng, alert khi `agent_info{version}` đổi ngoài lịch release.
  - **Cost theo ngân sách thật**: ngưỡng burn rate theo dự báo lưu lượng (vd so với trung bình 7 ngày), cost theo từng model/tenant (label ít giá trị), dự báo hết `DAILY_BUDGET_USD`.
  - **Latency theo từng bước**: alert riêng cho LLM p99 và tỉ lệ timeout/retry của upstream, rate limit 429 từ provider; tỉ lệ request bị 429 / 402 do rate limit và cost guard của chính agent (Part 6).
  - **Saturation**: CPU/memory từng container, độ dài hàng đợi / in-flight theo instance để autoscale trước khi p95 tăng (thấy rõ ở 1 instance 0.5 CPU).
  - **Error budget burn rate** nhiều cửa sổ (1h/6h) thay cho ngưỡng tức thời, để vừa bắt sự cố nhanh vừa giảm alert fatigue.

---

## Phụ lục — Exercise 7.1: Metrics của agent (develop)

`curl -s http://localhost:8002/metrics | grep -v "^#"` sau 1 request `/ask` (trích):

| Loại | Ví dụ trong output |
|---|---|
| **Counter** (chỉ tăng) | `http_requests_total{method="POST",route="/ask",status="200"} 1.0`, `llm_tokens_total{model="mock-llm-small",type="input"} 91.0`, `llm_cost_usd_total{model="mock-llm-small"} 4.6649999999999996e-05` |
| **Gauge** (lên xuống) | `agent_in_flight_requests 0.0`, `agent_info{model="mock-llm-small",version="v2"} 1.0` |
| **Histogram** (bucket + `_count` + `_sum`) | `http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 1.0` … `http_request_duration_seconds_sum{method="POST",route="/ask"} 0.18408987299972068`; `llm_request_duration_seconds_bucket{le="0.2",model="mock-llm-small"} 1.0` |

**Label `route` dùng `route.path` thay vì URL thật:** gọi thử 3 URL lạ `/wp-admin`, `/.env`, `/a1b2c3` → đều 404 và **gộp vào 1 series** `http_requests_total{method="GET",route="unmatched",status="404"} 3.0`. Nếu dùng `request.url.path`, mỗi URL bot quét tạo 1 time series mới (× mỗi method × status, × mọi bucket của histogram latency) → cardinality bùng nổ, Prometheus tốn RAM/disk và query chậm, thậm chí OOM; còn kẻ tấn công có thể cố ý làm sập monitoring bằng cách gọi URL ngẫu nhiên.

**Metric mới `agent_question_length_chars`** (Histogram, `develop/app.py`, observe trong `ask()` trước khi gọi LLM). Sau 1 câu hỏi 40 ký tự ("Prometheus thu thập metrics như thế nào?"):

```text
agent_question_length_chars_bucket{le="20.0"} 0.0
agent_question_length_chars_bucket{le="50.0"} 1.0
...
agent_question_length_chars_bucket{le="+Inf"} 1.0
agent_question_length_chars_count 1.0
agent_question_length_chars_sum 40.0
```

Dùng Histogram với bucket cố định (20, 50, 100, 200, 500, 1000, 2000) thay vì label `length=<n>`: độ dài có vô số giá trị, làm label sẽ bùng nổ cardinality; histogram chỉ thêm 8 bucket cố định và vẫn tính được percentile bằng `histogram_quantile`.
