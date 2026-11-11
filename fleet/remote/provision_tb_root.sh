#!/bin/bash
# (root) Docker for Terminal-Bench (harbor runs each task in a container).
set -euxo pipefail
U="${1:?user}"
export DEBIAN_FRONTEND=noninteractive
apt-get install -yq docker.io docker-compose-v2 docker-buildx
usermod -aG docker "$U"
systemctl enable --now docker
docker --version
echo TB_ROOT_PROVISION_DONE
