# Backend Local AI

Dịch vụ Python mở API nội bộ cho Spring Boot ở cổng 8765. Giao diện vận hành nằm trong FE chính tại **Admin → Vận hành AI → Local AI**. Container `financial-data-python` chạy API nguồn dữ liệu ở cổng 8000. Volume `local_ai_data` lưu các gói và lịch sử chạy.

- **Huấn luyện** chạy bộ `market_suite` cho rổ cổ phiếu, theo dõi tiến độ và nhật ký.
- **Đánh giá mô hình** chọn phiên bản, đọc chỉ số trên các tập đánh giá và quản lý gói.
- **Dự báo theo mã** xem kết quả nghiên cứu cho từng công ty và lịch sử gọi mô hình.
- **Hiển thị cho người dùng** chọn từng cặp mã và phiên bản để đăng hoặc ẩn kết quả trên trang cổ phiếu.

Kiểm tra API bằng `GET /api/health`. Các API quản trị yêu cầu Bearer token từ Java. Khi chạy cục bộ dùng `python run.py`. Các tác vụ huấn luyện tự động dùng cùng pipeline với tác vụ chạy tay. Việc bật hiển thị do Admin quyết định.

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
