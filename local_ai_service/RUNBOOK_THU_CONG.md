# Runbook Vận hành Thủ công Hằng tháng (`local_ai_service`)

> **Mục đích:** Chuẩn hóa quy trình vận hành thủ công giai đoạn **dev + BA test** (tắt `AUTO`, chủ dự án duyệt mọi lệnh bổ sung dữ liệu và phát hành model).  
> **Lịch chạy đầu tiên:** Ngay sau chốt tháng `30/11/2026` — dự kiến thực hiện khoảng **`03/12/2026`** cho origin **`2026-11-30`** (chân trời V2 = 63 phiên giao dịch).  
> **Quy tắc bất biến:**
> 1. **Không** phát hành đè model nếu `cutoff` chưa tăng sang kỳ mới (trừ khi nâng protocol có lý do).
> 2. **Không** phát hành nếu `readiness` chưa đạt (`gaps` khác rỗng, chưa kiểm tra/xử lý).
> 3. **Không** thay đổi cấu hình pipeline (công thức đặc trưng, chiến lược chia, cổng chọn) giữa các tháng; nếu cần thay đổi bắt buộc tạo protocol mới và khóa trước khi chạy.
> 4. **Không** bật `AUTO` hay đổi cơ chế đăng nhập `admin/admin` trong giai đoạn dev/test này.

---

## Quy trình 10 Bước Chuẩn

| Bước | Vai trò | Thao tác & Lệnh thực hiện | Tiêu chí kiểm tra / Ghi nhận |
|---|---|---|---|
| **1** | `[CHỦ]` | Khởi động dịch vụ + backend credentials trong PowerShell: `.\run_with_backend.ps1` (tự nhập tài khoản backend khi được hỏi). | Terminal hiện `Uvicorn running on http://127.0.0.1:8765`, `GET /api/health` trả `{"status":"UP"}`. |
| **2** | `[AI]` | Kiểm tra độ sẵn sàng dữ liệu đến phiên mới nhất (để trống `through`):<br>`POST /api/readiness {"through": null}` | Ghi lại `eligible` (yêu cầu ≥ 100/100 mã), `index_coverage`, và danh sách `gaps` (`PRICE`, `INDEX`, `FINANCIAL`). |
| **3** | `[AI]` | Nếu `gaps` không rỗng:<br>(a) Chạy dry-run `POST /api/fill {"apply": false, "kinds": ["PRICE","INDEX","FINANCIAL"], "reason": "Runbook tháng <MM/YYYY> dry-run"}` → báo `[CHỦ]` số lượng cửa sổ thiếu.<br>(b) Khi `[CHỦ]` đồng ý, chạy `apply=true` chia 2 đợt: `["PRICE","INDEX"]` trước, rồi `["FINANCIAL"]`. | Gọi lại `POST /api/readiness` xác nhận `gaps = {}` (`PRICE=0, INDEX=0, FINANCIAL=0`), `100/100` mã đạt readiness. |
| **4** | `[AI]` | Chạy truy vấn audit PostgreSQL `read_only`: kiểm tra 0 trùng khóa canonical giá/BCTC, 0 lỗi OHLC (`high < low`, giá âm/0), mọi BCTC mới tạo có `currency = 'VND'` và `unit_scale = 1`. | Ghi biên nhận kết quả audit vào [HANDOVER_LOCAL_AI.md](HANDOVER_LOCAL_AI.md) (Mục `10.3`). |
| **5** | `[AI]` | Chạy toàn bộ pipeline huấn luyện (chỉ đọc từ snapshot vừa dựng):<br>`POST /api/pipeline {"fill_data": false, "train": true, "reason": "Runbook tháng <MM/YYYY>"}` | Cả 3 thí nghiệm (`V1`, `V2`, `V3`) đạt trạng thái `COMPLETE_RESEARCH`; tạo đủ 3 model mới ở trạng thái `TRAINED` (`ACTIVE` cũ chưa đổi). |
| **6** | `[AI]` | So sánh 3 model mới (`TRAINED`) với 2 model đang `ACTIVE`: kiểm tra **có origin mới hay không** (V2 tháng: `cutoff` phải tăng 1 tháng, vd `2026-10-31` → `2026-11-30`; V1 quý: chỉ đổi sau cuối quý). | Lập bảng đối chiếu: `model_id` mới, `cutoff`, `target_end` (V2 là ngày làm việc thứ 63 kèm `target_end_estimated: true`), số mã (`>= 95`), `selected`, `IC dev`. |
| **7** | `[CHỦ]` | Duyệt phát hành **chỉ khi có `origin` mới hợp lệ** (từ chối nếu `cutoff` không đổi). Nếu đang ở mốc từ `cutoff >= 2026-12-31` và protocol `P2` đã được duyệt, cho phép chạy thêm bản shadow `P2` (chỉ lưu `TRAINED`, **không** publish). | Phê duyệt rõ `model_id` được phép phát hành (kèm lý do `reason`). |
| **8** | `[AI]` | Phát hành từng model đã được duyệt và đồng bộ tệp xuất:<br>`POST /api/models/<model_id>/publish {"reason": "Phát hành V2 tháng <MM/YYYY> theo runbook"}`<br>`..\.venv\Scripts\python.exe -B export_rankings.py` | Kiểm tra `exports/latest/` cập nhật tệp mới; gọi `GET /api/public/rankings/active` thấy `cutoff`, `target_end` mới, `horizon_sessions: 63`, `target_end_estimated: true` (V2). |
| **9** | `[AI]` | Cập nhật nhật ký vào bảng **Mục `10.3`** trong [HANDOVER_LOCAL_AI.md](HANDOVER_LOCAL_AI.md) và thêm dòng dự báo vừa phát hành vào [FORWARD_LOG.md](FORWARD_LOG.md).<br>Nếu có dự báo cũ vừa đến hạn (vd sau `31/12/2026` hay ~đầu `02/2027`), chạy `POST /api/forward` chấm kết quả và ghi lại đầy đủ kể cả kết quả xấu. | Nhật ký hai tệp đầy đủ `prediction_id`, `model_id`, `cutoff`, `target_end`, ngày chấm dự kiến / thực tế. |
| **10** | `[AI]` | Chạy xem trước dọn dẹp dữ liệu cục bộ:<br>`POST /api/maintenance/cleanup {"keep": 3, "keep_logs": 20, "dry_run": true}`<br>Báo cáo danh sách dung lượng/bản ghi dự kiến xoá cho `[CHỦ]`; chỉ gọi `dry_run: false` nếu `[CHỦ]` đồng ý. | Xác minh **không** có model `ACTIVE` hoặc model đã từng phát hành bị xoá; chạy lại `..\.venv\Scripts\python.exe -B -m unittest discover -s tests -t .` sau bất kỳ thao tác hệ thống. |
