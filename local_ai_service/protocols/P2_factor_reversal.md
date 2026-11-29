# Protocol Nghiên cứu P2-1: Giả thuyết Đảo chiều Phần bù Nhân tố (`P2_factor_reversal`)

> **TRẠNG THÁI:** **LOCKED DRAFT — CHƯA ĐƯỢC CHẠY (`DO NOT EXECUTE BEFORE LỆNH 1 & 2`)**  
> **Ngày khóa dự thảo:** `2026-11-28` (giờ Việt Nam)  
> **Tham chiếu:** Mục `5 P2-1` và Mục `10.2 Lệnh 7` trong [HANDOVER_LOCAL_AI.md](../HANDOVER_LOCAL_AI.md)  

---

## 1. Lý do Khoá Giao thức Trước (Pre-Registration Rule)

Kết quả thực nghiệm trước ngày `2026-11-28` (thí nghiệm `b7accad340cf4945` và `b1bab595843245a9`) cho thấy trên chiến lược **cửa sổ trượt 36 tháng (`rolling_window`, `window_months=36`)** ở biến thể **V2 Tháng (`market_rank`)**, cả ba thuật toán ML (`Logistic`, `HistGB`, `RandomForest`) đều đạt Spearman Rank IC âm có ý nghĩa thống kê trên giai đoạn Phát triển (`Logistic IC = −0,1635`, $t = −4,19$; `RandomForest IC = −0,1146`, $t = −3,30$; `HistGB IC = −0,0976`, $t = −2,96$).

Do giả thuyết đảo chiều được **rút ra sau khi đã quan sát tập dữ liệu lịch sử 2017–2026**, quy tắc `10.4` và `P2-1` nghiêm cấm:
- **KHÔNG** chạy lại mô hình đảo dấu trên dữ liệu 2017–09/2026 để "chứng minh" hiệu quả hay công bố IC hồi cứu.
- **KHÔNG** thay thế model `ACTIVE` hiện hành (`38650db4639a4ed1`, `ebe722ec37c84ae2`). Mọi thử nghiệm của giao thức này chỉ được lưu ở trạng thái **`TRAINED` song song (`SHADOW_RESEARCH_ONLY`)** và đánh giá duy nhất bằng **forward tương lai** bắt đầu từ `cutoff >= 2026-12-31` (sau khi hoàn tất `Lệnh 1` và `Lệnh 2`).

---

## 2. Phát biểu Giả thuyết Duy nhất (Single Confirmatory Hypothesis)

- **Giả thuyết ($H_1$):** Trên rổ ~100 cổ phiếu HOSE ở tần suất **tháng** (`horizon = 63 phiên`, nhãn `label_relative`), điểm xác suất $p_{i,t}$ sinh bởi mô hình tuyến tính điều chuẩn **`LogisticRegression`** huấn luyện trên **cửa sổ trượt 36 tháng gần nhất** (`rolling_window=36`, `embargo_months=1`) mang thông tin **ngược chiều** với thứ hạng lợi suất 63 phiên tiếp theo; tức tín hiệu đảo dấu $S^{\text{rev}}_{i,t} = 1 - p_{i,t}$ có kỳ vọng Spearman Rank IC dương trong mẫu **forward** tương lai thực sự.
- **Giả thuyết Không ($H_0$):** Tín hiệu đảo dấu $S^{\text{rev}}_{i,t}$ không đạt Rank IC forward dương có ý nghĩa thống kê hoặc không vượt `FACTOR_COMPOSITE` song song trên các kỳ forward sau ngày khóa.

---

## 3. Cấu hình Duy nhất Được Phép (Không Tuning Bổ sung Theo Kết quả Forward)

| Tham số khóa | Giá trị cố định |
|---|---|
| `protocol_id` | `P2_factor_reversal_v1_locked_20261128` |
| `frequency` | `month` (horizon 63 phiên) |
| `target` | `label_relative` |
| `feature_set` | `market_rank` (10 đặc trưng giá/khối lượng chuẩn `rank-v3`, **không** thêm biến mới) |
| `candidate_algorithm` | `LogisticRegression(class_weight="balanced", max_iter=2000)` + `Pipeline(SimpleImputer + StandardScaler)` |
| `split_strategy` | `rolling_window` với `window_months = 36`, `embargo_months = 1`, `min_train_rows = 80` |
| `hyperparameter_grid` | Giữ nguyên `model__C in [0.01, 0.1, 1.0]` chọn cố định trước mỗi origin mới |
| `transformation` | `reverse_score = 1.0 - predict_proba(X)[:, 1]` (chỉ áp dụng khi xuất điểm shadow, không chỉnh ngưỡng cắt) |
| `benchmark_parallel` | So sánh ghép cặp cùng `cutoff` với `FACTOR_COMPOSITE` (`ACTIVE` V2 tháng) |
| `activation_policy` | **Không tự publish `ACTIVE`.** Chỉ lưu shadow prediction và chấm `POST /api/forward` khi đến hạn 63 phiên. |

---

## 4. Chỉ tiêu Chính & Ngưỡng Đánh giá Forward (Pre-Specified Criteria)

Đánh giá chỉ được tính từ **các kỳ forward phát hành trước ngày đáo hạn (`FULL_HORIZON_RESEARCH`) với `cutoff >= 2026-12-31`**:
1. **Số kỳ tối thiểu trước khi kết luận:** $\ge 12$ origin tháng forward đã đáo hạn `REALIZED_RESEARCH` (tương đương đánh giá sơ bộ sau tháng `03/2028`, hoặc báo cáo quan sát ban đầu sau ≥ 3 kỳ đầu `03–06/2027` mà không kết luận sớm).
2. **Metric chính:** Trung bình cross-sectional **Spearman Rank IC** trên toàn bộ các kỳ forward.
3. **Ngưỡng vượt chuẩn (cần thỏa đồng thời):**
   - $\overline{\text{Rank IC}}_{\text{forward}} > +0,03$ với Newey–West $t\text{-stat} \ge 2,0$ (`lag = 1, 2`);
   - Tỷ lệ kỳ forward có IC dương $\ge 60\%$;
   - $\overline{\text{Top} - \text{Bottom}}_{20\%} > 0$;
   - Không thua `FACTOR_COMPOSITE` ở cùng tập origin forward.
4. **Quy tắc báo cáo trung thực:** Dù kết quả forward sau 12 tháng là thắng hay thất bại ($H_0$ không bị bác bỏ), toàn bộ chuỗi kết quả `REALIZED_RESEARCH` phải được ghi lại đầy đủ vào `HANDOVER_LOCAL_AI.md`.

---

## 5. Điều kiện Kích hoạt Thực thi (Gate Trước Khi Chạy)

Chỉ được bắt đầu thực hiện bước này khi **tất cả** các điều kiện sau đã hoàn thành:
- [ ] Hoàn tất **Lệnh 1** (`gaps: PRICE = 0, INDEX = 0, FINANCIAL = 0` hoặc có lý do trong biên nhận).
- [ ] Hoàn tất **Lệnh 2** (chạy lại pipeline V1/V2/V3 với 100 mã đủ BCTC Q3/2026).
- [ ] `[CHỦ]` xác nhận cho phép chạy thử nghiệm song song (shadow experiment) từ kỳ `cutoff >= 2026-12-31`.
