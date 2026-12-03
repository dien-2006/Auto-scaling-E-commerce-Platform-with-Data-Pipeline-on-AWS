# Xóa và dựng lại dev bằng một lệnh

Chỉ dành cho account `858525799322`, region `ap-southeast-1`, root Terraform
`terraform/environments/dev`, workspace `default`. Chạy từ WSL/local; không chạy
trong phiên EC2 sắp bị xóa. Các script này **chưa được chạy test hoặc xác minh
trên AWS trong lúc viết**. Chủ dự án tự chạy các bước dưới đây.

## Điều được phép xóa và tạo lại

Source dev hiện tạo thêm EC2 `ecommerce-dev-db-access` ngoài Kubernetes/ASG,
quản lý bằng Terraform. Xem [kết nối DB](DB-ACCESS.md) để bật SSH cho DBeaver hoặc
dùng SSM mặc định. Destroy chỉ chấp nhận máy này khi ID có trong Terraform state;
máy cũ tạo tay vẫn cần xử lý riêng, không được bỏ qua guard bằng cách đổi tên.

Chủ dự án đã chọn **destroy, không backup**, và cho phép tự nhập schema/demo vào
**RDS mới do script tạo**. Script không chỉnh sửa file `sql/`; không chạy DROP/
TRUNCATE để ép nhập vào DB đang có dữ liệu. RDS cũ, tất cả version ảnh/data lake,
image ECR và dữ liệu CSI monitoring được xóa. Đây không phải tạm dừng EC2.

Không xóa source local, Terraform state/config, `.env`, `data health/`, hoặc cấu
hình/mật khẩu Grafana/SMTP local. Những thứ này là đầu vào để dựng mới, không phải
backup dữ liệu DB. **Đừng xóa thư mục repo hoặc artifacts/deploy/dev sau destroy.**
Đơn hàng/tài khoản/ảnh phát sinh trên AWS không có trong nguồn demo local sẽ mất.

## Chuẩn bị một lần trước khi destroy

Cần AWS CLI có credential còn hạn, Terraform, Python 3 trên Linux/WSL, Docker
(bật daemon khi up), kubectl, Helm 3, uv, PostgreSQL client `psql`, Session Manager
plugin. Port local **15432 phải trống khi up**: đóng tunnel RDS đang chạy trước.
Quyền operator cần đủ các thao tác của Terraform, SSM, Secrets Manager và dọn
bucket version/ECR/Glue/Athena/CSI volume. Script không tự cấp quyền IAM mới.

Đầu vào cần có:

- `.env` có provider/email backend đã dùng với prepare-dev-release.py: Brevo API cần
  `MARKETPLACE_OTP_EMAIL_PROVIDER=brevo`, `MARKETPLACE_BREVO_API_KEY` và
  `MARKETPLACE_OTP_FROM_EMAIL`. OTP chỉ dùng Brevo API; SMTP monitoring là cấu hình riêng.
- Dev dùng schema SQL hiện hữu: `MARKETPLACE_LEGACY_SCHEMA=true`,
  `MARKETPLACE_CHECKOUT_OPTIONS_ENABLED=false`. Overlay và release renderer giữ
  hai biến này. Nếu checkout trả 503, xem [chẩn đoán schema](CHECKOUT-SCHEMA.md).
- `artifacts/deploy/dev/alertmanager.yaml` đã điền email/SMTP.
- `artifacts/deploy/dev/monitoring-secrets.json` khớp Alertmanager, có username/
  password Grafana và SMTP password. Nếu chưa có, chuẩn bị bằng script monitoring
  hiện có trước khi destroy; không gửi các file này lên chat/git.
- `sql/marketplace_schema.sql`, `sql/example_data.sql`, ảnh JPG trong
  `data health/ProductImages/` và `data health/logo/1.png`, `2.png`, `3.png`.

Chủ dự án chạy các kiểm tra offline (mock CLI/local code, không triển khai AWS):

