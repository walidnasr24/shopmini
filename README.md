# ShopMini – Python microservices on AWS EC2 with Prometheus & Grafana

A small microservices application, containerized with Docker, deployed on a single AWS EC2 instance, and monitored with Prometheus and Grafana.

## Architecture

```
                 Internet
                    │  :80 (HTTP)
            ┌───────▼────────┐
            │ frontend (Nginx)│  static page + API gateway (reverse proxy)
            └───┬─────────┬──┘
     /api/users │         │ /api/orders
        ┌───────▼───┐ ┌───▼──────────┐   HTTP call to check the user
        │ users-svc │◄┤ orders-svc   │
        │ (FastAPI) │ │ (FastAPI)    │
        └─────┬─────┘ └──────┬───────┘
              │ users_db     │ orders_db      (one database per service)
            ┌─▼──────────────▼─┐
            │   PostgreSQL 16   │  no public port
            └───────────────────┘

  Monitoring network:
  Prometheus ──scrapes──► users-svc /metrics, orders-svc /metrics,
                          node-exporter (VM metrics), cAdvisor (container metrics)
  Grafana ──queries──► Prometheus   (:3000, open to your IP only)
```

| Service        | Role                                            | Public?                |
|----------------|-------------------------------------------------|------------------------|
| frontend       | Nginx: web page + reverse proxy to the APIs     | Yes, port 80           |
| users-service  | Create / list / get / delete users              | No (via Nginx only)    |
| orders-service | Create / list orders, checks user exists        | No (via Nginx only)    |
| postgres       | users_db and orders_db, one DB user per service | No                     |
| prometheus     | Collects metrics, evaluates alert rules         | localhost (SSH tunnel) |
| grafana        | Dashboards                                      | Port 3000, your IP     |
| node-exporter  | CPU / RAM / disk of the EC2 instance            | No                     |
| cadvisor       | CPU / RAM per container                         | No                     |

## 1. Run it locally

Requirements: Docker Desktop (or Docker Engine + Compose plugin).

```bash
cp .env.example .env          # then edit the passwords
docker compose up -d --build
docker compose ps             # everything should be "healthy" / "running"
```

- App: http://localhost
- Grafana: http://localhost:3000 (admin / the password from `.env`). Open the dashboard **ShopMini → ShopMini – Overview**.
- Prometheus: http://localhost:9090 (look at *Status → Targets* and *Alerts*)
- API docs (Swagger), for local testing only: temporarily add `ports: ["8001:8000"]` to `users-service` in `docker-compose.yml` and open http://localhost:8001/docs

Generate traffic so the dashboards show data:

```bash
python3 scripts/generate_traffic.py http://localhost 120
```

Note: on Docker Desktop (Windows/Mac), node-exporter shows the metrics of Docker's internal VM, not of your PC, and cAdvisor can show fewer details. On EC2 (Linux) both work fully.

## 2. Deploy on AWS EC2

### 2.1 Before launching anything
1. **Billing → Budgets**: create a monthly cost budget (e.g. $10) with an email alert.
2. Do not use the root account day to day: create an IAM user with MFA for yourself.

### 2.2 Launch the instance
- AMI: **Ubuntu Server 24.04 LTS**
- Type: **t3.small** (2 GB RAM, the setup script adds 2 GB swap) or **t3.medium** (4 GB, more comfortable)
- Key pair: create one, download the `.pem` file (never commit it)
- Storage: 20 GB gp3
- Security Group:

| Type | Port | Source       | Why                         |
|------|------|--------------|-----------------------------|
| SSH  | 22   | **My IP**    | administration              |
| HTTP | 80   | 0.0.0.0/0    | the application             |
| TCP  | 3000 | **My IP**    | Grafana                     |

Prometheus (9090), the APIs (8000) and PostgreSQL (5432) are **not** opened.

### 2.3 Install and start

```bash
chmod 400 mykey.pem
ssh -i mykey.pem ubuntu@<EC2_PUBLIC_IP>

# on the instance
git clone https://github.com/<you>/shopmini.git
cd shopmini
bash scripts/ec2-setup.sh
newgrp docker
cp .env.example .env && nano .env      # set strong passwords
docker compose up -d --build
docker compose ps
```

- App: `http://<EC2_PUBLIC_IP>`
- Grafana: `http://<EC2_PUBLIC_IP>:3000`
- Prometheus through an SSH tunnel (from your PC):
  `ssh -i mykey.pem -L 9090:localhost:9090 ubuntu@<EC2_PUBLIC_IP>` then open http://localhost:9090

### 2.4 Useful commands

```bash
docker compose logs -f orders-service     # follow the logs of one service
docker compose restart users-service
docker stats                              # live CPU/RAM per container
docker compose down                       # stop (data is kept in volumes)
docker compose down -v                    # stop AND delete all data
```

### 2.5 Test the monitoring and alerts
```bash
docker compose stop users-service   # after ~1 minute: ServiceDown alert in Prometheus,
                                    # "DOWN" in Grafana, orders return 503
docker compose start users-service
```

## 3. Costs and cleanup
- t3.small ≈ $0.02/h, t3.medium ≈ $0.04/h, plus a small amount for the disk and the public IPv4 address. A weekend costs a few dollars of Free Tier credits.
- **Stop** the instance when you don't use it. When the project is finished: **terminate** it and delete leftover volumes, snapshots and Elastic IPs.

## 4. Possible next steps (good interview talking points)
- **CI/CD**: GitHub Actions building images, pushing to Amazon ECR, deploying to EC2
- **Managed database**: replace the Postgres container with Amazon RDS (backups, Multi-AZ)
- **HTTPS**: a domain + Let's Encrypt, or an Application Load Balancer with ACM
- **Secrets**: AWS Secrets Manager / SSM Parameter Store instead of `.env`
- **Infrastructure as Code**: create the EC2 instance and Security Group with Terraform
- **Alerting**: Alertmanager or Grafana alerts to email/Slack; CloudWatch alarms on the instance
- **Scaling**: ECS or Kubernetes (EKS) once there are many services

## 5. CI/CD with Jenkins

```
git push ──► Jenkins (polls GitHub every 2 min)
              1. Checkout          get the code
              2. Validate config   docker compose config
              3. Build images      users-service, orders-service, frontend, tagged with the build number
              4. Code checks       Python syntax check inside the images
              5. Integration tests scripts/ci-integration-test.sh (real containers, real HTTP calls)
              6. Push images       Docker Hub            (optional parameter)
              7. Deploy to EC2     ssh + docker compose   (optional parameter)
```

### Start Jenkins locally
```bash
cd jenkins
docker compose up -d --build                 # first time: 3-5 minutes
docker compose exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```
Open http://localhost:8081, paste the password, choose **Install suggested plugins**, create your admin user.

### Create the pipeline job
1. Push this project to a GitHub repository.
2. Jenkins → **New Item** → name `shopmini` → **Pipeline** → OK.
3. **Pipeline** section → Definition: **Pipeline script from SCM** → SCM: **Git** → your repository URL → Branch: `*/main` → Script Path: `Jenkinsfile`.
4. Save → **Build Now**. (The first run shows the parameters on the next runs: **Build with Parameters**.)

### Optional credentials (Manage Jenkins → Credentials → Global → Add)
| ID | Kind | Used for |
|----|------|----------|
| `dockerhub` | Username with password (password = Docker Hub access token) | Push images |
| `ec2-ssh-key` | SSH Username with private key (username `ubuntu`, paste the .pem content) | Deploy to EC2 |
