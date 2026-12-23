"""Linked cards and reconciled transfers between bank and trading accounts."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from cryptography.fernet import Fernet

from .db import connection
from .settings import settings


logger = logging.getLogger(__name__)


class BankRequestError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _provider(alias: str) -> dict:
    provider = settings.bank_providers.get(alias)
    if not isinstance(provider, dict):
        raise ValueError("This bank is not connected to Stock Service")
    return provider


def _request(url: str, *, method="GET", headers=None, body=None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=20) as response:
            return json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        message = error.read(8192).decode(errors="replace")
        raise BankRequestError(error.code, message or "Bank request failed") from None
    except (OSError, TimeoutError, ValueError) as error:
        raise BankRequestError(503, "Bank is temporarily unavailable") from error


def _token(provider: dict, fields: dict[str, str]) -> dict:
    credentials = base64.b64encode(
        (provider["clientId"] + ":" + provider["clientSecret"]).encode()
    ).decode()
    request = urllib.request.Request(
        provider["apiURL"].rstrip("/") + "/oauth2/token",
        data=urllib.parse.urlencode(fields).encode(),
        headers={"Authorization": "Basic " + credentials,
                 "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=20) as response:
            return json.loads(response.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        raise BankRequestError(error.code, "Bank authorization failed") from None
    except (OSError, TimeoutError, ValueError) as error:
        raise BankRequestError(503, "Bank authorization is temporarily unavailable") from error


def _bank(provider: dict, path: str, access_token: str, *, method="GET", body=None, extra_headers=None) -> dict:
    headers = {"Authorization": "Bearer " + access_token, **(extra_headers or {})}
    return _request(provider["apiURL"].rstrip("/") + path, method=method,
                    headers=headers, body=body)


def _fernet() -> Fernet:
    if not settings.token_encryption_key:
        raise RuntimeError("Stock Service token encryption is not configured")
    return Fernet(settings.token_encryption_key.encode())


def begin_link(account: dict, bank_alias: str, card_id: str, card_number: str) -> dict:
    if not re.fullmatch(r"[0-9]{16,19}", card_number):
        raise ValueError("Bank card could not be verified")
    provider = _provider(bank_alias)
    client_token = _token(provider, {
        "grant_type": "client_credentials", "scope": "openbanking:consents"
    })["access_token"]
    consent = _bank(provider, "/openbanking/account-access-consents/cards", client_token,
                    method="POST", body={"cardNumber": card_number, "walletOwnerEmail": account["email"]})
    if str(consent.get("cardId")) != str(card_id):
        raise ValueError("Bank card does not match the selected card")
    if consent.get("currency") != "USD":
        raise ValueError("This trading account accepts USD cards only")
    redirect_uri = provider["redirectURIs"][0]
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    with connection() as conn:
        conn.execute(
            """INSERT INTO stock_bank_link_attempts
                 (state, account_id, bank_alias, card_id, consent_id, verifier, redirect_uri, expires_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (state, account["id"], bank_alias, str(card_id), consent["consentId"],
             verifier, redirect_uri, expires_at),
        )
    authorization = urllib.parse.urlencode({
        "response_type": "code", "client_id": provider["clientId"],
        "redirect_uri": redirect_uri, "scope": "openbanking:cards.read openbanking:payments",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "consent_id": consent["consentId"],
    })
    return {"state": state,
            "authorization_url": provider["apiURL"].rstrip("/") + "/oauth2/authorize?" + authorization,
            "redirect_uri": redirect_uri, "card_id": str(card_id), "bank": bank_alias}


