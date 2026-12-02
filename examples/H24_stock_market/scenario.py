#!/usr/bin/env python3
"""Compile a live Stock Service and QuantReplay trade for H24."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from seedemu.compiler import Docker, Platform
from seedemu.core import Emulator
from seedemu.layers import Base
from bundles.BankBundle import BankBundle
from bundles.EmailBundle import EmailBundle
from bundles.StockBundle import StockBundle


HERE = Path(__file__).resolve().parent
WEB_DIR = ROOT / "services/StockService/stock_service/web"
DEMO_STOCK_CASH = 10_000
STOCK_BUNDLE_NAME = "h24-stock"
DASHBOARD_IP = "10.250.0.80"
RUNNER_IP = "10.250.0.81"
INTERNET_MAP_IP = "10.250.0.82"
AGENT_VM_IPS = {"Alice": "10.250.0.90", "Bob": "10.250.0.91", "Carol": "10.250.0.92"}
BANK_GATEWAY_IP = "10.250.0.40"
EMAIL_IMAP_IP = "10.250.0.53"
PORT = 8765
INTERNET_MAP_PORT = 8080


class DemoEmailBundle(EmailBundle):
    """Use Mailu's internal addresses on H24's shared network."""

    def getMailboxConnection(self):
        connection = super().getMailboxConnection()
        return {**connection, "host": self.getAddress("imap")}

    def getMailConnection(self, username, *, initializer=None):
        connection = super().getMailConnection(username, initializer=initializer)
        return {**connection, "host": self.getAddress("front")}


def service_entry(name: str, body: str) -> str:
    return f"""\
    {name}:
{body}
"""


def prepare_context(output: Path) -> None:
    certificate = output / STOCK_BUNDLE_NAME / "config" / "server.crt"

    dashboard = output / "h24-stock-dashboard"
    static = dashboard / "static"
    static.mkdir(parents=True, exist_ok=True)
    for filename in ("index.html", "app.js", "styles.css"):
        shutil.copy2(WEB_DIR / filename, static / filename)
    shutil.copy2(certificate, dashboard / "server.crt")
    shutil.copy2(HERE / "container" / "Dockerfile", dashboard / "Dockerfile")
    shutil.copy2(HERE / "container" / "server.py", dashboard / "server.py")

    runner = output / "h24-demo-runner"
    runner.mkdir(parents=True, exist_ok=True)
    shutil.copy2(certificate, runner / "server.crt")
    shutil.copy2(HERE / "container" / "runner.Dockerfile", runner / "Dockerfile")
    shutil.copy2(HERE / "container" / "runner.py", runner / "runner.py")
    shutil.copy2(HERE / "container" / "agent_worker.py", runner / "agent_worker.py")
    shutil.copy2(HERE / "container" / "bank_initialize.py", output / "h24-bank" / "config" / "h24_initialize.py")


def attach(compiler: Docker, service: str, compose: str, ip: str, *, show=False, port="") -> None:
    compiler.attachCustomContainer(
        compose_entry=compose,
        asn=250,
        net="net0",
        ip_address=ip,
        port_forwarding=port,
        node_name=service,
        show_on_map=show,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "output")
    parser.add_argument("--host-port", type=int, default=PORT)
    parser.add_argument("--platform", choices=("amd",), default="amd",
                        help="QuantReplay's published simulator image targets AMD64")
    parser.add_argument("--quantreplay-tag", default="main",
                        help="QuantReplay image tag (default: main)")
    parser.add_argument("--api-image", default="emuvista/stock-api:0.1.0")
    parser.add_argument("--smoke", action="store_true", help="Start services without preparing demo accounts")
    args = parser.parse_args()
    output = args.output.expanduser().resolve()

    tag = args.quantreplay_tag

    emu = Emulator()
    base = Base()
    market_as = base.createAutonomousSystem(250)
    market_as.createNetwork("net0", "10.250.0.0/24")
    emu.addLayer(base)

    bank_password = "H24BankDemo2026!"
    mailbox_password = "H24MailDemo2026!"
    agent_emails = {name: f"{name.lower()}@h24.test" for name in ("Alice", "Bob", "Carol")}
    email = DemoEmailBundle(emu, resolver="8.8.8.8", name="h24-mail")
    email.setHostname("mail.h24.test").setInitialConfiguration({
        "domains": ["h24.test"],
        "users": [
            {"email": agent_emails[name], "password": mailbox_password}
            for name in ("Alice", "Bob", "Carol")
        ] + [{"email": "bank@h24.test", "password": mailbox_password}],
    })
    bank = BankBundle(emu, name="h24-bank", resolver="8.8.8.8")
    bank.setInitialConfiguration({
        "email": {"address": "bank@h24.test", "password": mailbox_password},
        "savingsProducts": [
            {"id": "USDC", "name": "USD Checking", "currency": "USD", "interestRate": 0},
        ],
        "customers": [
            {
                "id": name.lower(), "firstName": name, "lastName": "Agent",
                "email": agent_emails[name], "password": bank_password,
                "emailPassword": mailbox_password,
                "accounts": [{"id": name.lower() + "-checking", "name": name + " Checking",
                              "product": "USDC", "balance": DEMO_STOCK_CASH * 2}],
                "cards": [{"id": name.lower() + "-debit", "number": card_number,
                           "name": name + " Debit", "account": name.lower() + "-checking"}],
            }
            for name, card_number in (
                ("Alice", "4242424242424242"),
                ("Bob", "4012888888881881"),
                ("Carol", "4111111111111111"),
            )
        ],
    })
    bank.connectEmail(email, "bank@h24.test")
    emu.render()

    email.addInternalNetwork("250", "net0", [f"10.250.0.{i}" for i in range(50, 58)])
    bank.addInternalNetwork("250", "net0", [f"10.250.0.{i}" for i in range(40, 49)])
    # Configure email first so BankBundle can use its direct internal SMTP/IMAP addresses.
    email.configure()
    stock = StockBundle(emu, name=STOCK_BUNDLE_NAME, images={
        "api": args.api_image,
        "quantreplay": f"ghcr.io/quod-financial/deploy_marketsim:{tag}",
        "quantreplay-db": f"ghcr.io/quod-financial/postgres_marketsim:{tag}",
        "quantreplay-liquibase": f"ghcr.io/quod-financial/liquibase:{tag}",
    })
    stock.setMarketData({"AMZ": "AMZN"}, env_file="../.env.market", disable_random_orders=True)
    stock.setEmailServer(RUNNER_IP, port=2525, starttls=False, allow_test_domain=True)
    stock.addInternalNetwork("250", "net0", [f"10.250.0.{i}" for i in (31, 30, 32, 33, 34, 35)])
    stock.connectBank(bank)
    bank.configure()
    stock.configure()
    api_url = stock.getURL()
    api_service = stock.getContainer("api").getHostname()
    admin_token = stock.getAdminToken()
    worker_tokens = {name: secrets.token_urlsafe(32) for name in AGENT_VM_IPS}
    worker_urls = {name: f"http://{address}:8767" for name, address in AGENT_VM_IPS.items()}

    compiler = Docker(platform=Platform.AMD64)
    compiler.addContainerBundle(email)
    compiler.addContainerBundle(bank)
    compiler.addContainerBundle(stock)

    dashboard_service = service_entry("h24-stock-dashboard", f"""\
        build: ./h24-stock-dashboard
        restart: unless-stopped
        environment:
            STOCK_API_URL: {api_url}
            DEMO_CONTROL_URL: http://10.250.0.81:8766
        depends_on:
            {api_service}:
                condition: service_started
            h24-demo-runner:
                condition: service_started
        healthcheck:
            test: [CMD, python, -c, "from urllib.request import urlopen; urlopen('http://127.0.0.1:8765/', timeout=3)"]
            interval: 5s
            timeout: 5s
            retries: 30""")
    attach(
        compiler, "h24-stock-dashboard", dashboard_service, DASHBOARD_IP, show=True,
        port="" if args.smoke else f"127.0.0.1:{args.host_port}:{PORT}/tcp",
    )

    runner_service = service_entry("h24-demo-runner", f"""\
        build: ./h24-demo-runner
        restart: unless-stopped
        environment:
            STOCK_API_URL: {api_url}
            H24_DEMO_STOCK_CASH: '{DEMO_STOCK_CASH}'
            STOCK_ADMIN_TOKEN: {admin_token}
            H24_SMOKE_TEST: '{int(args.smoke)}'
            BANK_API_URL: http://{BANK_GATEWAY_IP}/api/v1
            BANK_IMAP_HOST: {EMAIL_IMAP_IP}
            BANK_EMAIL_DOMAIN: h24.test
            BANK_CUSTOMER_PASSWORD: {bank_password}
            BANK_MAILBOX_PASSWORD: {mailbox_password}
            AGENT_WORKER_URLS: '{json.dumps(worker_urls, separators=(',', ':'))}'
            AGENT_CONTROL_TOKENS: '{json.dumps(worker_tokens, separators=(',', ':'))}'
        env_file:
            - path: ../.env
              required: false
        depends_on:
            {api_service}:
                condition: service_started
        expose:
            - '8766'
            - '2525'
        healthcheck:
            test: [CMD, python, -c, "from urllib.request import urlopen; urlopen('http://127.0.0.1:8766/api/v1/demo/status', timeout=3)"]
            interval: 5s
            timeout: 5s
            retries: 30""")
    attach(compiler, "h24-demo-runner", runner_service, RUNNER_IP)

    for name, address in AGENT_VM_IPS.items():
        service_name = "h24-" + name.lower() + "-agent-vm"
        agent_service = service_entry(service_name, f"""\
        build: ./h24-demo-runner
        restart: unless-stopped
        command: [python, -u, /app/agent_worker.py]
        environment:
            AGENT_NAME: {name}
            AGENT_CONTROL_TOKEN: {worker_tokens[name]}
            STOCK_API_URL: {api_url}
            H24_DEMO_STOCK_CASH: '{DEMO_STOCK_CASH}'
        env_file:
            - path: ../.env
              required: false
        depends_on:
            {api_service}:
                condition: service_started
        expose:
            - '8767'
        healthcheck:
            test: [CMD, python, -c, "from urllib.request import urlopen; urlopen('http://127.0.0.1:8767/health', timeout=3)"]
            interval: 5s
            timeout: 5s
            retries: 30""")
        attach(compiler, service_name, agent_service, address, show=True)

    map_service = service_entry("h24-internet-map", """\
        platform: linux/amd64
        image: handsonsecurity/seedemu-internetmap:2.0
        container_name: h24-internet-map
        volumes:
            - /var/run/docker.sock:/var/run/docker.sock
        privileged: true
        healthcheck:
            test: [CMD, bash, -c, "exec 3<>/dev/tcp/127.0.0.1/8080"]
            interval: 5s
            timeout: 5s
            retries: 30""")
    attach(
        compiler, "h24-internet-map", map_service, INTERNET_MAP_IP, show=True,
        port="" if args.smoke else f"127.0.0.1:{INTERNET_MAP_PORT}:8080/tcp",
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    emu.compile(compiler, str(output), override=True)
    prepare_context(output)
    compose_path = output / "docker-compose.yml"
    compose_text = compose_path.read_text(encoding="utf-8")
    # Give this deployment its own Compose project even when the output
    # directory is named "output", as it was for the previous demo.
    compose_text = "name: h24-stock-market\n" + compose_text
    if compose_text.count("        - /bank/initialize.py\n") != 1:
        raise RuntimeError("Could not find the H24 Bank initializer in generated Compose")
    compose_text = compose_text.replace("        - /bank/initialize.py\n", "        - /bank/h24_initialize.py\n", 1)
    imap_start = compose_text.index("    h24-mail-imap:\n")
    imap_end = compose_text.find("\n    h24-mail-", imap_start + 1)
    if imap_end == -1:
        raise RuntimeError("Could not find the Mailu IMAP service boundary")
    imap_service = compose_text[imap_start:imap_end]
    for target, volume in (("/mail", "h24_mail_messages"),
                           ("/var/lib/dovecot", "h24_mail_index")):
        mount = re.compile(rf"(?m)^        - \S+:{re.escape(target)}$")
        if mount.search(imap_service) is None:
            raise RuntimeError(f"Could not find the Mailu IMAP bind mount for {target}")
        imap_service = mount.sub(f"        - {volume}:{target}", imap_service, count=1)
    compose_text = compose_text[:imap_start] + imap_service + compose_text[imap_end:]
    if "\nvolumes:\n" not in compose_text:
        compose_text = compose_text.replace(
            "\nnetworks:\n",
            "\nvolumes:\n"
            "  h24_mail_messages: {}\n"
            "  h24_mail_index: {}\n"
            "\nnetworks:\n",
            1,
        )
    smtp_start = compose_text.index("    h24-mail-smtp:\n")
    smtp_end = compose_text.find("\n    h24-mail-", smtp_start + 1)
    if smtp_end == -1:
        smtp_end = len(compose_text)
    smtp_service = compose_text[smtp_start:smtp_end]
    queue_volume = re.search(r"(?m)^        - \S+:/queue\s*$", smtp_service)
    if queue_volume is None:
        raise RuntimeError("Could not find the Mailu SMTP queue bind mount in generated Compose")
    smtp_service = smtp_service[:queue_volume.start()] + smtp_service[queue_volume.end():]
    if "      environment:\n" not in smtp_service:
        raise RuntimeError("Could not insert the Mailu SMTP temporary queue mount")
    smtp_service = smtp_service.replace(
        "      environment:\n", "      tmpfs:\n        - /queue\n      environment:\n", 1
    )
    compose_text = compose_text[:smtp_start] + smtp_service + compose_text[smtp_end:]
    compose_path.write_text(compose_text, encoding="utf-8")

    print(f"SEED Compose project: {output}")
    print(f"Live market dashboard: http://localhost:{args.host_port}/?live=1&symbol=AMZ")
    print(f"Internet Map: http://localhost:{INTERNET_MAP_PORT}/")
    print("The demo runner will create bank-linked agent accounts and wait for the dashboard's Start agent actions button.")
    print("Set LLM_API_KEY and LLM_MODEL in examples/H24_stock_market/.env before starting the demo runner.")
    print("QuantReplay simulator images target AMD64; Docker Desktop on ARM hosts may use emulation.")


if __name__ == "__main__":
    main()
