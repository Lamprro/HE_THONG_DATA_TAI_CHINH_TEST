# Hướng dẫn Self-Hosting Python Financial Data Service (Thay thế Vercel)

Tài liệu này hướng dẫn triển khai **Financial Data & News API Playground** từ GitHub lên máy chủ riêng (VPS Linux, Docker host hoặc Windows Server) để **thay thế hoàn toàn deployment Vercel** (`https://he-thong-data-tai-chinh-test.vercel.app`) mà vẫn giữ nguyên 100% tương thích với Java Spring Boot Backend.

> [!IMPORTANT]
> **Thứ tự chuyển đổi an toàn:** Dựng và kiểm tra service mới trên máy host đạt đủ các bước nghiệm thu tại **Mục 6**, trỏ Java Backend sang URL mới và kiểm tra lại, **sau đó mới tắt/ngừng project trên Vercel**.

---

## 1. Thông tin Repository & Yêu cầu hệ thống

- **GitHub Repository:** `https://github.com/Lamprro/HE_THONG_DATA_TAI_CHINH_TEST.git`
- **Nhánh chính:** `main`
- **Cổng mặc định:** `8000`
- **Yêu cầu phần mềm (chọn 1 trong 2 cách):**
  - **Cách 1 (Khuyến nghị):** Docker Engine + Docker Compose v2 (`docker compose`).
  - **Cách 2 (Chạy trực tiếp):** Python `3.12`, `uv` hoặc `pip`, trình quản lý tiến trình `systemd` (Linux) hoặc Task Scheduler / NSSM (Windows).
- **Yêu cầu mạng (Outbound HTTPS):** Máy host cần truy cập được Internet tới các upstream dữ liệu (`vnstocks.com`, `api-finfo.vndirect.com.vn`, `cafef.vn`, `s.cafef.vn`, `api.worldbank.org`, `stats.bis.org`, và các domain IR/báo chí trong allowlist).

---

## 2. Clone source và cấu hình biến môi trường (`.env`)

Đăng nhập vào máy chủ, clone repo và tạo file `.env` từ mẫu `.env.example`:

```bash
git clone https://github.com/Lamprro/HE_THONG_DATA_TAI_CHINH_TEST.git financial-data-python
cd financial-data-python
cp .env.example .env
```

Sinh token xác thực ngẫu nhiên **tối thiểu 32 ký tự** (bắt buộc khi `APP_ENV=production` theo `app/core/access.py`):

```bash
openssl rand -hex 32
```

*(Hoặc dùng Python nếu máy không có `openssl`: `python3 -c "import secrets; print(secrets.token_urlsafe(36))"`)*

Mở file `.env` và điền các giá trị thực tế:

```env
APP_ENV=production
PYTHON_SERVICE_TOKEN=<dán-chuỗi-token-vừa-sinh-vào-đây>
PORT=8000
HOST_BIND=127.0.0.1
APP_BUILD_COMMIT=self-hosted
VNSTOCK_API_KEY=
```

**Giải thích biến quan trọng:**
- `APP_ENV=production`: Kích hoạt chế độ bảo mật production. Service sẽ trả `503 SERVICE_ACCESS_NOT_CONFIGURED` cho mọi API (trừ `/api/v1/health`) nếu `PYTHON_SERVICE_TOKEN` trống hoặc dưới 32 ký tự.
- `HOST_BIND`:
  - Giữ `127.0.0.1` nếu Java Backend chạy **trên cùng máy chủ** hoặc đi qua **Nginx/Caddy Reverse Proxy**.
  - Đổi thành `0.0.0.0` nếu Java Backend ở máy khác gọi qua IP/LAN trực tiếp tới cổng `8000` (khi đó bắt buộc khóa firewall chỉ cho phép IP của máy Java hoặc dùng VPN).
- `APP_BUILD_COMMIT`: Có thể gán bằng `git rev-parse --short HEAD` để `/api/v1/health` hiển thị đúng phiên bản đang chạy thay vì `unknown`.

> [!CAUTION]
> Tuyệt đối **không** commit file `.env` lên Git. File `.gitignore` đã loại trừ `.env`, nhưng luôn kiểm tra `git status` trước khi push thay đổi từ máy chủ.

---

## 3. Triển khai Service

### Cách 1: Chạy bằng Docker Compose (Khuyến nghị)

`Dockerfile` đã sử dụng `python:3.12-slim`, chạy dưới user non-root (`appuser` với `$HOME` có quyền ghi cho `vnstock`), bật `--proxy-headers` và có sẵn `HEALTHCHECK`.