def complete_link(account: dict, state: str, code: str) -> dict:
    with connection() as conn:
        attempt = conn.execute(
            """SELECT * FROM stock_bank_link_attempts
               WHERE state = %s AND account_id = %s FOR UPDATE""",
            (state, account["id"]),
        ).fetchone()
        if attempt is None or attempt["expires_at"] <= datetime.now(timezone.utc):
            raise ValueError("Bank linking request expired or belongs to another account")
        conn.execute("DELETE FROM stock_bank_link_attempts WHERE state = %s", (state,))
    provider = _provider(attempt["bank_alias"])
    tokens = _token(provider, {
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": attempt["redirect_uri"], "code_verifier": attempt["verifier"],
    })
    access_token = tokens["access_token"]
    card = _bank(provider, "/openbanking/cards/current", access_token)
    if (str(card.get("cardId")) != attempt["card_id"]
            or card.get("currency") not in provider["currencies"]
            or card.get("currency") != "USD"):
        _bank(provider, "/openbanking/cards/current/revoke", access_token, method="POST", body={})
        raise ValueError("Bank authorization returned another card or currency")
    link_id = uuid.uuid4()
    encrypted = _fernet().encrypt(json.dumps(tokens).encode()).decode()
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(1, int(tokens.get("expires_in", 0))))
    try:
        with connection() as conn:
            linked = conn.execute(
                """INSERT INTO stock_bank_links
                     (id, account_id, bank_alias, card_id, card_type, masked_card,
                      currency, encrypted_tokens, expires_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (account_id, bank_alias, card_id) DO UPDATE
                     SET active = TRUE, encrypted_tokens = EXCLUDED.encrypted_tokens,
                         expires_at = EXCLUDED.expires_at
                     WHERE NOT stock_bank_links.active
                   RETURNING id""",
                (link_id, account["id"], attempt["bank_alias"], attempt["card_id"],
                 card["type"], card["maskedCard"], card["currency"], encrypted, expires_at),
            ).fetchone()
            if not linked:
                raise ValueError("This card is already linked. Choose it from your linked cards.")
    except Exception:
        try:
            _bank(provider, "/openbanking/cards/current/revoke", access_token, method="POST", body={})
        except BankRequestError:
            pass
        raise
    return {"id": str(linked["id"]), "bank": attempt["bank_alias"], "type": card["type"],
            "masked_card": card["maskedCard"], "currency": card["currency"], "available": True}


def _link_access(conn, link: dict) -> tuple[dict, str]:
    # Callers lock this link while rotating its single-use refresh token.
    provider = _provider(link["bank_alias"])
    tokens = json.loads(_fernet().decrypt(link["encrypted_tokens"].encode()))
    if link["expires_at"] <= datetime.now(timezone.utc) + timedelta(seconds=30):
        if not tokens.get("refresh_token"):
            raise BankRequestError(401, "Reconnect this bank card to continue")
        old_tokens = tokens
        tokens = _token(provider, {"grant_type": "refresh_token", "refresh_token": old_tokens["refresh_token"]})
        if not tokens.get("refresh_token"):
            tokens["refresh_token"] = old_tokens["refresh_token"]
        encrypted = _fernet().encrypt(json.dumps(tokens).encode()).decode()
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(1, int(tokens.get("expires_in", 0))))
        conn.execute(
            "UPDATE stock_bank_links SET encrypted_tokens = %s, expires_at = %s WHERE id = %s AND active",
            (encrypted, expires_at, link["id"]),
        )
    return provider, tokens["access_token"]


def list_links(account: dict) -> list[dict]:
    with connection() as conn:
        links = conn.execute(
            """SELECT id, bank_alias, card_id, card_type, masked_card, currency,
                      encrypted_tokens, expires_at, active
               FROM stock_bank_links WHERE account_id = %s AND active ORDER BY created_at FOR UPDATE""",
            (account["id"],),
        ).fetchall()
        result = []
        for link in links:
            item = {"id": str(link["id"]), "bank": link["bank_alias"], "card_id": link["card_id"],
                    "type": link["card_type"], "masked_card": link["masked_card"],
                    "currency": link["currency"].strip(), "available": False}
            try:
                provider, access = _link_access(conn, link)
                card = _bank(provider, "/openbanking/cards/current", access)
                item["available"] = (str(card.get("cardId")) == link["card_id"]
                                     and card.get("currency") == item["currency"])
            except BankRequestError:
                pass
            result.append(item)
        return result


def unlink(account: dict, link_id: uuid.UUID) -> None:
    with connection() as conn:
        link = conn.execute(
            """SELECT * FROM stock_bank_links
               WHERE id = %s AND account_id = %s AND active FOR UPDATE""",
            (link_id, account["id"]),
        ).fetchone()
        if link is None:
            raise ValueError("Linked bank card not found")
        pending = conn.execute(
            """SELECT 1 FROM stock_cash_deposits
               WHERE bank_link_id = %s AND status IN ('REQUESTED', 'PENDING', 'NEEDS_REVIEW') LIMIT 1""",
            (link_id,),
        ).fetchone()
        if pending:
            raise ValueError("Wait for outstanding bank transfers to settle before unlinking this card")
        provider, access = _link_access(conn, link)
        _bank(provider, "/openbanking/cards/current/revoke", access, method="POST", body={})
        conn.execute(
            "UPDATE stock_bank_links SET active = FALSE, encrypted_tokens = '' WHERE id = %s",
            (link_id,),
        )


