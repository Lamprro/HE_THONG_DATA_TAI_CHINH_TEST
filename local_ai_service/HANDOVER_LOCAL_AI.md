# Bàn giao Local AI: phân tích, cách hoàn thiện và chỉ tiêu đánh giá

Cập nhật 02/12/2026 — Giao diện vận hành hiện nằm ở Admin → Vận hành AI → Local AI. Các đường dẫn giao diện web trong ghi chú lịch sử bên dưới thuộc phiên bản trước. Xem [README](README.md) để vận hành bản hiện tại.

## Cập nhật ngày 02/12/2026 cho luồng Admin

Admin chạy bộ dự báo thị trường bằng `market_suite` khi chạy tay, theo tháng và sau lô dữ liệu chuẩn mới. Phần xếp hạng ở tài liệu ngày 26/11 bên dưới là pipeline nghiên cứu riêng. Mô hình và mã huấn luyện nằm trong `vendor/market_suite`. Đóng gói xong, Admin có thể đọc đánh giá hoặc dự báo từng mã tại ngày chốt của phiên bản. Việc phát hành gói và hiển thị cho user là thao tác riêng.

Lượt train được lưu vào `jobs`; các cuộc gọi dự báo theo mã được lưu từ bản này vào `suite_calls` trong SQLite trên volume Local AI. Các lần đọc báo cáo đánh giá và các lần đọc dự báo đã lưu trên trang user không gọi lại mô hình. Dữ liệu lịch sử cũ vẫn dùng để tra cứu các lượt train.

Nghiệm thu tại máy: 32 bài Local AI đạt, 4 bài theo điều kiện bỏ qua. Một lượt train thật qua API trên môi trường cô lập dùng snapshot chỉ đọc, đóng gói 9 tác vụ, xác nhận 24 mã đủ dữ liệu, trả dự báo FPT và kiểm tra cuộc gọi theo đúng phiên bản. Gói thử không được phát hành.

**Ngày lập: 26/11/2026 (giờ Việt Nam).** Dành cho AI/agent tiếp quản. Đọc hết mục 1–4 trước khi sửa bất cứ thứ gì.
Mọi số liệu dưới đây đã được kiểm chứng trên máy và DB thật vào ngày lập, trừ khi ghi khác.

---

## 0. Tóm tắt một trang

| Câu hỏi | Trả lời ngắn |
|---|---|
| Local AI làm gì? | Xếp hạng tương đối ~100 cổ phiếu HOSE cho **quý tới** (V1) hoặc **63 phiên tới** (V2/V3): mã nào có khả năng vượt trung vị rổ. Đầu ra: score, percentile, nhóm TOP/MIDDLE/BOTTOM |
| Ở đâu? | `D:/HeThong_PhanTichTaiChinh/HE_THONG_DATA_TAI_CHINH_AI_LOCAL/local_ai_service` (service local, không phải git repo) |
| Chạy thế nào? | `run_with_backend.ps1` (hỏi tài khoản backend) hoặc `run.ps1`. UI + API tại `http://127.0.0.1:8765` |
| Chất lượng hiện tại | ML (Logistic/HistGB/RandomForest) **chưa thắng baseline** ở giai đoạn phát triển. Mô hình được chọn là `FACTOR_COMPOSITE` (baseline không fit, IC dev ≈ 0,04–0,05, **chưa có ý nghĩa thống kê**). **Chưa có forward.** Chỉ dùng làm **xếp hạng tham khảo** (`RESEARCH_ONLY`) |
| Dữ liệu | 103 mã có giá (79 mã từ 2016), VNINDEX/VN30 từ 2016, đủ đến **26/11/2026**; BCTC 105 mã. 100/100 mã qua cổng readiness |
| Việc còn lại quan trọng nhất | (1) Bổ sung 31 BCTC quý 3/2026 còn thiếu; (2) biên nhận audit cho lần sửa 10.092 báo cáo; (3) lịch forward tháng 01/2027; (4) báo cáo môn Học máy; (5) chỉ thử thêm giả thuyết đã khoá protocol trước |

---

## 1. Bản đồ hệ thống

| Thành phần | Vị trí / địa chỉ | Ghi chú |
|---|---|---|
| **Local AI Lab (code chính)** | `HE_THONG_DATA_TAI_CHINH_AI_LOCAL/local_ai_service` | Không có `.git`. Sao lưu thư mục trước khi sửa lớn |
| Python venv | `HE_THONG_DATA_TAI_CHINH_AI_LOCAL/.venv` | Python 3.13, sklearn 1.9.1, pandas 2.3.3, fastapi 0.115.6, uvicorn 0.32.1, psycopg2-binary 2.9.10 |
| Backend thật đang chạy | `http://192.168.50.12:8080`, build `cc4f883` (= `origin/main` của `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA`) | Spring Security + **JWT**: `POST /api/auth/login` với tài khoản role ADMIN |
| PostgreSQL | `192.168.50.12:5432/postgres` | Đọc qua `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA/application-local.properties` (`spring.datasource.*`) |
| Backend Java chính (source) | `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA` | Commit `a3d8f7a` **đã gỡ Local AI** khỏi backend; ranh giới: Local AI là dự án riêng |
| Repo cũ chứa bằng chứng | `HE_THONG_DATA_TAI_CHINH_TEST` (nhánh `feature/llm-processing`) | Được ghi là "bản clone cũ, chờ xóa". Chứa `scripts/local_ai_suite` (nguồn gốc code), `output/local-ai-review/*` (bằng chứng rank-v1..v3). 2 commit local chưa push |
| Repo Python provider | `HE_THONG_DATA_TAI_CHINH_PYTHON` | Commit `67f43d5` trên `main` (chưa push) gộp sửa currency + thay đổi phân trang API VNDirect |
| Repo tham khảo | `financial-ai-service` | Chỉ lấy ý tưởng luồng UI/API. **Không** dùng builder (Case A rò rỉ BCTC, dùng `close_price`, không purge) |

**Phụ thuộc DB bắt buộc:** view `vw_training_market_observations_v1`, `vw_training_statement_inputs_v1` trong `public`. Backend đã gỡ code Local AI nhưng còn giữ view. Nếu view mất, snapshot dừng với lỗi rõ ràng. Không tự tạo lại view trên DB nghiệp vụ khi chưa được chủ dự án đồng ý.

---

## 2. Bài toán học máy

### 2.1 Định nghĩa
- **Đơn vị mẫu:** (mã, origin). Origin = ngày cuối quý (V1) hoặc cuối tháng (V2/V3).
- **Đặc trưng:** chỉ dùng dữ liệu ≤ origin. 10 đặc trưng giá/khối lượng (return 1q/2q/4q, ret120, volatility, downside volatility, log volume, giá/MA50, giá/MA200, max drawdown) → **xếp hạng phần trăm trong cùng origin** (`*_rk`). V3 thêm 5 đặc trưng BCTC (`npat_yoy`, `revenue_yoy`, `debt_equity`, `roe_ttm`, `roa_ttm`) theo **Case B**: chỉ dùng báo cáo đã "khả dụng" theo quy tắc trễ 45 ngày (quý) / 90 ngày (năm).
- **Nhãn chính:** `label_relative` = 1 nếu lợi suất kỳ tới **vượt trung vị cả rổ** ở cùng origin. (`label_absolute` = giá tăng/không tăng, chỉ để đối chiếu.)
- **Horizon:** V1: cuối quý → cuối quý sau. V2/V3: 63 phiên từ cuối tháng (nhãn chồng lấp giữa các tháng → cần embargo).
- **Rổ mã:** danh sách mã đạt readiness (≥1200 phiên từ 2021, ≥95% lịch, có dữ liệu hai đầu). Giới hạn đã biết: **thiên lệch sống sót** (rổ theo danh sách niêm yết hiện tại).

### 2.2 Vì sao phải làm như vậy (bài học đã có bằng chứng)
1. **Nhãn tuyệt đối bị thị trường chung chi phối:** ~30% phương sai nhãn chỉ do "quý đó thị trường lên hay xuống" → mô hình học thị trường, không học cổ phiếu. Dùng nhãn tương đối.
2. **Rò rỉ BCTC (Case A):** ghép BCTC quý q vào mẫu dự báo quý q+1 cho IC giả +0,139 (t=3,6), ~90% tín hiệu nằm trong 45 ngày đầu quý sau = thời điểm công bố. Case B (trễ) cho IC ≈ 0. **Không bao giờ dùng Case A.**
3. **Ngày công bố trong DB không dùng được:** `published_at` trống 100%, `financial_periods.report_date` = ngày cuối kỳ. Dùng quy tắc trễ cố định.
4. **Cohort nhỏ thời kỳ đầu:** trước 2022 nhiều origin chỉ có 25 mã → cổng chọn chỉ chấm origin có cohort ≥ 90% cohort lớn nhất.

---

## 3. Kiến trúc Local AI Lab

```
readiness (chỉ đọc) ──► gaps ──► [fill qua backend thật] ──► readiness lại
        │                                     (ingestion → validation → build đúng version)
        ▼
snapshot chỉ đọc (Java CanonicalReadOnly, REPEATABLE READ, SHA từng file)
        ▼
dataset (Java RankDataset + verify_panel + Case B)  ── SHA dataset
        ▼
experiment = dataset + cấu hình khoá (thuật toán, grid, cách chia, gate)
        │   GridSearchCV trên fold PHÁT TRIỂN → chọn baseline/challenger → gate
        │   hồi cứu: chỉ báo cáo
        ▼
model (.joblib + SHA) → issued.json (dự báo phát hành) → publish (có lý do) / rollback
        ▼
forward: chấm khi nhãn đến hạn trên dataset quan sát sau
```

| File | Vai trò |
|---|---|
| `vendor/` | Mã rank-v3 giữ nguyên từng byte (`train_rank.py`, `predict_rank.py`, `evaluate_rank_forward.py`, 6 file Java, 9 SQL). SHA ở `vendor/VENDOR_SHA256.txt`. **Không sửa vendor**; muốn đổi logic thì viết trong `lab/` |
| `lab/settings.py` | Cấu hình qua biến môi trường |
| `lab/db.py` | Kết nối PostgreSQL `default_transaction_read_only=on` |
| `lab/readiness.py` | Readiness rank-v3 + gaps (giá/chỉ số từ phiên cuối +1 đến phiên hoàn tất gần nhất; BCTC thiếu kỳ có hạn công bố đã qua) |
| `lab/backend.py` | Client backend: login JWT, `POST /api/ingestions/manual`, đọc raw (**từ DB**, vì backend không trả body qua HTTP), `POST /api/admin/validation/raw-payloads/{id}`, `POST /api/ingestion-jobs/{job}/versions/{v}/build`; retry 409 và lỗi mất kết nối; tách cửa sổ quanh ngày OHLC lỗi; dừng nếu 5 cửa sổ dài liên tiếp trống; hỗ trợ huỷ |
| `lab/data_pipeline.py` | Snapshot + dataset |
| `lab/splitters.py` | `walk_forward`, `rolling_window`, `single_split` + purge theo `label_available_at`/`target_end` + embargo (mặc định 1 tháng cho dữ liệu tháng) |
| `lab/engine.py` | Tái hiện `run_variant` rank-v3, chỉ khác là splitter cấu hình được |
| `lab/lifecycle.py` | Thí nghiệm, train cuối, phát hành, rollback, forward |
| `lab/jobs.py` | Hàng đợi (1 job/lần), pipeline, scheduler tự động (mặc định tắt, **không tự phát hành**) |
| `lab/api.py`, `web/` | API Bearer token + UI 6 tab |
| `data/` | `lab.sqlite`, `snapshots/`, `datasets/`, `experiments/`, `models/`, `jobs/*.log`, `fill/*.json` (biên nhận từng lượt gọi backend) |

### 3.1 API
`GET /api/health` (không cần token) · `GET /api/overview` · `GET /api/options` · `POST /api/readiness {through?}` · `POST /api/fill {apply, kinds[], symbols[], reason}` · `POST /api/snapshots {through?}` · `GET /api/snapshots` · `POST /api/datasets {snapshot_id, frequency, financial, business_date}` · `GET /api/datasets` · `POST /api/experiments {dataset_id, config}` · `GET /api/experiments[/{id}]` · `POST /api/models {experiment_id, role}` · `GET /api/models` · `POST /api/models/{id}/publish {reason}` · `POST /api/models/rollback {frequency, reason}` · `GET /api/predictions[/active]` · `POST /api/forward {prediction_id, observed_dataset_id}` · `GET /api/forward` · `POST /api/pipeline {fill_data, train, through?, reason}` · `GET|PUT /api/auto` · `GET /api/jobs[/{id}]` · `POST /api/jobs/{id}/cancel`.

### 3.2 Cấu hình thí nghiệm (ví dụ)
```json
{
  "target": "label_relative",
  "feature_set": "market_rank",            // market_rank | market_financial_rank | market_raw
  "algorithms": {"Logistic": null, "HistGB": null, "RandomForest": null},   // null = grid mặc định rank-v3
  "baselines": ["MAJORITY", "MOM2_FIXED", "MOM120_RANK", "FACTOR_COMPOSITE"],
  "split": {"strategy": "walk_forward", "parameters": {"embargo_months": 1, "min_train_rows": 80}},
  "development_end": "2024-06-30",
  "retrospective_start": "2025-01-01",
  "min_cohort_fraction": 0.9,
  "gate": {"auc_gain": 0.02, "min_ic_t": 2, "min_win_fraction": 0.55, "min_recall": 0.45}
}
```

---

## 4. Hiện trạng và kết quả (đã kiểm chứng)

### 4.1 Kiểm thử
- **22 test đạt** ngày 26/11 (`..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t .`, ~1 phút):
  - `test_parity`: engine tái hiện rank-v3 V1 chính xác (sai số ≤ 1e-9: cùng model chọn, tham số, gate, mọi chỉ số).
  - `test_splitters` (6): không train trên nhãn chưa biết ở cả 3 cách chia; embargo tháng; đổi nhãn tương lai không đổi tập train; rolling bỏ dữ liệu cũ; single split dùng một tập train cố định; từ chối tham số lạ.
  - `test_backend_fill` (13, **backend giả lập — mock**): luồng login/ingestion/validation/build, retry 409, retry mất kết nối, tách cửa sổ OHLC lỗi, body thiếu → đọc DB, chặn nguồn trống bất thường, huỷ, giới hạn kích thước, mốc ngày.
  - `test_lifecycle_api` (2): experiment → train → publish → rollback; API từ chối khi thiếu/sai token.

### 4.2 Chạy thật
- Pipeline đầy đủ (dữ liệu đến 19/11): readiness → snapshot → 3 dataset → 3 thí nghiệm → 3 model, ~6 phút.
- Bổ sung dữ liệu thật ngày 26/11 qua backend `cc4f883`:
  - **Giá: 103/103 cửa sổ BUILT**, **chỉ số: 2/2 BUILT**, **BCTC: 19/50 BUILT** (job dừng ở lượt 20 do server đóng kết nối — đã thêm retry; **31 BCTC còn thiếu**).
  - Audit sau bổ sung (chỉ đọc): 261.833 phiên canonical (+968), 0 trùng (mã, ngày), 0 lỗi OHLC, VNINDEX/VN30 đủ đến 26/11 (coverage 100%), **100/100 mã đạt readiness**, 0 BCTC canonical trùng; BCTC mới có `currency=VND`, `unit_scale=1`.
  - Sự cố đã xảy ra: lần chạy đầu đọc body qua HTTP (backend không trả) nên coi là trống → **66 bản ghi raw audit + ingestion run, không ghi canonical**. Đã sửa (đọc raw từ DB).

### 4.3 Kết quả mô hình (dữ liệu đến 19/11, cùng snapshot)
| Thí nghiệm | Cách chia | Model được chọn | IC dev composite (t) | IC dev ML tốt nhất | Ghi chú |
|---|---|---|---|---|---|
| V1 quý | walk_forward | FACTOR_COMPOSITE | 0,036 (0,52) | RF −0,012 | 13 origin dev |
| V2 tháng | walk_forward | FACTOR_COMPOSITE | 0,049 (0,83) | RF −0,041 | Logistic −0,120 (t −2,55) |
| V3 tháng + BCTC | walk_forward | FACTOR_COMPOSITE | 0,049 (0,83) | HistGB −0,047 | BCTC không giúp |
| V2 tháng | rolling 36 tháng | FACTOR_COMPOSITE | 0,049 | HistGB −0,098 | **Logistic −0,164 (t −4,19)** |
| V2 tháng | single split 2022-12-31 | MOM2_FIXED | 0,013 | HistGB −0,012 | 15 origin |
| V1 quý | rolling 36 tháng | FACTOR_COMPOSITE | 0,036 | RF −0,033 | |

Hồi cứu 2025–Q3/2026 (chỉ để xem): ML IC 0,06–0,15 — **không dùng để chọn** vì giai đoạn này đã được xem nhiều lần và chỉ là một chu kỳ thị trường.

> Kết quả pipeline trên dữ liệu đã bổ sung đến 26/11: xem mục 4.4 (điền sau khi job chạy xong).

### 4.4 Pipeline trên dữ liệu đến 26/11 (job trong `data/current_pipeline_job.txt`, SUCCEEDED)
| Biến thể | Dataset | Origin mới nhất (số mã) | Model được chọn → ID | IC dev composite | IC dev ML tốt nhất |
|---|---|---|---|---|---|
| V1 quý | 3.607 dòng, 39 origin | 30/09/2026 (99) | FACTOR_COMPOSITE → `38650db4639a4ed1` | 0,036 | RF −0,012 |
| V2 tháng | 10.921 dòng, 118 origin | 31/10/2026 (**95**, trước bổ sung là 75) | FACTOR_COMPOSITE → `ebe722ec37c84ae2` | 0,049 | RF −0,041 |
| V3 tháng + BCTC | 10.921 dòng; BCTC phủ ROE 98,6%, NPAT YoY 97,9%, D/E 100% | 31/10/2026 (95) | FACTOR_COMPOSITE → `04055a82667c4964` | 0,049 | HistGB −0,046 |

Kết quả chọn mô hình giống lần chạy dữ liệu đến 19/11 (phần lịch sử dùng để chọn không đổi). Origin tháng 11 sẽ có sau 30/11.

**Phát hành 26/11 theo yêu cầu chủ dự án:** V1 `38650db4639a4ed1` (quý, ACTIVE) và V2 `ebe722ec37c84ae2` (tháng, ACTIVE). V3 `04055a82667c4964` giữ `TRAINED` vì cùng công thức composite với V2 nên cho cùng bảng xếp hạng (mỗi tần suất chỉ một model ACTIVE). Cả hai dự báo phát hành giữa kỳ (`PARTIAL_HORIZON_RESEARCH`), **không dùng làm bằng chứng forward**. Bảng xếp hạng xuất bằng `export_rankings.py` vào `exports/2026-11-26/` (CSV UTF-8 có BOM để mở bằng Excel, JSON, `summary.json`).

