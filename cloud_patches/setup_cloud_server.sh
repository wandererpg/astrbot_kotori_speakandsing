#!/usr/bin/env bash
# ============================================================
# Cloud Server Setup Script for Kotori QQ Bot SSH Reverse Tunnel
# Enables GatewayPorts clientspecified, allows Docker bridge access
# to 9880 (TTS) and 7860 (RVC), and optionally installs an SSH public key.
# ============================================================
set -euo pipefail

PUBKEY="${1:-}"

echo "[1/3] Enabling GatewayPorts clientspecified & PubkeyAuthentication in /etc/ssh/sshd_config ..."
if grep -q "^GatewayPorts" /etc/ssh/sshd_config; then
  sudo sed -i 's/^GatewayPorts.*/GatewayPorts clientspecified/' /etc/ssh/sshd_config
else
  echo "GatewayPorts clientspecified" | sudo tee -a /etc/ssh/sshd_config >/dev/null
fi
sudo sed -i 's/^#\?PubkeyAuthentication.*/PubkeyAuthentication yes/' /etc/ssh/sshd_config
sudo systemctl reload sshd || sudo systemctl reload ssh

if [[ -n "$PUBKEY" ]]; then
  echo "[2/3] Installing SSH public key into ~/.ssh/authorized_keys ..."
  mkdir -p ~/.ssh && chmod 700 ~/.ssh
  grep -qxF "$PUBKEY" ~/.ssh/authorized_keys 2>/dev/null || echo "$PUBKEY" >> ~/.ssh/authorized_keys
  chmod 600 ~/.ssh/authorized_keys
else
  echo "[2/3] No public key arg passed; skipping authorized_keys (pass as arg 1 to install)."
fi

echo "[3/3] Allowing Docker subnet (172.16.0.0/12) -> ports 9880 & 7860 (public internet stays blocked) ..."
if command -v ufw >/dev/null && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow from 172.16.0.0/12 to any port 9880 proto tcp
  sudo ufw allow from 172.16.0.0/12 to any port 7860 proto tcp
elif command -v firewall-cmd >/dev/null && sudo firewall-cmd --state 2>/dev/null | grep -q running; then
  sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="172.16.0.0/12" port port="9880" protocol="tcp" accept'
  sudo firewall-cmd --permanent --add-rich-rule='rule family="ipv4" source address="172.16.0.0/12" port port="7860" protocol="tcp" accept'
  sudo firewall-cmd --reload
else
  echo "Note: Neither ufw nor firewalld is active; verify iptables INPUT rules allow 172.16.0.0/12 -> 9880/7860."
fi

echo "=== Done! docker0 gateway IP: ==="
ip -4 addr show docker0 | grep inet || true
