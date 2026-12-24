"""Verify Paddle notifications against their unmodified request bytes."""

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from typing import Any

_SIGNATURE_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
_TIMESTAMP_RE = re.compile(r"[0-9]{1,12}\Z")
_TIMESTAMP_TOLERANCE_SECONDS = 5


@dataclass(frozen=True)
class CompletedPaddlePurchase:
    event_id: str
    transaction_id: str
    purchase_id: str
    price_id: str
    amount: int
    currency: str


def verify_paddle_signature(
    *,
    raw_body: bytes,
    signature_header: str | None,
    endpoint_secret: str,
    now: int | None = None,
) -> bool:
    """Check Paddle's ``ts:rawBody`` HMAC, including its replay window.

    ``now`` is injectable for deterministic tests; callers should omit it.
    Paddle may include more than one ``h1`` while rotating a destination key.
    """
    if not endpoint_secret:
        raise ValueError("Paddle notification endpoint secret is not configured")
    if not isinstance(raw_body, bytes):
        raise TypeError("Paddle signature verification requires raw bytes")
    if not signature_header or len(signature_header) > 1024:
        return False

    timestamps: list[str] = []
    signatures: list[str] = []
    for part in signature_header.split(";"):
        key, separator, value = part.strip().partition("=")
        if not separator:
            return False
        if key == "ts":
            timestamps.append(value)
        elif key == "h1":
            signatures.append(value)
        else:
            return False
    if (
        len(timestamps) != 1
        or not signatures
        or not _TIMESTAMP_RE.fullmatch(timestamps[0])
    ):
        return False
    timestamp = int(timestamps[0])
    current_time = int(time.time()) if now is None else now
    if abs(current_time - timestamp) > _TIMESTAMP_TOLERANCE_SECONDS:
        return False

    signed_bytes = timestamps[0].encode("ascii") + b":" + raw_body
    expected = hmac.new(
        endpoint_secret.encode("utf-8"), signed_bytes, hashlib.sha256
    ).digest()
    matched = False
    for signature in signatures:
        if not _SIGNATURE_RE.fullmatch(signature):
            return False
        matched = hmac.compare_digest(expected, bytes.fromhex(signature)) or matched
    return matched


def validated_completed_purchase(
    event: dict[str, Any],
    *,
    expected_transaction_id: str,
    expected_purchase_id: str,
    expected_price_id: str,
) -> CompletedPaddlePurchase:
    """Match a signed one-time Paddle event to an existing local purchase.

    Call only after signature verification. The caller must also deduplicate
    event IDs and lock the purchase before granting one generation entitlement.
    """
    data = event.get("data")
    if not isinstance(data, dict):
        raise ValueError("Paddle transaction data is missing")
    event_id = event.get("event_id")
    if (
        event.get("event_type") != "transaction.completed"
        or not isinstance(event_id, str)
        or not event_id.startswith("evt_")
        or data.get("id") != expected_transaction_id
        or data.get("status") != "completed"
        or data.get("collection_mode") != "automatic"
        or data.get("subscription_id") is not None
    ):
        raise ValueError("Paddle event is not the expected completed transaction")
    custom_data = data.get("custom_data")
    if (
        not isinstance(custom_data, dict)
        or custom_data.get("vireal_purchase_id") != expected_purchase_id
    ):
        raise ValueError("Paddle event does not match the local purchase")
    items = data.get("items")
    if not isinstance(items, list) or len(items) != 1:
        raise ValueError("Paddle transaction must contain exactly one item")
    item = items[0]
    if (
        not isinstance(item, dict)
        or type(item.get("quantity")) is not int
        or item["quantity"] != 1
        or not isinstance(item.get("price"), dict)
        or item["price"].get("id") != expected_price_id
        or item["price"].get("billing_cycle") is not None
    ):
        raise ValueError("Paddle transaction item does not match the one-time price")
    details = data.get("details")
    if not isinstance(details, dict):
        raise ValueError("Paddle transaction totals are missing")
    line_items = details.get("line_items")
    if (
        not isinstance(line_items, list)
        or len(line_items) != 1
        or not isinstance(line_items[0], dict)
        or line_items[0].get("price_id") != expected_price_id
        or line_items[0].get("quantity") != 1
    ):
        raise ValueError("Paddle transaction line item does not match the price")
    currency = data.get("currency_code")
    totals = details.get("totals")
    amount = totals.get("grand_total") if isinstance(totals, dict) else None
    if (
        not isinstance(currency, str)
        or not re.fullmatch(r"[A-Z]{3}", currency)
        or not isinstance(amount, str)
        or not re.fullmatch(r"[0-9]{1,12}", amount)
        or int(amount) < 1
    ):
        raise ValueError("Paddle transaction amount or currency is invalid")
    return CompletedPaddlePurchase(
        event_id=event_id,
        transaction_id=expected_transaction_id,
        purchase_id=expected_purchase_id,
        price_id=expected_price_id,
        amount=int(amount),
        currency=currency,
    )