**Về yêu cầu "mô hình phải đạt chuẩn":** model đạt chuẩn = model được cổng chọn. Không nới cổng hay chỉnh tham số theo kết quả để ML vượt cổng (đó là p-hacking; kết quả sẽ không giữ được khi forward). Con đường hợp lệ duy nhất để ML được chọn: giả thuyết mới khoá protocol trước (mục P2-1) và vượt cổng trên dữ liệu chưa dùng/forward.

### 4.5 Diễn giải
1. **ML âm ở quá khứ, dương ở 2025–2026** → quan hệ đặc trưng–lợi suất **đổi chiều theo chu kỳ**. Cửa sổ trượt 36 tháng làm IC âm mạnh và có ý nghĩa: quy luật học từ 3 năm gần nhất **thường đảo ở kỳ sau** (giả thuyết "đảo chiều phần bù nhân tố").
2. **BCTC trễ 1 quý không thêm thông tin** cho xếp hạng 3 tháng trong rổ này.
3. **Composite (ít sụt giảm + ít biến động + động lượng trung hạn)** là ổn định nhất nhưng vẫn yếu.
4. Kết luận vận hành: **dùng làm tham khảo; mọi tuyên bố chất lượng chỉ được dựa trên forward.**

---

## 5. Việc còn lại — cách làm chi tiết

Thứ tự: P0 → P1 → P2. Mỗi việc có **điều kiện xong** (Definition of Done).

### P0-1. Bổ sung 31 BCTC quý 3/2026 còn thiếu
1. Khởi động lại service để nạp code có retry: `.\run_with_backend.ps1` (chủ dự án **tự nhập** tài khoản ADMIN; agent không được nhập mật khẩu).
2. UI tab Dữ liệu → bỏ chọn Giá/Chỉ số, chỉ chọn BCTC → "Xem trước" → kiểm tra 31 mục → "Bổ sung thật". Hoặc API: `POST /api/fill {"apply":true,"kinds":["FINANCIAL"],"reason":"..."}`.
3. Theo dõi `GET /api/jobs/{id}`; nếu treo dùng `POST /api/jobs/{id}/cancel`.
4. Audit chỉ đọc: 0 BCTC canonical trùng `(security, financial_period, statement_type)`; các báo cáo mới có `currency='VND'`, `unit_scale=1`; `readiness.gaps(...)["summary"]` không còn `FINANCIAL` (trừ mã nguồn chưa có báo cáo — ghi lại danh sách).
**Xong khi:** gaps FINANCIAL = 0 hoặc mỗi mục còn lại có lý do ghi trong biên nhận.

### P0-2. Biên nhận audit cho lần sửa 10.092 báo cáo (21/11)
Lần sửa `currency/unit_scale` bằng SQL trực tiếp (`HE_THONG_DATA_TAI_CHINH_TEST/scripts/financial_metadata_repair.sql`) **không có dòng trong `data_correction_audit`** và ghi đè `metadata_provenance.source.currency` như thể nguồn cung cấp.
1. Xuất danh sách statement ID đã sửa (điều kiện: `metadata_provenance->'source'->>'provider'='vndirect'` và hiện `currency='VND'`, không có khoá `repair`).
2. Ghi file biên nhận JSON: ID, trạng thái trước (currency NULL, `missing_training_metadata` có currency/unit_scale), sau, SHA migration, bằng chứng suy luận (độ lớn số liệu: tổng tài sản trung vị 1.524 tỷ VND, ROA quý 1,26%, vốn chủ/tài sản 51%).
3. **Chỉ khi chủ dự án đồng ý:** migration qua isolate → apply thêm khoá `metadata_provenance.repair = {inferred:true, migration_sha256, date, evidence}` và dòng `data_correction_audit`.
**Xong khi:** có biên nhận; nếu được duyệt, có khoá `repair` + audit.

### P0-3. Bảo toàn mã nguồn
1. Sao lưu `local_ai_service/` (zip có ngày) — thư mục này không có git.
2. Repo TEST: push 2 commit local lên nhánh tên thường (không chứa `codex`) **khi chủ dự án đồng ý**.
3. Repo Python: chuyển `67f43d5` khỏi `main` sang nhánh riêng, tách commit "metadata currency" và "phân trang API", chạy test provider, rồi mới push.
**Xong khi:** không còn thay đổi chỉ nằm ở một bản duy nhất trên máy.

### P1-1. Đánh giá forward (bằng chứng duy nhất về chất lượng)
1. **Đầu tháng 01/2027:** chạy pipeline với dữ liệu đến 31/12/2026 → train → **phát hành** model V1 (origin 31/12/2026, đích 31/03/2027) với lý do ghi rõ. Dự báo phát hành trước khi biết kết quả = `FULL_HORIZON_RESEARCH`.
2. Hằng tháng: phát hành V2 (origin cuối tháng, đích +63 phiên).
3. Khi đến hạn: tạo snapshot + dataset mới → `POST /api/forward`. Lưu kết quả.
4. Không sửa model/cấu hình giữa chừng của một lượt forward.
**Xong khi:** có ≥ 1 kết quả `REALIZED_RESEARCH` cho V1 (sau 31/03/2027).

### P1-2. Hoàn thiện vận hành
- Huỷ cho mọi loại job (hiện chỉ fill), timeout job, dọn thư mục `data/` cũ theo chính sách giữ N bản.
- Thông báo khi job AUTO xong (log/UI).
- Test cho `scheduler_tick` (idempotency theo tháng, không tự phát hành).
- Kiểm tra UI trên trình duyệt sau mỗi thay đổi.
**Xong khi:** test mới đạt, toàn bộ test cũ vẫn đạt.

### P2-1. Giả thuyết nghiên cứu (chỉ làm khi đã khoá protocol trước)
Quy trình bắt buộc cho **mỗi** giả thuyết: viết file protocol (mục tiêu, cấu hình, metric chính, ngưỡng, ngày khoá) → chạy **một lần** trên giai đoạn phát triển → báo cáo cả khi thất bại → chỉ forward mới xác nhận.
1. **Đảo chiều phần bù nhân tố:** từ kết quả rolling 36 tháng (IC −0,164), thử chiến lược "đảo dấu" hoặc đặc trưng "IC gần đây của nhân tố" trên dữ liệu **sau** ngày khoá protocol. Đây là kết luận rút ra sau khi xem dữ liệu → **không được** coi kết quả hồi cứu là bằng chứng.
2. **Xếp hạng trong ngành** (sector-neutral): cần nguồn ngành có lịch sử.
3. Thêm đặc trưng thanh khoản/quy mô (log giá trị giao dịch), khoảng cách tới đỉnh 52 tuần.
4. Horizon khác (1 tháng), nhãn top/bottom tercile.

### P2-2. Tích hợp vào hệ thống chính (cần đội backend đồng ý)
- Phương án đề xuất: Lab xuất bản dự báo ACTIVE vào bảng/endpoint **chỉ đọc**; backend/FE user hiển thị "Xếp hạng tham khảo" + disclaimer + ngày cutoff. Không đưa logic train vào backend (đã có quyết định ranh giới).

### P3. Chuyển đặc trưng Java sang Python
Chỉ làm khi cần bỏ Java: viết bản Python, **test khớp 100%** với `dataset.csv` do Java sinh (sai số ≤ 1e-12) trên ít nhất 2 snapshot.

### Báo cáo môn Học máy (song song)
Ánh xạ rubric: ≥3 dòng thuật toán (Logistic, HistGB, RandomForest) · `Pipeline` + `ColumnTransformer` (`vendor/train_rank.py: estimator`) · `GridSearchCV` (engine) · nhiều chỉ số (mục 6) · phân tích lỗi (IC theo năm, đổi chiều theo chu kỳ, rò rỉ Case A, ablation BCTC) · `.joblib` + hàm dự đoán (`predict_rank.format_batch`). Biểu đồ nên có: IC theo năm từng phương pháp; so sánh 3 cách chia; Case A vs Case B; learning curve theo số dòng train.

---

## 6. Chỉ tiêu đánh giá

### 6.1 Chỉ số mô hình (tính theo từng origin rồi lấy trung bình)
| Chỉ số | Ý nghĩa | Dùng để |
|---|---|---|
| **Rank IC** | Spearman giữa score và lợi suất vượt trội trong cùng origin | Chỉ số chính |
| **t-stat IC (Newey–West)** | Độ tin cậy của IC trung bình (đã hiệu chỉnh nhãn chồng lấp ở dữ liệu tháng) | Cổng |
| **AUC theo origin** | Khả năng xếp hạng nhãn vượt trung vị | Chọn baseline/challenger |
| Mức tăng AUC ghép cặp | Challenger − baseline theo từng origin, bootstrap theo khối | Cổng |
| Tỷ lệ origin thắng | % origin challenger hơn baseline | Cổng |
| Recall từng lớp, BA | Không thiên một phía | Cổng |
| **Top−Bottom** | Lợi suất vượt trội nhóm top 20% − bottom 20% (**trên horizon 1 quý / 63 phiên, không phải 1 tháng**) | Diễn giải kinh tế |
| IC > 0 (% origin) | Độ ổn định | Báo cáo |

### 6.2 Cổng chọn model (giai đoạn phát triển, đã khoá)
Challenger chỉ thay baseline khi **đồng thời**: mức tăng AUC ghép cặp ≥ 0,02; IC > 0 và t ≥ 2; thắng ≥ 55% origin; recall mỗi lớp ≥ 45%. Chỉ dùng origin có cohort ≥ 90% cohort lớn nhất. Đổi cổng = nâng phiên bản protocol + ghi lý do **trước** khi chạy.

### 6.3 Tiêu chí forward để bỏ nhãn RESEARCH_ONLY (đề xuất, cần chủ dự án duyệt)
- ≥ 4 kết quả forward quý (V1) **hoặc** ≥ 12 forward tháng (V2) phát hành trước actual.
- IC forward trung bình > 0,03 với t ≥ 2; ≥ 60% kỳ IC dương; Top−Bottom trung bình > 0.
- Không thua `FACTOR_COMPOSITE` quá 0,01 IC (nếu model phát hành là ML).
- Không có sự cố dữ liệu chưa giải thích trong các kỳ đó.

### 6.4 Chỉ tiêu dữ liệu (mỗi lần train)
| Chỉ tiêu | Ngưỡng |
|---|---|
| Mã đạt readiness | ≥ 100 |
| VNINDEX/VN30 coverage từ 2016 | ≥ 95%, không ngày OHLC/lineage lỗi |
| Lỗi OHLC canonical | 0 |
| Trùng canonical (giá, BCTC) | 0 |
| Cohort origin mới nhất | ≥ 95% rổ |
| BCTC kỳ cần thiết (hạn công bố đã qua) | 100% mã hoặc có lý do |
| Snapshot | `read_only=true`, SHA khớp manifest |

### 6.5 Chỉ tiêu kỹ thuật
- Toàn bộ test đạt; `test_parity` phải đạt khi không cố ý đổi logic.
- Mọi thí nghiệm có `config_sha256` + `dataset sha256`; mọi model có SHA `.joblib` + input.
- Bổ sung dữ liệu: 100% lượt gọi có biên nhận trong `data/fill/`.

---

## 7. Quy tắc an toàn bắt buộc
1. **Không ghi trực tiếp vào DB nghiệp vụ.** Chỉ đọc (`read_only`). Bổ sung dữ liệu chỉ qua backend (ingestion → validation → build).
2. **Agent không nhập mật khẩu** đăng nhập hệ thống thật. Chủ dự án tự nhập qua `run_with_backend.ps1` (SecureString, chỉ trong tiến trình). Khuyến nghị: **đổi mật khẩu `admin/admin`** và tạo tài khoản ADMIN riêng cho Local AI.
3. **Không chọn model bằng hồi cứu.** Không đổi protocol/gate sau khi xem kết quả mà không nâng phiên bản và ghi lý do.
4. **Không tự phát hành.** Phát hành cần lý do; model là tham khảo, kèm disclaimer.
5. Không xoá raw, version, schema staging cũ, bằng chứng trong `output/local-ai-review` khi chưa được duyệt. Còn 7 schema tạm trong DB (`local_ai_suite_e2e_*` ×5, `market_stage_*` ×2) — chỉ dọn khi chủ dự án quyết định.
6. Tên nhánh/commit thông thường (không chứa `codex`); không push khi chưa được đồng ý.
7. PowerShell 5.1: không dùng `*>&1`/`2>&1` khi gọi native exe dưới `$ErrorActionPreference='Stop'` (cảnh báo stderr bị coi là lỗi).
8. Sau mỗi thay đổi: cập nhật file này (đã sửa gì, test nào thực sự chạy, còn tồn đọng gì).

## 8. Checklist nghiệm thu cho người tiếp quản
- [x] `unittest discover` đạt toàn bộ (29/29 test PASS ngày 28/11)
- [x] Service khởi động, `/api/health` = UP, API token & UI static assets phục vụ đúng (ghi chú: kiểm tra trình duyệt tương tác qua Chrome DevTools chưa chạy do thiếu MCP kết nối)
- [x] Readiness: 100/100 mã, chỉ số sẵn sàng (đến `2026-11-27`)
- [x] Fill dry-run & **fill thật hoàn tất ngày 28/11**: `105/105 BUILT` (`d29e77332ed44946` PRICE/INDEX 27/11) + `31/31 BUILT` (`4b14a80ad6644d0f` BCTC Q3/2026) → `gaps = {}`, Q3/2026 phủ `105/105` mã (`currency='VND'`, `unit_scale=1`)
- [x] Pipeline tạo đủ snapshot, 3 dataset, 3 thí nghiệm, 3 model (đã chạy lại ngày 28/11 trên `03c3dfb946e74dc6` → `2e75383d96444cc5`, `c2aec37cded14cd4`, `71f1fd22532a4282`; giữ nguyên `ACTIVE` theo Lệnh 2.3 vì cùng `cutoff` và cùng `FACTOR_COMPOSITE`)
- [x] Thí nghiệm hiển thị tách phát triển/hồi cứu, IC theo năm, gate
- [x] Publish/rollback hoạt động, dự báo ACTIVE có disclaimer (tự đồng bộ `exports/latest/` + `/api/public/rankings/active`)
- [x] Forward chạy được (đã chạy thật trạng thái `PENDING_TARGET_MATURITY` cho `00cf6e04372f4a5e` và test đủ các nhánh realised/one-class)
- [x] Bàn giao được cập nhật

---

## 9. Báo cáo hoàn thiện Local AI Service & Kế hoạch bước tiếp theo (28/11/2026)

Báo cáo này ghi nhận các công việc đã thực hiện, kết quả kiểm chứng thực tế trên DB/API ngày **28/11/2026 (giờ Việt Nam)** trong phạm vi **chỉ sửa mã nguồn Local AI (`local_ai_service/`)**, giữ nguyên 100% `vendor/` và không sửa code backend Java/Python hay ghi trực tiếp vào PostgreSQL nghiệp vụ.

### 9.1 Hiện trạng dữ liệu & hệ thống kiểm chứng ngày 28/11/2026 (chỉ đọc)

| Thành phần | Trạng thái quan sát | Chi tiết kiểm chứng |
|---|---|---|
| **Backend Java live** | `UP` (`http://192.168.50.12:8080`) | `buildCommit: cc4f88395bdf2977be18efae3e194149ad5ba01b`, DB `UP`. Repo local `HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA` đang ở nhánh `clean-admin-architecture` (không sửa). |
| **Backend Python live** | `ok` (`https://he-thong-data-tai-chinh-test.vercel.app`) | `version: 0.7.4`, `build_commit: 7205d8c6bc1633b44ee01fd40c7b7676694d7a1b`. Đã test cả 31/31 BCTC Q3/2026 còn thiếu trên Vercel: tất cả đều trả `HTTP 200`, có dữ liệu `2026-09-30` và `financial_metadata` (`currency='VND'`, `unit_scale=1`). Repo local chậm 7 commit so với `origin/main`. |
| **PostgreSQL (`public`)** | `read_only` kiểm đạt | 103 mã có giá, **100/100 mã đạt readiness** đến `2026-11-27`, `stock_ohlc_failures = 0`. `VNINDEX`/`VN30`: 2.720 phiên (`2016-01-04` → `2026-11-26`, coverage 100%, 0 lỗi). `16_key_quality.sql`: **0 nhóm trùng** ở giá, BCTC và chỉ số. Các view `vw_training_*_v1` còn nguyên vẹn. |
| **Phần dữ liệu còn thiếu** | **136 cửa sổ** | • `PRICE`: 103 mã thiếu phiên `2026-11-27` (thứ Sáu).<br>• `INDEX`: `VNINDEX`, `VN30` thiếu phiên `2026-11-27`.<br>• `FINANCIAL`: **31 BCTC Q3/2026** (`HPG balance-sheet` + 15 mã còn lại đủ cả `income-statement` & `balance-sheet`: `HSG, MBB, MSN, PNJ, PVD, PVS, REE, SHB, SSI, STB, TCB, VCB, VIC, VND, VNM`). |
| **Kiểm toán BCTC P0-2** | Đã xuất biên nhận | • `10.092` BCTC VNDIRECT tạo trước 26/11 (81 mã, `774.032/774.032` item `unit='VND'`) chưa có khoá `metadata_provenance.repair`.<br>• `1.383` BCTC VNDIRECT tạo ngày 26/11 (19 build trong `b844625d`) đã có sẵn `currency='VND', unit_scale=1` từ nguồn.<br>• `2` BCTC `VNM CASH_FLOW` (nguồn `vnstock`, 22/11) còn `currency=NULL` (không ảnh hưởng `17_rank_financial.sql`).<br>• Bảng `public.data_correction_audit` **chưa tồn tại** trong DB. |
| **Toàn vẹn `vendor/`** | Đạt 18/18 file | Khớp 100% SHA-256 trong `vendor/VENDOR_SHA256.txt`. |

### 9.2 Các hạng mục đã hoàn thiện trong `local_ai_service/`

1. **P0-2 — Xuất biên nhận audit BCTC 21/11 (chỉ đọc DB):**
   - Bổ sung module [lab/audit.py](lab/audit.py), endpoint `POST /api/audits/financial-repair` và nút bấm trên tab Dữ liệu.
   - Đã xuất [data/audits/financial_metadata_repair_20261121_receipt.json](data/audits/financial_metadata_repair_20261121_receipt.json) và danh sách đầy đủ `10.092` ID tại `data/audits/financial_metadata_repair_20261121_statements.json` (SHA-256: `178ee5e8e21ef20fc0f28694e85911332d8593e019ac9fac6de6a1604c8c000a`, migration SQL SHA-256: `9552af41a14241cf74158364ab31d967c4202cb4cbf33c282729e9111a0544a3`).
   - Bằng chứng định lượng tính từ DB thật: `774.032/774.032` items `unit='VND'`, tổng tài sản trung vị `1.501,54` tỷ VND, ROA quý trung vị `0,012577` (~1,26%), vốn chủ/tổng tài sản trung vị `0,507981` (~50,8%), 0 trùng khoá canonical.

