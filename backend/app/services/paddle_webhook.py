"""Verify Paddle notifications against their unmodified request bytes."""

import hashlib
import hmac
import re
import time

_SIGNATURE_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
_TIMESTAMP_RE = re.compile(r"[0-9]{1,12}\Z")
_TIMESTAMP_TOLERANCE_SECONDS = 5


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
