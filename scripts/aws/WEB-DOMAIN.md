# Cho phép tên miền dev trong xác thực

Tên miền đang dùng: `http://www.ngocdien2312006.id.vn` (không có dấu `/` cuối
trong cấu hình origin). Đây là origin khác với HTTP của ALB, HTTPS hoặc tên miền
không có `www`; từng origin phải được cho phép chính xác. Không dùng wildcard,
không tắt CSRF hoặc tự lấy Origin của mọi request để tin cậy.

Overlay dev khai báo origin này cho frontend/backend. File
`k8s/overlays/dev/web-origins.json` dùng cho task cập nhật live và danh sách CORS
ảnh trong Terraform. ALB vẫn là public origin mặc định và tiếp tục dùng được.
Không đổi `.env` local hoặc khóa xác thực để xử lý lỗi này.

## Kiểm tra và cập nhật website đang chạy

Chủ dự án chạy tại gốc repo trên máy local, không dùng sudo:

```bash
python3 -m unittest discover -s scripts/tests -p 'test_web_origin_task.py' -v &&
python3 scripts/aws/run-dev-task.py web-origin
```

Task tự đồng bộ CORS bucket ảnh bằng Terraform, sau đó cập nhật
`MARKETPLACE_ADDITIONAL_ORIGINS` trong hai Deployment và chờ rollout.
Không thay image, secret, SQL hoặc dữ liệu DB. Không cần build Docker.

Chạy lệnh `status` được in ra cho đến Success, rồi kiểm tra:

```bash
python3 scripts/aws/check-auth-dev.py --origin http://www.ngocdien2312006.id.vn
```

Probe dùng cookie mới và payload không hợp lệ, không tạo tài khoản/gửi OTP.
HTTP 422 VALIDATION_ERROR cho các POST là kết quả mong đợi. Khi passed=true,
mở đúng URL HTTP có www, tải lại và bấm gửi mã mới. Nếu trình duyệt tự chuyển
sang HTTPS, cần cấu hình HTTPS/ACM và origin HTTPS trước; không coi đó là cùng
origin đã cấu hình ở đây.

## CORS upload ảnh

Source Terraform lấy danh sách domain dev từ web-origins.json. Các task
web-origin, frontend-image và deploy tự đồng bộ CORS trước khi gửi SSM. Nếu chỉ
cần sửa CORS hiện tại, chủ dự án chạy một lệnh tại gốc repo local:

```bash
python3 scripts/aws/sync-image-cors-dev.py --apply
```

Script tự kiểm tra targeted plan, chỉ cho phép thay CORS bucket ảnh và đọc lại
S3 để xác nhận. Nếu plan đụng tài nguyên khác thì dừng trước apply.

Không đổi DNS, public bucket access hoặc dữ liệu ảnh trong quy trình này. Nếu
DNS đang trỏ qua một proxy khác thay vì ALB, cần kiểm tra thêm hành vi cookie,
cache và header; source review chưa xác nhận đường DNS live. Xem
[IMAGE-CORS.md](IMAGE-CORS.md) để kiểm tra phạm vi plan và chạy test offline.
