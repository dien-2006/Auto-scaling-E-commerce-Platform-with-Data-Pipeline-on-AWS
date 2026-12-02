# Kiểm tra và triển khai bản sửa xác thực dev

Chạy tại gốc repo, bằng tài khoản AWS của chủ dự án. Các lệnh dưới đây do chủ dự án tự chạy.

Bản sửa frontend cho phép mở form đăng nhập mật khẩu mà không chờ API cấu hình OTP. Đăng ký và đặt lại mật khẩu vẫn phải xác định chính sách OTP. Lỗi timeout, dịch vụ và giới hạn tần suất được giữ đúng loại, với thông báo đã lọc nội dung máy chủ.

Đây là lỗi tìm thấy qua đọc code; chưa chứng minh toàn bộ nguyên nhân lỗi đăng nhập trên AWS. Kiểm tra dưới đây không xác minh mật khẩu thật hoặc khả năng gửi email SMTP.

## 1. Kiểm tra đường xác thực AWS hiện tại

```bash
python3 scripts/aws/check-auth-dev.py
```

Script chỉ đọc danh tính AWS và output Terraform, lấy cấu hình OTP/CSRF, rồi gửi ba payload cố tình không hợp lệ tới login/register/otp-request. Không gửi email hợp lệ, tạo tài khoản, đổi mật khẩu hoặc nhập SQL. Cookie/token chỉ ở bộ nhớ và không được in ra. Kết quả mong đợi là `passed: true`, với ba kiểm tra validation trả HTTP 422 / VALIDATION_ERROR. Nếu thất bại, giữ kết quả để xác định lỗi routing/CSRF/proxy trước khi kết luận lỗi đã được khắc phục.

## 2. Kiểm tra source local

Yêu cầu Node.js 24 và dependency frontend đã cài.

```bash
npm --prefix frontend test &&
npm --prefix frontend run lint &&
npm --prefix frontend run typecheck &&
python3 -m unittest discover -s scripts/tests -p 'test_auth_probe.py' -v
```

## 3. Build, push và cập nhật riêng frontend

Chỉ thực hiện sau khi kiểm tra source thành công. Docker Engine phải hoạt động.

```bash
export COCO_AUTH_TAG="dev-auth-$(date -u +%Y%m%d%H%M%S)"
bash scripts/aws/build-push-frontend-dev.sh "$COCO_AUTH_TAG" &&
python3 scripts/aws/run-dev-task.py frontend-image --tag "$COCO_AUTH_TAG"
```

Theo dõi bằng lệnh `status` và Command ID được script in ra; chỉ tiếp tục khi Success. Không dùng tag chỉ có frontend này với `prepare-dev-release.py`, vì script đó yêu cầu cả hai repository có cùng tag. Manifest application cũ có thể chứa tag frontend trước đó; khi triển khai đầy đủ lần sau cần render lại release từ source mới.

Không cần Terraform apply, thay secret hoặc nhập lại dữ liệu để áp dụng bản sửa frontend này.

## 4. Kiểm tra sau rollout

```bash
python3 scripts/aws/check-auth-dev.py
terraform -chdir=terraform/environments/dev output -raw alb_dns_name
```

Mở HTTP của ALB hiện tại, tải lại bằng Ctrl+F5. Thử đăng ký bằng email của bạn, nhận/xác minh OTP, rồi đăng nhập bằng mật khẩu. Không gửi mật khẩu, mã OTP hoặc cookie cho người khác. Nếu chưa thành công, ghi nguyên văn thông báo trên trang và kết quả diagnostic đã lọc bí mật; không tự tắt CSRF/OTP hoặc đặt lại DB.
