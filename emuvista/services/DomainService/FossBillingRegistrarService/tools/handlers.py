"""Simulated domain registration, nameserver management and DNS hosting."""

import fcntl
import hashlib
import ipaddress
import json
import os
import re
import time
from decimal import Decimal
from html.parser import HTMLParser
from http.client import HTTPException
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    ProxyHandler,
    Request,
    build_opener,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Customer:
    def __init__(self, config):
        self.origin = config["registrar_url"].rstrip("/")
        self.cookies = CookieJar()
        self.http = build_opener(
            ProxyHandler({}), HTTPCookieProcessor(self.cookies), NoRedirect()
        )
        self.request("/")
        self.api(
            "guest/client/login",
            {"email": config["email"], "password": config["password"]},
        )

    def request(self, path, fields=None):
        headers = {}
        for cookie in self.cookies:
            if cookie.name in ("fossbilling_csrf", "csrf_token"):
                headers["X-CSRF-Token"] = unquote(cookie.value)
        body = None if fields is None else urlencode(fields).encode()
        with self.http.open(
            Request(self.origin + path, data=body, headers=headers), timeout=30
        ) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError("Response exceeds limit")
            return raw.decode()

    def api(self, path, fields):
        response = json.loads(self.request("/api/" + path, fields))
        if response.get("error"):
            raise ValueError("Registrar rejected request")
        return response["result"]


class PaymentForm(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "iframe" and "srcdoc" in attrs:
            nested = PaymentForm()
            nested.feed(attrs["srcdoc"])
            self.action, self.fields = nested.action, nested.fields
        elif tag == "form":
            self.action = attrs.get("action")
        elif tag == "input" and attrs.get("name"):
            self.fields[attrs["name"]] = attrs.get("value", "")


def domain_name(value):
    domain = value.lower().rstrip(".")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z]{2,63}", domain):
        raise ValueError("Provide a second-level ASCII domain, such as example.com")
    return domain


def journal_path(config, domain):
    key = hashlib.sha256(
        (config["registrar_url"] + "\n" + config["email"] + "\n" + domain).encode()
    ).hexdigest()
    root = Path(config.get("state_dir", "/home/emuvista-agent/domain-purchases"))
    root.mkdir(parents=True, exist_ok=True)
    return root / (key + ".json")


def save(path, state):
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w") as stream:
        os.chmod(temporary, 0o600)
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def report(state):
    # Invoice hashes and signed forms are bearer secrets, never return them.
    return {
        key: state[key]
        for key in (
            "domain",
            "stage",
            "successful",
            "outcome_unknown",
            "order_id",
            "invoice_id",
            "order_status",
            "invoice_status",
            "amount",
            "currency",
            "error",
        )
        if key in state
    }


