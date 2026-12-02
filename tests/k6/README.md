# k6 qua cùng URL web

## Demo HTTP cho HPA/worker dev

`web-scaling.js` chỉ dùng GET `/`, `/health/live` và `/api/v1/products`, đi qua
ALB → Next → backend; catalog dùng transaction read-only trong backend. Không
đăng nhập, tạo user/order, gửi OTP hay thay đổi bảng/dữ liệu DB. Script smoke cũ
bên dưới giữ nguyên để kiểm tra CSRF/auth, không dùng làm bài tải thuần GET.

Từ gốc repo **trên local**, chủ dự án chạy:

```sh
bash -n scripts/aws/demo-k6-dev.sh
bash scripts/aws/demo-k6-dev.sh smoke
```

Chỉ tiếp tục khi preflight và smoke qua. Wrapper kiểm tra AWS account, lấy đúng
ALB dev từ Terraform output, dùng k6 local nếu đã cài hoặc Docker image đã ghim
digest của harness hiện hữu. Không cần cài k6 lên EC2/control plane. Docker daemon
phải hoạt động nếu dùng fallback; lần đầu có thể tải image.

Nếu pause demo trước đó còn chạy, dừng và chờ SSM command Success trước khi thử
HTTP, để không nhầm worker tăng do request tài nguyên giả lập với HPA:

```sh
python3 scripts/aws/run-dev-task.py scaling-demo-stop
```

Chỉ chạy lệnh stop nếu đã tạo scaling-demo; nếu chưa tạo thì bỏ qua. Đây không phải
lệnh dừng k6 và không thay replica ứng dụng.

Khi smoke PASS, chủ động tạo tải:

```sh
bash scripts/aws/demo-k6-dev.sh scale
```

Mặc định ramp 0→5 trong 30s, 5→20 trong 1m, lên 50 VUs trong 2m, giữ 10m, giảm về
0 trong 1m; thêm tối đa 30s cho iteration kết thúc. VU là người dùng ảo đồng thời,
không phải request/giây. Mỗi iteration gồm hai GET tuần tự và nghỉ 0,5s. Thời gian
thực tế/throughput phụ thuộc latency. Đây là k6 HTTP, không chạy JavaScript của
trình duyệt hoặc tự tải toàn bộ ảnh/S3/CSS như browser.

Sau khi xem kết quả/CPU, có thể chủ động đổi tải có giới hạn:

```sh
PEAK_VUS=100 HOLD_SECONDS=600 bash scripts/aws/demo-k6-dev.sh scale
```

Giới hạn 1–200 VUs, giữ 60–1200s. Không tự tăng tải hoặc thay HPA/ASG để ép ra kết
quả. Có phí request/ALB/RDS và EC2/EBS nếu ASG tăng worker. Ctrl+C dừng phát tải
k6; Pod/worker có thể vẫn cao cho đến khi hết stabilization hoặc còn workload khác.
Lệnh k6 thất bại không tự dừng/tắt EC2 hoặc deployment.

## Quan sát và nghiệm thu

### Demo tối đa 50 VUs, cùng lịch 15 phút

Profile `demo50` giữ nguyên các mốc của `demo15` và giảm một nửa số VUs tại
mỗi mốc. Chạy riêng từng demo, sau khi smoke PASS:

```sh
bash scripts/aws/demo-k6-dev.sh demo50
```

| Thời gian | VUs |
|---|---|
| 00:00–01:00 | 0 → 5 |
| 01:00–02:00 | 5 → 10 |
| 02:00–03:00 | 10 → 15 |
| 03:00–04:00 | 15 → 20 |
| 04:00–04:30 | 20 → 25 |
| 04:30–06:00 | Giữ 25 |
| 06:00–06:30 | 25 → 50 |
| 06:30–08:00 | Giữ 50 |
| **07:00** | **50; sự cố worker do chủ dự án thực hiện thủ công nếu muốn** |
| 08:00–10:00 | 50 → 0 |
| 10:00–15:00 | Giữ 0, quan sát phục hồi |

