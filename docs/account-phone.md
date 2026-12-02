# Cập nhật số điện thoại và xử lý trùng đường dẫn shop

Số liên hệ được lưu vào cột `marketplace.users.phone` hiện có. Không thêm/sửa
bảng, cột, constraint hoặc SQL, không cập nhật dữ liệu cũ tự động. Người dùng
tự bấm Lưu số điện thoại tại `/tai-khoan` hoặc ngay trong form đăng ký shop.
Đây là số liên hệ, chưa xác minh SMS và không phải định danh đăng nhập/OTP.

`POST /api/v1/auth/phone` chỉ nhận `phone`: session + CSRF bắt buộc, kiểm trạng
thái tài khoản và khóa user trong transaction của WriteAccess. ID lấy từ phiên
đăng nhập; request chứa user_id, email, role hoặc password bị từ chối. Khoảng
trắng, ngoặc và gạch nối được chuẩn hóa, chỉ nhận 8–15 chữ số với dấu + đầu tùy
chọn. Lặp lại cùng số không cập nhật timestamp; lỗi ghi/commit rollback.
Không ghi số điện thoại vào audit hoặc log request body.

UI gọi CSRF, chỉ gửi một lần và kiểm tra response thuộc đúng user/số đã nhập.
Khi không xác nhận được kết quả, cần đọc lại tài khoản trước lần ghi tiếp theo.
Nút lưu SĐT là type=button, không submit form shop; Enter tại ô SĐT cũng không
gửi hồ sơ shop. Sau lưu, SessionProvider đọc lại hồ sơ để đồng bộ số tài khoản.
Trang tài khoản giữ editor khi refresh nền có tài khoản đã tải, tránh mất số
đang nhập theo chu kỳ refresh 60 giây. Editor tạm khóa khi đang kiểm tra phiên.

Shop slug vẫn duy nhất theo constraint DB. Khi SLUG_EXISTS, form tự mở và focus
ô Tùy chỉnh đường dẫn shop, hiện ví dụ, giữ nguyên những thông tin khác đã nhập.
Không tự thêm hậu tố hay âm thầm đổi URL. Người dùng có thể đổi slug, giữ tên
shop rồi gửi lại. Không cần SĐT để giải quyết lỗi slug.

## Chủ dự án tự kiểm tra tại gốc repo local

```bash
(cd backend && uv run --locked pytest tests/test_profile_phone.py -q)
(cd frontend && node --test tests/auth-notices.test.mjs tests/shopping.test.mjs tests/seller-shop.test.mjs)
(cd frontend && npm run typecheck)
MARKETPLACE_LEGACY_SCHEMA=true uv run --project backend --locked python tests/schema25/run.py --history-only
```

Test PostgreSQL chỉ dùng Docker test tạm, không RDS. Sau khi đạt, build/push hai
image với tag mới; rollout backend trước, chờ Success rồi rollout frontend cùng
tag, theo [hướng dẫn triển khai](business-history.md). Không terraform apply,
migration hoặc import lại SQL.

Nghiệm thu UI: nhập SĐT và lưu, tải lại trang tài khoản để xác nhận; trở lại đăng
ký shop, điền tên có slug trùng để kiểm tra ô sửa tự mở, chọn slug khác rồi gửi.
Không tự thử tạo shop hoặc gửi số thật vào AWS bằng test.