2. **P0-1 — Gia cố client bổ sung dữ liệu ([lab/backend.py](lab/backend.py)):**
   - Thêm retry cho HTTP tạm thời `429, 502, 503, 504` (tôn trọng `Retry-After`) bên cạnh retry lỗi ngắt kết nối TCP (`WinError 10054`).
   - Khi `POST /api/ingestion-jobs/{job}/versions/{v}/build` trả `HTTP 400` hoặc `409` do retry sau rớt socket mà server đã commit xong, client tự tra `data_versions.status` qua kết nối chỉ đọc — nếu đã là `ACTIVATED` thì ghi nhận `BUILT` (`alreadyActivated=True`) thay vì đánh lỗi.
   - *Lưu ý:* Chưa chạy `apply=True` bổ sung thật vì chưa có `LOCAL_AI_BACKEND_USERNAME`/`LOCAL_AI_BACKEND_PASSWORD` trong shell và tuân thủ quy tắc 7.2 (chủ dự án tự nhập qua `run_with_backend.ps1`).

3. **P1-1 — Hoàn thiện đánh giá forward & xuất bảng xếp hạng ([lab/lifecycle.py](lab/lifecycle.py), [export_rankings.py](export_rankings.py)):**
   - Sửa `forward()` kiểm tra khớp `frequency`, khớp `provider` theo `latest_features.csv` và xử lý an toàn trạng thái `REALIZED_ONE_CLASS` khi cohort thực tế chỉ có 1 lớp (tránh lỗi `roc_auc_score`).
   - Chạy kiểm chứng forward thật cho dự báo ACTIVE `00cf6e04372f4a5e` (`cutoff 2026-09-30` → `target_end 2026-12-31`) trên dataset `0135e52036da4edf`: trả về trạng thái `PENDING_TARGET_MATURITY` đúng thiết kế.
   - Đồng bộ tự động xuất xếp hạng ra `exports/<ngày>/` và `exports/latest/` (kèm `public_active_rankings.json`) mỗi khi `publish`, `rollback` hoặc chạy `export_rankings.py` (tự cô lập trong test khi đặt `LOCAL_AI_DATA_DIR`).

4. **P1-2 — Hoàn thiện vận hành & sửa lỗi tài nguyên ([lab/store.py](lab/store.py), [lab/jobs.py](lab/jobs.py), [lab/data_pipeline.py](lab/data_pipeline.py), [lab/engine.py](lab/engine.py), [lab/maintenance.py](lab/maintenance.py), [lab/api.py](lab/api.py), [web/](web/index.html)):**
   - Sửa rò rỉ `sqlite3.Connection` trong `lab/store.py` (đóng kết nối ở `finally`); thay `@app.on_event("startup")` bằng `lifespan` trong `lab/api.py`.
   - **Huỷ mọi loại job:** huỷ job đang `QUEUED` (bỏ qua thực thi → `CANCELLED`), kiểm tra huỷ hợp tác trong `pipeline`, `experiment` (giữa các thuật toán/origin), `train`, `snapshot`, `dataset`, `readiness`, `forward`; chấm dứt tiến trình con Java khi bị huỷ; trả HTTP `409` nếu huỷ job đã kết thúc.
   - **Timeout job:** thêm `LOCAL_AI_JOB_TIMEOUT_SECONDS` (mặc định 1800s) và `timeout_seconds` theo từng request (`10..86400`), quá hạn đánh dấu `TIMED_OUT` và dọn tiến trình con.
   - **Dọn thư mục `data/` giữ N bản:** viết `lab/maintenance.py` (`POST /api/maintenance/cleanup`, mặc định `dry_run=True`). Bảo vệ tuyệt đối model `ACTIVE`, mọi model từng `publish` (phục vụ rollback), mọi experiment/dataset/snapshot/prediction liên kết, `observed_dataset_id` trong `forward_results`, và job đang chạy/chờ. Chạy `dry_run=True` thực tế đề xuất dọn `12,79 MB` (1 model cũ, 1 prediction, 4 experiment dư) mà không đụng bản đang phát hành.
   - **Thông báo job `AUTO`:** lưu `auto_notifications` (tối đa 20 bản gần nhất) khi job `AUTO` kết thúc, trả trong `GET /api/overview`, có API `POST /api/notifications/ack` và banner cảnh báo trên tab Tổng quan.
   - **Giao diện web:** cập nhật [web/index.html](web/index.html) và [web/app.js](web/app.js) với nút Huỷ job, banner thông báo AUTO, khung Audit BCTC + Dọn dữ liệu ở tab Dữ liệu, và liên kết feed công khai ở tab Model & Dự báo.

5. **P2-2 — Contract tích hợp chỉ đọc cho hệ thống chính ([lab/api.py](lab/api.py)):**
   - Thêm endpoint `GET /api/public/rankings/active` (hợp đồng `local.stock.rank.public.v1`, chỉ đọc, không chứa secret/cấu hình, luôn gắn `research_only: true`, `production_eligible: false`, `replace_llm: false`, `disclaimer`, `cutoff`, `target_end`, `model_sha256`, `input_sha256`) và mirror file `exports/latest/public_active_rankings.json`.

6. **P0-3 — Sao lưu mã nguồn `local_ai_service/`:**
   - Đã tạo bản nén sao lưu ngày 28/11 tại `D:\HeThong_PhanTichTaiChinh\HE_THONG_DATA_TAI_CHINH_AI_LOCAL\backups\local_ai_service_20261128.zip` (`233` file, `58,69 MB`, SHA-256: `1c79f1f47f9e4732101c1b5edd8db95b163592164e14aea4d6ad805ae390526d`, gồm code, SQLite, snapshots, datasets, experiments, models, audits, exports; loại trừ cache `.class` ở `data/build/` và `__pycache__`).

### 9.3 Bằng chứng kiểm thử sau lần sửa cuối cùng

- **Unit & Integration Tests (`..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t . -v`):**
  - **29/29 test PASS (`65,805s`)**, 0 `ResourceWarning` rò rỉ kết nối SQLite.
  - Gồm `tests/test_ops_and_maintenance.py` mới (5 test: idempotency + no auto-publish của `scheduler_tick`, notification + ack, huỷ job `QUEUED`/`RUNNING`/subprocess + timeout, bảo vệ dữ liệu ACTIVE/rollback/forward khi dọn `keep=1`, và đầy đủ 4 nhánh `forward`), cùng test mới cho retry `502`, build retry `400 ACTIVATED`, và `/api/public/rankings/active`.
- **Kiểm tra live API trên server cục bộ (`http://127.0.0.1:8765`, sau đó đã tắt sạch sẽ để giải phóng cổng):**
  - `GET /api/health` → `200 UP`
  - `GET /api/public/rankings/active` → `200` (`month` 95 mã, `quarter` 99 mã, `research_only=True`)
  - Job `readiness` thật trên PostgreSQL → `SUCCEEDED` (`through=2026-11-27`, `eligible=100`, `gaps={'PRICE': 103, 'INDEX': 2, 'FINANCIAL': 31}`)
  - Job `fill` dry-run → `SUCCEEDED` (`136` cửa sổ)
  - `POST /api/maintenance/cleanup` (`dry_run=True, keep=3, keep_logs=30`) → `12,79 MB` có thể dọn
  - `POST /api/audits/financial-repair` → `10.092` BCTC, SHA-256 khớp biên nhận
  - Job `forward` (`00cf6e04372f4a5e` + `0135e52036da4edf`) → `SUCCEEDED` (`PENDING_TARGET_MATURITY`)
  - Static routes `/`, `/static/app.js`, `/static/styles.css` → `HTTP 200`, mọi ID DOM tĩnh khớp 100% và mọi API path trong `web/app.js` khớp `lab/api.py`.
- **Giới hạn kiểm thử còn lại:** Kiểm thử bấm trực tiếp trên trình duyệt qua Chrome DevTools chưa chạy được trong phiên này do `chrome_devtools` MCP chưa kết nối trong môi trường; khuyến nghị mở `http://127.0.0.1:8765/` bằng trình duyệt để xác nhận hiển thị thực tế khi chạy `run_with_backend.ps1`.

### 9.4 Các việc cần chủ dự án thực hiện tiếp & Đề xuất cho Backend Java / Python

#### A. Hành động vận hành tiếp theo với Local AI
1. **Chạy bổ sung thật P0-1 (136 cửa sổ còn thiếu):**
   - Khởi động `.\run_with_backend.ps1` và **tự nhập tài khoản ADMIN backend**.
   - Vào tab **Dữ liệu** → khuyên dùng chạy 2 đợt: bỏ chọn BCTC để bổ sung **Giá + Chỉ số (27/11)** trước (105 cửa sổ, rất nhanh), sau đó chỉ chọn **BCTC** để bổ sung **31 BCTC Q3/2026** còn thiếu. Theo dõi tab Jobs; nếu cần dừng dùng nút **Huỷ**.
   - Kiểm tra lại readiness sau fill: mục tiêu `gaps FINANCIAL = 0`, `PRICE = 0`, `INDEX = 0`.
2. **Train lại sau khi đủ BCTC Q3/2026 (hoặc sau 03/12/2026 khi có origin tháng 11):**
   - Chạy **Pipeline** ở tab Tự động (hoặc bật chế độ Tự động để scheduler chạy định kỳ từ ngày 03 hằng tháng — không tự phát hành), kiểm tra riêng V3 khi BCTC Q3/2026 đã phủ kín 100 mã.
3. **Lịch chấm forward (P1-1):**
   - **Đầu 01/2027:** chạy pipeline chốt `2026-12-31`, phát hành V1 cho Q1/2027 (`FULL_HORIZON_RESEARCH`).
   - **Sau `31/12/2026` (và `31/03/2027`):** tạo dataset quan sát mới rồi dùng tab Model & Dự báo → **Chấm forward** để lấy kết quả `REALIZED_RESEARCH` thật đầu tiên.

#### B. Các điểm cần chỉnh sửa / cập nhật bên Backend Java (`HE_THONG_DATA_TAI_CHINH_BACKEND_JAVA`)
1. **Tối ưu bộ nhớ & hiệu năng khi build BCTC lớn (nguyên nhân gốc gây `WinError 10054` ở lượt 20):**
   - Container `springboot-app` trong `docker-compose.yml` đang giới hạn `mem_limit: 768m`.
   - `FinancialStatementBuildPersistenceService.persist()` đang gọi `items.save(...)` từng dòng đơn lẻ cho toàn bộ lịch sử ~80 kỳ trong 1 transaction (`SSI balance-sheet` 13.827 dòng, `VND` 11.755 dòng, `REE` 10.829 dòng, `HPG` 9.970 dòng). Đề xuất chuyển sang `items.saveAll(...)` kết hợp JDBC batch (`spring.jpa.properties.hibernate.jdbc.batch_size=500`, `order_inserts=true`) và/hoặc tăng `mem_limit` container lên `1536m–2048m`.
2. **Làm rõ phản hồi idempotent ở endpoint build version:**
   - Hiện `POST /api/ingestion-jobs/{jobId}/versions/{versionId}/build` gọi `DataVersionLifecycleService.requireActive`, ném `IllegalArgumentException` → **HTTP 400** nếu `versionId` đã ở trạng thái `ACTIVATED`. Nếu client retry sau sự cố rớt mạng đúng lúc backend vừa commit, nên trả `200 NO_CHANGES` hoặc `409` kèm trạng thái `ACTIVATED`.
3. **Hoàn tất bảng audit và gắn khoá repair (`P0-2`, cần chủ dự án duyệt DB/migration):**
   - Tạo bảng `public.data_correction_audit` (hiện chưa có trong DB) qua quy trình migration chuẩn của backend Java.
   - Chạy migration qua schema cô lập để gắn `metadata_provenance.repair = {inferred: true, migration_sha256, date: "2026-11-21", evidence}` cho đúng `10.092` bản ghi liệt kê trong `data/audits/financial_metadata_repair_20261121_statements.json` và ghi dòng audit tương ứng.
   - Xử lý 2 bản ghi `VNM CASH_FLOW` (ngày 22/11, nguồn `vnstock`) đang có `currency=NULL, unit_scale=NULL` (hoặc ingest lại từ nguồn `vndirect` có metadata chuẩn), và quyết định dọn 7 schema tạm (`local_ai_suite_e2e_*` ×5, `market_stage_*` ×2).
4. **Tích hợp hiển thị xếp hạng Local AI sang Backend/Frontend chính (`P2-2`):**
   - Nếu đưa lên UI người dùng: Backend Java đọc chỉ đọc từ `GET http://127.0.0.1:8765/api/public/rankings/active` (hoặc đồng bộ từ `exports/latest/public_active_rankings.json` vào bảng chỉ đọc riêng), giữ nguyên disclaimer `RESEARCH_ONLY`, `cutoff`, `target_end` và không đưa logic train vào Java.
5. **Bật body diagnostics khi cần (tuỳ chọn):**
   - `GET /api/raw-payloads/{id}?includeBody=true` hiện không trả body ở bản deploy (`financial.raw-diagnostics.include-body-enabled=false`), nên Local AI phải đọc `raw_payloads` gián tiếp qua PostgreSQL read-only. Nếu muốn tách hẳn Local AI khỏi quyền đọc bảng `raw_payloads`, có thể cho phép role/API admin đọc raw body có kiểm soát.

#### C. Các điểm cần chỉnh sửa / cập nhật bên Backend Python (`HE_THONG_DATA_TAI_CHINH_PYTHON`)
1. **Đồng bộ Git local:** nhánh `main` local (`67f43d5`) đang chậm 7 commit so với `origin/main` (`7205d8c` đang chạy trên Vercel); nên đồng bộ (`pull`/tạo nhánh) trước khi phát triển tiếp.
2. **Hỗ trợ phân trang / lọc kỳ gần nhất cho BCTC VNDirect:**
   - Hiện `/api/v1/vndirect/equities/{symbol}/financials/{statement}` luôn kéo lại toàn bộ lịch sử từ 2007 (lên tới ~13.800 dòng/lần cho `SSI`/`VND`), dễ tiệm cận giới hạn timeout Vercel serverless. Đề xuất thêm query param tuỳ chọn (ví dụ `latest_quarters` hoặc `from_fiscal_date`) để khi cập nhật quý mới không phải tải lại toàn bộ 20 năm.
3. **Bổ sung `financial_metadata` (`currency`, `unit_scale`) cho provider `vnstock`:**
   - Khắc phục triệt để việc payload BCTC từ `vnstock` vẫn sinh bản ghi thiếu `currency`/`unit_scale` (như 2 bản ghi `VNM CASH_FLOW` ngày 22/11).

---

## 10. Xác nhận độc lập ngày 28/11/2026 và LỆNH THỰC HIỆN TIẾP

### 10.1 Kết quả xác nhận (chỉ đọc DB, chạy test)
| Hạng mục | Kết quả |
|---|---|
| Test | `unittest discover`: **29/29 đạt** (gồm `test_parity`) |
| Cổng chọn model | **Không bị thay đổi** (`lab/engine.py` dòng chọn `selected` và 4 điều kiện gate giữ nguyên); `vendor/` khớp SHA 18/18 |
| Audit BCTC 21/11, sao lưu, huỷ/timeout job, dọn dữ liệu, feed công khai | Có thật, đúng mô tả mục 9.2 |
| Model ACTIVE | V1 quý `38650db4639a4ed1`, V2 tháng `ebe722ec37c84ae2` (FACTOR_COMPOSITE); forward `00cf6e04` = `PENDING_TARGET_MATURITY` |
| **Dữ liệu thật** | **Chưa bổ sung.** Readiness đến 27/11: 100/100 mã nhưng còn **136 cửa sổ** (PRICE 103, INDEX 2, FINANCIAL 31 của HPG, HSG, MBB, MSN, PNJ, PVD, PVS, REE, SHB, SSI, STB, TCB, VCB, VIC, VND, VNM) |
| **Phát hiện mới** | **Không có `raw_payloads` nào tạo từ 27/11** → backend chính **không tự nhập dữ liệu hằng ngày**. Không giải quyết thì dữ liệu cũ dần và AUTO bị chặn ở readiness |

Đánh giá: pipeline/kỹ thuật ~90%; dữ liệu ~85% (thiếu 31 BCTC + nguồn hằng ngày); chất lượng mô hình = tham khảo (ML chưa thắng baseline, chưa có forward); báo cáo môn học chưa làm.

### 10.2 Lệnh thực hiện (làm theo đúng thứ tự)

Ký hiệu người làm: **[CHỦ]** = chủ dự án tự làm (đăng nhập, phê duyệt); **[AI]** = AI agent; **[BE]** = đội backend Java/Python.

#### Lệnh 1 — Bổ sung 136 cửa sổ dữ liệu [CHỦ đăng nhập → AI chạy]
1. [CHỦ] Mở PowerShell tại `local_ai_service`, chạy `powershell -NoProfile -ExecutionPolicy Bypass -File .\run_with_backend.ps1`, **tự nhập** tài khoản ADMIN. Chờ dòng `Uvicorn running on http://127.0.0.1:8765`. Không đóng cửa sổ này.
2. [AI] Đợt A — giá + chỉ số: `POST /api/fill {"apply":true,"kinds":["PRICE","INDEX"],"reason":"Bo sung phien moi"}`. Theo dõi `GET /api/jobs/{id}` đến `SUCCEEDED`.
3. [AI] Đợt B — BCTC: `POST /api/fill {"apply":true,"kinds":["FINANCIAL"],"reason":"Bo sung BCTC Q3/2026"}`. Nếu treo > 15 phút ở một mã: `POST /api/jobs/{id}/cancel`, ghi mã đó vào tồn đọng, chạy lại cho các mã còn lại bằng `"symbols":[...]`.
4. [AI] Audit chỉ đọc sau fill: 0 trùng `(security, ngày)` giá; 0 trùng `(security, financial_period, statement_type)` BCTC; 0 lỗi OHLC; báo cáo mới `currency='VND'`, `unit_scale=1`; `readiness.gaps` = 0 (hoặc từng mục còn lại có lý do trong biên nhận `data/fill/<job>.json`).
- **Xong khi:** PRICE = INDEX = FINANCIAL = 0 (hoặc có lý do) và audit sạch. Ghi kết quả vào mục 10.3.

#### Lệnh 2 — Train lại sau khi đủ dữ liệu [AI]
1. `POST /api/pipeline {"fill_data":false,"train":true,"reason":"Train lai sau bo sung BCTC Q3/2026"}`.
2. Kiểm tra: V3 có `roe_ttm_rk`, `npat_yoy_rk` phủ ≥ 97% và **100 mã** ở origin mới nhất; cohort origin mới nhất ≥ 95 mã cho V2/V3, ≥ 99 cho V1.
3. **Không phát hành** nếu model được chọn vẫn là FACTOR_COMPOSITE với cùng cutoff như bản ACTIVE (không có gì mới). Chỉ đề xuất phát hành khi có origin mới (tháng 11 sau 30/11).
- **Xong khi:** 3 thí nghiệm `COMPLETE_RESEARCH`, ghi bảng kết quả (IC dev composite + ML tốt nhất) vào mục 10.3.

