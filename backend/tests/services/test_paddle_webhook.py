"""Paddle's signed raw-body format and replay protection, without network I/O."""

import hashlib
import hmac

import pytest

from app.services.paddle_webhook import (
    validated_completed_purchase,
    verify_paddle_signature,
)

SECRET = "pdl_ntfset_synthetic_test_secret"
NOW = 1_797_000_000
BODY = b'{"event_id":"evt_test","data":{"name":"\xe5\xae\xa0\xe7\x89\xa9"}}'


def signature(body: bytes = BODY, timestamp: int = NOW, secret: str = SECRET) -> str:
    digest = hmac.new(
        secret.encode(), str(timestamp).encode() + b":" + body, hashlib.sha256
    ).hexdigest()
    return f"ts={timestamp};h1={digest}"


def verify(header: str | None, body: bytes = BODY, **kwargs: object) -> bool:
    return verify_paddle_signature(
        raw_body=body,
        signature_header=header,
        endpoint_secret=SECRET,
        now=NOW,
        **kwargs,
    )


def test_accepts_exact_raw_body_and_rotating_signatures():
    valid = signature()
    assert verify(valid)
    assert verify(f"ts={NOW};h1={'0' * 64};h1={valid.split('h1=')[1]}")
    assert verify(signature(timestamp=NOW - 5))
    assert verify(signature(timestamp=NOW + 5))


@pytest.mark.parametrize(
    ("header", "body"),
    [
        (None, BODY),
        ("", BODY),
        (signature(), BODY + b" "),
        (signature(secret="other-key"), BODY),
        (signature(timestamp=NOW - 6), BODY),
        (signature(timestamp=NOW + 6), BODY),
        (f"ts={NOW};h1=invalid", BODY),
        (f"ts={NOW};h1={'0' * 64};ts={NOW}", BODY),
        (f"ts={NOW};h1={'0' * 64};other=value", BODY),
        (f"ts=-1;h1={'0' * 64}", BODY),
    ],
)
def test_rejects_tampering_replays_and_malformed_headers(
    header: str | None, body: bytes
):
    assert not verify(header, body)


def test_fails_closed_on_missing_secret_or_transformed_body():
    with pytest.raises(ValueError, match="not configured"):
        verify_paddle_signature(
            raw_body=BODY, signature_header=signature(), endpoint_secret="", now=NOW
        )
    with pytest.raises(TypeError, match="raw bytes"):
        verify_paddle_signature(
            raw_body=BODY.decode(),
            signature_header=signature(),
            endpoint_secret=SECRET,
            now=NOW,  # type: ignore[arg-type]
        )


def completed_event() -> dict:
    return {
        "event_id": "evt_synthetic",
        "event_type": "transaction.completed",
        "data": {
            "id": "txn_synthetic",
            "status": "completed",
            "collection_mode": "automatic",
            "subscription_id": None,
            "custom_data": {"vireal_purchase_id": "purchase-synthetic"},
            "currency_code": "USD",
            "items": [
                {"quantity": 1, "price": {"id": "pri_synthetic", "billing_cycle": None}}
            ],
            "details": {
                "line_items": [{"price_id": "pri_synthetic", "quantity": 1}],
                "totals": {"grand_total": "599"},
            },
        },
    }


def validate(event: dict) -> None:
    validated_completed_purchase(
        event,
        expected_transaction_id="txn_synthetic",
        expected_purchase_id="purchase-synthetic",
        expected_price_id="pri_synthetic",
    )


def test_completed_one_time_purchase_matches_expected_transaction():
    result = validated_completed_purchase(
        completed_event(),
        expected_transaction_id="txn_synthetic",
        expected_purchase_id="purchase-synthetic",
        expected_price_id="pri_synthetic",
    )
    assert result.event_id == "evt_synthetic"
    assert result.amount == 599
    assert result.currency == "USD"


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("event_type",), "transaction.paid"),
        (("data", "id"), "txn_other"),
        (("data", "status"), "paid"),
        (("data", "collection_mode"), "manual"),
        (("data", "subscription_id"), "sub_other"),
        (("data", "custom_data", "vireal_purchase_id"), "other"),
        (("data", "items", 0, "quantity"), 2),
        (("data", "items", 0, "price", "id"), "pri_other"),
        (("data", "items", 0, "price", "billing_cycle"), {"interval": "month"}),
        (("data", "details", "line_items", 0, "price_id"), "pri_other"),
        (("data", "details", "totals", "grand_total"), "0"),
        (("data", "currency_code"), "INVALID"),
    ],
)
def test_rejects_completed_event_that_does_not_match_local_purchase(
    path: tuple, value: object
):
    event = completed_event()
    target = event
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        validate(event)
