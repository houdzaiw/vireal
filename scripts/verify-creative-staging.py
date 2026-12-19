"""Read-only checks for the closed creative H5 staging deployment.

This verifies public responses only. It cannot qualify migrations, reviewer
operations, storage, provider rights, generation quality or payment readiness.
"""

import argparse
from html.parser import HTMLParser
import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class CheckError(ValueError):
    """A fixed diagnostic safe to display without response contents."""


class MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "meta":
            values = dict(attrs)
            if values.get("name"):
                self.meta[values["name"]] = values.get("content") or ""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise CheckError(message)


def origin(value: str) -> str:
    parsed = urlparse(value)
    require(
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and parsed.hostname == parsed.hostname.encode("idna").decode("ascii")
        and re.fullmatch(r"[A-Za-z0-9.-]+", parsed.hostname) is not None
        and parsed.username is None
        and parsed.password is None
        and parsed.path in ("", "/")
        and not parsed.params
        and not parsed.query
        and not parsed.fragment,
        "Origins must be HTTPS hosts without paths or credentials",
    )
    return value.rstrip("/")


def fetch(url: str, *, limit: int = 2 * 1024 * 1024) -> tuple[int, bytes]:
    request = Request(
        url,
        headers={
            "Cache-Control": "no-store",
            "User-Agent": "Mozilla/5.0 (compatible; VirealStagingReadOnlyCheck/1.0)",
        },
        method="GET",
    )
    try:
        with urlopen(request, timeout=15) as response:
            require(response.geturl() == url, "A staging request redirected")
            body = response.read(limit + 1)
            require(len(body) <= limit, "A staging response is too large")
            return response.status, body
    except HTTPError as exc:
        require(exc.geturl() == url, "A staging request redirected")
        return exc.code, b""
    except (OSError, URLError):
        raise CheckError("A staging HTTPS request failed") from None


def json_object(body: bytes, label: str) -> dict:
    try:
        data = json.loads(body)
    except (UnicodeError, ValueError):
        raise CheckError(f"{label} is not valid JSON") from None
    require(isinstance(data, dict), f"{label} must be an object")
    return data


def has_js_marker(js: str, marker: str) -> bool:
    """Match source text or esbuild's ASCII-escaped browser bundle."""
    escaped = marker.encode("unicode_escape").decode("ascii")
    return marker in js or escaped.lower() in js.lower()


def validate_h5(html: bytes, app_js: bytes, api: str, commit: str) -> None:
    parser = MetaParser()
    try:
        parser.feed(html.decode("utf-8"))
        js = app_js.decode("utf-8")
    except UnicodeError:
        raise CheckError("H5 assets are not UTF-8") from None
    meta = parser.meta
    require(meta.get("vireal-api-base-url") == api, "H5 points to a different API")
    require(meta.get("vireal-backend-mode") == "1", "H5 backend mode is disabled")
    require(
        meta.get("vireal-release-commit") == commit,
        "H5 commit is not the reviewed commit",
    )
    require(
        meta.get("clerk-publishable-key", "").startswith("pk_test_"),
        "H5 is not using a staging Clerk key",
    )
    for marker in (
        "原创角色",
        "宠物趣事",
        "物品脑洞",
        "界面动效示意 · 非 AI 生成结果",
        "首批创作效果筹备中",
    ):
        require(has_js_marker(js, marker), "H5 creative preview is incomplete")


def validate_static_preview(html: bytes, app_js: bytes, commit: str) -> None:
    parser = MetaParser()
    try:
        document = html.decode("utf-8")
        parser.feed(document)
        js = app_js.decode("utf-8")
    except UnicodeError:
        raise CheckError("H5 assets are not UTF-8") from None
    meta = parser.meta
    require(
        meta.get("vireal-release-commit") == commit,
        "H5 commit is not the reviewed commit",
    )
    require(
        meta.get("vireal-release") == "creative-preview",
        "H5 is not a static preview build",
    )
    require(
        meta.get("vireal-creative-preview-only") == "1", "H5 preview guard is disabled"
    )
    require(
        meta.get("vireal-api-base-url") == "https://preview.invalid",
        "H5 embeds a live API",
    )
    require(meta.get("clerk-publishable-key") == "", "H5 embeds an auth key")
    require("vireal-auth.js" not in document, "H5 loads an auth bundle")
    require(
        '<script defer src="/assets/creative-preview.js"></script>' in document,
        "H5 does not load the isolated preview entry",
    )
    require("/assets/vireal-app.js" not in document, "H5 loads the full application")
    for forbidden in ("/api/v1/", "PayPal", "paypal", "kiss-", "romance-"):
        require(forbidden not in js, "H5 preview contains legacy business code")
    for marker in (
        "原创角色",
        "宠物趣事",
        "物品脑洞",
        "界面动效示意 · 非 AI 生成结果",
        "首批创作效果筹备中",
        "预览说明与使用规则",
        "隐私与数据",
    ):
        require(has_js_marker(js, marker), "H5 creative preview is incomplete")