```bash
python3 -m unittest discover -s scripts/tests -p 'test_dev_stack.py' -v
python3 -m unittest discover -s scripts/tests -p 'test_prepare_monitoring.py' -v
bash -n scripts/aws/dev-stack.sh scripts/db/init-rds-dev.sh
python3 -m py_compile scripts/aws/dev-stack.py scripts/aws/prepare-monitoring-dev.py etl/orchestration/complete_pipeline.py
```

Kiểm tra đầu vào, account và Docker, chưa ghi AWS hay chạy SQL:

```bash
bash scripts/aws/dev-stack.sh check
```

## Hiển thị tiến độ và các phần đã cài

`up` và `destroy` hiển thị thanh tiến trình theo **số bước hoàn tất**, tên bước
đang chạy, thời gian chờ và trạng thái SSM. Các lệnh kéo dài có thông báo chờ
mỗi 10 giây, kể cả khi output chứa JSON/Secret được giữ riêng. Log build Docker,
Terraform và ETL vẫn được in như trước. Thanh không ước lượng thời gian còn lại:
build hoặc tạo RDS có thể lâu hơn nhiều bước render cộng lại.

Ví dụ hình thức (không phải kết quả triển khai thật):

```text
[#########---------------] 8/21 bước (38%) | [OK] Triển khai frontend, backend, Redis và Metrics Server
[#########---------------] 8/21 bước (38%) | ... | đang chờ 00:01:20
```

Mở terminal local khác để xem checkpoint, không gọi AWS hoặc triển khai thêm:

```bash
bash scripts/aws/dev-stack.sh status
```

Lệnh liệt kê các bước `[OK]`, thời gian từng bước khi có, và bước đang chạy/lỗi/
bị ngắt. Bước render/build được ghi riêng với bước cài đặt; không đánh dấu đã
cài monitoring chỉ vì đã render manifest. Đây là tiến độ local được lưu lại,
**không thay cho kiểm tra sức khỏe live**. Nếu tiến trình bị kill hoặc máy tắt
đột ngột, checkpoint có thể còn ghi đang chạy dù tiến trình đã dừng.

File cũ chỉ có danh sách `done` vẫn đọc được; không cần xóa file tiến độ. Script
đang chạy không tự nạp mã hiển thị mới: để lần chạy hiện tại kết thúc, hoặc kiểm
tra trạng thái tác vụ đã gửi trước khi tiếp tục. Không chạy hai lệnh up/destroy
song song chỉ để xem giao diện mới.

## Lệnh xóa toàn bộ dev do repo quản lý, không backup

```bash
bash scripts/aws/dev-stack.sh destroy --delete-data
```

Lệnh này kiểm tra đầu vào dựng lại, lập/kiểm tra plan destroy, tắt/xóa trigger và
workflow ETL riêng của dev, từ chối xóa khi job đang chạy, đình chỉ ASG rồi dừng
EC2 để ngăn web/CA ghi thêm trong quá trình dọn dữ liệu. Sau đó xóa mọi object
version/delete marker/multipart upload của đúng hai bucket, xóa manifest ECR,
workgroup Athena và named query, parameter SSM của dev, rồi apply plan destroy mới.
Volume CSI được kiểm tra đúng cluster/namespace và xóa khi đã detach sau terminate.
Không force-detach volume. RDS dev hiện đặt `skip_final_snapshot=true`, không tạo
snapshot cuối. Terraform thông thường vẫn giữ `force_destroy=false` cho S3/ECR/
Athena; chỉ lệnh destroy có `--delete-data` này thực hiện dọn dữ liệu rõ ràng.

### Nếu destroy kẹt EIP/subnet/SG/OAC

`DependencyViolation` có thể do ENI của NAT Gateway/ALB còn hoạt động;
`OriginAccessControlInUse` là OAC vẫn được CloudFront tham chiếu. EIP còn gắn
vào NAT có thể báo AuthFailure khi cố disassociate riêng: không kết luận phải
cấp thêm quyền IAM hoặc xóa ENI thủ công chỉ từ thông báo này.

