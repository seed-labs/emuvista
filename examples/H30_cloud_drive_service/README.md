# H30: Cloud Drive

[中文](README_zh.md)

This example runs Cloud Drive with DNS and a local CA on a SEED network.
It includes two client hosts and two demo accounts for file sharing.

## Build and start

Run from this directory on an amd64 host with Docker Engine and Compose.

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

Wait for Cloud Drive to report `healthy`. To check HTTPS from a simulated client:

```bash
docker compose -p emuvista-h30 exec hnode_158_alice curl -fsS https://cloud.h30.seedvista.test/status.php
```

For browser access, map `cloud.h30.seedvista.test` to `127.0.0.1` in the host's
hosts file, trust the example CA, and open `https://cloud.h30.seedvista.test:18445`.
Export the CA from the client with:

```bash
docker compose -p emuvista-h30 exec -T hnode_158_alice sh -c 'cat /usr/local/share/ca-certificates/SEEDEMU_Internal_Root_CA_*.crt' > h30-root-ca.crt
```

Sign in as `alice` with `alice-password`, upload a file, and share it with
`bob`. Sign in as `bob` with `bob-password` to open the shared file.

## Stop

```bash
docker compose -p emuvista-h30 down
```

Cloud Drive data persists in `.runtime/cloud`. Regenerating the example creates
new CA material, so rebuild the node images together.
