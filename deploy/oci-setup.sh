#!/usr/bin/env bash
set -euo pipefail

# Bootstrap an Oracle Cloud Always Free Ubuntu 24.04 ARM64 (Ampere A1) VM.
# Run as a sudo-enabled user (`ubuntu`).

echo "[1/4] Creating 2 GB swapfile if missing..."
if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

echo "[2/4] Installing Docker Engine and Compose plugin..."
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg iptables-persistent
sudo install -m 0755 -d /etc/apt/keyrings
if [ ! -f /etc/apt/keyrings/docker.gpg ]; then
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
fi
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list >/dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"

echo "[3/4] Opening ports 80 and 443 in OCI Ubuntu iptables..."
# OCI Ubuntu images have an explicit REJECT rule in INPUT; insert ACCEPT rules before it.
for port in 80 443; do
  if ! sudo iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2>/dev/null; then
    sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport "$port" -j ACCEPT
  fi
done
sudo netfilter-persistent save

echo "[4/4] Done. Log out and back in (or run 'newgrp docker'), configure .env, and run:"
echo "  docker compose -f docker-compose.prod.yml up -d --build"
