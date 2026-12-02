# OTP email qua Brevo API

Ứng dụng chỉ gửi OTP qua Brevo HTTPS API. Cấu hình private nằm trong `.env`
ở gốc repo. Không dùng SMTP/SES cho OTP, không thêm bảng hoặc sửa SQL.
SMTP của Alertmanager là cấu hình monitoring riêng, vẫn được giữ nguyên.

## Cấu hình

Trong Brevo, xác minh địa chỉ người gửi và tạo API key tại SMTP & API → API Keys.
Điền vào `.env`, không gửi key qua chat hoặc commit lên Git:

```dotenv
MARKETPLACE_OTP_ENABLED=true
MARKETPLACE_OTP_EMAIL_PROVIDER=brevo
MARKETPLACE_BREVO_API_KEY=API_KEY_DAY_DU
MARKETPLACE_OTP_FROM_EMAIL=EMAIL_NGUOI_GUI_DA_XAC_MINH
```

Giữ nguyên JWT/proxy/OTP secret và cấu hình Redis hiện có. Xóa các biến
`MARKETPLACE_SMTP_*`, `MARKETPLACE_OTP_AWS_REGION`, `MARKETPLACE_OTP_SMS_PROVIDER`
cũ khỏi cấu hình backend private khi chuyển sang bản mới. Không xóa các trường
SMTP trong file Alertmanager.

## Chạy local

Compose chỉ dùng `docker-compose.yaml`, backend đọc `.env` gốc. Chạy thủ công:

```bash
docker compose up -d --wait otp-redis &&
docker compose build backend &&
docker compose up -d --no-deps --wait backend
```

Các lệnh không tạo bảng, seed hoặc xóa volume. DB local hiện có phải đang chạy
và tương thích. Không chạy `down -v` để chữa lỗi OTP.

Redis lưu mã, giới hạn gửi/thử và bằng chứng xác minh dùng chung giữa các pod.
Redis restart làm các mã đang chờ mất hiệu lực; người dùng cần yêu cầu mã mới.
Không mở Redis public. AWS dùng URL Redis nội bộ được overlay dev cung cấp.

## Triển khai AWS

Xem [lệnh kiểm tra, build và triển khai backend Brevo API](../scripts/aws/BREVO-API.md).
Lệnh chạy trên máy local, gửi task đến control plane qua SSM. Không cần sửa DB
hoặc dựng lại hạ tầng.

## Luồng và giới hạn

- Đăng ký: nhập email → gửi mã → nhập OTP, họ tên và mật khẩu → đăng ký → đăng nhập.
- Quên mật khẩu: gửi mã → xác minh → nhập mật khẩu mới. Reset không mở khóa tài khoản.
- OTP gồm 6 số, hết hạn sau 60 giây từ khi cấp. Bằng chứng xác minh có hạn 5 phút,
  chỉ dùng một lần, đúng mục đích. Mã/token không được ghi log hoặc lưu trong DB.
- Tối đa 5 lần nhập sai/mã, 5 yêu cầu/email/mục đích/giờ và 100 yêu cầu/peer IP/giờ.
  Người dùng gửi lại theo thời gian giao diện cho phép; không tự retry khi mất response.
- HTTP 201 và messageId chỉ chứng minh Brevo đã nhận thư; nếu chưa thấy email,
  kiểm tra Spam và Transactional email logs trong Brevo.
- Gửi chạy background, không có hàng đợi bền vững; process chết có thể chưa gửi thư.
  Không tắt OTP hoặc bỏ xác minh để vượt lỗi delivery.

## Chẩn đoán

`OTP_NOT_CONFIGURED`: thiếu provider/key/sender. `OTP_UNAVAILABLE`: Redis/DB lỗi.
`OTP_INVALID`: mã sai, hết hạn, chưa gửi thành công hoặc đã dùng.

Log backend có `otp_delivery_failed` với loại lỗi và HTTP status đã lọc; không
in recipient, key, OTP hoặc response của nhà cung cấp. 401/403 cần kiểm tra key/
quyền tài khoản, 400 cần kiểm tra sender, 429 là giới hạn gửi. Kiểm tra sau mỗi
thay đổi bằng mã mới; không dùng mã cũ đã hết hạn.

Tham khảo: https://developers.brevo.com/docs/send-a-transactional-email