#### Lệnh 3 — Chọn nguồn dữ liệu hằng ngày [CHỦ quyết định, BE hoặc AI thực hiện]
- Phương án A (khuyên dùng) [BE]: bật lịch ingestion giá/chỉ số hằng ngày của backend chính (job `MARKET_PRICE_BUILD`, `INDEX_PRICE_BUILD` cho rổ 103 mã + VNINDEX/VN30) sau 15:30 mỗi ngày giao dịch; BCTC hằng tuần sau hạn công bố.
- Phương án B [CHỦ + AI]: bật AUTO của Local AI với `fill_data=true`. Điều kiện bắt buộc trước: [CHỦ] **đổi mật khẩu `admin/admin`** và tạo **tài khoản ADMIN riêng cho Local AI**; service chạy liên tục bằng `run_with_backend.ps1` với tài khoản đó.
- **Xong khi:** 5 ngày giao dịch liên tiếp readiness không có gap PRICE/INDEX quá 1 phiên.

#### Lệnh 4 — Lịch forward [CHỦ phê duyệt phát hành, AI chạy]
| Ngày | Việc |
|---|---|
| 03/12/2026 | Pipeline (hoặc AUTO) tạo origin 30/11 cho V2 → [CHỦ] phát hành V2 tháng 11 (ghi lý do) → `export_rankings.py` |
| 05/01/2027 | Pipeline origin 31/12 → [CHỦ] phát hành V1 quý 1/2027 (`FULL_HORIZON_RESEARCH` nếu phát hành trước khi có nhãn) |
| Đầu mỗi tháng | Phát hành V2 origin tháng trước |
| Sau 31/12/2026 | `POST /api/forward` cho dự báo V1 `00cf6e04` (đích 31/12) — kết quả **partial-horizon**, chỉ tham khảo |
| ~05/03/2027 | Forward V2 origin 30/11 (đích +63 phiên) — kết quả forward tháng đầu tiên |
| Sau 31/03/2027 | Forward V1 quý 1/2027 — **bằng chứng forward sạch đầu tiên** |
- Quy tắc: không sửa cấu hình/model giữa một lượt forward; mọi kết quả (kể cả xấu) ghi vào bàn giao.
- Tiêu chí bỏ `RESEARCH_ONLY`: theo mục 6.3 (≥4 quý hoặc ≥12 tháng forward, IC > 0,03, t ≥ 2).

#### Lệnh 5 — Gửi đội backend [CHỦ chuyển cho BE]
Chuyển nguyên mục 9.4 B và C cho đội backend, ưu tiên:
1. Build BCTC theo lô (`saveAll` + JDBC batch) và/hoặc tăng `mem_limit` container (nguyên nhân rớt kết nối khi build BCTC lớn).
2. Endpoint build trả `200 NO_CHANGES`/`409` có trạng thái khi version đã `ACTIVATED` (idempotent).
3. Tạo bảng `data_correction_audit` + migration gắn khoá `repair` cho 10.092 báo cáo trong `data/audits/financial_metadata_repair_20261121_statements.json` (qua isolate → apply, có duyệt).
4. Python: đồng bộ `main` với `origin/main`; tham số lấy BCTC kỳ gần nhất; metadata `currency/unit_scale` cho nguồn vnstock.

#### Lệnh 6 — Báo cáo môn Học máy [AI soạn, CHỦ duyệt]
Tạo `local_ai_service/report/` gồm:
1. `figures/`: (a) IC theo năm từng phương pháp (từ `experiments/<id>/result.json → yearly_ic`); (b) so sánh 3 cách chia (bảng mục 4.3); (c) Case A vs Case B (IC 0,139 vs 0,050; IC 45 ngày đầu 0,123 vs 0,002); (d) phân bố nhãn và độ phủ dữ liệu theo năm; (e) ma trận nhầm lẫn/recall của model được chọn.
2. `BAO_CAO.md` (15–25 trang khi xuất): Giới thiệu → Dữ liệu & EDA → Bài toán & nhãn → Đặc trưng → Phương pháp (3 thuật toán, `Pipeline` + `ColumnTransformer`, `GridSearchCV`, 3 cách chia, purge/embargo) → Đánh giá (mục 6) → Kết quả → **Phân tích lỗi** (đổi chiều theo chu kỳ, rò rỉ Case A, ablation BCTC, cohort nhỏ) → Hạn chế (thiên lệch sống sót, chưa có forward) → Kết luận.
3. Slide 12–15 trang tóm tắt; ghi rõ phần kế thừa và phần nhóm làm.
- Số liệu lấy **trực tiếp** từ `data/experiments/*/result.json`, không chép tay; ghi rõ số nào là phát triển, số nào là hồi cứu.

#### Lệnh 7 — Nghiên cứu có kiểm soát (tuỳ chọn, sau Lệnh 1–2) [AI]
1. Viết `protocols/P2_factor_reversal.md` **trước khi chạy**: giả thuyết (quy luật học từ 36 tháng gần nhất đảo chiều ở kỳ sau), cấu hình duy nhất, metric chính (IC forward), ngưỡng, ngày khoá.
2. Không chạy trên giai đoạn đã xem để "chứng minh"; chỉ phát hành song song (không ACTIVE) và chấm bằng forward từ tháng 12/2026.

#### Lệnh 8 — Dọn dẹp [CHỦ quyết định trước]
- 7 schema tạm (`local_ai_suite_e2e_*` ×5, `market_stage_*` ×2) và 66 raw audit của lần fill lỗi 26/11 (`18af10d6…`): chỉ xoá khi chủ dự án đồng ý, qua quy trình của backend; trước khi xoá ghi danh sách ID vào bàn giao.
- `POST /api/maintenance/cleanup` với `dry_run=true` trước, xem danh sách, rồi mới `dry_run=false`.

### 10.3 Nhật ký thực hiện (AI tiếp quản điền vào)
| Ngày | Lệnh | Kết quả / số liệu | Test đã chạy | Tồn đọng |
|---|---|---|---|---|
| 28/11/2026 | Lệnh 1 | **HOÀN THÀNH (`136/136 BUILT`):** `[CHỦ]` đăng nhập `run_with_backend.ps1`; `[AI]` chạy Đợt A `d29e77332ed44946` (`105/105 BUILT`: 103 mã PRICE + `VNINDEX`, `VN30` phiên `2026-11-27`) và Đợt B `4b14a80ad6644d0f` (`31/31 BUILT`: 31 BCTC Q3/2026). Audit chỉ đọc sau fill: `readiness.gaps = {}` (`PRICE=0, INDEX=0, FINANCIAL=0`), `100/100` mã đạt readiness, `VNINDEX`/`VN30` `2.721` phiên (coverage `100%`), `261.936` dòng giá (`103/103` mã phiên `27/11`), `16_key_quality.sql = 0` nhóm trùng, `0` BCTC canonical trùng, `2.330/2.330` BCTC mới tạo `28/11` mang `currency='VND'`, `unit_scale=1`, Q3/2026 (`2026-09-30`) phủ `105/105` mã ở cả `BALANCE_SHEET` và `INCOME_STATEMENT`. | Audit PostgreSQL `read_only` (`16_key_quality.sql`, `readiness.check/gaps`) + `unittest discover` | Không còn tồn đọng dữ liệu ngày `27/11` (chờ Lệnh 3 giữ nguồn hằng ngày) |
| 28/11/2026 | Lệnh 2 | **HOÀN THÀNH (`68e237dd191948ae`):** Snapshot `03c3dfb946e74dc6` (`17_rank_financial.csv`: `34.817` dòng, `105` mã, `2026-09-30` có `105/105` mã). Dataset: `ee6ca27ceb964cd3` (V1 `3.607` dòng, cohort mới nhất `99` tại `30/09`), `8ae39e0fde004220` (V2 `10.921` dòng, cohort `95` tại `31/10`), `4aa2b7e61932475e` (V3 phủ toàn bộ `roe/roa_ttm_rk 98,59%`, `npat_yoy_rk 98,26%`, `debt_equity_rk 100%`, `revenue_yoy_rk 89,22%`; tại `31/10` phủ `95/95` = `100%` cho ROE/ROA/NPAT/DE). Kết quả 3 thí nghiệm `COMPLETE_RESEARCH`: **V1** `2e75383d96444cc5` (`FACTOR_COMPOSITE` IC dev `+0,0362`, RF `−0,0124`); **V2** `c2aec37cded14cd4` (`FACTOR_COMPOSITE` IC dev `+0,0491`, RF `−0,0408`); **V3** `71f1fd22532a4282` (`FACTOR_COMPOSITE` IC dev `+0,0491`, RF `−0,0509`, HistGB `−0,0515`, Logistic `−0,0977` `t=−2,31`; fail gate 3/4). Đều giữ model mới ở `TRAINED` (`e17853c392674234`, `45640b32317b430a`, `542102eaf9bc469c`), **không phát hành đè `ACTIVE`** (`38650db4639a4ed1`, `ebe722ec37c84ae2`) vì cùng `FACTOR_COMPOSITE` và cùng `cutoff`. | Pipeline live + đối chiếu `dataset.csv`/`result.json` + `unittest discover` | Chờ `origin 30/11` (ngày `03/12/2026`) để BCTC Q3/2026 (`+45d = 14/11`) đi vào đặc trưng V3 và phát hành V2 tháng 11 (Lệnh 4) |
| 28/11/2026 | Lệnh 3–5 | **Chờ `[CHỦ]` & `[BE]`:** Chưa tự động thực hiện vì thuộc quyền quyết định vận hành / sửa code backend chính. | Kiểm tra trạng thái backend (`cc4f883`) & DB chỉ đọc | `[CHỦ]` quyết định Lệnh 3 (đổi `admin/admin`, chọn nguồn hằng ngày), duyệt Lệnh 4 theo lịch, gửi Mục `9.4 B–C` cho đội `[BE]` (Lệnh 5) |
| 28/11/2026 | Lệnh 6 | **Hoàn thành (AI soạn, chờ `[CHỦ]` duyệt):** Tạo `report/report_data.json`, [report/generate_figures.py](report/generate_figures.py), 5 biểu đồ [report/figures/](report/figures/) (`fig1_yearly_ic.png`, `fig2_split_comparison.png`, `fig3_case_a_vs_b.png`, `fig4_label_and_coverage.png`, `fig5_confusion_and_recall.png`), báo cáo đầy đủ [report/BAO_CAO.md](report/BAO_CAO.md) và [report/SLIDE.md](report/SLIDE.md) (14 slide, tách rõ phần kế thừa vs nhóm làm, Phát triển vs Hồi cứu). Mọi số liệu xuất trực tiếp từ `data/experiments/*/result.json`, `dataset.csv` và `case_ab_retry.log`. | `python -B report/generate_figures.py` (0 lỗi/cảnh báo) + kiểm tra ảnh PNG + `unittest discover` | `[CHỦ]` duyệt nội dung báo cáo & slide trước khi nộp/xuất PDF |
| 28/11/2026 | Lệnh 7 (chuẩn bị) | **Đã khóa dự thảo protocol trước khi chạy:** Viết [protocols/P2_factor_reversal.md](protocols/P2_factor_reversal.md) (giả thuyết đảo dấu `Logistic` rolling 36 tháng trên V2 `market_rank`, đánh giá duy nhất bằng forward từ `cutoff >= 2026-12-31`, không phát hành `ACTIVE`). **Chưa chạy thí nghiệm.** | `unittest discover` | Chờ `[CHỦ]` duyệt chạy song song từ `cutoff >= 2026-12-31` |
| 28/11/2026 | Lệnh 8 (kiểm kê) | **Đã kiểm kê chỉ đọc, KHÔNG xóa tài nguyên:** Xuất đầy đủ danh sách 7 schema tạm (`local_ai_suite_e2e_1fd9ee0eb54648209e01cf7f7035b2d2`, `local_ai_suite_e2e_4ef5850f10304715bf37e2a67b40bb43`, `local_ai_suite_e2e_5fa4a10604484541b0ab7ad2dad8ce51`, `local_ai_suite_e2e_b62a9fd11237429db587e8fbdb740a36`, `local_ai_suite_e2e_d212245f96c747c2b4627f5ae0f59c76` mỗi schema 13 object; `market_stage_85c30f1723434729a5d3ee2d`, `market_stage_fac8a52c19404276aba1e404` mỗi schema 266 object) và 66 cặp `raw_payload_id`/`ingestion_run_id` của lần fill lỗi `18af10d6448b4a42` (`0` liên kết tới `data_versions`/`financial_statements`) vào [data/audits/cleanup_candidates_20261128.json](data/audits/cleanup_candidates_20261128.json). | Truy vấn PostgreSQL `read_only` + `unittest discover` | Chờ `[CHỦ]` duyệt mới xử lý 7 schema / 66 raw qua backend và chạy `POST /api/maintenance/cleanup` |
| 28/11/2026 | YC-6 | **HOÀN THÀNH:** Sửa [lab/lifecycle.py](lab/lifecycle.py) tính đích `V2` tháng = **63 phiên giao dịch** sau cutoff (`02_prices.csv` + `pd.bdate_range`), thêm `target_end_estimated: true` & `horizon_sessions: 63` vào `issued.json` tương lai & feed `/api/public/rankings/active` (giữ nguyên `issued.json` cũ); thêm CLI `--v1 --v2 --v3 --v2-rolling --v2-single --v1-rolling --out-dir` vào [report/generate_figures.py](report/generate_figures.py) (mặc định giữ ID báo cáo); cập nhật [README.md](README.md) và thêm 2 test mới trong [tests/test_lifecycle_api.py](tests/test_lifecycle_api.py). | `unittest discover` (**31/31 PASS**) + `python -B report/generate_figures.py` | Khởi động lại service `run_with_backend.ps1` ở lần chạy tiếp theo (~`03/12`) để nạp code `lifecycle.py` mới |
| 28/11/2026 | YC-1 & YC-2 | **Hoàn thiện kỹ thuật, chờ `[CHỦ]` điền #7–#8 & duyệt:** Sửa 8 điểm trong [report/BAO_CAO.md](report/BAO_CAO.md) và [report/SLIDE.md](report/SLIDE.md) (tên bảng PostgreSQL thật; ngữ cảnh Case A/B 25 mã `17/11`; diễn đạt Rolling 36m là giả thuyết hậu kiểm + gắn *(diễn giải định tính, chưa kiểm định)*; làm mềm giải thích ablation V3; bổ sung kiểm tra độ vững `71f1fd22532a4282`; ghi chú nguồn Bảng B; khung trang bìa `[CHỦ ĐIỀN]` & mục `1.3` minh bạch AI + Nhật ký thay đổi). Bổ sung `fig6_feature_eda.png`, `fig7_univariate_ic.png` (kèm lưu ý post-hoc), `fig8_learning_curve.png`, mục `5.5 Demo Dự đoán Dữ liệu Mới` (`format_batch` + API công khai top 5 + `ui_experiments.png` & `ui_models.png`). Xuất nháp [report/BAO_CAO.docx](report/BAO_CAO.docx) (22 trang, cập nhật TOC Word), [report/BAO_CAO.pdf](report/BAO_CAO.pdf) (16 trang, mục lục khớp trang), [report/SLIDE.pptx](report/SLIDE.pptx) & [report/SLIDE.pdf](report/SLIDE.pdf) (14 slide). | `report/export_docs.py` + kiểm tra trang/ZIP/ảnh PNG PDF + `unittest discover` | Chờ `[CHỦ]` cung cấp `#7` (trường, khoa, môn, tên đề tài được duyệt, nhóm, họ tên+MSSV, lớp, GVHD, ngày nộp) & `#8` (quy định AI của GV) để cập nhật bản nộp cuối |
| 28/11/2026 | YC-3 | **Hoàn thành dự thảo (chờ `[CHỦ]` duyệt):** Tạo [report/VAN_DAP.md](report/VAN_DAP.md) gồm đủ 12 cặp hỏi–đáp (3–5 câu/câu, trích số liệu trực tiếp từ `BAO_CAO.md` & mã `vendor/`/`lab/`, trả lời trung thực về `FACTOR_COMPOSITE` & hậu kiểm `Hình 7`). | Kiểm tra chéo số liệu & test | `[CHỦ]` đọc duyệt chuẩn bị vấn đáp |
| 28/11/2026 | YC-4 & YC-5 | **Đã tạo Runbook & Nhật ký Forward:** Tạo [RUNBOOK_THU_CONG.md](RUNBOOK_THU_CONG.md) (quy trình 10 bước vận hành thủ công dev/test) và [FORWARD_LOG.md](FORWARD_LOG.md) (ghi 2 dự báo `ACTIVE` `00cf6e04372f4a5e` / `903cce2ddca44fea` nhãn `PARTIAL_HORIZON_RESEARCH`, bản chấm `1b424cb4edc7471a`, lịch `12/2026–03/2027` và dòng tổng hợp Mục `6.3`). | Truy vấn SQLite `data/lab.sqlite` & `unittest discover` | Chạy `RUNBOOK_THU_CONG.md` lần đầu cho origin `2026-11-30` khoảng ngày **`03/12/2026`** (phát hành V2 chỉ khi `[CHỦ]` duyệt) |

### 10.4 Quy tắc cho AI tiếp quản (nhắc lại)
- Không nhập mật khẩu hệ thống thật; không ghi trực tiếp DB nghiệp vụ; không nới gate/đổi protocol sau khi xem kết quả; không tự phát hành; không xoá bằng chứng; sau mỗi lệnh chạy `unittest discover` và cập nhật mục 10.3.

---

## 11. Báo cáo Tổng kết Chốt Giai đoạn Local AI & Phân loại Backend (28/11/2026)

Báo cáo tổng hợp cuối tài liệu ghi nhận trạng thái hoàn thiện thực tế của **`local_ai_service/`** sau khi hoàn tất bổ sung dữ liệu thật, train lại mô hình và hoàn thiện báo cáo học thuật; đồng thời phân tách rõ những phần backend Java tạm thời đã xử lý / tạm bỏ qua theo thống nhất với Chủ dự án ngày **28/11/2026**.

### 11.1 Tổng kết thành quả đã đạt được của Local AI (`local_ai_service/`)

