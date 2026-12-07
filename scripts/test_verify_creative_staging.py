"""Offline decision checks for the read-only creative staging verifier."""

import importlib.util
from pathlib import Path
import unittest


SCRIPT = Path(__file__).with_name("verify-creative-staging.py")
SPEC = importlib.util.spec_from_file_location("verify_creative_staging", SCRIPT)
assert SPEC and SPEC.loader
verifier = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(verifier)


class CreativeStagingVerifierTests(unittest.TestCase):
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
