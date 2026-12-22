#!/bin/bash
# The server runs this once, when it is new. Terraform fills in the words in curly brackets.
set -euo pipefail

cat > /etc/tillkeeper <<'SETTINGS'
DOMAIN=${domain}
EMAIL=${email}
SECRET=${secret}
AWS_DEFAULT_REGION=${region}
SETTINGS

# The data disk. A new one gets a file system, an old one keeps what is on it. We find it by its
# label from now on, so that a disk made from a backup can take its place.
disk=/dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${disk}
until [ -b "$disk" ]; do sleep 2; done
blkid "$disk" || mkfs.ext4 -q -L tillkeeper "$disk"
mkdir -p /data
echo "LABEL=tillkeeper /data ext4 defaults,nofail 0 2" >> /etc/fstab
mount /data

# Building the website needs more than 4 GB for a moment.
fallocate -l 4G /swap && chmod 600 /swap && mkswap -q /swap && swapon /swap
echo "/swap none swap sw 0 0" >> /etc/fstab

# Docker keeps everything on the data disk, so the backups have all of it.
mkdir -p /etc/docker /data/docker
echo '{ "data-root": "/data/docker" }' > /etc/docker/daemon.json
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -qy docker.io docker-buildx docker-compose-v2 git jq unattended-upgrades
snap install aws-cli --classic

git clone --quiet https://github.com/${repository} /opt/tillkeeper
cp /opt/tillkeeper/infra/systemd/* /etc/systemd/system/
mkdir -p /etc/systemd/system/docker.service.d
echo -e "[Unit]\nRequiresMountsFor=/data" > /etc/systemd/system/docker.service.d/data.conf
systemctl daemon-reload
systemctl enable --now tillkeeper.service tillkeeper-watch.timer