```bash
# Ghi nhận commit hiện tại vào APP_BUILD_COMMIT (tùy chọn)
export APP_BUILD_COMMIT=$(git rev-parse --short HEAD)

# Build image và khởi chạy nền
docker compose up -d --build

# Xem trạng thái container và log khởi động
docker compose ps
docker compose logs -f --tail=50
```

Khi cập nhật code mới về sau:

```bash
git pull origin main
export APP_BUILD_COMMIT=$(git rev-parse --short HEAD)
docker compose up -d --build
```

---

### Cách 2: Chạy trực tiếp trên Linux (Python 3.12 + `systemd`, không dùng Docker)

Cài đặt môi trường bằng `uv` (khuyên dùng, đọc đúng `uv.lock` như CI) hoặc `pip`:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Chạy thử thủ công trước để xác nhận không thiếu thư viện:

```bash
set -a && source .env && set +a
uvicorn app.main:app --host "${HOST_BIND:-127.0.0.1}" --port "${PORT:-8000}" --proxy-headers
```

Tạo service `systemd` tại `/etc/systemd/system/financial-data-python.service` (thay đường dẫn `/opt/financial-data-python` và user cho đúng máy chủ của bạn):

```ini
[Unit]
Description=Financial Data & News FastAPI Service
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/opt/financial-data-python
EnvironmentFile=/opt/financial-data-python/.env
Environment=HOME=/var/lib/financial-data-python
ExecStart=/opt/financial-data-python/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --workers 2
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Tạo thư mục `$HOME` cho `vnstock` và kích hoạt service:

```bash
sudo mkdir -p /var/lib/financial-data-python
sudo chown -R www-data:www-data /var/lib/financial-data-python
sudo systemctl daemon-reload
sudo systemctl enable --now financial-data-python
sudo systemctl status financial-data-python
```

*(Nếu host trên **Windows Server**: tạo `.venv` với Python 3.12, cài `pip install -r requirements.txt`, load `.env` và chạy `uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers` qua NSSM hoặc Windows Service.)*

---

## 4. Cấu hình Reverse Proxy HTTPS (Nếu Java gọi từ server khác / qua Internet)

Nếu Java Backend gọi qua domain HTTPS (ví dụ `https://py-data.ten-mien-cua-ban.com`), đặt **Nginx** hoặc **Caddy** phía trước port `127.0.0.1:8000`:

### Mẫu Caddyfile (tự cấp chứng chỉ SSL Let's Encrypt):

```caddy
py-data.ten-mien-cua-ban.com {
    reverse_proxy 127.0.0.1:8000
}
```

### Mẫu Nginx block:

```nginx
server {
    listen 443 ssl http2;
    server_name py-data.ten-mien-cua-ban.com;

    # ssl_certificate / ssl_certificate_key ...

    client_max_body_size 30M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

*(Lưu ý `client_max_body_size 30M` và `proxy_read_timeout 120s` để không cắt ngang các request lấy PDF BCTC tối đa 25 MiB hoặc truy vấn VnStock/VNDirect nhiều trang.)*

---

## 5. Cập nhật cấu hình bên Java Spring Boot Backend

Trong repo `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA`, adapter gọi Python đọc cấu hình theo prefix `financial.python-service` (`PythonFinancialDataProperties.java` & `PythonFinancialDataConfiguration.java`).

Mở `application-local.properties` (hoặc biến môi trường lúc deploy Java) và trỏ sang server mới:

```properties
# Đổi từ https://he-thong-data-tai-chinh-test.vercel.app sang URL server Python tự host:
financial.python-service.base-url=https://py-data.ten-mien-cua-ban.com
# (Hoặc http://127.0.0.1:8000 nếu Java và Python chạy cùng máy)

# PHẢI khớp 100% với PYTHON_SERVICE_TOKEN trong .env của Python (>= 32 ký tự)
financial.python-service.api-token=${PYTHON_SERVICE_TOKEN}
financial.python-service.connect-timeout=5s
financial.python-service.read-timeout=45s
```

Restart Java Backend sau khi đổi cấu hình.

---

## 6. Kiểm tra nghiệm thu trước khi tắt Vercel

Chạy lần lượt các kiểm tra sau trên máy chủ / máy chạy Java:

```bash
# 1. Kiểm tra health (không cần token)
curl -sS http://127.0.0.1:8000/api/v1/health

# 2. Xác nhận API đã khóa bảo vệ khi không có token (phải trả HTTP 403)
curl -i -sS http://127.0.0.1:8000/api/v1/capabilities

