# Điều kiện mã giảm giá tại checkout hiện tại

Khi nhập hoặc chọn mã đã lưu trong ô giảm tiền hàng của checkout cũ
(`CHECKOUT_OPTIONS_ENABLED=false`), web gọi API đọc điều kiện sau debounce 400ms:

- Giá trị tiền hàng tối thiểu từ `coupons.min_order_amount`.
- Phạm vi toàn sàn hoặc một shop; tiền hàng shop khác không tính vào điều kiện.
- Giá trị tiền hàng được chọn/mua ngay thuộc phạm vi mã, tiền còn thiếu.
- Phần trăm giảm và hạn dùng.

Khối điều kiện hiện nhãn rõ ràng: Đủ điều kiện áp dụng (xanh), Chưa đủ điều kiện
áp dụng hoặc Chưa thể áp dụng mã (cam, kèm lý do). Nút Áp dụng bị khóa khi đang
kiểm tra, chưa đạt điều kiện hoặc không tải được kết quả. Đổi mã, đổi giỏ/nhóm
sản phẩm hoặc tải lại checkout yêu cầu kiểm tra mới; kết quả cũ không mở nút.
Khi tới hạn dùng, UI đổi sang thông báo hết hạn và khóa nút kể cả khi người dùng
giữ nguyên trang. Handler Áp dụng kiểm tra hạn một lần nữa trước khi gửi quote.

`POST /api/v1/coupons/conditions` dùng transaction READ ONLY, yêu cầu session
buyer và CSRF như quote. Không giữ chỗ hoặc dùng lượt mã, không tạo đơn và không
ghi DB. Mã hết hạn, bị tắt, hết lượt hoặc đã dùng trả lỗi thay vì hiển thị là
còn áp dụng. Mã shop có minimum 0 vẫn cần sản phẩm của shop đó trong đơn.

Frontend kiểm tra kiểu dữ liệu và tiền bằng số nguyên cent, hủy preview khi đổi
mã/ngữ cảnh để không hiển thị kết quả cũ. Preview không phải cam kết giữ mã;
quote và checkout tiếp tục kiểm tra lại giá trị, phạm vi và lượt dùng. Không đổi
schema hoặc SQL, không dùng localStorage làm nguồn điều kiện mã.

Phần checkout mở rộng nhiều mã/vận chuyển chưa bật giữ nguyên; API preview này
chỉ dành cho mã GOODS ở luồng hiện tại, không giả định điều kiện mã vận chuyển.

## Chủ dự án tự kiểm tra trên local tại gốc repo

```bash
(cd frontend && node --test tests/shopping.test.mjs)
(cd frontend && npm run typecheck)
MARKETPLACE_LEGACY_SCHEMA=true uv run --project backend --locked python tests/schema25/run.py --history-only
```

Runner DB dùng PostgreSQL Docker test riêng và bỏ migration mở rộng trong chế độ
legacy; không dùng RDS. Các test mới kiểm tra tiền còn thiếu, phạm vi shop, giỏ
đã chọn/mua ngay, mã không hợp lệ, session/CSRF và việc không sử dụng lượt mã.
Không có test mới nào đã được agent chạy thay chủ dự án.

Sau khi test đạt, build/push hai image với một tag mới bằng
`scripts/aws/build-push-dev.sh`. Deploy backend trước qua task `backend-image`,
chờ status Success rồi deploy frontend bằng task `frontend-image` cùng tag.
Xem cú pháp trong [hướng dẫn triển khai](business-history.md).
