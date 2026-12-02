# Đồng bộ CORS upload ảnh dev

Nguồn domain là `k8s/overlays/dev/web-origins.json`; Terraform ghép với localhost
và ALB dev. Sửa file local không tự đổi AWS. Các task chủ dự án chạy dưới đây
đã gọi bước đồng bộ trước khi gửi deployment:

- `python3 scripts/aws/run-dev-task.py frontend-image --tag TAG`
- `python3 scripts/aws/run-dev-task.py deploy`
- `python3 scripts/aws/run-dev-task.py web-origin`

Task `deploy` của `dev-stack up` cũng dùng bước này khi đến giai đoạn web.
Không chạy đồng bộ ở mỗi request upload. Backend-image không đổi domain/frontend
nên không gọi bước này. Khi đổi domain, dùng task web-origin để đồng bộ cả
frontend/backend origins và S3, không chỉ thay image.

## Sửa CORS hiện tại bằng một lệnh trên local

```bash
python3 scripts/aws/sync-image-cors-dev.py --apply
```

Không cần build Docker. Không tự chạy lệnh này thay chủ dự án. Nếu muốn xem
plan trước, bỏ `--apply`; plan preview tạm sẽ bị xóa, lần apply tạo plan mới.

Script kiểm tra account 858525799322, workspace default tại terraform/environments/dev,
tạo targeted plan cho đúng resource CORS của bucket ảnh. Chỉ chấp nhận create/update
CORS; từ chối xóa/replacement hoặc thay đổi managed resource khác, kể cả RDS/EC2.
Không dùng trực tiếp put-bucket-cors để tránh lệch Terraform state. Đọc lại CORS
từ S3 sau apply/no-op để xác nhận origins/methods/headers. Terraform cần được init
sẵn và credentials của chủ dự án cần quyền plan/apply CORS. Nếu đồng bộ lỗi, task
deploy dừng trước khi gửi SSM, không tự bỏ qua kiểm tra hoặc rollback bước đã áp dụng.

Plan file được giữ trong thư mục tạm private rồi dọn. JSON plan được đọc trong
memory, không in hoặc lưu ra Git. Không đổi private/public access, bucket policy,
IAM, object, prefix, bảng hoặc dữ liệu DB. Cấu trúc ProductImages/ nhập sẵn và
uploads/, product-images/ do web tạo giữ nguyên.

Chỉ khai báo origin thật, không wildcard và không path/trailing slash:

```json
["http://www.ngocdien2312006.id.vn"]
```

HTTPS, không www hoặc port khác là origin khác; khi dùng chúng phải khai báo rõ
và chạy task web-origin. Không tự đoán domain từ request của người truy cập.

## Test offline để chủ dự án chạy

```bash
python3 -m unittest discover -s scripts/tests -p 'test_sync_image_cors.py' -v
python3 -m unittest discover -s scripts/tests -p 'test_web_origin_task.py' -v
python3 -m unittest discover -s scripts/tests -p 'test_frontend_metrics_task.py' -v
```

Các test mock toàn bộ AWS/Terraform/deploy; không tạo tài nguyên hoặc upload ảnh.
Đồng bộ CORS chỉ xử lý chặn trình duyệt tại bước upload. Nếu lỗi nằm ở cấp quyền
upload hoặc xác nhận ảnh/DB, tiếp tục xem HTTP status và request ID theo
[runbook chẩn đoán ảnh](../../docs/seller-image-diagnostics.md).