| Nhóm hạng mục | Kết quả đạt được (đã kiểm chứng) | Bằng chứng / Tệp liên quan |
|---|---|---|
| **1. Kiến trúc, Lõi & Bảo toàn mã nguồn** | Giữ nguyên tuyệt đối chuẩn `rank-v3` trong `vendor/` (`18/18` file khớp SHA-256). Cô lập hoàn toàn khỏi DB nghiệp vụ (`default_transaction_read_only=on`). Đã nén bản sao lưu ngày 28/11 (`local_ai_service_20261128.zip`, `58,69 MB`, tạo lúc 11:11 trước đợt fill/report). | [vendor/VENDOR_SHA256.txt](vendor/VENDOR_SHA256.txt), [lab/db.py](lab/db.py) |
| **2. Vận hành Service, API & Bảo vệ Job** | Hoàn thiện Web UI 6 tab + API FastAPI (`http://127.0.0.1:8765`) với Bearer token: hàng đợi 1 job/lần, **huỷ hợp tác + chấm dứt tiến trình con Java** cho mọi loại job (`QUEUED`/`RUNNING`), **timeout job** (`TIMED_OUT`), dọn `data/` giữ N bản mà bảo vệ tuyệt đối model `ACTIVE`/`publish`/forward (`lab/maintenance.py`), thông báo job `AUTO`, sửa rò rỉ kết nối SQLite, và thêm endpoint chỉ đọc công khai `GET /api/public/rankings/active` (`local.stock.rank.public.v1`) đồng bộ sang `exports/latest/`. | [lab/api.py](lab/api.py), [lab/jobs.py](lab/jobs.py), [lab/maintenance.py](lab/maintenance.py), [export_rankings.py](export_rankings.py) |
| **3. Dữ liệu thật & Audit (`Lệnh 1`, `P0-1`, `P0-2`)** | Hoàn tất bổ sung **`136/136` cửa sổ `BUILT`** qua backend thật: Đợt A `d29e77332ed44946` (**105/105**: 103 mã PRICE + `VNINDEX`, `VN30` phiên `27/11/2026`) và Đợt B `4b14a80ad6644d0f` (**31/31**: toàn bộ BCTC Q3/2026). Audit chỉ đọc xác nhận: `readiness.gaps = {}` (`PRICE=0, INDEX=0, FINANCIAL=0`), `100/100` mã đạt readiness, `VNINDEX`/`VN30` `2.721` phiên (coverage `100%`), `261.936` dòng giá (`103/103` mã ngày `27/11`), **`0` nhóm trùng khóa** (`16_key_quality.sql`, `0` BCTC trùng), `2.330/2.330` BCTC mới mang `currency='VND'`, `unit_scale=1`, Q3/2026 phủ **`105/105` mã** ở cả `BALANCE_SHEET` và `INCOME_STATEMENT`. Đã xuất biên nhận audit P0-2 cho `10.092` BCTC và kiểm kê chỉ đọc Lệnh 8 (`7` schema tạm + `66` raw chưa xóa). | [data/fill/d29e77332ed44946.json](data/fill/d29e77332ed44946.json), [data/fill/4b14a80ad6644d0f.json](data/fill/4b14a80ad6644d0f.json), [data/audits/financial_metadata_repair_20261121_receipt.json](data/audits/financial_metadata_repair_20261121_receipt.json), [data/audits/cleanup_candidates_20261128.json](data/audits/cleanup_candidates_20261128.json) |
| **4. Huấn luyện lại & Kỷ luật Chọn Model (`Lệnh 2`)** | Chạy thành công pipeline `68e237dd191948ae` trên snapshot mới `03c3dfb946e74dc6` (`17_rank_financial.csv`: `34.817` dòng, `105` mã, `2026-09-30` đủ `105/105` mã). Sinh đủ 3 dataset (`ee6ca27ceb964cd3`, `8ae39e0fde004220`, `4aa2b7e61932475e`), 3 thí nghiệm `COMPLETE_RESEARCH` (`2e75383d96444cc5`, `c2aec37cded14cd4`, `71f1fd22532a4282`). Bộ V3 phủ toàn tập **`98,59%` ROE/ROA**, **`98,26%` NPAT YoY**, **`100%` D/E**, và tại cohort mới nhất `2026-10-31` đạt `95/95` (`100%`) cho các chỉ số này. Cả 3 biến thể giữ nguyên **`FACTOR_COMPOSITE`** theo đúng cổng Phát triển (`V1 IC = +0,0362`, `V2/V3 IC = +0,0491`; toàn bộ ML challengers đều âm ở Phát triển nên không qua cổng); không tự phát hành đè lên 2 bản `ACTIVE` (`38650db4639a4ed1`, `ebe722ec37c84ae2`, gắn nhãn `RESEARCH_ONLY`). Đã ghi nhận forward `1b424cb4edc7471a` trạng thái `PENDING_TARGET_MATURITY`. | [data/experiments/71f1fd22532a4282/result.json](data/experiments/71f1fd22532a4282/result.json), [exports/latest/public_active_rankings.json](exports/latest/public_active_rankings.json) |
| **5. Báo cáo Học máy & Giao thức (`Lệnh 6`, `Lệnh 7 prep`)** | Hoàn thiện đầy đủ báo cáo phân tích 10 chương (`BAO_CAO.md`), dàn ý 14 slide (`SLIDE.md`, tách bạch phần kế thừa vs nhóm làm), script tái lập số liệu & 5 biểu đồ PNG (`fig1..fig5`: IC theo năm, 3 cách chia, rò rỉ Case A vs B + ablation V2/V3, phân bố nhãn + độ phủ, ma trận nhầm lẫn + recall). Đã khóa trước dự thảo giao thức `P2_factor_reversal.md` (chưa chạy, chờ forward từ `>= 2026-12-31`). | [report/BAO_CAO.md](report/BAO_CAO.md), [report/SLIDE.md](report/SLIDE.md), [report/generate_figures.py](report/generate_figures.py), [protocols/P2_factor_reversal.md](protocols/P2_factor_reversal.md) |
| **6. Kiểm thử tự động** | Đạt **`29/29` unit & integration tests PASS** sau các lần sửa (gồm `test_parity` khớp `rank-v3` ≤ `1e-9`, `test_splitters`, `test_backend_fill`, `test_lifecycle_api`, `test_ops_and_maintenance`). | `..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t . -v` |

**Lưu ý trung thực còn lại ở phạm vi Local AI:**
- Tại `cutoff 2026-10-31`, V2/V3 có **95 mã** (đạt ngưỡng `>= 95` của Lệnh 2.2) vì 5 mã (`EIB, FPT, HPG, HSG, VNM`) bị `RankDataset` loại ở [exclusions.csv](data/datasets/8ae39e0fde004220/java/exclusions.csv) với lý do `SHORT_OR_STALE_HISTORY` (`FPT`, `HPG` mới có 12 phiên canonical trong tháng 10 ở DB); đồng thời BCTC Q3/2026 (`2026-09-30 + 45 ngày = 14/11/2026`) sẽ chính thức đi vào tập đặc trưng V3 ở **`origin 30/11/2026`** (đợt chạy `03/12/2026`).
- Giao diện web đã kiểm tra tĩnh HTTP 200, khớp ID DOM và API path, nhưng **chưa bấm thử tương tác trực tiếp trên Chrome DevTools** (do môi trường thiếu kết nối MCP `chrome_devtools`).
- Toàn bộ chất lượng mô hình hiện tại mới chỉ ở mức **tham khảo (`RESEARCH_ONLY`)**; **chưa có kết quả forward đáo hạn (`REALIZED_RESEARCH`)** cho tới sau `05/03/2027` (V2 tháng) và `31/03/2027` (V1 quý).

---

### 11.2 Trạng thái Phần Backend Java / Python & Những Phần Tạm Bỏ Qua

Theo quyết định cập nhật của Chủ dự án ngày **28/11/2026**, hệ thống backend thử nghiệm đã được xử lý qua một số vướng mắc để phục vụ thông suốt luồng Local AI; các vấn đề không ảnh hưởng tới vận hành hiện tại được **tạm bỏ qua** đối với Backend Java:

1. **Những vấn đề Backend đã tạm xử lý / không còn làm gián đoạn Local AI:**
   - **Cơ chế chịu lỗi khi đồng bộ dữ liệu sang Java Backend:** Phía Local AI (`lab/backend.py`) đã tự xử lý retry HTTP `429/502/503/504`, rớt socket TCP, đọc raw trực tiếp từ PostgreSQL `read_only`, và tự xác minh trạng thái `data_versions.status == 'ACTIVATED'` khi `/build` trả 400/409 — giúp toàn bộ đợt fill `136/136` cửa sổ chạy thật thành công 100% mà không lỗi dữ liệu.
   - **Tình huống HTTP 400 ở `DataVersionLifecycleService.requireActive` khi retry `build`:** Xác nhận đây là lỗi điều kiện tranh chấp nhất thời khi mất kết nối đúng khoảnh khắc transaction vừa commit xong `ACTIVATED` (còn chạy bình thường vẫn trả HTTP 200); tạm thời phía Local AI đã tự vượt qua được ở client.
2. **Các hạng mục Backend Java tạm bỏ qua (không ảnh hưởng môi trường test hiện tại):**
   - **Không đổi mật khẩu mặc định `admin/admin`:** Môi trường hiện là bản test nội bộ, không ảnh hưởng dữ liệu hay nghiệp vụ thật nên không bắt buộc thay đổi.
   - **Chưa cần bật `financial.raw-diagnostics.include-body-enabled=true` ở `IngestionController.java`:** Local AI đã đọc an toàn qua PostgreSQL `read_only`.
   - **Chưa cần chỉnh ngay endpoint `requireActive` sang trả idempotent (`200 NO_CHANGES` / `409 ACTIVATED`) nếu chưa đụng tới luồng retry trực tiếp trên API Java;** đồng thời phần tích hợp giao diện FE chính đọc `GET /api/public/rankings/active` (`P2-2`) để sau khi hoàn thiện các luồng cốt lõi khác.
3. **Các đầu việc Backend thực sự chỉ cần xử lý dần khi bước vào giai đoạn vận hành dài hạn / bảo trì tiếp theo (`Lệnh 3, 4, 5, 8`):**
   - **Backend Java (khi tối ưu / đồng bộ hằng ngày):** (a) bật lịch nhập giá & chỉ số hằng ngày (`MARKET_PRICE_BUILD`, `INDEX_PRICE_BUILD`) hoặc dùng tab Tự động của Local AI (`Lệnh 3`) và kiểm tra lại nguyên nhân `FPT`, `HPG` thiếu một số phiên giá tháng 10–11; (b) nâng cấp batch insert trong `FinancialStatementBuildPersistenceService.persist()` (`items.saveAll(...)` + JDBC batch + tăng `mem_limit` trong `docker-compose.yml`) nếu cần build BCTC lịch sử lớn; (c) khi duyệt audit DB (`Lệnh 5` / `Lệnh 8`), khôi phục bảng `data_correction_audit` kèm migration gắn khóa `repair` cho `10.092` BCTC và dọn 7 schema tạm + 66 raw trong `cleanup_candidates_20261128.json`.
   - **Backend Python (`HE_THONG_DATA_TAI_CHINH_PYTHON`):** Đồng bộ nhánh local với `origin/main`, bổ sung lọc kỳ gần nhất cho endpoint VNDirect, và điền mặc định `financial_metadata` cho nguồn `vnstock` khi tiếp tục phát triển phần provider.
   - **Mốc tự vận hành tiếp theo của Chủ dự án (`Lệnh 4`):** Ngày **`03/12/2026`** chạy pipeline lấy `origin 30/11/2026` (kiểm chứng V3 với Q3/2026 của 105 mã) và duyệt phát hành V2 tháng 11; ngày **`05/01/2027`** phát hành V1 quý 1/2027 (`FULL_HORIZON_RESEARCH`) để lấy bằng chứng forward sạch đầu tiên sau **`31/03/2027`**.

---

## 12. Rà soát độc lập báo cáo môn học (28/11/2026) — LỆNH SỬA

### 12.1 Đã xác minh đúng
- Mọi ID thí nghiệm/dataset trong `report/BAO_CAO.md` tồn tại trong `data/lab.sqlite`; số liệu chính khớp `result.json` (V1 `1a682100…`, V2 `b1bab595…`, V3 `653864c8…`, rolling `b7accad3…`/`d68c95a0…`, single split `8e43f3b7…`).
- Số liệu Case A/B khớp `HE_THONG_DATA_TAI_CHINH_TEST/output/local-ai-review/implementation-20261119/stage0/case_ab_retry.log`.
- 5 biểu đồ đúng số liệu, ghi rõ Phát triển/Hồi cứu. Slide 14 trang đúng khuôn 12–15.
- DB (chỉ đọc): readiness đến 27/11 = 100/100, `gaps = {}`, 0 trùng giá/BCTC, BCTC Q3/2026 phủ 105 mã. Lệnh 1–2 hoàn thành đúng như nhật ký 10.3.

### 12.2 Bắt buộc sửa (sai sự thật hoặc dễ bị bắt lỗi khi vấn đáp) [AI sửa, CHỦ duyệt]
1. **Tên bảng sai ở mục 1.2:** `stock_daily_ohlc`, `market_index_daily` không tồn tại → sửa thành `market_prices`, `index_prices`, `financial_statements`, `financial_statement_items`.
2. **Bối cảnh Case A/B (mục Tóm tắt, 8.2, Hình 3 trái):** ghi rõ thí nghiệm chạy ngày 17/11 trên **25 mã** (trước khi mở rộng 100 mã), đặc trưng là tăng trưởng LNST YoY (+ động lượng), nhãn tương đối; n = 928/904 mẫu. Không để người đọc hiểu là kết quả trên 100 mã.
3. **Bỏ khẳng định quá mức về "đảo chiều ~3 năm"** (Tóm tắt mục 3, mục 8.1, Kết luận): đổi "chỉ ra cấu trúc … có tính đảo chiều trung hạn" thành "**gợi ý giả thuyết** đảo chiều; giả thuyết rút ra sau khi đã xem dữ liệu nên **chưa phải kết luận**, đang được kiểm chứng bằng forward theo `protocols/P2_factor_reversal.md`". Phần giải thích nguyên nhân 2020–2021 vs 2022–2023 (đầu cơ/lãi suất) phải ghi là **diễn giải chưa kiểm định**.
4. **"Curse of dimensionality" ở 8.3:** đổi thành giả thuyết ("có thể do …"), không khẳng định.
5. **Nhất quán mốc dữ liệu:** báo cáo dùng thí nghiệm dữ liệu 26/11, trong khi đã có lần chạy 28/11 với BCTC Q3 đủ 105 mã (V3 `71f1fd22…`: RF −0,0509, HistGB −0,0515, Logistic −0,0977, t = −2,31). Thêm 1 đoạn "kiểm tra độ vững" ở 8.3 nêu kết quả 28/11 (kết luận không đổi).
6. **Bảng B (mục 7.1):** tiêu đề ghi dataset 19/11 (`522b8ec4…`, `d3c2c994…`) nhưng dòng walk-forward trích thí nghiệm 26/11. Thêm ghi chú: rolling/single split chạy trên dữ liệu 19/11; phần lịch sử dùng để chọn giống hệt 26/11 nên số walk-forward trùng khớp.
7. **Trang bìa:** bổ sung tên đề tài đã được duyệt, nhóm, họ tên + MSSV thành viên, lớp, giảng viên hướng dẫn, ngày nộp.
8. **Ghi nhận công cụ hỗ trợ:** cột "Phần nhóm thiết kế & hoàn thiện" ở 1.2 — theo quy định môn học, ghi rõ phần nào nhóm tự làm, phần nào có dùng công cụ AI hỗ trợ (sinh mã, soạn tài liệu) và nhóm đã kiểm chứng ra sao. [CHỦ] xác nhận quy định của giảng viên trước khi viết.

### 12.3 Nên bổ sung (điểm cộng theo rubric) [AI]
1. **EDA đặc trưng:** phân phối 10 đặc trưng thô; ma trận tương quan; tỷ lệ thiếu theo năm; **IC đơn biến từng đặc trưng theo thời gian** (đã có số trên dataset rank-100: `max_drawdown_1q_rk` IC ≈ +0,073, t ≈ 2,7; `volatility_1q_rk` ≈ −0,057; `return_2q_rk` ≈ +0,043) — giải thích vì sao `FACTOR_COMPOSITE` chọn đúng các dấu đó.
2. **Learning curve:** IC/AUC theo số dòng train ở từng origin (`fit_audit.csv`) — minh hoạ mô hình thiếu dữ liệu ở kỳ đầu.
3. **Demo "dự đoán dữ liệu mới":** đoạn code gọi `predict_rank.format_batch` hoặc `GET /api/public/rankings/active`, ảnh chụp UI (tab Thí nghiệm, Model & Dự báo) — rubric yêu cầu hàm dự đoán.
4. **Xuất file nộp:** `BAO_CAO.md` → DOCX/PDF (kiểm tra 15–25 trang, ảnh hiển thị, công thức hiển thị đúng); `SLIDE.md` → PPTX/PDF.
5. **Chuẩn bị vấn đáp:** 10 câu hỏi dự kiến kèm câu trả lời ngắn (vì sao không dùng K-fold ngẫu nhiên; vì sao nhãn tương đối; purge/embargo là gì; vì sao ML thua baseline mà vẫn là kết quả tốt; vì sao không chọn model theo hồi cứu; Case A sai ở đâu; IC khác accuracy thế nào; t Newey–West để làm gì; thiên lệch sống sót; kế hoạch forward).

### 12.4 Điều kiện hoàn thành
- 8 mục ở 12.2 đã sửa, có ghi chú thay đổi cuối báo cáo.
- Chạy lại `python -B report/generate_figures.py` nếu sửa hình; mọi số liệu mới lấy từ `result.json`.
- [CHỦ] đọc duyệt bản DOCX/PDF cuối trước khi nộp.

---

## 13. Đánh giá tổng thể, kiểm kê mô hình và đặc tả đầu ra (28/11/2026)

### 13.1 Hiện có bao nhiêu mô hình đang được train?
**Không có mô hình nào đang train lúc kiểm tra** (0 job `RUNNING`/`QUEUED`; chế độ tự động **chưa bật** — `auto` chưa cấu hình, mặc định tắt). Việc train chỉ diễn ra khi chạy Pipeline (thủ công hoặc AUTO).

**Mỗi lần chạy Pipeline đầy đủ** huấn luyện/đánh giá:

| Biến thể | Dataset | Ứng viên | Số lần fit (xấp xỉ) |
|---|---|---|---|
| V1 quý — giá/khối lượng | ~3.600 dòng, 39 origin | 3 ML (Logistic, HistGB, RandomForest) + 4 baseline | GridSearch 11 cấu hình × 13 fold = 143; walk-forward 3 ML × ~28 origin ≈ 84 |
| V2 tháng — giá/khối lượng | ~10.900 dòng, 118 origin | 3 ML + 4 baseline | 11 × 38 = 418; 3 × ~89 origin ≈ 267 |
| V3 tháng — giá/khối lượng + BCTC | ~10.900 dòng, 118 origin | 3 ML + 4 baseline | 11 × 38 = 418; 3 × ~89 origin ≈ 267 |
| **Tổng** | | **21 ứng viên (9 ML + 12 baseline)** | **≈ 1.600 lần fit, ~6 phút** |