def _post(conn, transfer: dict, kind: str, balance: Decimal, reserved: Decimal) -> None:
    """Write the cash change and its ledger entry in the same transaction."""
    changed = conn.execute(
        """UPDATE stock_cash_accounts
           SET balance = balance + %s, reserved = reserved + %s, updated_at = now()
           WHERE account_id = %s AND currency = %s AND balance + %s >= reserved + %s
           RETURNING account_id""",
        (balance, reserved, transfer["account_id"], transfer["currency"], balance, reserved),
    ).fetchone()
    if not changed:
        raise ValueError("Insufficient available USD. Check available cash and open buy orders.")
    entry_id = transfer["id"] if kind in ("DEPOSIT", "WITHDRAWAL") else uuid.uuid4()
    conn.execute(
        """INSERT INTO stock_cash_ledger
             (entry_id, account_id, entry_type, balance_delta, reserved_delta, external_reference)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (entry_id, transfer["account_id"], kind, balance, reserved, f"bank-{kind.lower()}:{transfer['id']}"),
    )


def _submit(account: dict, request_id: uuid.UUID, link_id: uuid.UUID, amount: Decimal, direction: str) -> dict:
    if not amount.is_finite() or not 0 < amount <= 1_000_000 or amount != amount.quantize(Decimal("0.01")):
        raise ValueError("Enter a positive USD amount up to 1000000 with at most two decimals.")
    # Persist the intent and any hold before asking the bank to move money.
    with connection() as conn:
        link = conn.execute(
            "SELECT active, currency FROM stock_bank_links WHERE id = %s AND account_id = %s FOR UPDATE",
            (link_id, account["id"]),
        ).fetchone()
        if not link:
            raise ValueError("Linked bank card not found")
        transfer = conn.execute(
            """INSERT INTO stock_cash_deposits (id, account_id, bank_link_id, amount, currency, direction, status)
               VALUES (%s, %s, %s, %s, %s, %s, 'REQUESTED') ON CONFLICT (id) DO NOTHING RETURNING *""",
            (request_id, account["id"], link_id, amount, link["currency"], direction),
        ).fetchone()
        if transfer is None:
            existing = conn.execute(
                """SELECT 1 FROM stock_cash_deposits
                   WHERE id = %s AND account_id = %s AND bank_link_id = %s AND amount = %s AND direction = %s""",
                (request_id, account["id"], link_id, amount, direction),
            ).fetchone()
            if not existing:
                raise ValueError("This request number was already used for a different transfer.")
        else:
            if not link["active"] or link["currency"] != "USD":
                raise ValueError("Choose an active linked USD card.")
            if conn.execute("SELECT 1 FROM stock_cash_ledger WHERE entry_id = %s", (request_id,)).fetchone():
                raise ValueError("This request number was already used for a different transaction.")
            conn.execute("INSERT INTO stock_cash_accounts (account_id) VALUES (%s) ON CONFLICT DO NOTHING",
                         (account["id"],))
            if direction == "WITHDRAWAL":
                _post(conn, transfer, "RESERVE", Decimal(0), amount)
    if transfer:
        _reconcile(request_id)
    return _status(account, request_id, direction)


def _bank_result(conn, transfer: dict, link: dict) -> tuple[str, int | None]:
    provider = _provider(link["bank_alias"])
    payout = transfer["direction"] == "WITHDRAWAL"
    request_id = str(transfer["id"])
    expected = {
        "cardId": link["card_id"], "amount": format(transfer["amount"], ".2f"),
        "currency": transfer["currency"].strip(), "payeeId": "stock:" + str(transfer["account_id"]),
        "payeeName": "Stock Service",
        "description": "Cash withdrawal from Stock Service" if payout else "Cash deposit to Stock Service",
    }
    client_token = _token(provider, {"grant_type": "client_credentials", "scope": "openbanking:payments"})["access_token"]
    # Look up the original receipt first, including after a timeout or process restart.
    try:
        receipt = _bank(provider, "/openbanking/payments/" + request_id, client_token)
    except BankRequestError as error:
        # A missing payment is reported as HTTP 409 by the bank consumer.
        try:
            missing = error.status == 409 and json.loads(str(error)).get("code") == (
                "error.msg.consumer.openbanking.payment.invalid"
            )
        except (AttributeError, ValueError):
            missing = False
        if transfer["status"] == "NEEDS_REVIEW" or not (missing or error.status == 404):
            raise
        headers = {"Idempotency-Key": request_id}
        path = "/openbanking/payments"
        if payout:
            path += "/payouts"
            headers["X-Payout-Client-Token"] = client_token
        try:
            _, access = _link_access(conn, link)
            receipt = _bank(provider, path, access, method="POST", body=expected, extra_headers=headers)
        except BankRequestError as refused:
            if refused.status in (400, 401, 403, 404, 405, 422):
                return "DECLINED", None
            raise

    redirect = urllib.parse.urlsplit(provider["redirectURIs"][0])
    try:
        matches = (
            receipt["id"] == request_id
            and receipt["clientId"] == provider["clientId"]
            and receipt["platform"] == redirect.scheme + "://" + redirect.netloc
            and receipt["payout"] is payout
            and Decimal(str(receipt["amount"])) == transfer["amount"]
            and all(receipt[key] == expected[key]
                    for key in ("cardId", "payeeId", "payeeName", "description", "currency"))
        )
    except (KeyError, TypeError, ArithmeticError):
        matches = False
    if not matches or receipt.get("status") == "needs_review":
        return "NEEDS_REVIEW", None
    if receipt.get("status") == "declined":
        return "DECLINED", None
    if receipt.get("status") == "completed":
        transaction_id = receipt.get("transactionId")
        if type(transaction_id) is int and transaction_id > 0:
            return "COMPLETED", transaction_id
        return "NEEDS_REVIEW", None
    return "PENDING", None


def _reconcile(request_id: uuid.UUID) -> None:
    # Only one worker settles this transfer. An ambiguous bank result keeps the hold.
    with connection() as conn:
        transfer = conn.execute(
            """SELECT * FROM stock_cash_deposits
               WHERE id = %s AND status IN ('REQUESTED', 'PENDING', 'NEEDS_REVIEW')
               FOR UPDATE SKIP LOCKED""",
            (request_id,),
        ).fetchone()
        if not transfer:
            return
        link = conn.execute(
            """SELECT * FROM stock_bank_links
               WHERE id = %s AND account_id = %s AND active FOR UPDATE""",
            (transfer["bank_link_id"], transfer["account_id"]),
        ).fetchone()
        status, transaction_id = "NEEDS_REVIEW", None
        if link:
            try:
                status, transaction_id = _bank_result(conn, transfer, link)
            except BankRequestError:
                if transfer["status"] != "NEEDS_REVIEW":
                    status = "PENDING"

        amount = transfer["amount"]
        if status == "COMPLETED":
            if transfer["direction"] == "DEPOSIT":
                _post(conn, transfer, "DEPOSIT", amount, Decimal(0))
            else:
                _post(conn, transfer, "WITHDRAWAL", -amount, -amount)
        elif status == "DECLINED" and transfer["direction"] == "WITHDRAWAL":
            _post(conn, transfer, "RELEASE", Decimal(0), -amount)
        conn.execute(
            """UPDATE stock_cash_deposits SET status = %s, bank_transaction_id = %s, updated_at = now()
               WHERE id = %s""",
            (status, transaction_id, request_id),
        )


def reconcile_pending() -> None:
    """Retry unfinished transfers in the background, independently of status reads."""
    with connection() as conn:
        pending = conn.execute(
            """SELECT id FROM stock_cash_deposits WHERE status IN ('REQUESTED', 'PENDING', 'NEEDS_REVIEW')
               ORDER BY updated_at LIMIT 20"""
        ).fetchall()
    for row in pending:
        try:
            _reconcile(row["id"])
        except Exception:
            logger.exception("Could not reconcile bank transfer %s", row["id"])


def _status(account: dict, request_id: uuid.UUID, direction: str) -> dict:
    with connection() as conn:
        row = conn.execute(
            """SELECT t.id, t.number, t.status, t.amount, t.currency, t.direction,
                      c.balance, c.balance - c.reserved AS available
               FROM stock_cash_deposits t JOIN stock_cash_accounts c USING (account_id)
               WHERE t.id = %s AND t.account_id = %s AND t.direction = %s""",
            (request_id, account["id"], direction),
        ).fetchone()
    if not row:
        raise ValueError(f"{direction.title()} not found")
    return {**row, "id": str(row["id"])}


def deposit(account: dict, deposit_id: uuid.UUID, link_id: uuid.UUID, amount: Decimal) -> dict:
    return _submit(account, deposit_id, link_id, amount, "DEPOSIT")


def deposit_status(account: dict, deposit_id: uuid.UUID) -> dict:
    return _status(account, deposit_id, "DEPOSIT")


def withdraw(account: dict, withdrawal_id: uuid.UUID, link_id: uuid.UUID, amount: Decimal) -> dict:
    return _submit(account, withdrawal_id, link_id, amount, "WITHDRAWAL")


def withdrawal_status(account: dict, withdrawal_id: uuid.UUID) -> dict:
    return _status(account, withdrawal_id, "WITHDRAWAL")