def purchase(arguments, context):
    domain = domain_name(arguments["domain"])
    config = _settings(context)
    if domain.split(".")[-1] not in config.get("tlds", ["com", "net"]):
        raise ValueError("Domain suffix is not offered by this registrar configuration")
    path = journal_path(config, domain)
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            result = report(json.loads(path.read_text()))
            result["reused"] = True
            result["next_action"] = (
                "Use domain_purchase.status; no new order or payment was submitted."
            )
            return result
        state = {
            "domain": domain,
            "stage": "login",
            "successful": False,
            "outcome_unknown": False,
        }
        try:
            customer = Customer(config)
            gateways = customer.api("guest/invoice/gateways", {"format": "pairs"})
            gateway = next(
                key for key, title in gateways.items() if title.lower() == "fakepayment"
            )
            products = customer.api("guest/product/get_list", {"per_page": 100})["list"]
            product = next(item["id"] for item in products if item["type"] == "domain")
            sld, tld = domain.split(".", 1)
            state["stage"] = "cart"
            customer.api(
                "guest/cart/add_item",
                {
                    "id": product,
                    "action": "register",
                    "register_sld": sld,
                    "register_tld": "." + tld,
                    "register_years": 1,
                },
            )
            # Save BEFORE checkout: after a crash we must not silently submit again.
            state.update(stage="checkout", outcome_unknown=True)
            save(path, state)
            checkout = customer.api("client/cart/checkout", {"gateway_id": gateway})
            state["order_id"] = checkout["order_id"]
            state["invoice_hash"] = checkout.get("invoice_hash")
            save(path, state)
            if not state["invoice_hash"]:
                raise ValueError("Expected an unpaid invoice")
            invoice = customer.api("guest/invoice/get", {"hash": state["invoice_hash"]})
            state.update(invoice_id=invoice["id"], invoice_status=invoice["status"])
            payment = customer.api(
                "guest/invoice/payment",
                {"hash": state["invoice_hash"], "gateway_id": gateway},
            )
            form = PaymentForm()
            form.feed(payment["result"])
            expected = config["payment_url"].rstrip("/") + "/pay"
            if form.action != expected or form.fields.get("invoice") != str(
                invoice["id"]
            ):
                raise ValueError("Payment destination or invoice mismatch")
            callback, registrar = (
                urlsplit(form.fields["notify"]),
                urlsplit(config["registrar_url"]),
            )
            if (callback.scheme, callback.netloc) != (
                registrar.scheme,
                registrar.netloc,
            ):
                raise ValueError("Payment callback origin mismatch")
            amount = Decimal(form.fields["amount"])
            currency = form.fields["currency"]
            if (
                not amount.is_finite()
                or amount <= 0
                or currency != config.get("currency", "USD")
            ):
                raise ValueError("Invalid payment amount or currency")
            state.update(amount=str(amount), currency=currency)
            if amount * 100 > arguments["max_amount_minor"]:
                state.update(
                    stage="payment_limit",
                    outcome_unknown=False,
                    error="amount_exceeds_limit",
                )
                save(path, state)
                return report(state)
            state["stage"] = "payment"
            save(path, state)
            fields = {
                k: form.fields[k]
                for k in ("invoice", "amount", "currency", "notify", "signature")
            }
            fields["action"] = "confirm"
            # Separate opener: never forward registrar cookies to payment service.
            with build_opener(ProxyHandler({}), NoRedirect()).open(
                Request(expected, data=urlencode(fields).encode()), timeout=30
            ) as response:
                response.read(4096)
            state["stage"] = "verification"
            save(path, state)
            deadline = time.monotonic() + 60
            while True:
                invoice = customer.api(
                    "guest/invoice/get", {"hash": state["invoice_hash"]}
                )
                order = customer.api("client/order/get", {"id": state["order_id"]})
                state.update(
                    invoice_status=invoice["status"], order_status=order["status"]
                )
                if invoice["status"] == "paid" and order["status"] == "active":
                    state.update(
                        successful=True, outcome_unknown=False, stage="complete"
                    )
                    break
                if time.monotonic() >= deadline:
                    state["stage"] = "pending"
                    break
                time.sleep(2)
            save(path, state)
        except Exception:
            # Do not echo cookies, credentials, invoice hashes or signed payment fields.
            state["error"] = "purchase_not_confirmed"
            if path.exists():
                save(path, state)
        return report(state)


def status(arguments, context):
    domain = domain_name(arguments["domain"])
    config = _settings(context)
    path = journal_path(config, domain)
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not path.exists():
            return {
                "domain": domain,
                "successful": False,
                "stage": "no_local_order",
                "outcome_unknown": False,
            }
        state = json.loads(path.read_text())
        if not state.get("order_id"):
            result = report(state)
            result["next_action"] = (
                "Check the registrar portal; checkout may have occurred. Do not resubmit."
            )
            return result
        try:
            customer = Customer(config)
            order = customer.api("client/order/get", {"id": state["order_id"]})
            state["order_status"] = order["status"]
            if state.get("invoice_hash"):
                invoice = customer.api(
                    "guest/invoice/get", {"hash": state["invoice_hash"]}
                )
                state["invoice_status"] = invoice["status"]
            state["successful"] = (
                state.get("invoice_status") == "paid"
                and state["order_status"] == "active"
            )
            if state["successful"]:
                state.update(stage="complete", outcome_unknown=False)
                state.pop("error", None)
            save(path, state)
            return report(state)
        except Exception:
            result = report(state)
            result.update(successful=False, error="status_unavailable")
            return result