Kết quả cuối mỗi biến thể là **1 model được cổng chọn**. Ở mọi lần chạy đến nay, cổng đều chọn **`FACTOR_COMPOSITE`** — công thức cố định, **không có tham số học** (bundle `.joblib` có `model = None`). Nghĩa là **chưa có mô hình ML nào được triển khai**; ML chỉ được train trong thí nghiệm để so sánh.

### 13.2 Kiểm kê kho (`data/lab.sqlite`)

| Loại | Số lượng | Ghi chú |
|---|---|---|
| Snapshot | 3 | 19/11, 26/11, 27/11 |
| Dataset | 9 | 3 biến thể × 3 snapshot |
| Thí nghiệm | 12 | Tất cả `COMPLETE_RESEARCH` (9 walk-forward + 3 so sánh cách chia) |
| Model đã lưu | 9 | **2 ACTIVE**, 7 TRAINED; **cả 9 đều là `FACTOR_COMPOSITE`** |
| Dự báo phát hành | 9 | 2 thuộc model ACTIVE |
| Kết quả forward | 1 | `PENDING_TARGET_MATURITY` (V1, đến hạn 31/12/2026) |

| Model ACTIVE | Tần suất | Cutoff → đích | Số mã | Phát hành |
|---|---|---|---|---|
| `38650db4639a4ed1` | Quý (V1) | 30/09/2026 → 31/12/2026 | 99 | 26/11, `PARTIAL_HORIZON_RESEARCH` |
| `ebe722ec37c84ae2` | Tháng (V2) | 31/10/2026 → +63 phiên (hiển thị ~31/01/2027) | 95 | 26/11, `PARTIAL_HORIZON_RESEARCH` |

7 model TRAINED còn lại là bản trùng công thức trên các snapshot khác (`e17853c3…`, `45640b32…`, `542102ea…` của 27/11; `04055a82…` của 26/11; `f191804f…`, `dfc4e87c…`, `120613e3…` của 19/11) — giữ để rollback, có thể dọn bằng `POST /api/maintenance/cleanup` (dry-run trước).

### 13.3 Đầu ra là gì
**Là bảng xếp hạng tương đối** khoảng 100 cổ phiếu HOSE cho kỳ tới. **Không phải** dự báo giá, **không phải** xác suất tăng giá, **không phải** khuyến nghị mua/bán.

Mỗi mã có:

| Trường | Ý nghĩa |
|---|---|
| `ticker` | Mã cổ phiếu |
| `score` | Điểm xếp hạng (với FACTOR_COMPOSITE = phân vị của điểm tổng hợp trong cùng origin, 0–1) |
| `rank_percentile` | Vị trí phần trăm trong rổ (1,0 = đứng đầu) |
| `bucket` | `TOP` (top 20%), `MIDDLE`, `BOTTOM` (bottom 20%) |
| `probability_status` | Luôn `uncalibrated` — điểm **không** phải xác suất |
| `rank` | Thứ hạng (trong feed công khai/CSV) |

Diễn giải: nhóm `TOP` là các mã mô hình kỳ vọng **có lợi suất vượt trung vị rổ** trong kỳ tới (quý tới với V1; 63 phiên với V2). Mức chênh lịch sử TOP−BOTTOM ở giai đoạn phát triển **xấp xỉ 0** (−0,2%) và chỉ dương ở hồi cứu đã xem nhiều lần → **chưa chứng minh có lợi thế**.

Kèm theo mỗi bảng: `cutoff`, `target_end`, `timing`, `universe_size`, `universe_hash`, `feature_version`, `model_sha256`, `input_sha256`, `production_eligible=false`, `replace_llm=false`, `disclaimer`.

**Bốn kênh đầu ra:**
1. `GET /api/public/rankings/active` (không cần token) — hợp đồng `local.stock.rank.public.v1`, dành cho backend/FE chính.
2. `exports/latest/` (và `exports/<ngày>/`): `ranking_quarter_<cutoff>.csv`, `ranking_month_<cutoff>.csv` (cột: hang, ma, nhom, percentile, score, cutoff, dich, model, model_id, ghi_chu; UTF-8 BOM mở bằng Excel), bản `.json` tương ứng, `public_active_rankings.json`, `summary.json`. Tự cập nhật khi publish/rollback hoặc chạy `export_rankings.py`.
3. UI `http://127.0.0.1:8765` → tab Tổng quan / Model & Dự báo.
4. `data/models/<id>/issued.json` (bản gốc có SHA, schema `local.stock.rank.output.v3`).

Lưu ý hiển thị: với V2, `target_end` là ước lượng `cutoff + 3 tháng`; đích thật là **63 phiên giao dịch** sau cutoff.

### 13.4 Đánh giá tổng thể

| Mảng | Điểm | Nhận xét |
|---|---|---|
| Kỹ thuật & quy trình | **9/10** | Snapshot chỉ đọc có SHA, chống rò rỉ (purge/embargo/Case B), 3 cách chia, cổng khoá trước, parity với rank-v3, 29 test, audit, sao lưu, API/UI, huỷ/timeout job |
| Dữ liệu | **8/10** | 100/100 mã đến 27/11, BCTC Q3 đủ 105 mã. Trừ điểm: chưa có nguồn cập nhật hằng ngày, thiên lệch sống sót, chưa có ngày công bố BCTC thật |
| Chất lượng dự báo (dùng làm **tham khảo**) | **Đạt mức kỳ vọng của bài toán** | IC dev 0,036–0,049 nằm trong khoảng thường gặp của tín hiệu xếp hạng cổ phiếu (0,02–0,05), nhưng t < 1 vì mới có 13–38 kỳ đánh giá → **chưa chứng minh được, cũng chưa bị bác bỏ**. ML âm ở giai đoạn phát triển nên không được chọn. Chưa có forward |
| Vận hành | **Không chấm (chủ đích)** | Môi trường đang cho dev và BA test: job **cố ý không tự động** để chủ động xử lý và quản lý dữ liệu; tài khoản `admin/admin` là tài khoản test. Chỉ cần xem lại khi chuyển sang môi trường chạy thật |
| Học thuật (môn Học máy) | **8/10** | Báo cáo trung thực, phân tích lỗi tốt; cần sửa 8 điểm ở mục 12.2 |

**Kết luận:** Local AI là một **phòng thí nghiệm học máy hoàn chỉnh và kỷ luật**; đầu ra **đạt yêu cầu dùng làm con số tham khảo**, đúng với kỳ vọng ban đầu (dự báo xếp hạng cổ phiếu theo quý vốn không thể cho kết quả quá khả quan). Nên mô tả là "hệ thống xếp hạng nghiên cứu có kiểm chứng", không phải "AI dự báo cổ phiếu". Khi trình bày cần nói rõ: (1) điểm xếp hạng không phải xác suất hay dự báo giá; (2) chưa có forward; (3) mức tín hiệu nhỏ, chưa có ý nghĩa thống kê. Muốn nâng chất lượng chỉ có **thời gian (forward)** hoặc **thông tin mới thật sự** — không phải thêm thuật toán.

**Ghi chú 28/11 (theo chủ dự án):** việc chưa bật AUTO và tài khoản `admin/admin` là **chủ đích của môi trường dev/BA test**, không phải tồn đọng. Các việc #2, #3, #4 ở mục 13.5 chỉ áp dụng khi chuyển sang môi trường chạy thật; trong giai đoạn hiện tại job được kích hoạt thủ công.

### 13.5 Giao việc tiếp theo

| # | Việc | Người làm | Hạn | Xong khi |
|---|---|---|---|---|
| 1 | Sửa 8 điểm báo cáo (mục 12.2), bổ sung EDA đặc trưng/learning curve/demo (12.3), xuất DOCX/PDF + PPTX | AI soạn, CHỦ duyệt | Trước hạn nộp môn | Bản PDF 15–25 trang, slide 12–15 trang được duyệt |
| 2 | *(Khi lên môi trường thật)* Đổi mật khẩu `admin/admin`; tạo tài khoản ADMIN riêng cho Local AI | CHỦ | Khi chuyển production | Không đăng nhập được bằng mật khẩu mặc định |
| 3 | *(Khi lên môi trường thật)* Chọn nguồn dữ liệu hằng ngày (mục 10.2 Lệnh 3). Hiện tại: bổ sung dữ liệu **thủ công** qua tab Dữ liệu trước mỗi lần train | CHỦ quyết, BE/AI làm | Khi chuyển production | 5 phiên liên tiếp readiness không có gap |
| 4 | *(Khi lên môi trường thật)* Bật AUTO: `PUT /api/auto {...}`. Hiện tại: chạy Pipeline **thủ công** | AI, CHỦ duyệt | Khi chuyển production | Job AUTO đầu tiên có thông báo |
| 5 | Sau 30/11 (khoảng 03/12): bổ sung dữ liệu thủ công → chạy Pipeline thủ công → phát hành V2 origin 30/11 → `export_rankings.py` | CHỦ duyệt, AI chạy | 03–05/12 | Model V2 mới ACTIVE, `exports/latest` cập nhật |
| 6 | Chấm forward V1 `00cf6e04` sau 31/12 (partial-horizon, chỉ tham khảo) | AI | Đầu 01/2027 | Có `REALIZED_RESEARCH` hoặc lý do pending |
| 7 | Phát hành V1 origin 31/12/2026 (forward sạch đầu tiên) | CHỦ duyệt, AI chạy | ~05/01/2027 | Dự báo `FULL_HORIZON_RESEARCH` được lưu |
| 8 | Chạy song song giả thuyết P2 (không ACTIVE) từ cutoff 31/12 theo `protocols/P2_factor_reversal.md` | AI, CHỦ duyệt protocol | Từ 01/2027 | Có dự báo P2 phát hành song song, chấm cùng lịch forward |
| 9 | Dọn 7 model TRAINED trùng + 7 schema tạm + 66 raw lỗi (mục 10.2 Lệnh 8) | CHỦ quyết, AI/BE làm | Khi rảnh | Danh sách đã xoá ghi vào bàn giao |
| 10 | Gửi đội backend mục 9.4 B–C (build BCTC theo lô, endpoint idempotent, `data_correction_audit`, metadata vnstock) | CHỦ → BE | Khi có thể | BE xác nhận đã nhận/lên kế hoạch |
| 11 | (Tuỳ chọn) Tích hợp hiển thị: backend/FE đọc `GET /api/public/rankings/active` hoặc `exports/latest/public_active_rankings.json`, luôn hiện disclaimer | BE | Sau khi báo cáo xong | Màn hình người dùng hiện "Xếp hạng tham khảo" có ngày cutoff |

Quy tắc giữ nguyên mục 10.4: không nhập mật khẩu hệ thống thật, không ghi trực tiếp DB, không nới gate, không tự phát hành, không xoá bằng chứng; sau mỗi việc chạy `unittest discover` và ghi nhật ký vào mục 10.3.

---

## 14. YÊU CẦU THỰC HIỆN CHI TIẾT VÀ ĐÁNH GIÁ CHỐT (giao cho AI tiếp quản, 28/11/2026)

> Bối cảnh bắt buộc đọc trước: môi trường hiện tại là **dev + BA test**. Job **không tự động** (chủ dự án chủ động kích hoạt); `admin/admin` là tài khoản test. **Không** bật AUTO, **không** đổi cơ chế đăng nhập trong giai đoạn này. Local AI là **công cụ xếp hạng tham khảo**; mục tiêu giai đoạn này là **hoàn thiện báo cáo môn học + vận hành thủ công đúng quy trình + bắt đầu thu bằng chứng forward**, không phải tối ưu để ML "thắng".

### 14.1 Đánh giá chốt (để AI tiếp quản hiểu đúng mục tiêu)
| Hạng mục | Kết luận chốt | Bằng chứng |
|---|---|---|
| Pipeline & kỹ thuật | **Hoàn thiện** | 29/29 test, parity rank-v3 ≤ 1e-9, vendor 18/18 SHA, snapshot chỉ đọc, 3 cách chia có purge/embargo, gate khoá trước, audit, sao lưu, API/UI |
| Dữ liệu | **Đủ cho giai đoạn hiện tại** | Readiness đến 27/11: 100/100 mã, `gaps = {}`, 0 trùng, BCTC Q3/2026 phủ 105 mã. Bổ sung thủ công qua tab Dữ liệu trước mỗi lần train |
| Chất lượng đầu ra | **Đạt mức tham khảo, đúng kỳ vọng ban đầu** | Model phát hành `FACTOR_COMPOSITE`, IC dev 0,036–0,049 (trong khoảng thường gặp 0,02–0,05), t < 1 do ít kỳ → chưa chứng minh, chưa bác bỏ. ML không vượt cổng nên không được chọn |
| Vận hành | **Không chấm (chủ đích dev/test)** | Thủ công theo runbook 14.4 |
| Báo cáo môn học | **Cần sửa trước khi nộp** | 8 lỗi ở mục 12.2, 5 bổ sung ở 12.3 |

**Định nghĩa "hoàn thành giai đoạn này"** (AI tiếp quản phải đạt đủ):
1. Báo cáo + slide đã sửa đủ mục 12.2, bổ sung mục 12.3, xuất PDF/DOCX + PPTX, chủ dự án duyệt.
2. Có tài liệu chuẩn bị vấn đáp.
3. Đã chạy runbook tháng 11 (origin 30/11) và phát hành V2 tháng 11 khi chủ dự án duyệt.
4. Có file theo dõi forward và lịch chấm.
5. Toàn bộ test đạt sau mọi thay đổi code; mục 10.3 được ghi nhật ký.

---

### 14.2 YC-1 — Sửa báo cáo `report/BAO_CAO.md` (ưu tiên 1)
Thực hiện đúng 8 điểm mục 12.2. Hướng dẫn cụ thể:

| # | Vị trí | Sửa thế nào |
|---|---|---|
| 1 | Mục 1.2, dòng "Hạ tầng dữ liệu nền" | Thay `stock_daily_ohlc` → `market_prices`, `market_index_daily` → `index_prices`; giữ `financial_statements`, thêm `financial_statement_items`, `raw_payloads`, `data_versions` |
| 2 | Tóm tắt điều hành ý 1; mục 8.2; tiêu đề Hình 3 trái | Thêm câu: "Thí nghiệm Case A/B chạy ngày 17/11/2026 trên **25 mã** ban đầu (trước khi mở rộng 100 mã), đặc trưng tăng trưởng LNST YoY kết hợp động lượng, nhãn tương đối; n = 928 (A) / 904 (B)." Sửa tiêu đề hình trong `report/generate_figures.py` hàm `fig3_case_a_vs_b`, chạy lại script |
| 3 | Tóm tắt ý 3; mục 8.1; Kết luận | Thay "chỉ ra … có tính đảo chiều trung hạn (~3 năm)" bằng "gợi ý **giả thuyết** đảo chiều; giả thuyết được rút ra **sau khi đã xem dữ liệu** nên chưa phải kết luận, đang kiểm chứng bằng forward theo `protocols/P2_factor_reversal.md`". Đoạn giải thích 2020–2021 (đầu cơ) vs 2022–2023 (lãi suất) thêm "(diễn giải định tính, chưa kiểm định)" |
| 4 | Mục 8.3 câu cuối | "làm tăng nhiễu chiều đặc trưng (curse of dimensionality)" → "**có thể** do thông tin BCTC đã phản ánh vào giá trước cutoff và số mẫu mỗi origin nhỏ (~90–100); cần thêm kiểm định" |
| 5 | Mục 8.3 | Thêm đoạn "Kiểm tra độ vững (dữ liệu 27/11, BCTC Q3 đủ 105 mã, thí nghiệm `71f1fd22532a4282`)": FACTOR_COMPOSITE +0,0491; RandomForest −0,0509; HistGB −0,0515; Logistic −0,0977 (t = −2,31) → kết luận không đổi. Lấy số trực tiếp từ `data/experiments/71f1fd22532a4282/result.json` |
| 6 | Mục 7.1 Bảng B | Thêm ghi chú dưới bảng: "Rolling và single split chạy trên dữ liệu 19/11 (`522b8ec4…`, `d3c2c994…`); walk-forward trích thí nghiệm dữ liệu 26/11. Giai đoạn phát triển (≤ 06/2024) giống hệt giữa hai mốc nên số walk-forward trùng khớp." |
| 7 | Đầu file | Thêm trang bìa: trường, khoa, môn, **tên đề tài đã được duyệt**, nhóm, họ tên + MSSV từng thành viên, lớp, GVHD, ngày nộp. **Hỏi chủ dự án** các thông tin này, không tự điền |
| 8 | Mục 1.2 + mục mới "Phân công & công cụ hỗ trợ" | **Hỏi chủ dự án quy định của giảng viên** về dùng công cụ AI. Viết trung thực: phần nhóm tự làm (chọn đề tài, định nghĩa bài toán, kiểm tra kết quả, viết/duyệt báo cáo…), phần có công cụ AI hỗ trợ (sinh mã, soạn nháp), cách nhóm kiểm chứng (test tự động, đối chiếu số liệu) |

**Xong khi:** 8 mục đã sửa; cuối báo cáo có mục "Nhật ký thay đổi" liệt kê từng sửa đổi; hình đã chạy lại không lỗi.

### 14.3 YC-2 — Bổ sung nội dung báo cáo (ưu tiên 1)
Viết thêm vào `report/generate_figures.py` (hàm mới, chạy cùng `main()`), xuất vào `report/figures/`, chèn vào báo cáo:

1. **Hình 6 — EDA đặc trưng** (mục 2 báo cáo): từ dataset V2 mới nhất (`data/datasets/<id V2>/dataset.csv`, cột thô trong `vendor.train_rank.RAW`):
   - (a) histogram/boxplot 10 đặc trưng thô (cắt 1%–99% để dễ nhìn);
   - (b) ma trận tương quan Spearman giữa 10 đặc trưng `*_rk`;
   - (c) tỷ lệ thiếu theo năm của từng đặc trưng.