# 3. Kiểm tra capabilities & providers với Bearer token
TOKEN="<PYTHON_SERVICE_TOKEN>"
curl -sS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/capabilities
curl -sS -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8000/api/v1/providers

# 4. Kiểm tra gọi thật upstream (VNDirect proxy + CafeF index)
curl -sS -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8000/api/v1/proxy/providers"
curl -sS -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8000/api/v1/cafef/indices/VNINDEX/ohlcv?start=2026-11-01&end=2026-11-15"
```

Sau đó gọi API kiểm tra phía **Java Backend** (`GET /api/external-financial-data/capabilities`) để xác nhận Java kết nối tới server Python mới thành công. Khi mọi kiểm tra đạt chuẩn, bạn có thể vào Vercel Dashboard để **Pause / Delete deployment** hoặc gỡ domain Vercel an toàn.

### VnStock SDK v6 trên Docker

Docker cài `vnstock` và `vnstock-oapi` từ `requirements-vnstock.txt`. Nếu chạy Python trực tiếp ngoài Docker, dùng `pip install -r requirements.txt -r requirements-vnstock.txt`.

Khai báo khóa Open API trong `/home/mai-van-nam/app-config/.env.python` theo nguồn cần dùng:

```dotenv
VNSTOCK_INDEX_SOURCE=kbs
FHSC_API_KEY=
SSI_API_KEY=
SSI_API_SECRET=
```

- Mặc định, nến ngày VNINDEX, VN30 và HNXINDEX tiếp tục dùng KBS trực tiếp, không yêu cầu key. Đặt `VNSTOCK_INDEX_SOURCE=fhsc` hoặc `ssi` và khai báo khóa tương ứng để lấy nến qua SDK.
- Adapter dùng FHSC cho giá cổ phiếu, hồ sơ và báo cáo tài chính. Tuyến thành phần chỉ số dùng SSI. Khóa tài khoản `VNSTOCK_API_KEY` phục vụ bộ chỉ tiêu theo quyền và tách biệt với các khóa nguồn.
- SDK v6 đã bỏ tuyến tin theo doanh nghiệp. Route cũ trả 501 có mã `VNSTOCK_COMPANY_NEWS_REMOVED`. Gói sponsor `vnstock_news` là tích hợp riêng.
- Kiểm tra ngày 30/11/2026: 74 bài kiểm thử Python đạt, kho chính thức trả cả hai gói tương thích Linux x86-64/Python 3.12, và API VNINDEX thử với KBS thật trả hai phiên 26–27/11. Các tuyến SSI và FHSC báo thiếu khóa trong môi trường thử nên chưa xác nhận dữ liệu upstream của hai nguồn đó.

---

## 7. Chạy thêm Local AI Pipeline (`local_ai_service`) trên cùng máy host

Code pipeline sạch của **Local AI** đã được đưa vào thư mục `local_ai_service/` của repo này (đã cấu hình `.gitignore` để loại trừ `.venv`, `data/`, `exports/`, `report/`, `.joblib`, `.pkl`, `.ipynb`, `service_token.txt`, `application-local.properties`).

### Cách A: Chạy đồng thời bằng Docker Compose (`--profile local-ai`)

`local_ai_service/Dockerfile` cài sẵn **Python 3.12 + OpenJDK 21** để biên dịch/chạy các đặc trưng Java và mô hình `scikit-learn`. Thêm tùy chọn `LOCAL_AI_SERVICE_TOKEN` vào `.env` ở thư mục gốc rồi chạy:

```bash
docker compose --profile local-ai up -d --build
curl -sS http://127.0.0.1:8765/api/health
```

*(Dữ liệu SQLite, dataset và model `.joblib` train mới sẽ được giữ bền vững trong Docker volume `local_ai_data`.)*

### Cách B: Chạy trực tiếp bằng Python 3.12 (+ Java 21)

```bash
cd local_ai_service
cp .env.example .env
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -B run.py --host 127.0.0.1 --port 8765
```

### Lưu ý khi chuyển đổi dần sang luồng "Java đẩy dữ liệu — Python không query DB"

1. Tách riêng 2 cấu hình base URL bên Java Backend: cổng `8000` cho proxy/dữ liệu ngoài và cổng `8765` cho `local_ai_service`.
2. Khi nâng cấp giai đoạn tiếp theo để bỏ hẳn `LOCAL_AI_DB_PROPERTIES`, giữ Python thuần nhận dataset tổng hợp từ Java, tự chia thời gian, trả JSON đánh giá cho Admin UI và mở thêm endpoint `POST /api/models/active/predict`.