REGISTRAR_READ_ERRORS = (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError)


class PrecheckError(Exception):
    """A safe, actionable error detected before any write."""

    def __init__(self, error, next_action, **details):
        super().__init__(error)
        self.result = {
            "successful": False, "outcome_unknown": False, "propagation_verified": False,
            "error": error, "next_action": next_action, **details,
        }


def _order_domain_hint(order):
    # Avoid reading every zone in a large account. Localized order titles are unreliable.
    config = order.get("config") or {}
    if order["service_type"] == "dns":
        return config.get("domain_name")
    action = config.get("action", "register")
    sld, tld = config.get(action + "_sld"), config.get(action + "_tld")
    return sld + "." + tld.lstrip(".") if sld and tld else None


def _active_service(customer, domain, kind):
    """Resolve one service from the current customer, including portal orders."""
    page = 1
    match = None
    while True:
        orders = customer.api("client/order/get_list", {
            "type": kind, "status": "active", "page": page, "per_page": 100,
        })
        for order in orders["list"]:
            if order["service_type"] != kind or order["status"] != "active":
                continue
            hint = _order_domain_hint(order)
            if hint and hint.lower().rstrip(".") != domain:
                continue
            order_id = order["id"]
            service = customer.api("client/order/service", {"id": order_id})
            actual = service["domain_name" if kind == "dns" else "domain"]
            if actual.lower().rstrip(".") != domain:
                continue
            if match is not None and match[0] != order_id:
                raise PrecheckError("multiple_active_orders",
                                     "Resolve duplicate active orders in the registrar portal.")
            match = order_id, service
        if page >= orders["pages"]:
            break
        page += 1
    if match is None:
        if kind == "dns":
            raise PrecheckError("hosting_not_active",
                                 "Check the domain and DNS Hosting status for this account.")
        raise PrecheckError("registration_not_active",
                             "Check the domain and registration status for this account.")
    return match


def set_nameservers(arguments, context):
    """Replace NS for an owned active domain order; does not create glue or zones."""
    domain = domain_name(arguments["domain"])
    nameservers = arguments["nameservers"]
    if not 2 <= len(nameservers) <= 4:
        raise ValueError("Provide two to four nameserver hostnames")
    normalized = []
    for value in nameservers:
        name = value.lower().rstrip(".")
        if len(name) > 253 or "." not in name or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in name.split(".")
        ):
            raise ValueError("Invalid nameserver hostname")
        normalized.append(name)
    if len(set(normalized)) != len(normalized):
        raise ValueError("Nameserver hostnames must be distinct")
    try:
        customer = Customer(_settings(context))
        order_id, _ = _active_service(customer, domain, "domain")
    except PrecheckError as error:
        return dict(error.result, domain=domain)
    except REGISTRAR_READ_ERRORS:
        return {"successful": False, "outcome_unknown": False,
                "domain": domain, "error": "registration_unavailable"}
    fields = {"order_id": order_id, "ns1": normalized[0],
              "ns2": normalized[1], "ns3": "", "ns4": ""}
    if len(normalized) >= 3:
        fields["ns3"] = normalized[2]
    if len(normalized) == 4:
        fields["ns4"] = normalized[3]
    try:
        accepted = customer.api("client/servicedomain/update_nameservers", fields)
    except Exception:  # noqa: BLE001 - Never retry an uncertain write or expose response data.
        return {"successful": False, "outcome_unknown": True,
                "domain": domain, "error": "nameserver_update_not_confirmed",
                "next_action": "Inspect the registrar portal and DNS before retrying."}
    return {"successful": accepted is True, "outcome_unknown": accepted is not True,
            "domain": domain, "nameservers": normalized,
            "propagation_verified": False}