2. **Hình 7 — IC đơn biến từng đặc trưng** (mục 4 hoặc 8): với mỗi `*_rk`, tính Spearman với `excess_return_vs_universe` theo từng `cutoff`, vẽ IC trung bình ± sai số chuẩn, tách giai đoạn phát triển (`target_end ≤ 2024-06-30`) và hồi cứu. Dùng để giải thích vì sao `FACTOR_COMPOSITE` chọn dấu: ít sụt giảm (+), ít biến động (−), động lượng trung hạn (+). **Ghi rõ:** dấu của composite đặt theo lý thuyết tài chính; bảng IC này là kiểm tra hậu kiểm.
3. **Hình 8 — Learning curve:** từ `data/experiments/<id V2 walk_forward>/fit_audit.csv` (cột `rows`, `cutoff`) ghép với IC theo origin của RandomForest/HistGB (từ `development.csv`): trục x = số dòng train, trục y = IC origin (kèm đường trung bình trượt).
4. **Mục mới "Demo dự đoán dữ liệu mới"** (sau mục 5.4):
   - Đoạn code Python tối thiểu: nạp `data/models/<id>/model.joblib` + `latest_features.csv`, gọi `predict_rank.format_batch(bundle, rows, symbols=["FPT","VCB"])`, in kết quả.
   - Ví dụ gọi `GET http://127.0.0.1:8765/api/public/rankings/active?frequency=quarter` và trích 5 dòng đầu.
   - 2 ảnh chụp UI (tab Thí nghiệm — chi tiết một thí nghiệm; tab Model & Dự báo). Lưu ảnh vào `report/figures/ui_*.png`.
5. **Xuất file nộp:** `report/BAO_CAO.docx` + `report/BAO_CAO.pdf` (kiểm tra 15–25 trang, ảnh và công thức hiển thị đúng, mục lục đúng số trang); `report/SLIDE.pptx` + PDF (12–15 slide, mỗi slide tối đa 6 ý, có hình). Có thể dùng pandoc; nếu công thức LaTeX lỗi khi xuất, chuyển thành ảnh hoặc viết dạng chữ.

**Xong khi:** 3 hình mới + mục demo có trong báo cáo; file DOCX/PDF/PPTX tồn tại và mở được; số trang đạt.

### 14.4 YC-3 — Tài liệu chuẩn bị vấn đáp `report/VAN_DAP.md` (ưu tiên 2)
Tối thiểu 12 câu, mỗi câu trả lời 3–5 câu, có số liệu dẫn từ báo cáo:
1. Bài toán là gì, đầu ra là gì, khác gì dự báo giá?
2. Vì sao dùng nhãn tương đối thay cho tăng/giảm?
3. Vì sao không dùng K-fold ngẫu nhiên? Purge và embargo là gì?
4. Case A sai ở đâu? Vì sao không cần ngày công bố chính xác mà vẫn chống rò rỉ được?
5. Ba cách chia khác nhau thế nào, kết quả ra sao?
6. Vì sao ML thua baseline mà vẫn là kết quả tốt?
7. Vì sao không chọn mô hình theo kết quả hồi cứu dù hồi cứu đẹp hơn?
8. Rank IC, t-stat Newey–West, AUC theo origin, BA khác accuracy thế nào?
9. FACTOR_COMPOSITE là gì, có phải "gian lận" vì chọn dấu sau khi xem dữ liệu không? (trả lời trung thực: dấu theo lý thuyết, nhưng đã xem dữ liệu → vì vậy cần forward)
10. Thiên lệch sống sót và các hạn chế khác?
11. Pipeline/ColumnTransformer/GridSearchCV dùng ở đâu trong code?
12. Kế hoạch kiểm chứng forward và tiêu chí bỏ nhãn RESEARCH_ONLY?

**Xong khi:** file có ≥ 12 câu, chủ dự án đọc duyệt.

### 14.5 YC-4 — Runbook vận hành thủ công hằng tháng (ưu tiên 2, chạy lần đầu sau 30/11)
Viết thành `RUNBOOK_THU_CONG.md` và thực hiện lần đầu khoảng **03/12/2026**:

| Bước | Ai | Thao tác | Kiểm tra |
|---|---|---|---|
| 1 | CHỦ | Chạy `run_with_backend.ps1`, tự nhập tài khoản test | Thấy `Uvicorn running on http://127.0.0.1:8765` |
| 2 | AI | `POST /api/readiness` (để trống `through` = phiên gần nhất) | Ghi `eligible`, `gaps` |
| 3 | AI | Nếu có gaps: `POST /api/fill` dry-run → báo CHỦ số cửa sổ → khi CHỦ đồng ý chạy `apply` (giá+chỉ số trước, BCTC sau) | Readiness lại: `gaps = {}` |
| 4 | AI | Audit chỉ đọc: 0 trùng giá/BCTC, 0 lỗi OHLC, BCTC mới `currency=VND`, `unit_scale=1` | Ghi kết quả |
| 5 | AI | `POST /api/pipeline {"fill_data":false,"train":true,"reason":"Runbook thang <MM/YYYY>"}` | 3 thí nghiệm `COMPLETE_RESEARCH` |
| 6 | AI | So sánh với model ACTIVE: có origin mới không (V2 tháng: cutoff tăng 1 tháng; V1: chỉ đổi sau cuối quý) | Lập bảng: model mới, cutoff, số mã, model được chọn, IC dev |
| 7 | CHỦ | Duyệt phát hành **chỉ khi có origin mới** | — |
| 8 | AI | `POST /api/models/<id>/publish {"reason":"..."}` → `python -B export_rankings.py` | `exports/latest` cập nhật; `GET /api/public/rankings/active` trả cutoff mới |
| 9 | AI | Ghi nhật ký mục 10.3 + `FORWARD_LOG.md` (YC-5) | — |
| 10 | AI | `POST /api/maintenance/cleanup` **dry-run**, báo CHỦ; chỉ chạy thật khi CHỦ đồng ý | Model ACTIVE và model từng phát hành không bị xoá |

Quy tắc: không phát hành khi cutoff không đổi; không phát hành nếu readiness chưa đạt; không đổi cấu hình pipeline giữa các tháng (nếu cần đổi → nâng protocol, ghi lý do).

**Xong khi:** runbook có trong thư mục; lần chạy đầu (origin 30/11) có nhật ký đầy đủ.

### 14.6 YC-5 — Theo dõi forward `FORWARD_LOG.md` (ưu tiên 2)
Tạo bảng (mỗi dự báo phát hành một dòng):

| prediction_id | model_id | Tần suất | Cutoff | Đích | Phát hành lúc | Timing | Ngày chấm dự kiến | Trạng thái | Rank IC | AUC | Top−Bottom | Ghi chú |
|---|---|---|---|---|---|---|---|---|---|---|---|---|

- Điền ngay 2 dự báo đang ACTIVE (V1 `00cf6e04…`, V2 của model `ebe722ec…`), đánh dấu `PARTIAL_HORIZON_RESEARCH` (chỉ tham khảo, không tính vào tiêu chí 6.3).
- Lịch chấm: V1 30/09 → sau 31/12/2026; V2 31/10 → sau phiên thứ 63 (~đầu 02/2027); V2 30/11 → ~đầu 03/2027; V1 31/12 → sau 31/03/2027 (**forward sạch đầu tiên**).
- Khi đến hạn: tạo snapshot + dataset mới cùng tần suất → `POST /api/forward {"prediction_id","observed_dataset_id"}` → ghi kết quả (kể cả xấu).
- Thêm một dòng tổng hợp lũy kế: số kỳ forward sạch, IC trung bình, t, % kỳ IC > 0 — đối chiếu tiêu chí mục 6.3.

**Xong khi:** file tồn tại, có 2 dòng hiện tại và lịch chấm.

### 14.7 YC-6 — Sửa nhỏ trong code (ưu tiên 3)
1. **`target_end` của V2 hiển thị sai bản chất** (`lab/lifecycle.py`, dòng `target_end = origin + … pd.DateOffset(months=3)`): với tần suất tháng, ước lượng ngày đích bằng **63 phiên giao dịch** sau cutoff (dùng lịch phiên từ `02_prices.csv` của snapshot cho phần đã biết + `pandas.bdate_range` cho phần tương lai), thêm trường `target_end_estimated: true` và `horizon_sessions: 63` vào `issued.json` và feed công khai. V1 giữ `QuarterEnd`. Viết test: cutoff 2026-10-31 → ngày đích là ngày làm việc thứ 63.
   - **Lưu ý:** không sửa `issued.json` của dự báo đã phát hành (giữ SHA); chỉ áp dụng cho lần phát hành sau.
2. **Sinh lại hình báo cáo theo thí nghiệm mới nhất:** `report/generate_figures.py` đang cố định ID (`b1bab595…`, `1a682100…`). Thêm tham số dòng lệnh `--v1 <id> --v2 <id> --v3 <id>` (mặc định giữ ID hiện tại để báo cáo tái lập được).
3. Chạy `unittest discover` sau sửa; cập nhật README nếu thêm tham số.

**Xong khi:** test mới đạt, toàn bộ test cũ vẫn đạt (≥ 30 test).

### 14.8 YC-7 — Giả thuyết P2 chạy song song (ưu tiên 3, từ cutoff 31/12/2026)
- Chỉ thực hiện khi chủ dự án duyệt `protocols/P2_factor_reversal.md` (ghi ngày duyệt vào file).
- Mỗi lần chạy runbook sau 31/12: chạy thêm đúng cấu hình đã khoá trong protocol, train, **không publish** (giữ `TRAINED`), lưu dự báo của nó vào `FORWARD_LOG.md` với nhãn `P2-SHADOW`.
- Chấm forward cùng lịch với model chính. Không đổi cấu hình giữa chừng; báo cáo cả khi thất bại.

### 14.9 Việc để dành khi chuyển sang môi trường chạy thật (KHÔNG làm bây giờ)
Ghi lại để không quên, chỉ làm khi chủ dự án thông báo chuyển production:
- Đổi `admin/admin`, tạo tài khoản ADMIN riêng cho Local AI.
- Nguồn dữ liệu hằng ngày (backend bật lịch ingestion hoặc AUTO + fill).
- Bật AUTO (`PUT /api/auto`), không tự phát hành.
- Việc của đội backend mục 9.4 B–C; tích hợp hiển thị đọc `GET /api/public/rankings/active` kèm disclaimer.
- Dọn 7 model TRAINED trùng, 7 schema tạm, 66 raw lỗi (khi chủ dự án đồng ý).

### 14.10 Thứ tự thực hiện đề xuất
1. YC-1 → YC-2 → YC-3 (báo cáo, trước hạn nộp môn).
2. YC-5 (tạo file theo dõi forward ngay).
3. YC-6 (sửa nhỏ, trước lần phát hành 03/12).
4. YC-4 lần đầu khoảng 03/12/2026.
5. YC-7 từ 01/2027 nếu được duyệt.

Sau mỗi YC: chạy `..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t .`, ghi nhật ký vào mục 10.3 (ngày, YC, kết quả, test, tồn đọng), giữ nguyên các quy tắc ở mục 7 và 10.4.

---

## 15. ĐỐI CHIẾU VỚI THIẾT KẾ BAN ĐẦU: bộ nhiều tác vụ + stacking (29/11/2026) — LỆNH KHÔI PHỤC

### 15.1 Thiết kế ban đầu của Local AI (đúng như chủ dự án nhớ)
Local AI ban đầu **không chỉ có một model xếp hạng**. Bản phát hành `HE_THONG_DATA_TAI_CHINH_AI_LOCAL/local_ai_release_20261023` (25 mã, 23/10/2026) gồm **11 tác vụ**:

| Tác vụ | Dự báo gì | Vai trò |
|---|---|---|
| `direction_h1`…`direction_h4` | Giá cuối quý đích **tăng / không tăng** so với hiện tại (1–4 quý) | Đầu ra chính "tăng hay giảm" |
| `return_h1` | **Lợi suất** quý tới (số liệu, dạng fraction) | Chỉ số phụ + đầu vào stacking |
| `quantile_h1` | **Khoảng lợi suất P10/P50/P90** quý tới | Chỉ số rủi ro/khoảng tin cậy |
| `volatility_h1` | **Biến động** quý tới (annualized) | Chỉ số rủi ro + đầu vào stacking |
| `drawdown_h1` | **Mức sụt giảm tối đa** trong quý tới | Chỉ số rủi ro + đầu vào stacking |
| `ensemble_h1` | Tăng / không tăng H1 bằng **stacking**: 4 model con (`direction`, `return`, `volatility`, `drawdown`) → Logistic meta | **Kết quả model này làm đầu vào cho model kia** |
| `npat_h1`, `npat_h2` | Lợi nhuận sau thuế FPT 1–2 quý tới (VND) | Nhánh BCTC riêng |

Code gốc: `HE_THONG_DATA_TAI_CHINH_TEST/scripts/local_ai_suite/{pipeline.py, train.py, estimators.py, training_helpers.py, ensemble.py}` và Java `RiskDataset`, `VolatilityFeatures`, `RegimeFeatures`, `EnrichFeatures`, `LongFeatures` (`scripts/local_ai_suite/java/`). Stacking: `ensemble.py` (`META = child_direction, child_return, child_volatility, child_drawdown`), model con chỉ học nhãn đã đến hạn trước origin; meta học trên OOF của model con.

### 15.2 Kết quả lịch sử của bộ 11 tác vụ (bằng chứng `evidence/market/reports/release_decisions.json`, 25 mã)
| Tác vụ | Model được cổng chọn | Trạng thái |
|---|---|---|
| direction_h1–h3 | Baseline (`MOM2_FIXED`, `MOM1_FIXED`) — BA dev 0,53–0,57 | RESEARCH_ONLY — ML không vượt cổng |
| direction_h4 | **ML `PREV_LR_CORE_C0.3`** vượt cổng phát triển (BA 0,549 vs baseline 0,517) | RESEARCH_ONLY — hồi cứu yếu/lệch lớp, chưa forward |
| return_h1 | Baseline `MEDIAN` | RESEARCH_ONLY |
| quantile_h1 | Baseline `HIST_ALL` | RESEARCH_ONLY |
| **volatility_h1** | **ML `QR_MARKET_W0.5` (vượt cổng phát triển)** | RESEARCH_ONLY (hồi cứu yếu, chưa forward) |
| **drawdown_h1** | **ML `QR_MARKET_W0.5` (vượt cổng phát triển)** | **SHADOW_CANDIDATE — tốt nhất bộ** |
| ensemble_h1 (stacking) | Baseline `MOM1_FIXED` | RESEARCH_ONLY — stacking không vượt cổng |
| npat_h1 (FPT) | Baseline `LAST` (WAPE 6,6%; Ridge 8,5%) | RESEARCH_ONLY |
| npat_h2 (FPT) | **ML `RIDGE_A100`** (WAPE 8,7%) | RESEARCH_ONLY — chỉ 1 mã, 18/37 fact do AI đọc ảnh chưa duyệt |

Đã train đủ cả 11 tác vụ với pipeline hoàn chỉnh (snapshot → đặc trưng Java → walk-forward → cổng → 34 file PKL → nghiệm thu Spring → lưu dự báo). Giới hạn: **25 mã, dữ liệu đến 20–23/10/2026**, code ở repo TEST; backend chính đã gỡ phần runtime này (commit `a3d8f7a`).

Ý nghĩa: **tăng/giảm và lợi suất khó dự báo** (baseline thắng); **biến động và sụt giảm dự báo được** (ML thắng cổng). Đây là lý do các nhận xét trước đây nói "volatility/drawdown là bài toán có tín hiệu thật" — chúng **chính là các model con trong thiết kế ban đầu**, không phải bài toán mới.

### 15.3 Khoảng cách: Local AI Lab hiện tại chỉ còn 1 nhánh
Khi mở rộng lên 100 mã (19–20/11), công việc chuyển sang nhánh **xếp hạng tương đối** (`train_rank.py`, V0–V3) vì nhãn tăng/giảm tuyệt đối bị thị trường chung chi phối. `local_ai_service` chỉ vendor nhánh này. **Chưa có trong Lab:**
- direction tuyệt đối H2–H4 (H1 tuyệt đối có thể chạy bằng `target = label_absolute`, đặc trưng `market_raw`);
- return_h1, quantile_h1, volatility_h1, drawdown_h1;
- **ensemble_h1 stacking** (đầu ra model con → đầu vào model meta);
- npat_h1/h2.

Hệ quả: các model đang ACTIVE (`FACTOR_COMPOSITE`) chỉ trả **xếp hạng**, không trả **tăng/giảm**, **lợi suất**, **khoảng P10–P90**, **biến động**, **sụt giảm** như thiết kế ban đầu.

### 15.4 LỆNH KHÔI PHỤC bộ nhiều tác vụ trong Lab (YC-8, giao AI tiếp quản)
Mục tiêu: đưa lại đủ tác vụ của thiết kế ban đầu vào `local_ai_service`, chạy trên dữ liệu **100 mã**, cùng kỷ luật hiện có (snapshot chỉ đọc, purge/embargo, cổng khoá trước, forward). **Không** bật AUTO; vận hành thủ công.

**Bước 1 — Vendor nguyên trạng (không sửa logic)**
- Copy vào `vendor/suite/`: `train.py`, `estimators.py`, `training_helpers.py`, `ensemble.py`, phần đặc trưng của `pipeline.py` (`features()`, `prepare_models()`), và Java `ReturnDataset`, `EnrichFeatures`, `LongFeatures`, `RiskDataset`, `VolatilityFeatures`, `RegimeFeatures` từ `HE_THONG_DATA_TAI_CHINH_TEST/scripts/local_ai_suite/` (lấy đúng bản đã dùng cho `local_ai_release_20261023` hoặc `model_suite_20261023_v2` — đối chiếu `source/` trong thư mục evidence). Ghi SHA vào `vendor/suite/VENDOR_SHA256.txt`.
- **Parity test bắt buộc:** chạy lại trên snapshot cũ của bản 23/10 (thư mục evidence có `data/snapshot` hoặc dataset đã lưu) → `selection_before_retrospective.json` của 9 tác vụ thị trường khớp bằng chứng (`selected`, `challenger`, `baseline`, metric dev ≤ 1e-9).

**Bước 2 — Dataset nhiều tác vụ trên 100 mã**
- Module mới `lab/suite_pipeline.py`: từ snapshot hiện có, chạy chuỗi Java (`ReturnDataset` h1–h4 → `EnrichFeatures` → `LongFeatures` → `RiskDataset` → `VolatilityFeatures` → `RegimeFeatures`) với **roster 100 mã** (universe.txt của snapshot).
- Lưu từng dataset tác vụ (direction_h1..h4, return_h1, quantile_h1, volatility_h1, drawdown_h1) vào registry với SHA.
- Kiểm tra: không có dòng nào dùng dữ liệu sau cutoff (test "future invariance" như bản cũ), nhãn chỉ khi đã đến hạn.

**Bước 3 — Train + cổng cho từng tác vụ**
- Dùng `train.train_one` (vendor) qua job mới `suite_experiment`, giữ nguyên cổng của bản cũ theo từng loại:
  - Phân loại (direction, ensemble): BA, recall từng lớp, thắng ≥ 1/2 số quý, ≥ +2 điểm BA so với baseline mạnh nhất.
  - Hồi quy (return, volatility, drawdown): MAE / pinball, so với baseline (MEDIAN, SHRINK, HAR…), mức cải thiện ghép cặp theo quý.
  - Quantile: pinball loss P10/P50/P90 + độ phủ khoảng (coverage ~80%).
- Lưu `selection_before_retrospective.json` **trước** hồi cứu cho từng tác vụ.

