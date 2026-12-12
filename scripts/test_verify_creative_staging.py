"""Offline decision checks for the read-only creative staging verifier."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("verify-creative-staging.py")
SPEC = importlib.util.spec_from_file_location("verify_creative_staging", SCRIPT)
assert SPEC and SPEC.loader
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


class CreativeStagingVerifierTests(unittest.TestCase):
    def test_static_preview_requires_separate_release_and_never_checks_api(self):
        commit = "a" * 40
        html = (
            '<meta name="vireal-release" content="creative-preview">'
            '<meta name="vireal-creative-preview-only" content="1">'
            '<meta name="vireal-release-commit" content="' + commit + '">'
            '<meta name="vireal-api-base-url" content="https://preview.invalid">'
            '<meta name="clerk-publishable-key" content="">'
            '<script defer src="/assets/creative-preview.js"></script>'
        ).encode()
        js = "原创角色 宠物趣事 物品脑洞 界面动效示意 · 非 AI 生成结果 首批创作效果筹备中 预览说明与使用规则 隐私与数据".encode()
        verifier.validate_static_preview(html, js, commit)
        escaped_js = js.decode().encode("unicode_escape")
        verifier.validate_static_preview(html, escaped_js, commit)
        with self.assertRaises(verifier.CheckError):
            verifier.validate_static_preview(
                html, b"old preview without notices", commit
            )
        for bad in (
            html.replace(b"creative-preview", b"v1.2-production"),
            html.replace(b"https://preview.invalid", b"https://api.example.com"),
            html.replace(b'content="1"', b'content="0"'),
            html + b'<script src="/assets/vireal-auth.js"></script>',
            html + b'<script src="/assets/vireal-app.js"></script>',
        ):
            with self.subTest(bad=bad), self.assertRaises(verifier.CheckError):
                verifier.validate_static_preview(bad, js, commit)

        responses = {
            "https://preview.example.com/": (200, html),
            "https://preview.example.com/assets/creative-preview.js": (200, js),
            "https://preview.example.com/robots.txt": (
                200,
                b"User-agent: *\nDisallow: /\n",
            ),
        }
        with patch.object(
            verifier, "fetch", side_effect=lambda url, **_: responses[url]
        ) as fetch:
            verifier.check(
                "https://preview.example.com", None, commit, preview_only=True
            )
        self.assertEqual(fetch.call_count, 3)
        for legacy in (b"/api/v1/", b"PayPal", b"kiss-1", b"romance-1"):
            with self.subTest(legacy=legacy), self.assertRaises(verifier.CheckError):
                verifier.validate_static_preview(html, js + legacy, commit)

    def test_exact_h5_commit_and_preview_required(self):
        commit = "a" * 40
        html = (
            '<meta name="vireal-api-base-url" content="https://api.example.com">'
            '<meta name="vireal-backend-mode" content="1">'
            '<meta name="vireal-release-commit" content="' + commit + '">'
            '<meta name="clerk-publishable-key" content="pk_test_example">'
        ).encode()
        js = "原创角色 宠物趣事 物品脑洞 界面动效示意 · 非 AI 生成结果 首批创作效果筹备中".encode()
        verifier.validate_h5(html, js, "https://api.example.com", commit)
        with self.assertRaises(verifier.CheckError):
            verifier.validate_h5(html, js, "https://api.example.com", "b" * 40)
        with self.assertRaises(verifier.CheckError):
            verifier.validate_h5(html, b"old app", "https://api.example.com", commit)

    def test_all_commercial_and_acceptance_switches_must_be_closed(self):
        config = dict.fromkeys(
            (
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
            ),
            False,
        )
        verifier.validate_config(config)
        for flag in config:
            with self.subTest(flag=flag):
                changed = config | {flag: True}
                with self.assertRaises(verifier.CheckError):
                    verifier.validate_config(changed)
                changed.pop(flag)
                with self.assertRaises(verifier.CheckError):
                    verifier.validate_config(changed)

    def test_retired_effects_are_not_public(self):
        verifier.validate_catalog({"categories": [{"effects": [{"slug": "dance-1"}]}]})
        for slug in ("kiss-1", "romance-1", "anime-1"):
            with self.subTest(slug=slug), self.assertRaises(verifier.CheckError):
                verifier.validate_catalog(
                    {"categories": [{"effects": [{"slug": slug}]}]}
                )

    def test_only_plain_https_origins(self):
        self.assertEqual(
            verifier.origin("https://staging.example.com/"),
            "https://staging.example.com",
        )
        for value in (
            "http://example.com",
            "https://example.com/path",
            "https://user@example.com",
        ):
            with self.subTest(value=value), self.assertRaises(verifier.CheckError):
                verifier.origin(value)


if __name__ == "__main__":
    unittest.main()
