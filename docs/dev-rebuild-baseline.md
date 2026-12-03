# Cấu hình dev dùng cho lần dựng lại

Đối chiếu ngày 02/12/2026 bằng đọc source, EC2 Auto Scaling/RDS API và lệnh
kubectl chỉ đọc qua SSM. Không apply Terraform, restart, thay HPA live, chạy SQL
hoặc tắt hệ thống trong lần đối chiếu này. Đây không phải kiểm tra drift toàn bộ
Terraform hay nghiệm thu lại tất cả chức năng web.

## Cấu hình lưu trong source

| Thành phần | Giá trị dựng mới |
| --- | --- |
| HPA backend | min 2, max 16, CPU 60% request |
| HPA frontend | min 2, max 8, CPU 60% request |
| HPA scale-down | stabilization 300s; tối đa 25% mỗi 60s |
| Backend mỗi Pod | request 300m/384Mi; limit 1 CPU/768Mi |
| Frontend mỗi Pod | request 100m/128Mi; limit 500m/512Mi |
| Worker ASG | min 2, desired ban đầu 2, max 4; t3.medium, AZ 1a/1b |
| Cluster Autoscaler | 2–4 worker; delay-after-add 10m, unneeded 10m, unready 20m; giảm song song tối đa 1 node |
| Cảnh báo thiếu worker | cùng giá trị min 2 với ASG, qua local.worker_min_size |
| RDS | Multi-AZ DB instance, primary 1a + standby 1b theo lần đọc live; db.t4g.small; retention 1 ngày |
| kube-state-metrics | chạy trên control plane dev; prod không kế thừa vị trí này |
| Frontend metrics | COCO_FRONTEND_METRICS_LISTEN_PORT=9091 |
| k6 demo50/demo15 | 10 phút tạo tải + teardown quan sát 5 phút; sự cố worker do chủ dự án thực hiện thủ công |

Live tại lần đọc vẫn dùng HPA CPU **10%**, ASG desired **3**. Hai giá trị này
không được chép thành mặc định dựng lại. Source HPA đã là **60%**; lần dựng mới
bắt đầu 2 worker. Trên cluster còn hoạt động, autoscaler có thể giữ trên min do
requests, PDB, volume và bảo vệ node/Pod; min không phải lệnh ép về 2 worker.

Nguồn chính: `k8s/base/*/deployment.yaml`, `k8s/base/*/hpa.yaml`,
`k8s/autoscaling/cluster-autoscaler-dev.yaml`, `terraform/environments/dev/`,
`k8s/monitoring/values-dev.yaml`, dashboard JSON và `tests/k6/web-scaling.js`.

## Các thay đổi ứng dụng đã có trong working tree

- OTP qua Brevo API; SMTP còn dùng riêng cho Alertmanager.
- Origin tên miền dùng chung cho web và CORS upload S3; ALB/CloudFront lấy từ
  Terraform output mới khi render, không đóng cứng IP EC2 cũ.
- Cập nhật số điện thoại tài khoản, hiển thị điều kiện coupon và chẩn đoán upload ảnh.
- Ghi audit/history vào bảng hiện hữu; xử lý xóa vĩnh viễn sản phẩm chưa có giao dịch;
  giữ chặn xóa khi có liên kết giao dịch; không sửa SQL/schema.
- Khôi phục yêu cầu mua ngay chưa rõ kết quả, giữ khóa chống tạo đơn trùng.
- Dashboard throughput/P95/5xx, Pod/HPA/worker và trạng thái nguồn metrics.
- Lifecycle dựng/xóa có checkpoint, timeout và tiến độ; sửa bước render monitoring.

Các file này đang có thay đổi chưa commit và có file mới chưa được Git theo dõi.
`git diff --stat` không liệt kê file untracked; xem cả `git status --short`.
Không suy ra rằng mọi sửa đổi local đã được deploy: image live lúc đối chiếu là
`dev-product-delete-20261130191608`. Lần dựng mới build source hiện tại với tag mới.

## Trước khi xóa và dựng lại

Giữ repo, `.env`, SQL/ảnh demo local, Terraform state/config và các đầu vào riêng
trong `artifacts/deploy/dev/` (Alertmanager, mật khẩu Grafana/SMTP). Không commit
Secret hoặc toàn bộ thư mục artifacts. Dữ liệu phát sinh trên AWS không tự được
chép ngược vào source; destroy không backup sẽ làm mất chúng.

`dev-stack.sh up` của một thế hệ đã ready không tự triển khai lại code mới.
Sau khi destroy hoàn tất, thế hệ mới build image, render lại manifest từ source,
khôi phục cấu hình backend qua SSM và dùng values/dashboard monitoring trong repo.
Không sửa trực tiếp manifest được sinh trong artifacts để lưu cấu hình lâu dài.

