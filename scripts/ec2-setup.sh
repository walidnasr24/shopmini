#!/bin/bash
# Prepares a fresh Ubuntu 24.04 EC2 instance: swap + Docker + Docker Compose.
# Usage (on the EC2 instance):  bash scripts/ec2-setup.sh
set -euo pipefail

echo "==> Creating 2 GB swap (protects small instances from out-of-memory crashes)"
if ! swapon --show | grep -q /swapfile; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

echo "==> Installing Docker Engine + Compose plugin"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sudo sh
fi
sudo usermod -aG docker "$USER"
sudo systemctl enable --now docker

echo "==> Done. Log out and back in (or run 'newgrp docker'), then:"
echo "    cp .env.example .env && nano .env"
echo "    docker compose up -d --build"