**Bước 4 — Stacking `ensemble_h1`**
- Chạy `ensemble.py` (vendor) sau khi có 4 dataset con: model con chỉ dùng nhãn đã đến hạn trước origin, meta chỉ học OOF của con; so với baseline `RATE`, `BASE_H1_LR15`, `MOM1`.
- Kiểm tra ràng buộc: OOF không dùng model con cuối cùng; ghi `child_maturity_audit.csv`.

**Bước 5 — Đầu ra hợp nhất**
- Mở rộng `issued.json`/feed công khai thành hợp đồng `local.stock.suite.public.v1`, mỗi mã gồm:
  `direction_h1` (UP/NOT_UP + điểm), `direction_h2..h4`, `return_h1`, `quantile_h1` (P10/P50/P90), `volatility_h1`, `drawdown_h1`, `ensemble_h1`, và **`rank` hiện có** (xếp hạng tương đối). Mỗi trường ghi model được chọn, trạng thái (`RESEARCH_ONLY` / `SHADOW_CANDIDATE`), cutoff, đích.
- Xuất CSV một dòng/mã có đủ các cột trên vào `exports/latest/suite_<cutoff>.csv`.
- UI: tab Model & Dự báo thêm bảng theo mã hiển thị đủ chỉ số.

**Bước 6 — Báo cáo và forward**
- Bổ sung mục "Bộ nhiều tác vụ và stacking" vào báo cáo môn học (sau khi chủ dự án duyệt) — đây là phần thể hiện "kết quả model này làm đầu vào cho model kia".
- Thêm các tác vụ vào `FORWARD_LOG.md`; ưu tiên theo dõi `volatility_h1`, `drawdown_h1` (có khả năng vượt baseline cao nhất).

**Điều kiện hoàn thành YC-8:** parity bản 23/10 đạt; 9 tác vụ thị trường + ensemble chạy được trên 100 mã từ UI/API; mỗi tác vụ có quyết định cổng lưu trước hồi cứu; feed/CSV hợp nhất có đủ trường; toàn bộ test cũ + test mới đạt; nhật ký mục 10.3.

**Không làm trong YC-8:** nới cổng để direction/ensemble "thắng"; bật AUTO; ghi trực tiếp DB. NPAT (FPT) để sau vì phụ thuộc dữ liệu tài liệu riêng và ngày công bố.

### 15.5 Kỳ vọng thực tế khi khôi phục
- **Tăng/giảm (direction) và lợi suất:** nhiều khả năng vẫn chỉ ở mức tham khảo (baseline thắng) — đúng như bản 25 mã và bản xếp hạng 100 mã.
- **Biến động và sụt giảm:** có khả năng **vượt baseline thật** (bản 25 mã đã vượt cổng phát triển); với 100 mã có thêm dữ liệu để kiểm chứng — đây là phần có thể tiến tới "dự báo thực tế".
- **Stacking:** chỉ có ích nếu model con có tín hiệu; với 25 mã chưa vượt cổng, cần đo lại trên 100 mã.

---

## 16. PHÁT HÀNH CẢ 11 TÁC VỤ Ở MỨC THAM KHẢO (kể cả tác vụ ML chưa qua cổng) — YC-9

### 16.1 Nguyên tắc (chủ dự án đã thống nhất 29/11/2026)
- Mục tiêu giai đoạn này: **mọi tác vụ đều có đầu ra tham khảo**, vì giá cổ phiếu biến động mạnh nên chỉ kỳ vọng mức dự báo cơ bản.
- **"Chưa qua cổng" không có nghĩa là không phát hành.** Cổng chỉ quyết định **dùng model nào**:
  - ML vượt cổng → phát hành model ML.
  - ML không vượt cổng → phát hành **baseline được cổng chọn** (động lượng, trung vị, phân vị lịch sử, `LAST`…). Đây chính là dự báo cơ bản, vẫn là con số tham khảo hợp lệ.
- **Không** phát hành model ML đã thua cổng như thể nó tốt hơn; **không** nới cổng để ML "qua". Nếu muốn cho người dùng xem ML thua cổng, chỉ hiển thị ở mục "so sánh nghiên cứu", ghi rõ "kém baseline ở giai đoạn phát triển".
- Mọi đầu ra gắn `research_only = true`, `production_eligible = false` và disclaimer.

### 16.2 Phát hành gì cho từng tác vụ
| Tác vụ | Đầu ra tham khảo cho mỗi mã | Model phát hành (theo cổng) | Nhãn trạng thái | Cách diễn giải cho người dùng |
|---|---|---|---|---|
| direction_h1–h3 | UP / NOT_UP + điểm | Baseline động lượng (nếu cổng trên 100 mã vẫn chọn baseline) | `RESEARCH_ONLY · baseline` | "Theo xu hướng giá gần đây"; không phải xác suất |
| direction_h4 | UP / NOT_UP + điểm | Model cổng chọn (bản 25 mã: ML Logistic) | `RESEARCH_ONLY` | Như trên, 4 quý tới |
| return_h1 | Lợi suất dự báo quý tới (%) | Thường là `MEDIAN` | `RESEARCH_ONLY · baseline` | "Mức lợi suất điển hình", sai số lớn (MAE ~16%) |
| quantile_h1 | P10 / P50 / P90 lợi suất quý tới | Thường là `HIST_ALL` | `RESEARCH_ONLY` | "Khoảng dao động có thể xảy ra" (độ phủ lịch sử ~84%) — **hữu ích nhất cho người dùng** |
| volatility_h1 | Biến động quý tới (năm hoá, %) | ML hồi quy phân vị (nếu vẫn vượt cổng) | `RESEARCH_ONLY` (cân nhắc `SHADOW_CANDIDATE`) | "Mức rủi ro dao động" |
| drawdown_h1 | Mức sụt giảm tối đa dự kiến quý tới (%) | ML hồi quy phân vị (nếu vẫn vượt cổng) | `SHADOW_CANDIDATE` | "Rủi ro giảm sâu nhất có thể" |
| ensemble_h1 | UP / NOT_UP tổng hợp từ 4 model con | Model cổng chọn (bản 25 mã: baseline MOM1) | `RESEARCH_ONLY` | Hiển thị cạnh direction_h1 |
| npat_h1/h2 | LNST quý tới (tỷ VND) | Cổng chọn (`LAST` / Ridge) | `RESEARCH_ONLY · chỉ FPT` | Chỉ hiển thị cho mã có dữ liệu fact đã duyệt |
| rank (hiện có) | Xếp hạng tương đối TOP/MIDDLE/BOTTOM | `FACTOR_COMPOSITE` | `RESEARCH_ONLY` | Như hiện tại |

Mỗi trường phải kèm: `model` (tên), `model_type` (`baseline` / `ml`), `gate_passed` (true/false), `cutoff`, `target_end`, `status`.

### 16.3 Các bước thực hiện (sau hoặc song song YC-8)
1. **Hoàn thành YC-8 bước 1–4** (vendor bộ 11 tác vụ, parity bản 23/10, dataset 100 mã, train + cổng + stacking). Chưa có YC-8 thì không có model trên 100 mã để phát hành.
2. **Train cuối cho từng tác vụ** bằng model cổng chọn, lưu `.joblib` + `artifact.json` (SHA) như nhánh rank.
3. **Phát hành theo bộ (bundle):** một lần publish tạo `suite_release` gồm 9 tác vụ thị trường + rank (+ npat nếu có), cùng `cutoff`; chủ dự án duyệt một lần, có lý do; rollback theo bộ.
4. **Đầu ra hợp nhất:** feed `GET /api/public/suite/active` (hợp đồng `local.stock.suite.public.v1`) và `exports/latest/suite_<cutoff>.csv` — **một dòng mỗi mã**, cột: `ma, rank_bucket, rank_percentile, direction_h1..h4, direction_score_h1..h4, ensemble_h1, return_h1, p10, p50, p90, volatility_h1, drawdown_h1, npat_h1, npat_h2` + cột `model_type`/`gate_passed` cho từng tác vụ + `cutoff, target_end, disclaimer`.
5. **UI:** tab Model & Dự báo thêm bảng theo mã (lọc theo mã, sắp theo cột), mỗi ô có tooltip "baseline/ML, qua cổng/chưa".
6. **Forward:** thêm mọi tác vụ vào `FORWARD_LOG.md`; metric chấm: BA + recall (direction/ensemble), MAE (return/volatility/drawdown), pinball + độ phủ (quantile), WAPE (npat).
7. **Tài liệu:** cập nhật README + báo cáo (mục "Bộ nhiều tác vụ"), ghi rõ tác vụ nào dùng baseline.

### 16.4 Điều kiện hoàn thành YC-9
- Có một `suite_release` ACTIVE với đủ 9 tác vụ thị trường + rank trên 100 mã (npat nếu dữ liệu sẵn sàng).
- Feed + CSV hợp nhất trả đủ cột, mỗi tác vụ ghi `model_type`, `gate_passed`, `status`.
- Không tác vụ nào phát hành model ML đã thua cổng; cổng không bị thay đổi.
- Test mới (định dạng feed/CSV, bundle publish/rollback) + toàn bộ test cũ đạt; nhật ký mục 10.3.

### 16.5 Lưu ý khi trình bày
- Nói rõ: "Đây là các chỉ số **tham khảo**. Với hướng giá và lợi suất, mô hình hiện chỉ ở mức dự báo cơ bản (theo xu hướng/giá trị điển hình) vì giá cổ phiếu biến động mạnh; các chỉ số **rủi ro** (khoảng P10–P90, biến động, sụt giảm) có độ tin cậy cao hơn."
- Không dùng màu "mua/bán" hay từ "khuyến nghị".

---

## 17. GIỚI HẠN TỐI ƯU HIỆN TẠI VÀ HƯỚNG NÂNG CẤP THỰC CHẤT (29/11/2026)

### 17.1 Đã tối ưu đến đâu
Trên **dữ liệu + đặc trưng hiện có**, các vòng tối ưu đã thực hiện:
- Bộ 11 tác vụ: train 21–23/10, tối ưu lại 9 tác vụ (`model_suite_20261023_v2`), nhiều họ mô hình (Logistic, Ridge, quantile regression, cây, trạng thái thị trường, stacking).
- Nhánh xếp hạng: nhãn tuyệt đối → tương đối; 25 → 100 mã; backfill 2016–2020; thêm BCTC Case B đủ 105 mã; 3 cách chia (walk-forward, rolling 36 tháng, single split); GridSearchCV; baseline mạnh `FACTOR_COMPOSITE`.
- Kết quả hội tụ: hướng giá/lợi suất ML không thắng baseline; rủi ro (volatility, drawdown) ML thắng.

**Kết luận:** tiếp tục chỉnh tham số / đổi thuật toán **trên cùng dữ liệu** gần như chắc chắn chỉ tạo cải thiện ảo (overfitting vào giai đoạn đã xem nhiều lần). **Dừng tối ưu theo hướng này.**

### 17.2 Vì sao hướng giá có trần thấp
- Thị trường gần hiệu quả: thông tin công khai phản ánh nhanh vào giá; phần dự báo được rất nhỏ.
- Nhiễu lớn, các mã cùng chịu yếu tố thị trường chung → số quan sát độc lập ít.
- Quy luật đổi theo chu kỳ (IC âm khi học từ 36 tháng gần nhất).
- Mức trần thực tế với dữ liệu tốt: BA hướng giá ~0,55–0,58; IC xếp hạng ~0,05–0,08. Hiện đã ở gần vùng dưới của mức này.

### 17.3 Cách nâng cấp CÒN LẠI (theo mức khả thi, mỗi cách là một thí nghiệm mới, khoá protocol trước)
| # | Hướng | Vì sao có thể giúp | Điều kiện / chi phí |
|---|---|---|---|
| 1 | **Ngày công bố BCTC thật** (lưu `published_at` khi thu thập) | Cho phép đặc trưng sự kiện: bất ngờ lợi nhuận, trôi giá sau công bố (post-earnings drift) — tín hiệu kinh điển hơn BCTC trễ cố định | Sửa luồng thu thập phía backend/Python; cần ≥ vài quý dữ liệu mới |
| 2 | **Phân ngành theo thời gian** | Xếp hạng trong ngành (sector-neutral), giảm nhiễu chu kỳ ngành | Cần nguồn phân ngành lịch sử |
| 3 | **Điểm tin tức/LLM có timestamp** (sentiment 7/30 ngày trước cutoff) | Thông tin mới, không trùng giá | Luồng NEWS cần nhãn đã duyệt và lịch sử đủ dài; kiểm soát rò rỉ thời gian |
| 4 | **Dòng tiền khối ngoại/tổ chức** | Tín hiệu hành vi dòng tiền | DB hiện có `security_foreign_observations` (~6,5k dòng) — cần lịch sử đủ dài, đủ mã |
| 5 | **Mở rộng rổ** (HOSE ~400 mã, thêm HNX) và **mã đã huỷ niêm yết** | Nhiều quan sát hơn, giảm thiên lệch sống sót | Backfill qua Spring như đợt 20/11 |
| 6 | **Tập trung tác vụ rủi ro** (volatility, drawdown, quantile): mô hình HAR/EWMA mở rộng, dữ liệu trong ngày | Đây là nơi ML đã thắng và còn dư địa | Nằm trong YC-8/YC-9 |
| 7 | Đổi hàm mục tiêu (hồi quy/ranking trực tiếp), mô hình theo trạng thái thị trường | Có thể ổn định hơn chút | Lợi ích nhỏ, rủi ro overfit cao — chỉ làm khi có protocol khoá trước |

Không có cách nào trong số này đảm bảo thành công; mỗi cách phải đi qua cùng quy trình: protocol khoá trước → đánh giá trên giai đoạn phát triển → **forward** mới là bằng chứng.

### 17.4 Thứ tự đề xuất
1. Hiện tại: YC-1…YC-7 (báo cáo, runbook, forward), YC-8/YC-9 (khôi phục và phát hành bộ 11 tác vụ ở mức tham khảo).
2. Sau môn học: hướng #1 (ngày công bố thật) và #2 (phân ngành) — chi phí vừa, lợi ích tiềm năng rõ nhất cho hướng giá.
3. Khi luồng NEWS/LLM ổn định: hướng #3 thành biến thể `V4`.
4. Song song: hướng #6 cho các tác vụ rủi ro.

---

## 18. QUYẾT ĐỊNH VỀ NGÀY BCTC VÀ CHỐT TRẠNG THÁI THAM KHẢO (29/11/2026)

### 18.1 Quyết định của chủ dự án
- **Không** đi tìm ngày công bố chính xác của từng BCTC (không nguồn nào có ngày chuẩn; các nguồn lệch nhau vài ngày). Không mở thêm việc cào/đối chiếu `published_at` lịch sử.
- **Dữ liệu từ nay về sau:** mốc "biết tin" = **`created_at` của bản ghi BCTC trong hệ thống** (thời điểm job/admin đưa báo cáo vào DB) + đệm 1 ngày. Dự báo chỉ dùng BCTC sau mốc này, vì thị trường biến động theo BCTC sau khi báo cáo ra.
- **Dữ liệu lịch sử (2016 → Q3/2026):** `created_at` là ngày nạp bù (09–11/2026), **không dùng được** làm mốc. Giữ quy tắc cố định **Case B: `end_date` + 45 ngày (quý) / + 90 ngày (năm kiểm toán)** như `vendor/train_rank.py`.

### 18.2 Hiện tại có cần sửa pipeline không? — **KHÔNG**
- V1, V2 (model đang ACTIVE) chỉ dùng giá/khối lượng → không bị ảnh hưởng bởi ngày BCTC.
- V3 (có BCTC) chạy theo lịch cuối tháng; quy tắc +45/+90 áp dụng **đồng thời cho train và dự báo** → khớp nhau, không rò rỉ. Ở các kỳ sau hạn +45 ngày (28/02, 31/05, 31/08, 30/11), BCTC quý mới tự động được dùng.
- Quy tắc +45 ngày luôn an toàn (không bao giờ dùng sớm hơn ngày có thật); cái giá phải trả chỉ là dùng BCTC muộn hơn vài tuần.
- **Tiếp tục vận hành đúng như hiện tại:** đọc DB chỉ đọc → snapshot → Case B → walk-forward → cổng → runbook thủ công (`RUNBOOK_THU_CONG.md`).

### 18.3 Khi nào mới cần đổi (để sau, bản V4 — không sửa `vendor/`)
Chỉ khi muốn dự báo **ngay sau khi BCTC vào hệ thống** (ví dụ chạy 31/10 dùng Q3 vừa nạp 29/10):
- Quy tắc khả dụng mới trong module riêng (`lab/`), áp dụng theo từng bản ghi:
  - Nếu `created_at − end_date ≤ 90 ngày` (bản ghi được nạp "đúng lúc", tức có job/admin chạy khi có thông báo): `available = created_at (giờ VN) + 1 ngày`.
  - Nếu `created_at − end_date > 90 ngày` (bản ghi nạp bù lịch sử): `available = end_date + 45 ngày (quý) / + 90 ngày (năm)`.
- Khi đổi phải: khoá protocol mới (V4), dùng **cùng một quy tắc cho cả train và dự báo**, chạy parity để chứng minh dữ liệu lịch sử không đổi, đánh giá bằng forward.
- Điều kiện tiên quyết: có job/admin nạp BCTC đều đặn khi doanh nghiệp công bố (để `created_at` sát ngày công bố thật).

### 18.4 Chốt trạng thái
- **Local AI đã đủ để dùng làm tham khảo.** Trên dữ liệu và đặc trưng hiện có, đã tối ưu gần hết mức; không tiếp tục chỉnh tham số/đổi thuật toán (xem mục 17).
- Giá cổ phiếu chịu quá nhiều yếu tố (vĩ mô, lãi suất, tâm lý, tin tức, chu kỳ) → hướng giá/lợi suất chỉ đạt mức dự báo cơ bản; các chỉ số rủi ro đáng tin hơn.
- Việc cần làm tiếp vẫn theo thứ tự: chốt báo cáo môn học (điền trang bìa + quy định dùng công cụ AI) → runbook 03/12 và 05/01 → theo dõi forward. YC-8/YC-9 (bộ 11 tác vụ) chỉ làm khi thật sự cần hiển thị thêm chỉ số rủi ro lên frontend; ưu tiên hoàn thiện luồng LLM trước.

### 01/12/2026 — Market suite
The admin market tab uses the five original market model families from model_suite_20261023_v2. The packaged October snapshot includes eight market tasks and the H1 ensemble. The separate FPT disclosure experiment belongs to the older release. Research predictions use a specific package and its frozen cutoff. Jobs take a fresh canonical snapshot for the original 25-symbol universe, generate features in Java and fit the v2 candidate configurations with temporal selection boundaries. Review and activate packages manually. Cross-sectional ranking models retain their own registry. The local smoke test used the original FPT inputs and verified all nine selected artifact hashes. Four conditional tests were skipped.
