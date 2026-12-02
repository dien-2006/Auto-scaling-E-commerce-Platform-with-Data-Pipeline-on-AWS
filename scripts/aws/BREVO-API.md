# Chuyển OTP dev sang Brevo HTTPS API

Tất cả lệnh dưới đây chạy tại gốc repo trên máy local, không chạy trong EC2.
Không cần sửa SQL, DB, frontend hoặc Terraform. Chủ dự án tự chạy lệnh; việc
gửi OTP thật chỉ xảy ra khi chủ dự án thao tác trên web sau triển khai.

## Cấu hình riêng tư

Trong Brevo, vào Settings → SMTP & API → API Keys và tạo API key cho COCO.
Đây là API key, khác SMTP key. Trong `.env`, thay/thêm đúng một dòng cho mỗi biến:

```ini
MARKETPLACE_OTP_EMAIL_PROVIDER=brevo
MARKETPLACE_BREVO_API_KEY=API_KEY_DAY_DU_CUA_BAN
MARKETPLACE_OTP_FROM_EMAIL=EMAIL_NGUOI_GUI_DA_XAC_MINH
```

Không đưa key vào Git, frontend, build argument, shell history hoặc chat.
Xóa các biến `MARKETPLACE_SMTP_*`, `MARKETPLACE_OTP_AWS_REGION` và
`MARKETPLACE_OTP_SMS_PROVIDER` cũ khỏi `.env`. Cấu hình Alertmanager
vẫn dùng SMTP riêng; thay đổi này chỉ chuyển email OTP của ứng dụng.

Adapter gọi endpoint cố định `https://api.brevo.com/v3/smtp/email`, dùng header
`api-key`, timeout 10 giây, không retry hoặc đi theo redirect. Chỉ coi là được Brevo
chấp nhận khi HTTP 201 và có messageId. Điều đó không bảo đảm email vào Inbox;
kiểm tra Transactional email logs trên Brevo nếu thư bị chặn/bounce.

Tham khảo: https://developers.brevo.com/docs/send-a-transactional-email

## Kiểm tra source (không gửi email)

```bash
(cd backend && uv run pytest tests/test_otp_delivery.py -q) &&
python3 -m unittest discover -s scripts/tests -p 'test_prepare_email.py' -v &&
python3 -m unittest discover -s scripts/tests -p 'test_prepare_release.py' -v &&
python3 -m unittest discover -s scripts/tests -p 'test_backend_email_task.py' -v
```

Các test này dùng giả lập transport/AWS; không gọi Brevo hoặc DB.

## Build và triển khai

Docker Engine cần hoạt động, AWS CLI có credential đúng account dev.

```bash
export COCO_BREVO_TAG="dev-brevo-$(date -u +%Y%m%d%H%M%S)"
bash scripts/aws/build-push-backend-dev.sh "$COCO_BREVO_TAG" &&
python3 scripts/aws/prepare-email-dev.py --store &&
python3 scripts/aws/run-dev-task.py backend-image --tag "$COCO_BREVO_TAG"
```

Script chuẩn bị đọc `.env`, lấy backend env hiện tại từ SSM, chỉ thay nhóm email
và ghi SecureString bằng KMS hiện tại. Không sinh lại JWT, proxy/OTP secret hoặc
đổi DB. Không in key/mật khẩu. Mặc định bỏ `--store` chỉ cập nhật file private
local từ backend-secret.env hiện có.

Task SSM cập nhật Kubernetes Secret rồi đổi image backend sang tag mới; không
áp lại manifest application cũ hoặc đổi frontend. Chạy lệnh `status` với Command
ID được in ra cho đến khi Success. Không dùng tag backend-only này với
`prepare-dev-release.py` vì release đầy đủ yêu cầu hai repository cùng tag.
Không restart image backend cũ với cấu hình provider mới; image cũ chưa hiểu `brevo`.

Khi dựng lại toàn bộ bằng dev-stack sau này, cấu hình provider/API key được đọc
từ `.env`; ConfigMap dev cũng chọn Brevo API.

## Xác minh

Mở website, bấm gửi mã mới và kiểm tra email/Spam. OTP vẫn hết hạn sau một phút.
Nếu chưa có thư, chạy trong phiên EC2 control plane:

```bash
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf -n coco \
  logs -l app=coco-backend --all-containers=true --since=10m --prefix=true --tail=100
```

Lỗi gửi có event `otp_delivery_failed` với loại lỗi và status đã lọc, không có
key, OTP hoặc địa chỉ nhận. HTTP 401/403 cần kiểm tra key/quyền và chính sách tài
khoản Brevo, 400 cần kiểm tra sender/request, 429 là giới hạn gửi. Không tự retry
gửi thư khi mất response; chủ dự án bấm gửi lại theo thời gian giao diện cho phép.
