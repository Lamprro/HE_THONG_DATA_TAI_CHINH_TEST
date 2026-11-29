# Nhật ký Theo dõi Kiểm chứng Forward (`local_ai_service`)

> **Quy tắc bất biến:**
> - **Mục đích:** Ghi nhận trung thực toàn bộ các dự báo đã phát hành và kết quả chấm `forward` tương lai (kể cả kết quả xấu).
> - **Phân biệt `PARTIAL_HORIZON_RESEARCH` vs `FULL_HORIZON_RESEARCH`:** Các dự báo phát hành trong ngày `26/11/2026` cho `cutoff = 2026-09-30` (V1) và `2026-10-31` (V2) có một phần cửa sổ đích (`10–11/2026`) đã trôi qua trước ngày phát hành nên mang nhãn **`PARTIAL_HORIZON_RESEARCH`** — **chỉ tham khảo**, **không** tính vào tiêu chí bỏ nhãn `RESEARCH_ONLY` ở Mục `6.3`.
> - **Tiêu chí Mục `6.3` (HANDOVER_LOCAL_AI.md):** Để cân nhắc gỡ `RESEARCH_ONLY`, cần tối thiểu **≥ 4 kỳ forward quý (V1)** hoặc **≥ 12 kỳ forward tháng (V2)** đạt trạng thái `FULL_HORIZON_RESEARCH` → `REALIZED_RESEARCH`, với Rank IC forward trung bình `> 0,03` ($t \ge 2,0$), `≥ 60%` kỳ có IC dương, `Top − Bottom > 0`, không thua `FACTOR_COMPOSITE` quá `0,01` IC (nếu là ML), và `0` sự cố dữ liệu chưa giải thích.
> - **Quy trình khi đến hạn:** Dựng snapshot + dataset mới cùng tần suất (đến sau ngày chấm) → gọi `POST /api/forward {"prediction_id": "...", "observed_dataset_id": "..."}` → ghi kết quả vào bảng dưới đây.

---

## Bảng Theo dõi Dự báo Phát hành & Lịch Chấm Forward

| prediction_id | model_id | Tần suất | Cutoff | Đích (`target_end`) | Phát hành lúc | Timing | Ngày chấm dự kiến | Trạng thái | Rank IC | AUC | Top−Bottom | Ghi chú |
|---|---|---|---|---|---|---|---|---|---:|---:|---:|---|
| `00cf6e04372f4a5e` | `38650db4639a4ed1` | Quý (`V1`) | `2026-09-30` | `2026-12-31` | `2026-11-26T21:56:56+07:00` | `PARTIAL_HORIZON_RESEARCH` | Sau `31/12/2026` | `PENDING_TARGET_MATURITY` (`1b424cb4edc7471a`) | — | — | — | **ACTIVE (V1).** 99 mã (`FACTOR_COMPOSITE`). Đã test `POST /api/forward` ngày `28/11` trên dataset `0135e52036da4edf`. Chỉ tham khảo (không tính Mục `6.3`). |
| `903cce2ddca44fea` | `ebe722ec37c84ae2` | Tháng (`V2`) | `2026-10-31` | `2027-01-31` *(ước lượng cũ; đích thật = +63 phiên)* | `2026-11-26T21:58:52+07:00` | `PARTIAL_HORIZON_RESEARCH` | Sau phiên thứ 63 (~đầu `02/2027`) | Chờ đến hạn (`ACTIVE`) | — | — | — | **ACTIVE (V2).** 95 mã (`FACTOR_COMPOSITE`). Bản phát hành trước sửa `YC-6.1`; từ kỳ `30/11` trở đi `target_end` sẽ tính +63 phiên làm việc. Chỉ tham khảo (không tính Mục `6.3`). |
| *(Dự kiến ~`03/12/2026`)* | *(Chờ runbook)* | Tháng (`V2`) | `2026-11-30` | *(+63 phiên làm việc)* | *(Chờ `[CHỦ]` duyệt)* | `PARTIAL_HORIZON_RESEARCH` *(do 01–02/12 trước ngày phát hành)* | Sau phiên thứ 63 (~đầu `03/2027`) | Dự kiến theo `RUNBOOK_THU_CONG.md` | — | — | — | Lần chạy runbook đầu tiên với BCTC Q3 đủ 105 mã (`V3` đối chứng) và `target_end_estimated: true`, `horizon_sessions: 63`. |
| *(Dự kiến ~`05/01/2027`)* | *(Chờ `[CHỦ]` duyệt)* | Quý (`V1`) | `2026-12-31` | `2027-03-31` | *(Chờ `[CHỦ]` duyệt)* | **`FULL_HORIZON_RESEARCH`** | **Sau `31/03/2027`** | Lịch chuẩn (**Forward sạch đầu tiên**) | — | — | — | **Mốc đầu tiên tính vào Mục `6.3`** nếu phát hành đầu `01/2027` trước phần lớn kỳ Q1/2027 (hoặc chấm sau khi đủ toàn kỳ). Cân nhắc chạy song song shadow `P2_factor_reversal` (`TRAINED`, nhãn `P2-SHADOW`) nếu `[CHỦ]` đã ký duyệt `protocols/P2_factor_reversal.md`. |

---

## Tổng hợp Lũy kế Forward Sạch (Đối chiếu Tiêu chí Mục `6.3`)

| Nhóm đánh giá | Số kỳ sạch (`FULL_HORIZON_RESEARCH` → `REALIZED`) | Yêu cầu tối thiểu (Mục `6.3`) | Rank IC TB | $t$-stat | % kỳ `IC > 0` | `Top−Bottom` TB | Sự cố dữ liệu | Đạt chuẩn bỏ `RESEARCH_ONLY`? |
|---|---:|---|---:|---:|---:|---:|---|---|
| **V1 Quý (Chính)** | **0** *(kỳ sạch đầu tiên: origin `2026-12-31`, chấm sau `31/03/2027`)* | $\ge 4$ kỳ quý (`V1`) | — | — | — | — | 0 | **Chưa** (`0 / 4` kỳ) |
| **V2 Tháng (Chính)** | **0** *(kỳ `30/11` là tham khảo; các kỳ từ `31/12/2026` bắt đầu tích lũy)* | $\ge 12$ kỳ tháng (`V2`) | — | — | — | — | 0 | **Chưa** (`0 / 12` kỳ) |
