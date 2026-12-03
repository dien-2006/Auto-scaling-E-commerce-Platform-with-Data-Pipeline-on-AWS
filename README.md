# COCO — E-commerce Platform with Data Pipeline on AWS

COCO là dự án thương mại điện tử kết hợp phân tích dữ liệu trên AWS. Frontend
Next.js và backend FastAPI phục vụ nghiệp vụ mua bán; pipeline PostgreSQL →
AWS Glue → S3 Data Lake → Athena phục vụ báo cáo.

Hạ tầng được khai báo bằng Terraform. Ứng dụng chạy trên **Kubernetes kubeadm tự
quản lý trên EC2**, có HPA, Cluster Autoscaler và Prometheus/Grafana. Đây là môi
trường **dev/demo**, không phải EKS hay production đã được nghiệm thu.

**Các lệnh chạy từ gốc repo trên máy local/WSL**, trừ khối ghi rõ **trong EC2**.
Sửa source chưa đồng nghĩa cấu hình đã được triển khai lên AWS.

## Nội dung

1. [Chức năng và kiến trúc](#1-chức-năng-và-kiến-trúc)
2. [Cấu hình dev](#2-cấu-hình-dev)
3. [Cấu trúc repo](#3-cấu-trúc-repo)
4. [Chuẩn bị môi trường](#4-chuẩn-bị-môi-trường)
5. [Chạy local](#5-chạy-local)
6. [Dựng và cập nhật AWS](#6-dựng-và-cập-nhật-aws)
7. [Kubernetes, Grafana và DBeaver](#7-kubernetes-grafana-và-dbeaver)
8. [Demo autoscaling bằng k6](#8-demo-autoscaling-bằng-k6)
9. [Pipeline ETL](#9-pipeline-etl)
10. [Kiểm tra và xử lý lỗi](#10-kiểm-tra-và-xử-lý-lỗi)
11. [Xóa và dựng lại hệ thống](#11-xóa-và-dựng-lại-hệ-thống)

## 1. Chức năng và kiến trúc

| Nhóm | Chức năng trong source |
| --- | --- |
| Người mua | Đăng ký/đăng nhập, OTP email, catalog, giỏ hàng nhiều shop, địa chỉ, coupon, checkout COD, theo dõi/hủy đơn theo điều kiện |
| Người bán | Đăng ký shop, quản lý sản phẩm, ảnh, tồn kho và đơn bán |
| Quản trị | Quản lý người dùng, danh mục, sản phẩm và phê duyệt shop |
| Lịch sử | Audit và lịch sử nghiệp vụ ghi vào các bảng hiện hữu |
| Phân tích | Extract/transform dữ liệu, Glue Catalog và báo cáo Athena |

OTP dùng **Brevo HTTPS API**; Alertmanager dùng **SMTP riêng**. Checkout COD
không phải cổng thanh toán online. Các nút đăng nhập mạng xã hội chưa phải tích
hợp OAuth hoàn chỉnh.

```mermaid
flowchart LR
    Client[Trình duyệt / k6] --> ALB[Application Load Balancer]
    ALB --> FE[Next.js / BFF]
    FE --> BE[FastAPI]
    BE --> RDS[(RDS PostgreSQL Multi-AZ)]
    BE --> Redis[Redis OTP]
    BE --> Brevo[Brevo API]
    BE -->|Cấp quyền upload| Client
    Client -->|Upload có chữ ký| Images[(S3 ảnh private)]
    Client --> CDN[CloudFront / OAC]
    CDN --> Images
    DBeaver[DBeaver] --> Access[EC2 db-access / SSH hoặc SSM]
    Access --> RDS
    RDS --> Extract[Glue Extract]
    Extract --> Lake[(S3 Data Lake)]
    Lake --> Transform[Glue Transform]
    Transform --> Lake
    Lake --> Athena[Athena / Glue Catalog]
    Prometheus[Prometheus] --> FE
    Prometheus --> BE
    Prometheus --> Nodes[Node / Kubernetes metrics]
    Grafana[Grafana] --> Prometheus
    Prometheus --> Alertmanager[Alertmanager / SMTP]
```

Terraform quản lý network, IAM, EC2/ASG, ALB, RDS, S3, CloudFront, ECR, Glue và
CloudWatch. Bootstrap dựng Kubernetes/Flannel; các script triển khai web,
Metrics Server, CSI, monitoring và autoscaler qua SSM.

## 2. Cấu hình dev

| Thành phần | Mặc định trong source |
| --- | --- |
| AWS | Account `858525799322`, region `ap-southeast-1` — Singapore |
| Network | Hai public subnet, hai private subnet ở AZ `1a`/`1b`, một NAT Gateway |
| Kubernetes | Minor 1.34; một control plane `t3.medium` |
| Worker ASG | `t3.medium`, min **2**, desired ban đầu **2**, max **4** |
| Truy cập DB | Một EC2 `t3.micro`, Amazon Linux 2023, ngoài cluster/ASG |
| Frontend HPA | **2–8 Pod**, CPU mục tiêu **60% request** |
| Backend HPA | **2–16 Pod**, CPU mục tiêu **60% request** |
| RDS | PostgreSQL `db.t4g.small`, **Multi-AZ DB instance**, database `coco_marketplace` |
| Ảnh | S3 private; CloudFront/OAC đọc các prefix được cho phép |
| Monitoring | Prometheus, Grafana, Alertmanager, node-exporter, kube-state-metrics, blackbox exporter |
| Storage monitoring | EBS CSI, StorageClass `coco-monitoring-gp3` |
| ETL | Glue 5.0, S3 Data Lake, Glue Catalog, Athena; lịch **01:00 giờ Việt Nam** |

Ban đầu có **3 node Kubernetes = 1 control plane + 2 worker**. Cộng máy truy cập
DB là **4 EC2**; db-access không xuất hiện trong `kubectl get nodes`.
RDS Multi-AZ instance có primary và standby dùng chung endpoint; standby không
phục vụ truy vấn đọc riêng và không phải Multi-AZ DB cluster.

| Container | CPU request / limit | RAM request / limit |
| --- | --- | --- |
| Backend | `300m` / `1` | `384Mi` / `768Mi` |
| Frontend | `100m` / `500m` | `128Mi` / `512Mi` |

HPA tính CPU trung bình của Pod theo **CPU request**, không theo CPU worker.
Scale-down có cửa sổ ổn định **300s**, giới hạn **25% mỗi 60s**. Mức CPU 10% từng
thử nghiệm không phải mặc định dựng lại.

Cluster Autoscaler tăng worker khi cần thêm chỗ xếp Pod; ASG thực hiện thay đổi
số máy EC2. Cấu hình chờ sau khi thêm node **10 phút**, node không cần thiết
**10 phút**, node không Ready **20 phút**; giảm song song tối đa một node.
**Min 2 không ép cluster luôn về 2**: PDB, PVC, requests và annotation bảo vệ có
thể ngăn scale-down. Pod tăng cũng không bắt buộc worker tăng.

| Cần chỉnh | File nguồn |
| --- | --- |
| CPU/RAM Pod | `k8s/base/backend/deployment.yaml`, `k8s/base/frontend/deployment.yaml` |
| Số Pod/ngưỡng CPU | `k8s/base/backend/hpa.yaml`, `k8s/base/frontend/hpa.yaml` |
| Worker ASG | `terraform/environments/dev/main.tf`, `locals.tf` |
| Autoscaler | `k8s/autoscaling/cluster-autoscaler-dev.yaml` |
| Máy truy cập DB | `terraform/environments/dev/db-access.tf`, các biến `db_access_*` |

Dev có một control plane, Redis OTP và monitoring đơn lẻ, **chưa HA toàn hệ
thống**. kube-state-metrics đặt trên control plane để quan sát demo lỗi worker.
Redis không lưu bền OTP. Một số node/Pod được bảo vệ để tránh mất workload/state.

## 3. Cấu trúc repo

| Đường dẫn | Nội dung |
| --- | --- |
| [`frontend/`](frontend/) | Next.js, giao diện, BFF/API proxy và metrics |
| [`backend/`](backend/) | FastAPI, xác thực, nghiệp vụ, storage và metrics |
| [`sql/`](sql/README.md) | Schema `marketplace` và dữ liệu demo nguồn |
| [`data health/`](<data health/>) | Ảnh nguồn `ProductImages/` và `logo/` |
| [`terraform/`](terraform/README.md) | Modules và environments dev/prod |
| [`k8s/`](k8s/README.md) | Base, overlays, monitoring, CSI và autoscaling |
| [`etl/`](etl/README.md) | Extract, transform, orchestration và báo cáo |
| [`scripts/`](scripts/README.md) | Build/push, deployment và lifecycle |
| [`tests/`](tests/) | k6, kiểm thử schema, E2E và bảo mật |
| [`docs/`](docs/) | Tài liệu API, nghiệp vụ và vận hành |
| `artifacts/deploy/dev/` | Manifest render, cấu hình riêng và checkpoint; đã gitignore |

Luồng AWS chính là Terraform + Kubernetes + `scripts/aws/`. Profile Compose EC2
và các thử nghiệm trong `infra/`, `etl/glue_test/` không thay thế luồng này.

## 4. Chuẩn bị môi trường

- Local: Docker Engine/Desktop và Docker Compose.
- Source: Node.js **24**, npm, Python **3.13** cho backend, `uv`.
- AWS: Bash/Python 3 trên Linux/WSL, AWS CLI có credentials, Terraform **>=1.7**
  cho mock-provider tests, `kubectl`, Helm **3**, `psql`, Session Manager plugin.
- k6 native hoặc Docker đang hoạt động để dùng fallback.

Trên WSL, bật Docker Desktop integration đúng distro; `docker info` phải trả
được phần **Server**, không chỉ Client.

Chỉ tạo `.env` khi chưa có:

```bash
if [ ! -f .env ]; then cp .env.example .env; fi
```

Điền theo [env/Docker](docs/docker-release.md) và [Brevo API](scripts/aws/BREVO-API.md).
File mẫu chưa đủ cho mọi chức năng: cần khóa JWT/proxy/OTP, sender đã xác minh,
Brevo API key và storage phù hợp. Với schema hiện tại, giữ
`MARKETPLACE_LEGACY_SCHEMA=true`, `MARKETPLACE_CHECKOUT_OPTIONS_ENABLED=false`.
Không đưa `.env`, `.pem`, Secret, state hoặc plan Terraform lên Git.

Muốn DBeaver SSH, cấu hình trước trong `terraform/environments/dev/terraform.tfvars`:

```hcl
db_access_key_name  = "ecommerce-dev-db-access"
db_access_ssh_cidrs = ["YOUR_PUBLIC_IP/32"]
```

Thay IP bằng IP public thật; key pair phải tồn tại ở Singapore, bạn giữ file
`.pem` tương ứng. Mặc định SSH đóng và dùng SSM. Xem [DB access](scripts/aws/DB-ACCESS.md).

## 5. Chạy local

Repo dùng chung **`docker-compose.yaml`**: PostgreSQL, Redis OTP, backend và
frontend. Profile `ec2` bổ sung nginx cho cách chạy Compose riêng trên EC2.

**Bước 1 — Database và Redis:**

```bash
docker compose up -d --wait postgres otp-redis
```

**Bước 2 — Chỉ với DB local mới:** review rồi tự nhập schema/data:

```bash
docker compose exec -T postgres sh -c \
  'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' \
  < sql/marketplace_schema.sql

docker compose exec -T postgres sh -c \
  'exec psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' \
  < sql/example_data.sql
```

Bỏ qua bước nhập nếu DB đã có dữ liệu. SQL nguồn không phải migration chạy lại
tùy ý. Compose không mount `database/init`; backend không tự tạo bảng/migrate/
seed. Local mặc định dùng `marketplace_db`; RDS dùng `coco_marketplace`.

**Bước 3 — Build và chạy web:**

```bash
docker compose build backend frontend
docker compose up -d --wait --wait-timeout 180 backend frontend
docker compose ps
```

- Web: **http://localhost:3001**.
- Backend: **http://localhost:8000**; `/docs` khi chế độ ứng dụng cho phép.
- `/health/live`: process sống; `/health/ready`: sẵn sàng, kiểm tra DB/schema/OTP store theo cấu hình.

Dừng local và giữ dữ liệu PostgreSQL:

```bash
docker compose down
```

Không thêm `-v` nếu muốn giữ volume database.

## 6. Dựng và cập nhật AWS

### Dựng mới hoặc dựng sau destroy

Luồng một lệnh cần SQL/ảnh local, `.env`, cấu hình Alertmanager và
`monitoring-secrets.json` khớp nhau trong `artifacts/deploy/dev/`. Chuẩn bị đầu
vào theo [DEV-STACK.md](scripts/aws/DEV-STACK.md) và [monitoring](k8s/monitoring/README.md), rồi chạy:

```bash
bash scripts/aws/dev-stack.sh check
bash scripts/aws/dev-stack.sh up
```

`check` kiểm tra đầu vào/account/Docker, không tạo hạ tầng. `up` tạo Terraform,
chờ cluster, nhập schema/demo vào **RDS mới**, build/push ECR, render cấu hình,
upload ảnh và triển khai web/Redis/Metrics Server/CSI/monitoring/autoscaler.
Sau đó chạy batch ETL đầu tiên, bật lịch và kiểm tra HTTP smoke.

`up` dựng stack trống hoặc tiếp tục thế hệ đang dựng; không cập nhật code của
stack đã ready. Khi lỗi, xem bước dừng/SSM Command ID, sửa nguyên nhân rồi tiếp
tục theo runbook. Không chạy hai phiên `up`/`destroy` song song.

Xem checkpoint từ terminal local khác:

```bash
bash scripts/aws/dev-stack.sh status
```

Tiến độ tính theo bước, không phải thời gian còn lại hay kiểm tra sức khỏe live.
Nếu triển khai từng bước, xem [Terraform dev](terraform/environments/dev/README.md),
[web dev](k8s/overlays/dev/README.md), [monitoring](k8s/monitoring/README.md),
[autoscaling](k8s/autoscaling/README.md) và [ETL](etl/README.md).

### Cập nhật ứng dụng trên stack đang chạy

```bash
export COCO_IMAGE_TAG="dev-$(date -u +%Y%m%d%H%M%S)"
bash scripts/aws/build-push-dev.sh "$COCO_IMAGE_TAG"
python3 scripts/aws/prepare-dev-release.py --tag "$COCO_IMAGE_TAG"

COCO_DEPLOY_KEY="$(terraform -chdir=terraform/environments/dev output -raw deployment_secret_kms_key_arn)"
aws ssm put-parameter \
  --region ap-southeast-1 \
  --name /ecommerce/dev/application/backend-env \
  --type SecureString --tier Standard \
  --key-id "$COCO_DEPLOY_KEY" \
  --value file://artifacts/deploy/dev/backend-secret.env \
  --overwrite --query Version --output text --no-cli-pager

python3 scripts/aws/run-dev-task.py deploy
```

Kiểm tra Command ID được trả về:

```bash
python3 scripts/aws/run-dev-task.py status COMMAND_ID
```

Chờ **Success** rồi kiểm tra web. Dùng tag mới, render theo output hiện tại;
không deploy manifest cũ sau destroy. Sửa resource/HPA/YAML không cần build lại
image, nhưng phải áp dụng manifest mới theo runbook.

### Ảnh và tên miền

```bash
bash scripts/aws/upload-catalog-images.sh --dry-run
# Chỉ upload sau khi đã kiểm tra đúng bucket/key:
bash scripts/aws/upload-catalog-images.sh --upload
```

Script giữ key `ProductImages/...` và `logo/1.png` đến `3.png`. Ảnh upload từ web
đi theo luồng cấp quyền upload/xác nhận riêng. S3 private: URL S3 trực tiếp không
mặc nhiên công khai; dùng delivery URL của ứng dụng/CloudFront.

Origin tên miền dev lưu ở `k8s/overlays/dev/web-origins.json`; cần đồng nhất
Origin/CSRF với CORS S3. Sau dựng mới, cập nhật DNS ngoài AWS sang ALB mới.
Xem [tên miền](scripts/aws/WEB-DOMAIN.md), [CORS ảnh](scripts/aws/IMAGE-CORS.md)
và [chẩn đoán upload](docs/seller-image-diagnostics.md).

## 7. Kubernetes, Grafana và DBeaver

### Mở phiên control plane

Chạy trên **local**, không chạy trong EC2:

```bash
COCO_CP_ID="$(aws ec2 describe-instances \
  --region ap-southeast-1 \
  --filters 'Name=tag:Name,Values=ecommerce-dev-control-plane' \
            'Name=instance-state-name,Values=running' \
  --query 'Reservations[].Instances[].InstanceId | [0]' \
  --output text --no-cli-pager)"

if [ -n "$COCO_CP_ID" ] && [ "$COCO_CP_ID" != "None" ]; then
  aws ssm start-session --region ap-southeast-1 --target "$COCO_CP_ID"
else
  echo "Không tìm thấy control plane đang chạy."
fi
```

Sau khi vào **EC2 control plane**:

```bash
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf get nodes -o wide
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf get pods -A -o wide --sort-by=.spec.nodeName
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf -n coco get hpa
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf -n coco top pods
```

`/etc/kubernetes/admin.conf` nằm trên control plane. `exit` hoặc `Ctrl+D` thoát
EC2. `NotReady` không chứng minh EC2 đã terminated; đối chiếu provider ID với EC2
trước khi dọn node cũ.

### Mở Grafana bằng hai terminal

**Terminal 1:** vào EC2 như trên rồi giữ lệnh này chạy:

```bash
sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf \
  -n monitoring port-forward svc/monitoring-grafana 3003:80
```

**Terminal 2:** mở terminal **local/WSL mới**, lấy ID và mở tunnel:

```bash
COCO_CP_ID="$(aws ec2 describe-instances \
  --region ap-southeast-1 \
  --filters 'Name=tag:Name,Values=ecommerce-dev-control-plane' \
            'Name=instance-state-name,Values=running' \
  --query 'Reservations[].Instances[].InstanceId | [0]' \
  --output text --no-cli-pager)"

if [ -n "$COCO_CP_ID" ] && [ "$COCO_CP_ID" != "None" ]; then
  aws ssm start-session \
    --region ap-southeast-1 --target "$COCO_CP_ID" \
    --document-name AWS-StartPortForwardingSession \
    --parameters '{"portNumber":["3003"],"localPortNumber":["3003"]}'
else
  echo "Không tìm thấy control plane đang chạy."
fi
```

Mở **http://localhost:3003/d/coco-application**, giữ hai terminal mở. Tài khoản
Grafana lấy từ cấu hình riêng đã chuẩn bị. Cổng bận thì kiểm tra tunnel cũ hoặc
đổi cổng đồng nhất, không restart ứng dụng để chữa port-forward.

Dashboard gồm throughput/P95/HTTP 5xx frontend–backend, CPU HPA, Pod desired/ready,
Pending, worker Ready/NotReady, CPU/RAM và trạng thái nguồn metrics. **5xx không
bao gồm mọi timeout mạng/ALB**; `Không có dữ liệu` không có nghĩa là 0. Worker
NotReady có thể gồm node cũ, không chỉ sự cố vừa tạo.

Cập nhật dashboard từ JSON trong repo, chạy **local**:

```bash
python3 scripts/aws/run-dev-task.py dashboards
```

### DBeaver

Máy db-access không chạy database. SSH dùng user `ec2-user`, key pair/IP đã cấu
hình; DBeaver Main trỏ tới RDS endpoint, port 5432, database `coco_marketplace`.
SSM dùng tunnel local 15432, phải giữ phiên mở. Xem [hướng dẫn DB access](scripts/aws/DB-ACCESS.md).

## 8. Demo autoscaling bằng k6

Chạy trên **local**, qua ALB lấy từ Terraform output. Smoke trước:

```bash
bash scripts/aws/demo-k6-dev.sh smoke
```

Sau khi smoke đạt, chọn **một** profile:

```bash
bash scripts/aws/demo-k6-dev.sh demo50   # Tối đa 50 VUs
# Hoặc:
bash scripts/aws/demo-k6-dev.sh demo15   # Tối đa 100 VUs
```

| Thời gian scenario | demo50 | demo15 |
| --- | --- | --- |
| 00:00–04:00 | Mỗi phút qua 5, 10, 15, 20 | Mỗi phút qua 10, 20, 30, 40 |
| 04:00–04:30 | 20 → 25 | 40 → 50 |
| 04:30–06:00 | Giữ 25 | Giữ 50 |
| 06:00–06:30 | 25 → 50 | 50 → 100 |
| 06:30–08:00 | Giữ 50 | Giữ 100 |
| **07:00** | Sự cố worker thủ công nếu muốn | Sự cố worker thủ công nếu muốn |
| 08:00–10:00 | 50 → 0 | 100 → 0 |
| 10:00–15:00 | Không phát tải, quan sát | Không phát tải, quan sát |

Hai profile có **10 phút load + 5 phút chờ trong `teardown()`**, in tiến độ mỗi
phút. Scenario hiển thị 10 phút là đúng; tổng lượt cộng setup/kết thúc. Script
không tự dừng EC2 hoặc đổi HPA. Mỗi iteration gồm hai GET tuần tự trang chủ/
catalog và nghỉ 0,5 giây. Đây là HTTP test, không tải toàn bộ tài nguyên như
trình duyệt; VUs không phải request/giây. Giảm VU có thể ngắt iteration.

Trong Grafana chọn **Last 30 minutes**, refresh **10s**; xem tải → CPU HPA → Pod →
Pending → worker. Ngưỡng k6: checks **>99%**, request lỗi **<5%**, P95 **<5s**.
Throughput trung bình cuối bài tính cả thời gian chờ; xem riêng giai đoạn load
khi đánh giá tải. VUs nằm ở terminal k6, chưa được gửi vào Prometheus.

Muốn tùy chỉnh tải/giữ đỉnh, dùng `scale`; hai demo cố định bỏ qua các biến này:

```bash
PEAK_VUS=50 HOLD_SECONDS=600 bash scripts/aws/demo-k6-dev.sh scale
```

Không bảo đảm scale-in xong trong 15 phút. Demo trước có timeout và chưa đạt
ngưỡng; dựng lại không phải bằng chứng đã chữa lỗi. Xem [k6 README](tests/k6/README.md).

## 9. Pipeline ETL

Glue Extract đọc RDS; các bước extract/transform tạo dữ liệu raw/silver/gold;
orchestrator publish Glue Catalog và kiểm tra báo cáo Athena. Resource Glue tồn
tại không đồng nghĩa data lake đã có dữ liệu hoặc batch thành công.

Lifecycle `up` tự chạy batch đầu và bật lịch. Các lệnh dưới dành cho quản lý
pipeline thủ công; không chạy đồng thời với lifecycle:

```bash
python3 scripts/aws/prepare-etl-dev.py
bash scripts/aws/etl-dev.sh check
bash scripts/aws/etl-dev.sh upload
bash scripts/aws/etl-dev.sh setup --replace-start-trigger
bash scripts/aws/etl-dev.sh finish --timeout-seconds 7200
bash scripts/aws/etl-dev.sh enable-schedule --replace-start-trigger
```

`setup` chuyển về manual; lệnh cuối bật lịch **01:00 giờ Việt Nam**, tương ứng
`cron(0 18 * * ? *)` UTC ngày hôm trước. `finish` có thể tiếp tục batch đã lưu
hoặc chạy batch mới có phí; xem receipt/Run ID sau timeout trước khi tạo batch
khác. Pipeline không tự tạo/sửa bảng hay ghi đè RDS nguồn. Xem [ETL README](etl/README.md).

## 10. Kiểm tra và xử lý lỗi

Kiểm tra release local:

```bash
bash scripts/check-release.sh
```

Script kiểm tra shell, unit tests, một nhóm backend tests, frontend test/lint/
typecheck và Terraform validate/mock tests; có thể tải dependency/provider.
Không build/deploy AWS hoặc chạy SQL vào DB nghiệp vụ. Kiểm thử PostgreSQL tách
biệt và E2E có hướng dẫn riêng trong `docs/`, `tests/`.

| Triệu chứng | Kiểm tra trước |
| --- | --- |
| Docker chỉ có Client hoặc timeout | Docker Desktop/Engine và WSL integration |
| Backend unhealthy / readiness 503 | `docker compose logs --tail=100 backend postgres otp-redis`; DB, bảng và Redis |
| Thiếu `/etc/kubernetes/admin.conf` | Bạn đang ở local/sai EC2; vào control plane |
| SSM `Target` rỗng | Tìm control plane trên local; kiểm tra credentials/region/tag |
| Grafana `address already in use` | Tunnel/port-forward cũ chiếm cổng |
| Không nhận OTP | Brevo API key, sender, cấu hình đã rollout; không dùng SMTP key thay API key |
| Upload ảnh lỗi | Origin, CORS S3, quyền upload và phản hồi từng bước |
| Worker không giảm | PDB, PVC, protected nodes/Pod, requests; không chỉ CPU thấp |
| Destroy chờ VPC | EC2/SG/ENI tạo tay còn phụ thuộc; không xóa state để bỏ qua |

## 11. Xóa và dựng lại hệ thống

**Destroy xóa dữ liệu dev, không backup**: RDS, ảnh/data lake S3, image ECR, volume
monitoring và tài nguyên Terraform/lifecycle quản lý. Đây không phải tạm dừng
EC2. db-access trong Terraform cũng được xóa; tài nguyên tạo tay ngoài state cần
xử lý riêng nếu chặn VPC.

Chạy trên **local**, sau khi đóng tunnel:

```bash
bash scripts/aws/dev-stack.sh destroy --delete-data
```

Chờ tất cả bước xong và trạng thái `destroyed`. Nếu lỗi, kiểm tra rồi chạy lại
cùng lệnh để tiếp tục checkpoint; không xóa state/file tiến độ. Không apply dựng
mới khi destroy còn dở.

Lần cần dùng tiếp:

```bash
bash scripts/aws/dev-stack.sh up
```

**Giữ repo, `.env`, `terraform.tfvars`, Terraform state/lockfile, SQL/ảnh local
và `artifacts/deploy/dev/`**, đặc biệt Alertmanager và credentials Grafana/SMTP.
Không commit các file riêng này. Lần dựng mới dùng source hiện tại, HPA 60%, ban
đầu 2 worker và thêm EC2 truy cập DB.

Khôi phục được **cấu hình và dữ liệu demo nguồn**, không phải toàn bộ trạng thái
cũ: tài khoản/đơn hàng/ảnh mới, metric và annotation không có trong nguồn sẽ mất.
IP/Instance ID, endpoint, ALB/CloudFront và mật khẩu RDS có thể đổi; cập nhật DNS/
DBeaver và mở lại tunnel. AMI/package/base image chưa khóa toàn bộ theo digest,
không bảo đảm bản dựng giống từng byte.

Xem [runbook lifecycle](scripts/aws/DEV-STACK.md) và [đối chiếu dựng lại](docs/dev-rebuild-baseline.md).
Render/test thành công không thay cho kiểm tra web, email, Prometheus targets,
ETL và failover thực tế. Cấu hình prod được tách trong
[Terraform prod](terraform/environments/prod/README.md) và [Kubernetes prod](k8s/overlays/prod/README.md).
