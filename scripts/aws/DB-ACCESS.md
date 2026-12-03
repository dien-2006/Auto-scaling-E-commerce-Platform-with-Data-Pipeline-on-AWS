# EC2 truy cập RDS do Terraform quản lý

Dev có thêm một `ecommerce-dev-db-access` riêng ngoài Kubernetes/ASG: Amazon
Linux 2023 x86_64, `t3.micro`, ổ gp3 8 GiB mã hóa, IMDSv2, public subnet 1.
Máy có thể hoạt động độc lập khi worker tăng/giảm; vẫn phát sinh phí EC2/EBS/public
IPv4 khi dùng. Không chạy PostgreSQL trên máy này và không mở RDS ra Internet.

EC2 chỉ có role SSM riêng, không có quyền lấy mật khẩu RDS/Secrets Manager.
RDS cho phép cổng 5432 từ security group của máy này. SSM dùng HTTPS outbound;
SSH inbound mặc định đóng. Đăng nhập Amazon Linux bằng user `ec2-user`.
Đây là một máy truy cập đơn, không phải bastion HA.

## Nếu đang destroy dở

Không apply một plan dựng mới trong lúc lifecycle đang `destroying`. EC2 cũ tạo
tay vẫn bị từ chối nếu chưa nằm trong Terraform state, kể cả trùng tên. Chọn xử lý
máy cũ trên Console như luồng destroy đã hướng dẫn, rồi tiếp tục destroy. Sau khi
destroy thành công, `up` tạo máy truy cập mới cùng hệ thống. Không tự import máy
cũ vì AMI/subnet/key/volume có thể không khớp và plan có thể yêu cầu thay máy.

Security group/rule tạo tay trước đây cũng không tự được import; nếu chúng còn
phụ thuộc VPC, cần xử lý theo tài nguyên thực tế, không xóa nhầm SG của RDS/worker.

## Cấu hình SSH cho DBeaver (tùy chọn)

Thêm vào `terraform/environments/dev/terraform.tfvars` local, không chép đè các
biến khác đang có:

```hcl
db_access_key_name  = "ecommerce-dev-db-access"
db_access_ssh_cidrs = ["YOUR_PUBLIC_IP/32"]
```

Thay IP ví dụ bằng IP public thật. Key pair cùng tên phải tồn tại ở Singapore;
file `.pem` phải có trên máy người kết nối. Không đưa `.pem`, mật khẩu hoặc API
key vào Terraform/Git. Thêm IP thành viên khác vào danh sách nếu cần. Đổi mạng/IP
cần sửa danh sách và apply lại. Không điền CIDR thì vẫn dùng được SSM.

## Kiểm tra local do chủ dự án chạy

```bash
python3 -m unittest discover -s scripts/tests -p 'test_dev_stack.py' -v
terraform -chdir=terraform/environments/dev fmt
terraform -chdir=terraform/environments/dev init
terraform -chdir=terraform/environments/dev validate
terraform -chdir=terraform/environments/dev test -filter=tests/environment.tftest.hcl
```

File test này dùng mocked AWS provider, không tạo EC2/RDS thật. `init` chỉ nạp
provider/module. Các lệnh trên chưa được chạy trong lượt viết này.

## Dựng sau khi destroy hoàn tất

```bash
bash scripts/aws/dev-stack.sh up
```

Nếu hệ thống đang hoạt động bình thường và không ở giữa destroy, tạo plan mới
để review trước khi apply; không dùng lifecycle `up` để nâng cấp stack đã ready:

```bash
terraform -chdir=terraform/environments/dev plan -out=db-access.tfplan
terraform -chdir=terraform/environments/dev show -no-color db-access.tfplan
# Chỉ apply sau khi đã review đúng EC2/IAM/SG truy cập DB và thay đổi mong muốn:
terraform -chdir=terraform/environments/dev apply db-access.tfplan
```

Dừng nếu plan xóa/thay RDS, worker, control plane hoặc thay đổi không mong muốn.
Mật khẩu/schema/data RDS không cần đổi cho kết nối qua máy truy cập.

## DBeaver qua SSH

Lấy thông tin trên local:

```bash
terraform -chdir=terraform/environments/dev output -raw db_access_public_ip
terraform -chdir=terraform/environments/dev output -raw rds_endpoint
```

- Main: Host = RDS endpoint mới, port `5432`, database `coco_marketplace`;
  username/password DB do chủ dự án lấy riêng.
- SSH: Host = `db_access_public_ip`, port `22`, user `ec2-user`, Public Key =
  file `.pem` khớp key pair đã cấu hình. Không dùng IP worker hoặc user `ubuntu`.
- SSL: `require` mã hóa kết nối; nếu dùng `verify-full`, cấu hình CA RDS tương ứng.

Không cần terminal SSM khi dùng SSH tunnel tích hợp của DBeaver. EC2/RDS phải
đang chạy và IP máy người dùng phải nằm trong danh sách cho phép. Public IP có
thể đổi sau stop/start hoặc dựng mới; lấy lại output, không giữ IP cũ.

## DBeaver qua SSM (mặc định, không cần SSH key)

Trên local, giữ terminal chạy:

```bash
COCO_DB_ACCESS_ID="$(terraform -chdir=terraform/environments/dev output -raw db_access_instance_id)"
COCO_RDS_HOST="$(terraform -chdir=terraform/environments/dev output -raw rds_endpoint)"
aws ssm start-session \
  --region ap-southeast-1 \
  --target "$COCO_DB_ACCESS_ID" \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters "{\"host\":[\"$COCO_RDS_HOST\"],\"portNumber\":[\"5432\"],\"localPortNumber\":[\"15432\"]}"
```

DBeaver Main dùng `127.0.0.1:15432`, tắt tab SSH, DB/user/password như trên và SSL
`require`. Đóng terminal thì tunnel ngừng. Máy cần xuất hiện SSM Online; người
dùng local cần AWS credentials và Session Manager plugin. Trên một số môi trường
Windows/WSL cần chạy tunnel trong cùng môi trường mạng với DBeaver.

## Destroy

Lifecycle chỉ chấp nhận db-access khi Instance ID trùng `aws_instance.db_access`
trong Terraform state, sau đó Terraform xóa EC2/IAM/SG theo dependency. Không
đổi guard thành cho phép mọi EC2 cùng tên. Máy tạo tay không thuộc state vẫn bị
chặn. RDS vẫn được xóa theo lựa chọn destroy không backup trước đó.
