# Local AI Lab

Dịch vụ local để **kiểm tra dữ liệu → bổ sung dữ liệu qua backend thật → snapshot chỉ đọc → tạo dataset → đánh giá
(3 cách chia dữ liệu) → train → phát hành có duyệt → chấm forward**, có giao diện admin và chế độ tự động train lại.

Mô hình là **xếp hạng tham khảo** (`RESEARCH_ONLY`), không phải khuyến nghị đầu tư.

## Chạy

```powershell
cd D:\HeThong_PhanTichTaiChinh\HE_THONG_DATA_TAI_CHINH_AI_LOCAL\local_ai_service
# (tuỳ chọn) tài khoản ADMIN của backend để tự bổ sung dữ liệu — chỉ đặt trong phiên shell, không ghi vào file
$env:LOCAL_AI_BACKEND_USERNAME = '<admin>'
$env:LOCAL_AI_BACKEND_PASSWORD = '<mật khẩu>'
.\run.ps1            # mở http://127.0.0.1:8765, token ở data\service_token.txt
```

Test:

```powershell
..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t .
```

Sinh lại biểu đồ báo cáo (mặc định dùng bộ thí nghiệm `26/11`, có thể chỉ định ID mới):

```powershell
python -B report\generate_figures.py --v1 1a682100bae04703 --v2 b1bab595843245a9 --v3 653864c8150e4668
```

## Kiến trúc

| Thư mục | Nội dung |
|---|---|
| `vendor/` | Mã rank-v3 giữ nguyên từng byte (`train_rank.py`, `predict_rank.py`, Java đặc trưng, SQL export). SHA trong `VENDOR_SHA256.txt`. Không còn phụ thuộc repo `HE_THONG_DATA_TAI_CHINH_TEST` |
| `lab/readiness.py` | Readiness theo quy tắc rank-v3 + phát hiện phần thiếu (giá, chỉ số, BCTC kỳ mới) |
| `lab/backend.py` | Bổ sung dữ liệu qua backend đang chạy: đăng nhập JWT → `/api/ingestions/manual` → validation → build đúng version. Lưu biên nhận từng lượt |
| `lab/data_pipeline.py` | Snapshot chỉ đọc (REPEATABLE READ, SHA) và dataset (Java `RankDataset`, BCTC Case B) |
| `lab/splitters.py` | `walk_forward`, `rolling_window`, `single_split` — luôn purge theo ngày biết nhãn + embargo |
| `lab/engine.py` | GridSearchCV trên giai đoạn phát triển, baseline (gồm `FACTOR_COMPOSITE`), gate, chọn model. Hồi cứu chỉ để báo cáo |
| `lab/lifecycle.py` | Train cuối, `.joblib` + SHA, dự báo phát hành, publish/rollback, chấm forward |
| `lab/jobs.py` | Hàng đợi job (một job/lần), pipeline đầy đủ, scheduler tự động |
| `lab/api.py`, `web/` | API (Bearer token, chỉ nghe `127.0.0.1`) và giao diện admin |
| `data/` | SQLite registry, snapshot, dataset, thí nghiệm, model, log job, biên nhận bổ sung dữ liệu |

## Quy tắc an toàn

- **Không ghi trực tiếp vào DB nghiệp vụ.** Đọc qua kết nối `read_only`. Bổ sung dữ liệu chỉ qua API backend (ingestion → validation → build), chỉ cho khoảng chưa có dòng canonical, có giới hạn số lượt (`LOCAL_AI_FILL_MAX_WINDOWS`, mặc định 400), dừng ngay khi lỗi đăng nhập/quyền/kết nối.
- **Chỉ chọn model trên giai đoạn phát triển.** Hồi cứu đã được xem nhiều lần nên không dùng để chọn.
- **Tự động train, không tự phát hành.** Phát hành cần lý do; có rollback.
- Mỗi thí nghiệm lưu cấu hình đã khoá + SHA dataset + SHA cấu hình.

## Cấu hình (biến môi trường)

| Biến | Mặc định |
|---|---|
| `LOCAL_AI_DB_PROPERTIES` | `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA/application-local.properties` (chỉ đọc `spring.datasource.*`) |
| `LOCAL_AI_BACKEND_URL` | `http://192.168.50.12:8080` |
| `LOCAL_AI_BACKEND_USERNAME` / `LOCAL_AI_BACKEND_PASSWORD` | không có — cần để bổ sung dữ liệu |
| `LOCAL_AI_SERVICE_TOKEN` | tự tạo ở `data/service_token.txt` |
| `LOCAL_AI_UNIVERSE_TARGET` | 100 |

Bàn giao đầy đủ (phân tích, việc còn lại, chỉ tiêu đánh giá): [HANDOVER_LOCAL_AI.md](HANDOVER_LOCAL_AI.md).

## Nghiệm thu ngày 26/11/2026

- 18 test đạt: parity với rank-v3 (sai số ≤ 1e-9), 6 test chống rò rỉ cho 3 cách chia, 9 test bổ sung dữ liệu với backend giả lập (mock), vòng đời model và API token.
- Chạy thật: pipeline đầy đủ (readiness → snapshot chỉ đọc → 3 dataset → 3 thí nghiệm → 3 model) hết khoảng 6 phút. Dữ liệu chốt đến 19/11, 100 mã đạt.
- Bổ sung dữ liệu: dry run thật đã lập được 155 lượt gọi (78 mã thiếu từ 20/11, 23 mã thiếu từ 17/10, 2 chỉ số, BCTC quý 3/2026 của 25 mã). **Chưa chạy thật** vì cần tài khoản ADMIN do chủ dự án cấp qua biến môi trường.
- Kết quả: cả 3 cách chia đều không có ML vượt cổng. Mô hình được chọn là FACTOR_COMPOSITE (single split chọn MOM2_FIXED). Rolling 36 tháng làm ML âm mạnh hơn ở giai đoạn phát triển (Logistic IC −0,164, t = −4,19).

## Phụ thuộc DB

Snapshot đọc các view `vw_training_market_observations_v1` và `vw_training_statement_inputs_v1` trong `public`. Backend chính đã gỡ mã Local AI nhưng còn giữ các view này; nếu chúng bị xoá, snapshot sẽ dừng với lỗi rõ ràng.