Lệnh dưới đây do chủ dự án tự chạy ở gốc repo local; không chạy song song:

```bash
bash scripts/aws/dev-stack.sh check
# Chỉ chạy khi quyết định xóa dữ liệu AWS, không backup:
bash scripts/aws/dev-stack.sh destroy --delete-data
# Vào ngày cần dựng mới:
bash scripts/aws/dev-stack.sh up
```

Source hiện đã bổ sung EC2 db-access do Terraform quản lý, xem
[DB-ACCESS.md](../scripts/aws/DB-ACCESS.md). SSH key hoặc rule tạo tay trên Console
không mặc nhiên được import; máy db-access cũ tạo tay cũng không tự thành máy được
quản lý. Chưa tự import hoặc xóa chúng. DNS tên miền bên ngoài AWS vẫn cần trỏ
tới ALB mới sau khi dựng lại.

Kiểm tra gần nhất từ log chủ dự án: 226 test PostgreSQL đã pass trước lần sửa
k6 cuối; demo tải gần nhất chưa đạt checks/P95/error-rate. Không coi đồng bộ
cấu hình hoặc dựng lại là đã chữa lỗi hiệu năng/chuyển luồng khi worker sập.

## Kết quả kiểm tra khả năng dựng lại

**Không tái tạo nguyên trạng mọi dữ liệu và định danh hiện tại.** Luồng `up`
đã gọi đủ các bước Terraform, bootstrap cluster, import SQL demo vào RDS mới,
build/push, render web/SSM, upload ảnh nguồn, Metrics Server, CSI, monitoring,
Cluster Autoscaler, ETL batch đầu tiên và lịch 01:00 giờ Việt Nam, rồi k6 smoke.
Đây là xác nhận thứ tự trong source, không phải chạy thử destroy/up mới.

### Điểm chặn đã xác nhận trên AWS

EC2 tạo tay `ecommerce-dev-db-access` (`i-0258898fd8e66d7b2`) vẫn **running**
trong VPC dev tại lần đọc 02/12/2026. Bản cũ của `freeze_compute()` chỉ chấp nhận
worker/control-plane. Bản mới thêm db-access khi đúng ID trong Terraform state;
máy tạo tay chưa import vẫn bị từ chối. Một số bước destroy như dừng
ETL có thể đã diễn ra trước lúc từ chối. Không chạy destroy với giả định bastion
sẽ tự được xóa hoặc dựng lại; phải xử lý tài nguyên tạo tay trước. Không bỏ guard
hay tự xóa bastion trong lần kiểm tra này. Dừng bastion đơn thuần vẫn để ENI và
phụ thuộc subnet/VPC; cần xem cả security group/rule và volume tạo tay.

### Những phần khác với phiên hiện tại

- DB mới chỉ có schema/data từ hai file SQL nguồn. Tài khoản, đơn hàng, shop,
  sản phẩm và history phát sinh sau đó không có trong SQL sẽ không trở lại.
- Upload nguồn chỉ lấy `ProductImages/**/*.jpg` và `logo/1.png` đến `3.png`.
  Ảnh seller upload trên S3 không có ở nguồn local không được phục hồi.
- Prometheus/Grafana dùng volume mới: mất metric cũ, annotation demo và thay đổi
  dashboard chỉ lưu trên giao diện. Dashboard provision từ JSON vẫn được tạo lại.
- EC2 ID/IP, RDS endpoint/password, ALB DNS và CloudFront có thể đổi. Renderer
  dùng output mới cho web/ETL; DNS tên miền ngoài AWS và cấu hình DBeaver/tunnel
  vẫn phải cập nhật. Không sao chép endpoint cũ vào manifest mới.
- ASG desired bắt đầu 2 thay vì 3 hiện tại; HPA CPU 60% thay vì 10% thử nghiệm.
  Vị trí Pod và diễn biến scale không nhất thiết giống lần demo trước.
- Chọn AMI Ubuntu `most_recent=true`, apt cài patch Kubernetes mới trong minor
  1.34, containerd từ repo và base Docker dùng tag Python/Node có thể thay đổi.
  Các lockfile dependency có mặt nhưng chưa khóa toàn bộ OS/image theo digest;
  không phải bản dựng giống từng byte.
- SMTP/Brevo, AWS credentials/quota, Docker và khả năng tải OCI/apt vẫn là phụ
  thuộc bên ngoài. Preflight chỉ kiểm tra cấu hình, không xác nhận gửi mail thành công.

Các đầu vào được kiểm tra tồn tại, không in nội dung: `.env`, hai SQL nguồn,
ba logo, `backend/uv.lock`, `frontend/package-lock.json`, Terraform provider
lockfile, `alertmanager.yaml`, `monitoring-secrets.json`. Chưa chạy preflight,
test, build, Terraform plan hoặc một vòng dựng/xóa để xác nhận thực thi.