Đọc inventory thực tế dựa trên VPC gốc trong checkpoint (không init/apply, không
ghi AWS, không cần Docker Engine chạy):

```bash
bash scripts/aws/dev-stack.sh destroy-check
```

Sau khi kiểm tra đúng các tài nguyên dev, tiếp tục bằng lệnh destroy như trên.
Bước `network-cdn-cleanup` mới được chạy cả khi các bước cũ đã hoàn tất: kiểm tra
account, VPC, tên và tag dev; dừng nếu gặp tài nguyên khác scope. Nó xóa NAT, chờ
deleted; xóa ALB, chờ AWS thu hồi ENI; tắt CloudFront ảnh, giữ nguyên các trường
cấu hình khác, chờ disabled/Deployed rồi lấy ETag mới để xóa distribution.
Terraform sau đó tạo plan destroy **mới**, refresh tài nguyên đã mất và xóa phần
còn lại: EIP, OAC, subnet, SG. Không apply lại saved plan tạo trước bước cleanup.

Bước này tìm cả tài nguyên dev còn tồn tại trên AWS khi Terraform state đã bị
xóa một phần; không giả định chỉ thêm depends_on sẽ giải quyết mọi trường hợp.
Không xóa state, không remove ENI do AWS quản lý, không tự tắt deletion protection,
không thay IAM rộng hơn. Các lệnh read/validation bị từ chối quyền sẽ dừng, không
bị coi là tài nguyên đã biến mất. CloudFront/NAT vẫn có thể cần thời gian chờ.
Nếu còn lỗi, gửi đúng bước/API lỗi mới; không chạy up khi destroy chưa hoàn tất.

Không phải lệnh quét/xóa mọi tài nguyên trong account. Snapshot/backup thủ công
cũ, log group dùng chung hoặc tài nguyên tạo ngoài repo không tự bị xóa. Key KMS
do Terraform quản lý đi vào thời gian chờ xóa (cấu hình hiện tại 30 ngày). Không
cam kết hóa đơn lập tức bằng 0; kiểm tra tài nguyên còn lại trên console sau đó.

Nếu lỗi, **không xóa Terraform state hoặc file tiến độ**. Sửa nguyên nhân rồi chạy
lại cùng lệnh destroy; các bước hoàn tất được bỏ qua. Khi script đã bắt đầu dừng
compute, web sẽ offline kể cả khi bước dọn dữ liệu sau đó chưa xong. Phải hoàn tất
destroy trước up; không dùng up để khôi phục một lần destroy đang dở.

## Một lệnh dựng lại khi cần demo

```bash
bash scripts/aws/dev-stack.sh up
```

Chỉ chạy từ state trống, hoặc tiếp tục đúng generation mà lệnh up này đang dựng.
Không dùng để sửa/nâng cấp một stack đang chạy. Lệnh sẽ:

1. Terraform init/plan/apply toàn bộ dev; chỉ chấp nhận create/no-op, dừng nếu có
   update/delete/replace bất ngờ.
2. Chờ cloud-init control plane, ít nhất hai worker Ready ở hai AZ và CoreDNS.
3. Lấy mật khẩu RDS mới qua Secrets Manager, mở tunnel riêng qua worker dev đang
   healthy/InService trong ASG và SSM Online, nhập SQL nguồn trong
   một transaction có guard schema trống; không hỏi mật khẩu hoặc in credential.

   Tunnel RDS đi qua **worker**, vì SG RDS cho phép worker và Glue kết nối 5432;
   control plane không có rule đó. Các task kubectl/Helm vẫn gửi tới control plane.
   Script bỏ các PG* override cũ của shell, dùng password file tạm mode 600, và
   phân biệt lỗi authentication/database với lỗi tunnel đang chờ. Nếu đã timeout
   ở bước database trước đây, đóng tunnel cũ giữ port 15432 rồi chạy lại `up`;
   không cần apply Terraform, xóa checkpoint hoặc tạo lại cluster để đổi target.
