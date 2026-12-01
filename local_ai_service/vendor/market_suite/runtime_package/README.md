# Bộ mô hình local AI nghiên cứu

Đã train và đóng gói file thật. Mọi kết quả là RESEARCH_ONLY; selected là cấu hình chọn ở development, có thể là baseline. Không tự thay LLM, không tự học khi predict, không nối các model mới với Spring/DB nghiệp vụ. Chỉ nạp pickle tin cậy từ dự án; checksum không làm pickle lạ an toàn.

## Chạy thử

Dùng Python 3.13 và đúng các thư viện trong requirements.txt. Từ thư mục gói:

```powershell
python serve.py --root . --input example_request.json --output result.json --ledger local-research.sqlite
```

Đổi tickers/request_id trong example_request.json. Chỉ nhận mã có đủ đặc trưng ở tất cả model và cutoff đã đóng băng. Kết quả có các horizon/target_period riêng: H2/H3/H4 so giá cuối kỳ với cùng giá tại origin, không phải tăng/giảm riêng từng quý ở giữa.

## API

Đặt LOCAL_AI_RESEARCH_TOKEN riêng tư, tối thiểu32ký tự. Chạy `python serve.py --root . --port 8788 --ledger local-research.sqlite`. POST http://127.0.0.1:8788/predict, Authorization Bearer, body như example_request.json. Không mở cổng public. Lặp request_id cùng dữ liệu dùng cache; khác dữ liệu bị từ chối. SQLite chỉ là audit local, không phải bảng backend.

Muốn dùng quý mới phải chạy lại pipeline Java với dữ liệu đã qua ingestion/validation/builder của Spring, tạo snapshot/version mới và kiểm định lại. Không đổi ngày request để ép gói cũ dự đoán quý mới. Xem báo cáo ngoài gói về cổng chất lượng, mô hình chưa thắng baseline và các đầu ra tài chính còn thiếu nguồn.