def validate_config(data: dict) -> None:
    for flag in (
        "registration_enabled",
        "recharge_enabled",
        "uploads_enabled",
        "generation_enabled",
        "staging_sign_in_enabled",
        "generation_acceptance_mode",
        "controlled_account_setup_mode",
        "internal_sign_in_enabled",
        "payment_only_acceptance_mode",
        "pilot_mode",
    ):
        require(data.get(flag) is False, f"Staging is not closed: {flag}")


def validate_catalog(data: dict) -> None:
    categories = data.get("categories")
    require(isinstance(categories, list), "Catalog categories are invalid")
    for category in categories:
        require(isinstance(category, dict), "Catalog category is invalid")
        effects = category.get("effects")
        require(isinstance(effects, list), "Catalog effects are invalid")
        for effect in effects:
            require(isinstance(effect, dict), "Catalog effect is invalid")
            slug = effect.get("slug")
            require(isinstance(slug, str), "Catalog effect slug is invalid")
            require(slug == "dance-1", "An unqualified legacy effect is public")


def check(h5: str, api: str | None, commit: str, *, preview_only: bool = False) -> None:
    script = "/assets/creative-preview.js" if preview_only else "/assets/vireal-app.js"
    for label, url in (("H5", h5 + "/"), ("H5 script", h5 + script)):
        status, body = fetch(url)
        require(status == 200, f"{label} returned HTTP {status}")
        if label == "H5":
            html = body
        else:
            app_js = body
    if preview_only:
        validate_static_preview(html, app_js, commit)
    else:
        require(api is not None, "Staging API origin is required")
        validate_h5(html, app_js, api, commit)

    status, body = fetch(h5 + "/robots.txt", limit=4096)
    require(
        status == 200 and b"Disallow: /" in body, "Staging robots policy is missing"
    )
    if preview_only:
        return
    assert api is not None
    status, body = fetch(api + "/api/v1/utils/health-check/", limit=4096)
    require(status == 200 and body.strip() == b"true", "API health check failed")
    for path, label, validator in (
        ("/api/v1/app/paypal/config", "Public config", validate_config),
        ("/api/v1/app/effect-catalog", "Effect catalog", validate_catalog),
    ):
        status, body = fetch(api + path)
        require(status == 200, f"{label} returned HTTP {status}")
        validator(json_object(body, label))
    for path in ("/api/v1/app/wallet", "/api/v1/app/video-tasks?skip=0&limit=1"):
        status, _ = fetch(api + path)
        require(status in (401, 403), "An anonymous account endpoint is accessible")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--h5", required=True, help="Closed staging H5 HTTPS origin")
    parser.add_argument("--api", help="Staging API HTTPS origin for integrated checks")
    parser.add_argument(
        "--preview-only",
        action="store_true",
        help="Check the independent static preview without an API",
    )
    parser.add_argument("--commit", required=True, help="Reviewed 40-character commit")
    args = parser.parse_args()
    try:
        h5 = origin(args.h5)
        require(
            args.preview_only or args.api is not None, "Staging API origin is required"
        )
        api = origin(args.api) if args.api else None
        require(
            re.fullmatch(r"[0-9a-f]{40}", args.commit) is not None,
            "Commit must be a 40-character Git SHA",
        )
        check(h5, api, args.commit, preview_only=args.preview_only)
    except CheckError as exc:
        print(f"Creative staging check failed: {exc}", file=sys.stderr)
        return 1
    if args.preview_only:
        print(
            "Static creative preview checks passed; API and runtime gates remain separate"
        )
    else:
        print(
            "Closed creative H5 public checks passed; runtime and content gates remain separate"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