4. Build/push cả hai image với tag mới, render lại ALB/CDN/RDS/Secret, tải lại ảnh
   local và triển khai web/metrics-server qua SSM, chờ từng command Success.
5. Render/cài CSI, Prometheus/Grafana/Alertmanager/dashboards với credential local,
   rồi cài Cluster Autoscaler. Không tự chạy demo worker-pressure hoặc k6 tải lớn.
6. Upload ETL scripts, chạy một batch extract/transform, publish Catalog và kiểm
   tra ba report Athena; sau thành công bật lịch 01:00 giờ Việt Nam (18:00 UTC).
7. Chạy k6 smoke rồi in URL web mới. ALB/CloudFront/EC2/RDS ID có thể đổi; các
   manifest/credential được render lại từ output mới, không dùng manifest cũ.

Lệnh up tạo tài nguyên có phí và chạy một batch Glue/Athena có phí. Một lệnh
không có nghĩa là xong ngay: giữ terminal/mạng và Docker hoạt động, dự trù hơn
một giờ; lần đầu có thể lâu hơn tùy AWS, build và ETL. Chưa có số đo thực tế.
Grafana vẫn private: mở lại hai phiên SSM/port-forward theo monitoring README;
script không mở Grafana ra Internet hoặc duy trì tunnel GUI sau khi kết thúc.

Tiến độ lưu riêng mode 600 trong `artifacts/deploy/dev/stack-lifecycle.json`.
Nếu terminal ngắt/timeout, chạy lại `up` để tiếp tục chờ đúng SSM command/ETL Run
ID. Nếu một SSM command đã Failed, đọc lỗi bằng get-command-invocation và sửa
nguyên nhân trước, rồi chủ dự án mới chạy:

```bash
bash scripts/aws/dev-stack.sh up --retry-failed
```

Khi bước `images` đã hoàn tất trong checkpoint, `up` tiếp tục monitoring/ETL mà
không kiểm tra Docker Engine lại ở đầu phiên. Docker vẫn cần nếu chưa build xong.
Bước k6 smoke cuối dùng k6 native nếu có; nếu dùng Docker fallback, nó kiểm tra
Engine với timeout 30 giây riêng. Nếu Engine lỗi ở bước cuối, sửa Docker hoặc
cài k6 native rồi tiếp tục `up`; không đánh dấu smoke thành công hay deploy lại
các phần đã hoàn tất. Lệnh `check` riêng vẫn kiểm tra Docker cho một lần dựng mới.

Flag này chỉ cho phép submit lại SSM task đã terminal Failed/TimedOut/Cancelled;
không bỏ qua task đang chạy. ETL dùng receipt riêng cho từng generation, tránh
nhầm Run ID của workflow cũ đã bị xóa. Retry không khôi phục dữ liệu đã destroy.

## Nguồn tải chart monitoring

Render local và cài monitoring trên EC2 dùng chart OCI chính thức
`oci://ghcr.io/prometheus-community/charts/kube-prometheus-stack`, ghim `93.7.0`.
Luồng này không tải index từ GitHub Pages, tránh điểm timeout từng gặp ở
`prometheus-community.github.io/helm-charts`. Helm tự tải chart OCI, không cần
Docker Engine. Vẫn cần kết nối tới GHCR và nơi lưu blob; đây không phải chế độ
offline hoặc bỏ kiểm tra TLS. Nếu OCI cũng lỗi, gửi stderr mới; không đổi chart
sang latest, tắt TLS hoặc bỏ qua bước cài monitoring.

Nguồn: [hướng dẫn chính thức của chart](https://github.com/prometheus-community/helm-charts/blob/main/charts/kube-prometheus-stack/README.md).

Tham chiếu hành vi RDS: [Deleting a DB instance](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_DeleteInstance.html).
