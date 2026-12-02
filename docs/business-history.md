# Lịch sử nghiệp vụ trên schema hiện tại

Backend ghi vào các bảng sẵn có, không migration, DDL hoặc backfill dữ liệu cũ.
Chỉ thao tác mới qua những service đã nối bên dưới mới tạo lịch sử.
Thay đổi trực tiếp qua DBeaver/SQL, seed và ETL không được cơ chế này theo dõi.

| Thao tác | Bảng lịch sử |
|---|---|
| Tạo sản phẩm có tồn ban đầu lớn hơn 0 | inventory_movements: IMPORT |
| Seller điều chỉnh tồn | inventory_movements: ADJUSTMENT |
| Đặt hàng | inventory_movements: SALE; shop_order_status_history: PENDING |
| Seller/buyer hủy đơn | inventory_movements: RETURN; shop_order_status_history |
| Seller chuyển trạng thái đơn | shop_order_status_history |
| Seller đổi giá thực sự | product_price_history |
| Admin duyệt, từ chối hoặc khóa shop | shop_approval_history |

Audit chung vào audit_logs/audit_log_changes cho các thao tác trên, tạo/sửa/ẩn/xóa
sản phẩm và admin khóa/mở tài khoản. Chỉ ghi các trường cho phép trong
`app/services/history.py`; không ghi email, số điện thoại, địa chỉ, password hash,
OTP, token, raw request hoặc provider response. Decimal được lưu bằng chuỗi
để giữ chính xác tiền. Không cung cấp API public để đọc/sửa/xóa audit.

Các lệnh INSERT lịch sử dùng cùng Session/transaction với nghiệp vụ. Lỗi ghi
lịch sử làm toàn bộ nghiệp vụ rollback thay vì trả thành công mà thiếu dấu vết.
Checkout phát lại cùng idempotency key, chuyển về trạng thái hiện tại và giá
không đổi không ghi thêm lịch sử. Điều chỉnh tồn dùng precondition số lượng cũ;
đây không phải idempotency key tổng quát cho mọi request.

Sản phẩm chưa có giỏ hàng hoặc lịch sử giao dịch được xóa hẳn, kể cả có tồn kho
ban đầu, lịch sử IMPORT/ADJUSTMENT và lịch sử giá. Các bản ghi này, tồn kho và
thông tin ảnh được xóa trong cùng transaction; audit chung được giữ lại và ghi
thêm DELETE. Không xóa object S3 trong transaction DB. Sản phẩm có đơn hàng
(kể cả đơn hủy), SALE/RETURN hoặc movement gắn order vẫn bị chặn (409
PRODUCT_IN_USE); dữ liệu tham chiếu khác tiếp tục được khóa ngoại bảo vệ.
Lý do duyệt shop hiện chưa có trong API nên để NULL, không tự tạo lý do.
Chưa bổ sung vận chuyển, thanh toán thật, trang admin xem audit hoặc
lịch sử cho mọi bảng khác.

## Chủ dự án tự kiểm tra tại gốc repo local

Không chạy test PostgreSQL với thông tin RDS nghiệp vụ. Runner dưới đây tạo
PostgreSQL Docker tmpfs riêng, dùng schema fixture 25 bảng, rồi dọn đúng container
test của mình. Với LEGACY_SCHEMA=true, runner không áp dụng migration mở rộng.

```bash
(cd backend && uv run --locked pytest tests/test_history.py -q)
(cd frontend && node --test tests/http-metrics.test.mjs tests/metrics-preload.test.mjs)
MARKETPLACE_LEGACY_SCHEMA=true uv run --project backend --locked python tests/schema25/run.py --history-only
```

Sau khi nhóm kiểm tra trên đạt, có thể chạy toàn bộ suite với schema test mở rộng:

```bash
uv run --project backend --locked python tests/schema25/run.py
```

## Build và triển khai AWS sau khi test đạt

Chạy trên local, không cần terraform apply, init lại DB hoặc import SQL:

```bash
export COCO_IMAGE_TAG="dev-history-$(date -u +%Y%m%d%H%M%S)"
bash scripts/aws/build-push-dev.sh "$COCO_IMAGE_TAG"
python3 scripts/aws/run-dev-task.py backend-image --tag "$COCO_IMAGE_TAG"
```

Kiểm tra `status COMMAND_ID` mà script in ra. Chỉ khi backend Success mới chạy:

```bash
python3 scripts/aws/run-dev-task.py frontend-image --tag "$COCO_IMAGE_TAG"
```

Kiểm tra status frontend đến Success rồi kiểm tra metrics:

```bash
python3 scripts/aws/run-dev-task.py http-metrics
```

Task http-metrics kiểm listener và áp dụng tài nguyên monitoring HTTP của repo;
kiểm tra status task này đến Success. Không cần render/apply toàn bộ manifest web
để tránh ghi đè cấu hình origin, secrets hoặc image đang dùng. Port listener mới
`COCO_FRONTEND_METRICS_LISTEN_PORT` mặc định 9091, độc lập với biến Service
`COCO_FRONTEND_METRICS_PORT=tcp://...` mà Kubernetes tự tạo.

Nghiệm thu thủ công bằng thao tác mới trên web: đổi giá, điều chỉnh tồn, đặt/hủy
đơn và duyệt shop. Đối chiếu bảng tương ứng bằng DBeaver. Không dùng k6 GET để
nghiệm thu lịch sử vì nó không tạo/sửa nghiệp vụ. Không kỳ vọng bản ghi lịch sử
cho thao tác trước khi deploy bản này.