def hosting_purchase(arguments, context):
    domain = domain_name(arguments["domain"])
    config = _settings(context)
    path = journal_path(config, domain).with_suffix(".hosting.json")
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists():
            result = report(json.loads(path.read_text()))
            result["reused"] = True
            result["next_action"] = (
                "Use domain_purchase.hosting_status; no new order or payment was submitted."
            )
            return result
        state = {
            "domain": domain,
            "stage": "login",
            "successful": False,
            "outcome_unknown": False,
        }
        try:
            customer = Customer(config)
            gateways = customer.api("guest/invoice/gateways", {"format": "pairs"})
            gateway = next(
                key for key, title in gateways.items() if title.lower() == "fakepayment"
            )
            products = customer.api("guest/product/get_list", {"per_page": 100})["list"]
            candidates = [item["id"] for item in products if item["type"] == "dns"]
            if len(candidates) != 1:
                raise ValueError("Expected exactly one DNS Hosting product")
            state["stage"] = "cart"
            customer.api("guest/cart/add_item", {"id": candidates[0], "domain_name": domain})
            # Save BEFORE checkout: after a crash we must not silently submit again.
            state.update(stage="checkout", outcome_unknown=True)
            save(path, state)
            checkout = customer.api("client/cart/checkout", {"gateway_id": gateway})
            state["order_id"] = checkout["order_id"]
            state["invoice_hash"] = checkout.get("invoice_hash")
            if not state["invoice_hash"]:
                state["invoice_status"] = "not_required"
            save(path, state)
            if state["invoice_hash"]:
                invoice = customer.api("guest/invoice/get", {"hash": state["invoice_hash"]})
                state.update(invoice_id=invoice["id"], invoice_status=invoice["status"])
                payment = customer.api(
                    "guest/invoice/payment",
                    {"hash": state["invoice_hash"], "gateway_id": gateway},
                )
                form = PaymentForm()
                form.feed(payment["result"])
                expected = config["payment_url"].rstrip("/") + "/pay"
                if form.action != expected or form.fields.get("invoice") != str(
                    invoice["id"]
                ):
                    raise ValueError("Payment destination or invoice mismatch")
                callback, registrar = (
                    urlsplit(form.fields["notify"]),
                    urlsplit(config["registrar_url"]),
                )
                if (callback.scheme, callback.netloc) != (
                    registrar.scheme,
                    registrar.netloc,
                ):
                    raise ValueError("Payment callback origin mismatch")
                amount = Decimal(form.fields["amount"])
                currency = form.fields["currency"]
                if (
                    not amount.is_finite()
                    or amount <= 0
                    or currency != config.get("currency", "USD")
                ):
                    raise ValueError("Invalid payment amount or currency")
                state.update(amount=str(amount), currency=currency)
                if amount * 100 > arguments["max_amount_minor"]:
                    state.update(
                        stage="payment_limit",
                        outcome_unknown=False,
                        error="amount_exceeds_limit",
                    )
                    save(path, state)
                    return report(state)
                state["stage"] = "payment"
                save(path, state)
                fields = {
                    k: form.fields[k]
                    for k in ("invoice", "amount", "currency", "notify", "signature")
                }
                fields["action"] = "confirm"
                # Separate opener: never forward registrar cookies to payment service.
                with build_opener(ProxyHandler({}), NoRedirect()).open(
                    Request(expected, data=urlencode(fields).encode()), timeout=30
                ) as response:
                    response.read(4096)
            else:
                state.update(invoice_status="not_required", amount="0", currency=config.get("currency", "USD"))
            state["stage"] = "verification"
            save(path, state)
            deadline = time.monotonic() + 60
            while True:
                if state["invoice_hash"]:
                    invoice = customer.api("guest/invoice/get", {"hash": state["invoice_hash"]})
                    state["invoice_status"] = invoice["status"]
                order = customer.api("client/order/get", {"id": state["order_id"]})
                state["order_status"] = order["status"]
                if state["invoice_status"] in ("paid", "not_required") and order["status"] == "active":
                    state.update(
                        successful=True, outcome_unknown=False, stage="complete"
                    )
                    break
                if time.monotonic() >= deadline:
                    state["stage"] = "pending"
                    break
                time.sleep(2)
            save(path, state)
        except Exception:
            # Do not echo cookies, credentials, invoice hashes or signed payment fields.
            state["error"] = "hosting_purchase_not_confirmed"
            if path.exists():
                save(path, state)
        return report(state)


