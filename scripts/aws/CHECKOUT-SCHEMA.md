# Checkout 503 do cấu hình schema dev

## Bằng chứng đã kiểm tra trên AWS

- Backend ghi `POST /orders/checkout` trả 503 trong 11.72 ms vào
  `2026-11-28T06:34:55.610150+00:00`, request ID
  `42e29271-e83b-4668-9dc7-c867ca64262a`. Pod vẫn Running/Ready.
- Process backend thiếu `MARKETPLACE_LEGACY_SCHEMA`; mapping vì vậy có
  `orders.shipping_discount_amount`, trong khi bảng RDS không có cột này.
- Trong transaction READ ONLY, SELECT Order LIMIT 0 trả SQLSTATE 42703 /
  UndefinedColumn. Không tạo đơn hoặc đọc bản ghi khách hàng.
- Với biến legacy=true chỉ trong process kiểm tra tạm, SELECT LIMIT 0 trên
  25 bảng mapping đều pass. Cấu hình Deployment chưa được thay bằng kiểm tra đó.

## Bản sửa

Dev dùng `MARKETPLACE_LEGACY_SCHEMA=true` và
`MARKETPLACE_CHECKOUT_OPTIONS_ENABLED=false` để phù hợp SQL hiện hữu. Overlay,
release renderer và mẫu env đều giữ hai biến này cho lần dựng lại.
Không thay model mặc định cho môi trường khác, không thêm cột, chạy migration
hoặc sửa SQL/dữ liệu để chữa lỗi.

## Chủ dự án chạy trên máy local, tại gốc repo

```bash
python3 -m unittest discover -s scripts/tests -p 'test_schema_compat_task.py' -v &&
python3 -m unittest discover -s scripts/tests -p 'test_prepare_release.py' -v &&
python3 scripts/aws/run-dev-task.py schema-compat
```

Task cập nhật đúng hai biến trong Deployment backend, chờ rollout và kiểm tra
mapping từng pod bằng transaction chỉ đọc/SELECT LIMIT 0. Không build/đổi image,
thay Secret hoặc chạy DDL/DML. Theo dõi Command ID bằng lệnh status được in ra.

Sau Success, quay lại trang thanh toán, bấm Kiểm tra lại để tra kết quả với mã
yêu cầu cũ trước. Giữ session storage/idempotency key, không tự gửi lại bằng mã
mới. Việc đặt đơn thật có ghi đơn và giảm tồn kho; chỉ chủ dự án thực hiện.

Để kiểm tra lại schema mà không sửa Deployment:

```bash
python3 scripts/aws/run-dev-task.py schema-status
```

Đây là kiểm tra cột/mapping, chưa kiểm chứng toàn bộ giao dịch checkout, trigger,
quyền ghi hoặc dữ liệu cụ thể của đơn hàng. Nếu còn lỗi sau khi schema pass,
cần kiểm tra SQLSTATE/log cho lần yêu cầu tiếp theo.