`demo50` bỏ qua PEAK_VUS/HOLD_SECONDS, không tự tạo sự cố hay thay cấu hình
HPA/ASG. Không chạy đồng thời với `demo15` vì tải của hai lượt sẽ cộng lại.

### Demo 100 người trong buổi trình bày 15 phút

Profile `demo15` dùng lịch cố định, không đổi HPA, giới hạn Pod, ASG hoặc dữ liệu.
Chủ dự án chạy từ máy local tại gốc repo, sau khi smoke PASS:

```sh
bash scripts/aws/demo-k6-dev.sh demo15
```

| Thời gian từ lúc phát tải | Người dùng ảo | Tình huống |
|---|---|---|
| 0:00–1:00 | 0 → 10 | Bắt đầu Flash Sale |
| 1:00–2:00 | 10 → 20 | Tăng tải |
| 2:00–3:00 | 20 → 30 | Tăng tải |
| 3:00–4:00 | 30 → 40 | Tăng tải |
| 4:00–4:30 | 40 → 50 | Cao điểm lần 1 |
| 4:30–6:00 | Giữ 50 | Quan sát HPA |
| 6:00–6:30 | 50 → 100 | Tăng tải đột biến |
| 6:30–8:00 | Giữ 100 | Duy trì cao điểm |
| **7:00** | **100** | **Chủ dự án tự gây sự cố một worker; k6 không thực hiện** |
| 8:00–10:00 | 100 → 0 | Giảm tải dần |
| 10:00–15:00 | Giữ 0 | Quan sát phục hồi và giảm tài nguyên |

Mốc 7:00 nằm trong thời gian giữ 100 VUs, không cộng thêm thời lượng. Script
không gọi lệnh dừng/xóa EC2, cordon/drain hoặc thay cấu hình Kubernetes. Nếu demo
sự cố, thực hiện thủ công ở terminal khác, theo đồng hồ elapsed của scenario k6.
Không dùng `UTC start` của wrapper làm mốc chính xác vì còn thời gian preflight/setup.

K6 có 10 stages tạo tải trong 10 phút, sau đó `teardown()` chờ quan sát 5 phút,
in tiến độ mỗi phút và không gửi thêm HTTP request. Không dùng stage cuối 0 VU
để chờ vì executor có thể kết thúc ngay khi không còn VU hoạt động.
Phần đầu output có thể ghi scenario dài 10 phút; toàn bộ lượt demo khoảng
15 phút cộng thời gian setup và kết thúc iteration. `teardownTimeout=5m30s`
cho phép hoàn tất khoảng chờ này. Nếu ngắt tiến trình hoặc dùng `--no-teardown`,
không bảo đảm có đủ 5 phút quan sát.
Thời gian được tính sau setup/preflight. `gracefulRampDown=0s` kết thúc iteration
của VU bị rút ngay, nên iteration có thể bị ngắt khi giảm tải.
Thời gian kéo Docker image và chuẩn bị tunnel không thuộc lịch trên; chuẩn bị
trước khi trình bày. `demo15` bỏ qua PEAK_VUS/HOLD_SECONDS để giữ đúng lịch;
dùng profile `scale` nếu muốn tùy chỉnh hai biến này.

Mở dashboard trước khi chạy, chọn Last 15 minutes; xem Throughput/P95/Error Rate,
CPU HPA và Số Pod sẵn sàng — Backend / Frontend. Khi k6 kết thúc vẫn để Grafana
theo dõi. HPA có stabilization scale-down 300s và giới hạn giảm 25% Pod mỗi 60s;
phần trăm được Kubernetes làm tròn theo số Pod nguyên nên không phải mỗi lượt
luôn giảm đúng 25%. Giới hạn này cần được áp dụng lên cluster trước khi demo.
Worker có thời gian riêng và có
thể chưa giảm trong 15 phút. 100 VUs không bảo đảm CPU vượt mục tiêu hoặc tạo Pod
Pending, nên không bảo đảm Pod/worker tăng. Không tạo workload worker-pressure
hoặc sửa tài nguyên để giả thành kết quả scaling của truy cập web.