def hosting_status(arguments, context):
    domain = domain_name(arguments["domain"])
    config = _settings(context)
    path = journal_path(config, domain).with_suffix(".hosting.json")
    with open(path.with_suffix(".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not path.exists():
            return {
                "domain": domain,
                "successful": False,
                "stage": "no_local_order",
                "outcome_unknown": False,
            }
        state = json.loads(path.read_text())
        if not state.get("order_id"):
            result = report(state)
            result["next_action"] = (
                "Check the registrar portal; checkout may have occurred. Do not resubmit."
            )
            return result
        try:
            customer = Customer(config)
            order = customer.api("client/order/get", {"id": state["order_id"]})
            state["order_status"] = order["status"]
            if state.get("invoice_hash"):
                invoice = customer.api(
                    "guest/invoice/get", {"hash": state["invoice_hash"]}
                )
                state["invoice_status"] = invoice["status"]
            state["successful"] = (
                state.get("invoice_status") in ("paid", "not_required")
                and state["order_status"] == "active"
            )
            if state["successful"]:
                state.update(stage="complete", outcome_unknown=False)
                state.pop("error", None)
            save(path, state)
            return report(state)
        except Exception:
            result = report(state)
            result.update(successful=False, error="status_unavailable")
            return result


def _host(name, domain):
    """Use one relative spelling for both FOSSBilling rows and agent inputs."""
    host = name.strip().lower()
    if host == "@" or host.removesuffix(".") == domain:
        return "@"
    if host.removesuffix(".").endswith("." + domain):
        host = host.removesuffix(".").removesuffix("." + domain)
    if (len(host + "." + domain) > 253
            or not re.fullmatch(r"(?:\*|[a-z0-9_-]{1,63})(?:\.[a-z0-9_-]{1,63})*", host)):
        raise PrecheckError("invalid_record_name",
                             "Use @, a relative host, or a full name in this zone.")
    return host


def _records(service, domain):
    if domain_name(service["domain_name"]) != domain or not isinstance(service["records"], list):
        raise ValueError("Unexpected DNS Hosting service")
    return [dict(row, host=_host(row["host"] or "@", domain), type=row["type"].upper())
            for row in service["records"]]


def _public_records(records):
    return [{key: row[key] for key in ("host", "type", "value", "ttl", "priority") if key in row}
            for row in records]


def _matching_records(records, name, kind):
    return [row for row in records
            if (name is None or row["host"] == name) and (kind is None or row["type"] == kind)]


def dns_list(arguments, context):
    """List registrar-managed records, not recursive DNS lookup results."""
    domain = domain_name(arguments["domain"])
    try:
        _, service = _active_service(Customer(_settings(context)), domain, "dns")
        name = _host(arguments["record_name"], domain) if "record_name" in arguments else None
        records = _matching_records(_records(service, domain), name, arguments.get("record_type"))
        return {"successful": True, "outcome_unknown": False, "domain": domain,
                "records": _public_records(records), "propagation_verified": False}
    except PrecheckError as error:
        return dict(error.result, domain=domain)
    except REGISTRAR_READ_ERRORS:
        return {"successful": False, "outcome_unknown": False,
                "error": "dns_records_unavailable", "propagation_verified": False,
                "next_action": "Check access to the registrar and retry dns_list."}


def _select_record(matches, arguments, selector):
    if selector in arguments:
        matches = [row for row in matches if row["value"] == arguments[selector]]
    if not matches:
        raise PrecheckError("record_not_found", "Check the current record with dns_list.")
    if len(matches) > 1:
        values = [row["value"] for row in matches]
        action = (f"Specify {selector} to select one current value."
                  if len(set(values)) > 1 else "Resolve duplicate values in the registrar portal.")
        raise PrecheckError("multiple_records_found", action, candidates=values)
    return matches[0]


def _write_fields(order_id, records, domain, arguments, operation):
    # Only send provider fields. Selectors are used locally, never passed through.
    if ("record_id" in arguments or "order_id" in arguments
            or not arguments.get("record_name") or not arguments.get("record_type")):
        raise PrecheckError("invalid_selector", "Use domain, record_name and record_type without IDs.")
    fields = {"order_id": order_id}
    name = _host(arguments["record_name"], domain)
    kind = arguments["record_type"]
    if operation == "add":
        fields.update(record_name=name, record_type=kind, record_ttl=arguments.get("record_ttl", 3600))
    else:
        selector = "old_value" if operation == "update" else "record_value"
        row = _select_record(_matching_records(records, name, kind), arguments, selector)
        fields["record_id"] = row["id"]
        if operation == "del":
            return fields
        fields["record_ttl"] = arguments.get("record_ttl", row["ttl"])

    value = arguments["record_value"]
    if kind in ("A", "AAAA"):
        try:
            address = ipaddress.ip_address(value)
            if address.version != (4 if kind == "A" else 6):
                raise ValueError
        except ValueError:
            raise PrecheckError("invalid_record_value",
                                 f"Provide a valid IP address for {kind}.") from None
    if not value and kind != "TXT":
        raise PrecheckError("invalid_record_value", "Provide a nonempty record value.")
    fields["record_value"] = value
    if "record_priority" in arguments:
        if kind != "MX":
            raise PrecheckError("invalid_record_priority", "Priority applies only to MX records.")
        fields["record_priority"] = arguments["record_priority"]
    return fields


def _dns_write(arguments, context, operation):
    domain = domain_name(arguments["domain"])
    try:
        customer = Customer(_settings(context))
        order_id, service = _active_service(customer, domain, "dns")
        fields = _write_fields(order_id, _records(service, domain), domain, arguments, operation)
    except PrecheckError as error:
        return dict(error.result, domain=domain)
    except REGISTRAR_READ_ERRORS:
        return {"successful": False, "outcome_unknown": False, "error": "dns_precheck_failed",
                "propagation_verified": False,
                "next_action": "Check the current records with domain_purchase.dns_list."}
    try:
        if customer.api("client/servicedns/" + operation, fields) is not True:
            raise ValueError("Write was not confirmed")
    except Exception:  # noqa: BLE001 - Never retry an uncertain write or expose response data.
        return {"successful": False, "outcome_unknown": True, "error": "dns_write_not_confirmed",
                "propagation_verified": False,
                "next_action": "Use domain_purchase.dns_list to inspect current records before retrying."}
    # An accepted mutation remains accepted even if the subsequent read fails.
    result = {"successful": True, "outcome_unknown": False, "domain": domain,
              "operation": operation, "propagation_verified": False, "records_readback": False}
    try:
        service = customer.api("client/order/service", {"id": order_id})
        result.update(records=_public_records(_records(service, domain)), records_readback=True)
    except Exception:  # noqa: BLE001 - Readback failure must not turn acceptance into failure.
        result["next_action"] = "Write accepted; use domain_purchase.dns_list to read records. Do not resubmit the write."
    return result


def dns_add(arguments, context):
    return _dns_write(arguments, context, "add")


def dns_update(arguments, context):
    return _dns_write(arguments, context, "update")


def dns_delete(arguments, context):
    return _dns_write(arguments, context, "del")


def _settings(context):
    """Read per-person credentials from the current AgentService persona."""
    if hasattr(context, "accounts"):
        return context.accounts["domain_purchase"]
    return context.service("domain_purchase")
