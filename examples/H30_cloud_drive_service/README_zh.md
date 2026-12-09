# H30：网盘服务

[English](README.md)

本例在 SEED 网络中部署网盘、DNS 和本地 CA，并提供两个客户端容器和两个用于演示文件分享的账号。

## 构建和启动

在装有 Docker Engine 和 Compose 的 amd64 主机上，从本例目录运行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python CloudDriveTopology.py
cd output
DOCKER_BUILDKIT=0 docker compose -p emuvista-h30 build
docker compose -p emuvista-h30 up -d
docker compose -p emuvista-h30 ps
```

等网盘容器显示 `healthy` 后，可以从仿真客户端验证 HTTPS。

```bash
docker compose -p emuvista-h30 exec hnode_158_alice curl -fsS https://cloud.h30.seedvista.test/status.php
```

从宿主机访问时，在宿主机的 hosts 文件中将 `cloud.h30.seedvista.test`
指向 `127.0.0.1`，信任本例的 CA，然后打开
`https://cloud.h30.seedvista.test:18445`。可以从客户端导出 CA 证书。

```bash
docker compose -p emuvista-h30 exec -T hnode_158_alice sh -c 'cat /usr/local/share/ca-certificates/SEEDEMU_Internal_Root_CA_*.crt' > h30-root-ca.crt
```

用 `alice` 和密码 `alice-password` 登录，上传文件并分享给 `bob`。
再用 `bob` 和密码 `bob-password` 登录，打开收到的文件。

## 停止

```bash
docker compose -p emuvista-h30 down
```

网盘数据保存在 `.runtime/cloud`。重新生成例子后，CA 会重新生成，需一起重新构建节点镜像。