Giữ tunnel Grafana đang mở; chọn Last 1 hour, refresh 30s. Dashboard
`Coco - Application`: request/s, p95, lỗi 5xx, CPU/memory và HPA desired/max.
Để xem replica thật trong Explore → Prometheus → Code → Range:

```promql
sum by (deployment) (kube_deployment_status_replicas_available{namespace="coco",deployment=~"coco-backend|coco-frontend"})
```

Tổng node Ready (bao gồm một control plane; 3→5 tổng node tương ứng 2→4 worker):

```promql
sum(kube_node_status_condition{condition="Ready",status="true"})
```

Hoặc mở phiên SSM control plane ở terminal khác và theo dõi:

```sh
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf -n coco get hpa -w
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf -n coco get pods -o wide -w
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf get nodes -w
```

Chạy từng lệnh watch ở terminal riêng, hoặc Ctrl+C chuyển lệnh; Ctrl+C watch không
dừng workload. Script in UTC start/finish để đối chiếu đúng khoảng trên Grafana.
Không dùng port-forward Grafana làm BASE_URL của k6.

Chỉ kết luận HPA khi CPU/request vượt mục tiêu và replicas tự tăng, sau tải tự giảm.
Chỉ kết luận worker scaling nếu Pod Pending vì thiếu tài nguyên khiến ASG tăng,
worker mới Ready và worker dư tự rút sau khi bỏ tải. Nếu 2 worker còn đủ chỗ thì
HPA có thể tăng Pod mà ASG vẫn giữ 2; đó là kết quả hợp lệ, không ép tăng node.
Theo dõi scale-down 10–20 phút hoặc lâu hơn khi còn PDB/protection/workload khác.

Ngưỡng demo: checks >99%, lỗi HTTP <5%, p95 <5s. Nếu fail/5xx nhiều, xem p95,
CPU/DB/pool/events; không coi test đạt chỉ vì Pod tăng. Đây không phải chứng nhận
capacity/SLO production. Chưa có lượt chạy AWS của bài demo mới được xác nhận;
harness k6 cô lập từng PASS bên dưới không chứng minh bài tải AWS hiện tại.

Tham khảo [k6 ramping-vus](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/ramping-vus/).

## Smoke CSRF/auth hiện hữu

Xem [schema25/CRUD/k6](../../docs/schema25-crud-k6.md) cho kiến trúc AWS, cấu hình origin, kết quả và giới hạn.

```powershell
k6 run -e BASE_URL=https://YOUR_STAGING_DOMAIN tests/k6/web-smoke.js
```

Mặc định1VU/5iterations,25checks; không đăng ký tài khoản, đặt hàng hoặc thay đổi tồn. PubliccatalogGET/cookie-CSRF loginvalidation/guestAdmin denial được kiểm. K6 quản lý cookies theoVU; APIprivate không có đường bypass. BASE_URL bắt buộc, root origin không chứacredential/path/query. PUBLIC_ORIGIN mặc định bằngBASE_URL; override chỉ khi testcontainer dùng host.docker.internal để gọi app có origin riêng được cấu hình rõ ràng.

Load tùy chọn: `-e TEST_ENV=staging -e VUS=5 -e ITERATIONS=50`, chỉ môi trường test được chỉ định; các giới hạn không phải chứng nhận capacity/AutoScaling. Không dùng chính sách này để tự chạy stress lên DB nghiệp vụ. Không cần sửa CORS để chạy k6HTTP.

Smoke cô lập trước đây đã chạyPASS bằng `E2E_SUITE=k6` trên tests/e2e/run.py, Dockerk6v2.4.0 digestpin, Nextproduction/FastAPI/PostgreSQL16SQL25bảng test riêng. Kết quả đó không chứng minh bài tải mới trên AWS hiện tại; chạy dev theo phần đầu tài liệu. LAN/localhost không phảiURLpublic theo sơ đồ. Các bài k6 không tự thay AWSresource/Terraform/firewall.
