# Chẩn đoán tạo sản phẩm và cập nhật ảnh

Đã bổ sung [đồng bộ CORS tự động trước deployment](../scripts/aws/IMAGE-CORS.md).
Để sửa CORS hiện tại, chủ dự án chạy trên local:
`python3 scripts/aws/sync-image-cors-dev.py --apply`.

Chưa có HTTP response/log của lỗi live AWS nên không kết luận CORS, IAM, sequence
hay schema là nguyên nhân. Các test DB riêng không thay thế kiểm tra AWS.

Frontend hiện chỉ rõ bước lỗi: xin quyền upload, gửi file lên S3, xác nhận/liên
kết ảnh, cập nhật hoặc bỏ ảnh. Lỗi S3 phân biệt 403, HTTP khác và lỗi mạng/CORS;
không in XML, URL có chữ ký, policy hoặc token. Trạng thái 1/3–3/3 hiện khi upload.
Lỗi API có HTTP status và request ID an toàn để đối chiếu. Tạo sản phẩm cũng giữ
status/request ID khi API từ chối. Không tự retry request ghi.

Backend log `database_write_failed` tại WriteAccess có request_id, SQLSTATE,
constraint_name và loại lỗi. Không ghi SQL, params, mật khẩu, dữ liệu người dùng
hoặc exception text. Dùng mã lỗi để quyết định bước sửa, không tự sửa sequence,
GRANT, bảng hoặc dữ liệu để thử.

## Chủ dự án tự chạy tại gốc repo local

```bash
(cd backend && uv run --locked pytest tests/test_database_write_logging.py -q)
(cd frontend && node --test tests/product-images.test.mjs tests/seller-products.test.mjs)
(cd frontend && npm run typecheck)
MARKETPLACE_LEGACY_SCHEMA=true uv run --project backend --locked python tests/schema25/run.py --history-only
```

Nhóm history-only đã thêm test ảnh với MemoryS3 và test ký policy offline. Chỉ
PostgreSQL Docker test riêng; không upload S3 hoặc tạo sản phẩm trên RDS.

Để lấy bằng chứng từ bản AWS đang chạy, mở F12 Network và xem HTTP status + JSON
Response của request lỗi. Không chia sẻ Cookie, token, policy hay URL upload ký.
Các request ảnh lần lượt là `/images/upload-url`, POST trực tiếp S3, `/images`.

Kiểm tra CORS chỉ đọc trên local:

```bash
aws s3api get-bucket-cors \
  --bucket ecommerce-dev-product-images-858525799322-ap-southeast-1 \
  --region ap-southeast-1 --no-cli-pager
```

AllowedOrigins phải chứa chính xác origin trình duyệt (scheme + hostname + port).
HTTP/HTTPS, có www/không www là origin khác nhau. Không tắt private bucket hoặc
mở quyền công khai để sửa lỗi upload.

Log backend: chạy trong SSM control plane, không ở terminal local:

```bash
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf \
  -n coco logs deployment/coco-backend --all-pods=true --since=10m --tail=150
```

Sau khi test đạt, build/push hai image mới và deploy backend trước, frontend sau,
chờ từng task Success theo [hướng dẫn](business-history.md). Chưa có thao tác
AWS/DB/upload/test nào được agent chạy trong lượt sửa này.
