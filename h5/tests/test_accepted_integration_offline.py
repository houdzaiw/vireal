"""Historical fixed-diff audit against the 2026 pilot baseline.

Retained for provenance, but excluded from the current offline regression suite:
later reviewed staging and global launch work changed its pinned source files.
Never import application settings or DB fixtures here.
"""

import ast
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "b017fccf2373b40508aec9bcafa4cac5adfd5830"
INTEGRATED_BASE = "9e30a0fc98202a9cc0e3e967e089fa02adb68df9"
# The fixed branch received an independently reviewed native Clerk update.
# Compare the later product work to that exact commit so its vendor files do
# not become a blanket exception for future changes.
PRODUCT_BASE = "6ec40f8"


def accepted(path, ref=BASE):
    return subprocess.check_output(
        ["git", "show", f"{ref}:{path}"], cwd=ROOT, text=True
    )


def current(path):
    return (ROOT / path).read_text()


def js_function(text, name):
    start = re.search(rf"^  (?:async )?function {name}\(", text, re.M)
    if start is None:
        raise AssertionError(f"Missing protected function: {name}")
    end = text.index("\n  }\n", start.start()) + 5
    return text[start.start() : end]


class AcceptedIntegrationOfflineTests(unittest.TestCase):
    def test_backend_only_adds_public_config_hints(self):
        # The accepted local integration now also authorizes pilot admission at
        # customer order/capture boundaries. Undo only those explicit additions;
        # reconciliation, fulfillment, recovery and all other code stay exact.
        path = "backend/app/api/routes/app_paypal.py"
        old, new = ast.parse(accepted(path)), ast.parse(current(path))

        class UndoPilot(ast.NodeTransformer):
            def visit_ImportFrom(self, node):
                if node.module == "app.api.routes.app_catalog":
                    self_outer.assertEqual(
                        [alias.name for alias in node.names],
                        ["public_launch_catalog_available"],
                    )
                    return None
                if node.module == "app.services.resource_limits":
                    self_outer.assertEqual(
                        [alias.name for alias in node.names], ["admission_available"]
                    )
                    return None
                return (
                    None
                    if node.module
                    in {"app.services.pilot_access", "app.services.operational_budget"}
                    else node
                )

            def visit_Expr(self, node):
                if (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id
                    in {"require_pilot_commerce", "require_budget", "reserve_cost"}
                ):
                    return None
                return self.generic_visit(node)

            def visit_If(self, node):
                if (
                    ast.unparse(node.test)
                    == "not _public_recharge_supply_available(session)"
                ):
                    self_outer.assertEqual(len(node.body), 1)
                    self_outer.assertEqual(
                        ast.unparse(node.body[0]),
                        "raise HTTPException(503, 'Generation supply is unavailable; new recharge is paused')",
                    )
                    return None
                # Approved conservative retry protection: an unknown provider
                # submission no longer gets another paid create attempt.
                if ast.unparse(node.test) == "order.provider_order_id is None":
                    node.test = ast.Name(id="payment_only", ctx=ast.Load())
                return self.generic_visit(node)

            def visit_Call(self, node):
                if (
                    isinstance(node.func, ast.Name)
                    and node.func.id == "require_new_commerce_user"
                ):
                    self_outer.assertEqual(
                        {kw.arg for kw in node.keywords},
                        {"session", "user", "verify_profile"},
                    )
                    node.keywords = []
                return node

            def visit_FunctionDef(self, node):
                if node.name in {
                    "payment_config",
                    "_public_recharge_supply_available",
                }:
                    return None
                if node.name == "capture_paypal_order":
                    node.args.args = [
                        arg for arg in node.args.args if arg.arg != "request"
                    ]
                return self.generic_visit(node)

        self_outer = self
        old.body = [
            n
            for n in old.body
            if not isinstance(n, ast.FunctionDef) or n.name != "payment_config"
        ]
        new = UndoPilot().visit(new)
        self.assertEqual(ast.dump(old), ast.dump(new))

    def test_accepted_config_only_adds_explicit_staging_configuration(self):
        # Preserve the already accepted staging login guards, adding only the
        # default-off pilot and positive global cap, and rejecting mixed modes.
        path = "backend/app/core/config.py"
        old, new = ast.parse(accepted(path)), ast.parse(current(path))
        pool_fields = {
            "DATABASE_POOL_SIZE": "DATABASE_POOL_SIZE: int = Field(default=5, ge=1, le=20)",
            "DATABASE_POOL_MAX_OVERFLOW": "DATABASE_POOL_MAX_OVERFLOW: int = Field(default=0, ge=0, le=20)",
            "DATABASE_POOL_TIMEOUT_SECONDS": "DATABASE_POOL_TIMEOUT_SECONDS: float = Field(default=10.0, ge=0.1, le=30.0, allow_inf_nan=False)",
        }
        deletion_fields = {
            "APP_ACCOUNT_DELETION_DAYS": "APP_ACCOUNT_DELETION_DAYS: int | None = Field(default=None, ge=1)",
            "APP_ACCOUNT_DELETION_RETENTION_NOTICE": "APP_ACCOUNT_DELETION_RETENTION_NOTICE: str | None = None",
        }
        fal_fields = {
            "FAL_ENABLED": "FAL_ENABLED: bool = False",
            "FAL_API_KEY": "FAL_API_KEY: str | None = None",
            "FAL_REQUEST_TIMEOUT_SECONDS": "FAL_REQUEST_TIMEOUT_SECONDS: float = 30.0",
            "FAL_POC_MAX_SUBMISSIONS": "FAL_POC_MAX_SUBMISSIONS: int = 0",
        }
        self.assertLessEqual(
            pool_fields.keys(),
            {
                node.target.id
                for node in ast.walk(new)
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
            },
        )
        checker = self

        class UndoPilot(ast.NodeTransformer):
            def visit_AnnAssign(self, node):
                if (
                    isinstance(node.target, ast.Name)
                    and node.target.id == "APP_LAUNCH_EFFECT_SLUGS"
                ):
                    checker.assertEqual(ast.literal_eval(node.value), [])
                    node.value = ast.parse('["dance-1", "romance-1"]', mode="eval").body
                    return node
                if (
                    isinstance(node.target, ast.Name)
                    and node.target.id == "APP_VIDEO_SUBMISSIONS_ENABLED"
                ):
                    checker.assertIs(ast.literal_eval(node.value), False)
                    node.value = ast.Constant(value=True)
                    return node
                if isinstance(node.target, ast.Name) and node.target.id in pool_fields:
                    checker.assertEqual(
                        ast.dump(node),
                        ast.dump(ast.parse(pool_fields[node.target.id]).body[0]),
                    )
                    return None
                if (
                    isinstance(node.target, ast.Name)
                    and node.target.id in deletion_fields
                ):
                    checker.assertEqual(
                        ast.dump(node),
                        ast.dump(ast.parse(deletion_fields[node.target.id]).body[0]),
                    )
                    return None
                if isinstance(node.target, ast.Name) and node.target.id in fal_fields:
                    checker.assertEqual(
                        ast.dump(node),
                        ast.dump(ast.parse(fal_fields[node.target.id]).body[0]),
                    )
                    return None
                if isinstance(node.target, ast.Name) and node.target.id in {
                    "APP_PILOT_ENABLED",
                    "APP_PILOT_INVITED_EMAILS",
                    "APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS",
                    "APP_RESOURCE_GUARD_ENABLED",
                    "APP_RESOURCE_SCOPE",
                    "APP_MEDIA_READ_BASE_URL",
                    "APP_BUDGET_GUARD_ENABLED",
                    "APP_OPERATIONAL_ALERT_DELIVERY_ENABLED",
                    "OPS_RESEND_API_KEY",
                    "OPS_ALERT_FROM",
                    "OPS_EMAIL_QUOTA_VERIFIED_UNTIL",
                    "OPS_MONITOR_READ_TOKEN",
                    "APP_PUBLIC_MARKET_COUNTRIES",
                }:
                    return None
                return node

            def visit_FunctionDef(self, node):
                if node.name == "_validate_fal_configuration":
                    guard = ast.unparse(node)
                    for required in (
                        "self.FAL_ENABLED",
                        "self.FAL_API_KEY",
                        "self.FAL_POC_MAX_SUBMISSIONS == 0",
                        "self.APP_IMAGE_STORAGE_BACKEND != 'r2'",
                        "self.R2_REPLICATE_URL_EXPIRE_SECONDS < 900",
                    ):
                        checker.assertIn(required, guard)
                    return None
                if node.name == "_validate_account_deletion_intake":
                    policy = ast.unparse(node)
                    checker.assertIn("self.APP_PUBLIC_REGISTRATION_ENABLED", policy)
                    checker.assertIn("self.APP_ACCOUNT_DELETION_DAYS", policy)
                    checker.assertIn(
                        "self.APP_ACCOUNT_DELETION_RETENTION_NOTICE", policy
                    )
                    return None
                if node.name in {
                    "_validate_pilot_emails",
                    "pilot_configuration_safe",
                    "_validate_public_market_countries",
                    "public_market_restrictions_required",
                }:
                    return None
                return self.generic_visit(node)

            def visit_If(self, node):
                test = ast.unparse(node.test)
                if "self.public_market_restrictions_required()" in test:
                    checker.assertIn("APP_PUBLIC_MARKET_COUNTRIES", test)
                    checker.assertIn("approved buyer countries", ast.unparse(node))
                    return None
                if (
                    "Hosted generation requires an explicit nonempty launch catalogue"
                    in ast.unparse(node)
                ):
                    checker.assertIn("self.APP_VIDEO_SUBMISSIONS_ENABLED", test)
                    checker.assertIn("self.APP_GENERATION_ACCEPTANCE_ENABLED", test)
                    return ast.parse(
                        'if self.ENVIRONMENT == "production" and not self.APP_LAUNCH_EFFECT_SLUGS:\n'
                        '    raise ValueError("Production must explicitly select a nonempty launch catalogue")'
                    ).body[0]
                if test in {
                    "self.APP_PILOT_ENABLED and (not self.pilot_configuration_safe())",
                    "self.APP_PILOT_ENABLED and not self.pilot_configuration_safe()",
                    "self.APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS < 1",
                }:
                    return None
                return self.generic_visit(node)

            def visit_BoolOp(self, node):
                node.values = [
                    v
                    for v in node.values
                    if ast.unparse(v) != "not self.APP_PILOT_ENABLED"
                ]
                return self.generic_visit(node)

        new = UndoPilot().visit(new)
        self.assertEqual(ast.dump(old), ast.dump(new))
        source = current(path)
        self.assertIn("APP_PILOT_ENABLED: bool = False", source)
        self.assertIn("APP_PILOT_INVITED_EMAILS: list[EmailStr] = []", source)
        self.assertIn("APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS: int = 1", source)

    def test_accepted_session_logic_is_preserved_around_staging_guards(self):
        path = "backend/app/api/routes/app_auth.py"
        old, new = ast.parse(accepted(path)), ast.parse(current(path))
        deletion_import = ast.parse(
            "from app.services.account_deletion import get_deletion_request"
        ).body[0]
        user_lock = ast.parse(
            "app_user = session.exec("
            "select(AppUser).where(AppUser.id == identity.app_user_id)"
            ".with_for_update().execution_options(populate_existing=True)"
            ").first()"
        ).body[0]
        deletion_guard = ast.parse(
            "if get_deletion_request(session, app_user.id) is not None:\n"
            "    if app_session is None or app_session.app_user_id != app_user.id:\n"
            "        raise HTTPException(status_code=403, detail='Account deletion is pending')\n"
            "    return AppAuthSessionResponse("
            "app_user=serialize_app_user(app_user, identity), is_new_user=False)"
        ).body[0]
        self_outer = self

        class UndoPilot(ast.NodeTransformer):
            def visit_ImportFrom(self, node):
                if node.module == "app.services.account_deletion":
                    self_outer.assertEqual(ast.dump(node), ast.dump(deletion_import))
                    return None
                return (
                    None
                    if node.module
                    in {"app.services.pilot_access", "app.services.operational_budget"}
                    else node
                )

            def visit_Expr(self, node):
                if (
                    isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == "reserve_cost"
                ):
                    return None
                return self.generic_visit(node)

            def visit_Assign(self, node):
                if ast.dump(node) == ast.dump(user_lock):
                    return ast.parse(
                        "app_user = session.get(AppUser, identity.app_user_id)"
                    ).body[0]
                if any(
                    isinstance(t, ast.Name)
                    and t.id in {"pilot_requested", "pilot_admission"}
                    for t in node.targets
                ):
                    return None
                return node

            def visit_If(self, node):
                if (
                    ast.unparse(node.test)
                    == "get_deletion_request(session, app_user.id) is not None"
                ):
                    self_outer.assertEqual(ast.dump(node), ast.dump(deletion_guard))
                    return None
                if (
                    isinstance(node.test, ast.BoolOp)
                    and isinstance(node.test.values[0], ast.Name)
                    and node.test.values[0].id == "pilot_admission"
                ):
                    return None
                if (
                    isinstance(node.test, ast.BoolOp)
                    and isinstance(node.test.op, ast.Or)
                    and "pilot_requested" in ast.unparse(node.test)
                ):
                    return None
                return self.generic_visit(node)

            def visit_BoolOp(self, node):
                node.values = [
                    v for v in node.values if ast.unparse(v) != "not pilot_admission"
                ]
                return self.generic_visit(node)

        self.assertEqual(ast.dump(old), ast.dump(UndoPilot().visit(new)))

    def test_existing_payment_and_special_mode_functions_are_verbatim(self):
        path = "h5/src/vireal-app.js"
        old, new = accepted(path), current(path)
        protected = (
            "generationAcceptanceAllowed",
            "originalPaymentOrder",
            "paymentCheckout",
            "refreshPayments",
            "recoveryText",
            "inspectPayment",
            "rechargeOrderRow",
            "paymentContext",
            "releasePayPal",
            "paymentInstance",
            "paypalSdk",
            "mountPayPal",
            "selectedVariant",
            "internalAcceptanceNotice",
            "signInRegionAllowed",
            "controlledAccountSetupAllowed",
            "signupAvailable",
            "taskVisual",
            "taskDelivery",
            "generationPage",
            "worksPage",
            "walletPage",
            "startPolling",
            "refreshPlayback",
            "saveTask",
            "deleteTask",
        )
        for name in protected:
            with self.subTest(function=name):
                candidate = js_function(new, name)
                if name == "paymentCheckout":
                    candidate = candidate.replace(
                        "    if (!pilotCommerceAllowed()) return null\n", "", 1
                    )
                elif name == "signupAvailable":
                    candidate = candidate.replace(
                        "    if (state.commerce?.pilot_mode === true) return Boolean(!controlled && pilotLanding\n"
                        "      && !accountSetupRestricted() && state.commerce?.region_allowed === true\n"
                        "      && state.commerce.pilot_registration_enabled === true)\n",
                        "",
                        1,
                    )
                elif name == "walletPage":
                    candidate = candidate.replace(
                        "const available = pilotCommerceAllowed() && ",
                        "const available = ",
                        1,
                    )
                    # The closed state may hide stale offers and payment consent;
                    # the accepted checkout, recovery, and order logic stays verbatim.
                    candidate = (
                        candidate.replace(
                            "const products = available ? offeredProducts.map(",
                            "const products = offeredProducts.map(",
                            1,
                        )
                        .replace(
                            ').join("") : ""\n    const orders',
                            ').join("")\n    const orders',
                            1,
                        )
                        .replace(
                            '${products ? `<div class="pack-grid recharge-products">${products}</div>` : ""}',
                            '<div class="pack-grid recharge-products">${products}</div>',
                            1,
                        )
                        .replace(
                            '${available || resumeOrder || replacementReady ? paymentText("点击支付即确认服务条款与充值说明。", "By paying, you accept the terms and recharge information.") : paymentText("可查看服务条款、隐私说明及历史充值与退款帮助。", "Review the terms, privacy notice, and help for historical recharge and refunds.")}',
                            '${paymentText("点击支付即确认服务条款与充值说明。", "By paying, you accept the terms and recharge information.")}',
                            1,
                        )
                    )
                elif name == "taskVisual":
                    # Preserve the accepted render path around the AI label and report hold.
                    candidate = (
                        candidate.replace(
                            '<div class="ai-video-wrap"><video', "<video", 1
                        )
                        .replace(
                            '</video><span class="ai-video-badge">AI生成</span></div>',
                            "</video>",
                            1,
                        )
                        .replace(
                            '    if (task?.content_review_status === "pending") return `<div class="status-visual"><div class="status-center"><div><span class="status-symbol failed">${icons.warning}</span><h2>作品审核中</h2><p>作品正在等待审核；如已提交举报，也会在此状态下处理。审核完成前暂不可播放或下载。</p></div></div></div>`\n',
                            "",
                            1,
                        )
                    )
                elif name == "taskDelivery":
                    candidate = candidate.replace(
                        "</div>${taskReportControls(task)}`", "</div>`", 1
                    )
                elif name == "generationPage":
                    candidate = candidate.replace(
                        "${reviewAwareStatusText(task)}",
                        "${statusText(task.status)}",
                        1,
                    )
                elif name == "worksPage":
                    candidate = candidate.replace(
                        "你的生成任务与作品会显示在这里，可先到首页查看创作流程。",
                        "选择一个效果，上传照片生成你的第一条 AI 视频。",
                        1,
                    ).replace(
                        'data-route="home">查看创作流程</button>',
                        'data-route="home">开始创作</button>',
                        1,
                    )
                    candidate = candidate.replace(
                        "${reviewAwareStatusText(task)}",
                        "${statusText(task.status)}",
                        1,
                    )
                    candidate = candidate.replace(
                        ' && task.content_review_status !== "pending"', "", 1
                    )
                self.assertEqual(js_function(old, name), candidate)

    def test_legacy_order_route_only_adds_the_hosted_write_rejection(self):
        path = "backend/app/api/routes/app_orders.py"
        old, new = ast.parse(accepted(path)), ast.parse(current(path))
        function = next(
            node
            for node in new.body
            if isinstance(node, ast.FunctionDef) and node.name == "create_order"
        )
        guard = ast.parse(
            'if settings.ENVIRONMENT != "local":\n'
            '    raise HTTPException(403, "Legacy mobile payment orders are unavailable")'
        ).body[0]
        self.assertEqual(ast.dump(function.body[-2]), ast.dump(guard))
        self.assertEqual(
            ast.dump(function.body[-1].value.func),
            ast.dump(ast.parse("crud.create_app_order", mode="eval").body),
        )
        del function.body[-2]
        # Retain every historical read and special-mode branch verbatim in AST.
        self.assertEqual(ast.dump(old), ast.dump(new))

    def test_previously_accepted_pilot_additions_remain_exact(self):
        # These additions were untracked in the original local-only check.
        # Pin them to the reviewed integration instead of broadly allowing edits.
        for path in (
            "backend/app/services/pilot_access.py",
            "backend/tests/api/routes/test_global_video_concurrency.py",
            "backend/tests/api/routes/test_pilot_admission.py",
            "h5/tests/browser/pilot-admission.spec.ts",
        ):
            with self.subTest(path=path):
                old, new = accepted(path, INTEGRATED_BASE), current(path)
                if path == "backend/tests/api/routes/test_pilot_admission.py":
                    # The race test supplies the new required rights assertion;
                    # its storage-cleanup and admission assertions stay exact.
                    expected = old.replace(
                        "        headers=headers(token, path),\n"
                        '        files={"file": ("test.png", b"synthetic", "image/png")},\n',
                        "        headers=headers(token, path),\n"
                        '        data={"rights_confirmed": "true"},\n'
                        '        files={"file": ("test.png", b"synthetic", "image/png")},\n',
                        1,
                    )
                    self.assertNotEqual(expected, old)
                    self.assertEqual(expected, new)
                else:
                    self.assertEqual(old, new)

    def test_h5_workflow_only_adds_history_and_complete_offline_regression(self):
        path = ".github/workflows/test-h5.yml"
        old, new = accepted(path), current(path)
        pilot_branch = "      - codex/pilot-five-global-one-20261101\n"
        self.assertEqual(new.count(pilot_branch), 1)
        new = new.replace(pilot_branch, "", 1)
        preview_steps = (
            "      - name: Build static creative preview\n"
            "        run: bun run build\n"
            "        env:\n"
            '          VIREAL_CREATIVE_PREVIEW_ONLY: "1"\n'
            "      - name: Install the selected browser\n"
            "        env:\n"
            "          BROWSER_PROJECT: ${{ matrix.browser }}\n"
            '        run: bunx playwright install --with-deps "$BROWSER_PROJECT"\n'
            "      - name: Check static creative preview in browser\n"
            "        env:\n"
            "          BROWSER_PROJECT: ${{ matrix.browser }}\n"
            '        run: bun run test:preview --project="$BROWSER_PROJECT"\n'
        )
        self.assertEqual(new.count(preview_steps), 1)
        self.assertLess(
            new.index(preview_steps), new.index("      - name: Build production H5")
        )
        new = new.replace(preview_steps, "", 1)
        browser_install = (
            "      - name: Install the selected browser\n"
            "        env:\n"
            "          BROWSER_PROJECT: ${{ matrix.browser }}\n"
            '        run: bunx playwright install --with-deps "$BROWSER_PROJECT"\n'
        )
        marker = "      - name: Run 390px, 430px, and desktop browser acceptance\n"
        self.assertEqual(new.count(marker), 1)
        new = new.replace(marker, browser_install + marker, 1)
        additions = (
            "          # Offline provenance checks compare against accepted historical commits.\n"
            "          fetch-depth: 0\n",
            "      - name: Run H5 offline regression tests\n"
            "        run: bun run test:offline\n",
            "      - name: Test independent operations monitor with synthetic transports\n"
            "        run: node --test ../edge/operations-monitor/monitor.test.mjs\n",
        )
        self.assertLess(new.index("run: bun ci"), new.index(additions[1]))
        self.assertLess(new.index(additions[1]), new.index("run: bun run test\n"))
        for addition in additions:
            self.assertEqual(new.count(addition), 1)
            new = new.replace(addition, "", 1)
        # Required checks now run on backend-only and docs-only changes as well.
        path_filter = (
            "    paths:\n"
            "      - h5/**\n"
            "      - edge/**\n"
            "      - scripts/verify-production.sh\n"
            "      - scripts/verify-release-contract.py\n"
            "      - .github/workflows/test-h5.yml\n"
        )
        self.assertEqual(old.count(path_filter), 2)
        old = old.replace(path_filter, "")
        self.assertEqual(old, new)

    def test_no_other_accepted_tracked_paths_changed(self):
        changed = set(
            subprocess.check_output(
                ["git", "diff", "--name-only", PRODUCT_BASE], cwd=ROOT, text=True
            ).splitlines()
        )
        self.assertLessEqual(
            changed,
            {
                # Reviewed native client, offline prototype and fixed-branch policy.
                ".gitignore",
                ".railwayignore",
                "AGENTS.md",
                ".typos.toml",
                "backend/tests/api/routes/test_app_clerk_auth.py",
                # Admin removal retains personal data; the UI and response must
                # describe that truthfully and hide actions on removed users.
                "backend/app/api/routes/admin_app.py",
                # A user-initiated deletion request is recorded separately from
                # admin access removal and requires a configured retention policy.
                "backend/app/api/routes/app_users.py",
                "backend/app/api/routes/app_contents.py",
                # Public feed and detail suppress content after its author
                # requests deletion; administrative review remains available.
                "backend/app/crud.py",
                "backend/app/services/account_deletion.py",
                # A manual, bounded R2 media purge leaves deletion completion
                # and financial retention for a separate reviewed operation.
                "backend/app/services/account_deletion_media.py",
                "backend/tests/services/test_account_deletion_media.py",
                # Resolving a payment case cannot release a separate account
                # deletion hold and reopen checkout.
                "backend/app/services/paypal_orders.py",
                "backend/app/alembic/versions/9d2e4f6a8b0c_account_deletion_requests.py",
                "backend/tests/api/routes/test_account_deletion_requests.py",
                "backend/tests/api/routes/test_app_users_contents.py",
                "frontend/src/components/AppAdmin/AppUserActionsMenu.tsx",
                "design/ios-prototype/.gitignore",
                "design/ios-prototype/ACCEPTANCE.md",
                "design/ios-prototype/API.md",
                "design/ios-prototype/DESIGN.md",
                "design/ios-prototype/README.md",
                "design/ios-prototype/app.js",
                "design/ios-prototype/assets/demo-motion.mp4",
                "design/ios-prototype/assets/demo-photo.svg",
                "design/ios-prototype/checks/verify.cjs",
                "design/ios-prototype/design-tokens.json",
                "design/ios-prototype/index.html",
                "design/ios-prototype/styles.css",
                "docs/development.md",
                "ios/.gitignore",
                "ios/Config/Debug.xcconfig",
                "ios/Config/Local.example.xcconfig",
                "ios/Config/Release.xcconfig",
                "ios/Config/Staging.xcconfig",
                "ios/README.md",
                "ios/STAGING.md",
                "ios/VALIDATION.md",
                "ios/Vireal.xcodeproj/project.pbxproj",
                "ios/Vireal.xcodeproj/project.xcworkspace/contents.xcworkspacedata",
                "ios/Vireal.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
                "ios/Vireal.xcodeproj/xcshareddata/xcschemes/Vireal.xcscheme",
                "ios/Vireal.xcodeproj/xcshareddata/xcschemes/VirealLive.xcscheme",
                "ios/Vireal/AppDelegate.swift",
                "ios/Vireal/Core/API.swift",
                "ios/Vireal/Core/AppState.swift",
                "ios/Vireal/Core/Authentication.swift",
                "ios/Vireal/Core/Configuration.swift",
                "ios/Vireal/Core/Models.swift",
                "ios/Vireal/Core/PhotoProcessor.swift",
                "ios/Vireal/Resources/Assets.xcassets/AppIcon.appiconset/AppIcon.png",
                "ios/Vireal/Resources/Assets.xcassets/AppIcon.appiconset/Contents.json",
                "ios/Vireal/Resources/Assets.xcassets/Contents.json",
                "ios/Vireal/Resources/Info.plist",
                "ios/Vireal/Resources/PrivacyInfo.xcprivacy",
                "ios/Vireal/SceneDelegate.swift",
                "ios/Vireal/Testing/Fixtures.swift",
                "ios/Vireal/UI/AccountController.swift",
                "ios/Vireal/UI/AppCoordinator.swift",
                "ios/Vireal/UI/CatalogController.swift",
                "ios/Vireal/UI/CreateController.swift",
                "ios/Vireal/UI/LoginController.swift",
                "ios/Vireal/UI/TaskController.swift",
                "ios/Vireal/UI/Theme.swift",
                "ios/Vireal/UI/WorksController.swift",
                "ios/VirealTests/CoreTests.swift",
                "ios/VirealTests/HTTPTests.swift",
                "ios/VirealTests/LiveServiceTests.swift",
                "ios/VirealUITests/CreationFlowTests.swift",
                "ios/project.yml",
                "ios/scripts/check-backend.py",
                "ios/scripts/generate-icon.swift",
                # Explicit local resource-accounting scope; positive/negative
                # behavior is tested separately, not waived by this allowlist.
                "backend/app/main.py",
                "backend/app/models_resources.py",
                "backend/app/services/resource_limits.py",
                "backend/app/services/media_grants.py",
                "backend/app/services/media_privacy.py",
                "backend/app/services/storage.py",
                "backend/app/api/routes/app_media.py",
                "backend/app/alembic/versions/e7f8a9b0c1d2_resource_allocations.py",
                "backend/tests/api/routes/test_resource_limits.py",
                "backend/tests/utils/resources.py",
                "backend/tests/services/test_media_privacy.py",
                "backend/tests/core/test_db_pool.py",
                "backend/app/core/db.py",
                "tools/ci/pilot_cost_bound.py",
                "tools/ci/pilot_capacity_bound.py",
                "tools/ci/test_pilot_capacity_bound.py",
                "tools/ci/test_pilot_cost_bound.py",
                "docs/pilot-cost-acceptance.md",
                "docs/neon-security-acceptance.md",
                "docs/pilot-resource-release.md",
                # Hosted API/worker startup checks the reviewed schema without
                # migrating; CI migrations stay explicit on isolated databases.
                "backend/README.md",
                "backend/pyproject.toml",
                "backend/app/schema_readiness.py",
                "backend/scripts/prestart.sh",
                "backend/tests/core/test_schema_readiness.py",
                "deployment-cloudflare-railway.md",
                # Isolated qualification only; the dedicated CI policy suite
                # separately rejects deploys, credentials and persistent storage.
                ".github/workflows/pilot-offline-acceptance.yml",
                ".github/workflows/detect-conflicts.yml",
                "tools/ci/run_backend_offline.py",
                "tools/ci/check_tls_loopback.py",
                "tools/ci/offline-network-guard/sitecustomize.py",
                "tools/ci/test_pilot_ci_profile.py",
                "h5/scripts/test-prelaunch-isolated.py",
                # Exact reviewed legacy-deployment protection scope.
                ".github/workflows/deploy-docker-compose.yml",
                ".github/workflows/deploy.yml",
                ".pre-commit-config.yaml",
                "tools/ci/README.md",
                "tools/ci/legacy_deploy_policy.py",
                "tools/ci/test_legacy_deploy_guards.py",
                ".env.example",
                ".github/workflows/test-h5.yml",
                ".github/workflows/pre-commit.yml",
                ".github/workflows/zizmor.yml",
                ".github/workflows/playwright.yml",
                ".github/workflows/test-docker-compose.yml",
                ".github/workflows/test-backend.yml",
                ".github/workflows/test-video-task-admin-ui.yml",
                "backend/tests/services/test_alert_limits.py",
                "tools/operations/backup_once.py",
                "tools/operations/backup_capacity.py",
                "tools/operations/restore_candidate_checks.py",
                "tools/operations/test_email_once.py",
                "tools/operations/test_local_tools.py",
                "tools/operations/test_managed_security.py",
                "tools/operations/README.md",
                "docs/launch-local-closure.md",
                "README.md",
                "backend/app/api/routes/app_orders.py",
                "backend/app/api/main.py",
                "backend/app/api/routes/operations.py",
                "backend/app/api/routes/payment_webhooks.py",
                "backend/app/api/routes/replicate_webhooks.py",
                "backend/app/api/routes/app_uploads.py",
                "backend/app/models.py",
                "backend/app/models_operations.py",
                "backend/app/alembic/versions/d6e7f8a9b0c1_add_operational_budget.py",
                "backend/app/services/operational_budget.py",
                # Default-off Fal pet candidate with a finite submission cap;
                # isolated tests cover its fixed queue contract and failures.
                "backend/app/services/fal_video.py",
                "backend/isolated_tests/test_fal_video.py",
                "backend/app/services/video_task_reconciliation.py",
                "deploy/railway-variables.example",
                # Portrait delivery preserves the complete foreground and strips
                # provider audio before the reviewed AIGC labeling step.
                "backend/isolated_tests/test_portrait_video_output.py",
                "backend/app/services/operational_alerts.py",
                "backend/app/services/paypal_replacement.py",
                "backend/app/workers/video_tasks.py",
                "backend/tests/workers/test_video_tasks.py",
                "backend/tests/conftest.py",
                "backend/tests/api/routes/test_operational_controls.py",
                "backend/tests/api/routes/test_paypal_commerce.py",
                "backend/tests/api/routes/test_video_launch_convergence.py",
                "backend/tests/services/test_operational_budget.py",
                "backend/tests/utils/operations.py",
                "edge/operations-monitor/monitor.mjs",
                "edge/operations-monitor/monitor.test.mjs",
                "backend/app/api/routes/app_paypal.py",
                # Reviewed creative reposition: retired intimacy effects stay
                # inaccessible, while new themes remain visibly in design.
                "backend/app/api/routes/app_catalog.py",
                # New creative effects need an active preview at publish time
                # and while the public catalog and generation routes serve them.
                "backend/app/api/routes/admin_catalog.py",
                "backend/tests/api/routes/test_effect_catalog_wallet.py",
                "backend/app/alembic/versions/4d3e2f1a0b9c_retire_intimacy_effects.py",
                "backend/tests/api/routes/test_live_acceptance_access.py",
                "docs/creative-reposition-20261205.md",
                "docs/creative-content-review-sop.md",
                "scripts/verify-creative-staging.py",
                "scripts/test_verify_creative_staging.py",
                # Creative launch checks preserve the legacy contract mode and
                # require an exact reviewed catalog and four public switches.
                "scripts/verify-production.sh",
                "scripts/verify-release-contract.py",
                "h5/src/vireal-production.css",
                "h5/src/vireal-v1.2.html",
                "h5/scripts/build-vireal-pages.sh",
                "backend/app/api/routes/app_auth.py",
                "backend/app/services/clerk_auth.py",
                "backend/tests/services/test_clerk_auth.py",
                "backend/app/core/config.py",
                "backend/app/api/routes/app_video_tasks.py",
                "backend/app/services/video_quota.py",
                "backend/app/services/commercial_access.py",
                "backend/app/services/generation_acceptance.py",
                "backend/app/services/pilot_access.py",
                "backend/tests/api/routes/test_global_video_concurrency.py",
                "backend/tests/api/routes/test_pilot_admission.py",
                "backend/tests/api/routes/test_legacy_order_gate.py",
                "backend/tests/core/test_config_v12.py",
                "backend/tests/api/routes/test_app_video_tasks.py",
                "backend/app/services/staging_login_acceptance.py",
                "backend/tests/api/routes/test_staging_login_acceptance.py",
                "h5/src/vireal-app.js",
                "h5/src/creative-preview.js",
                # Reviewed CC0 pet input and compressed AI trial for the closed preview.
                "h5/src/media/pet-orange-source.jpg",
                "h5/src/media/pet-orange-trial.mp4",
                "h5/outputs/vireal-wan-video-h5/prototype/vireal-auth.js",
                "h5/package.json",
                "h5/tests/browser/vireal-v1.2.spec.ts",
                "h5/tests/browser/staging-login-acceptance.spec.ts",
                "h5/tests/browser/pilot-admission.spec.ts",
                "h5/tests/preview/creative-preview-only.spec.ts",
                "h5/playwright.preview.config.ts",
                "h5/playwright.staging-login.config.ts",
                "h5/tests/unit/login-closure.test.mjs",
                "h5/tests/test_vireal_h5_prototype.py",
                "h5/tests/test_public_availability_offline.py",
                "h5/tests/test_accepted_integration_offline.py",
                # Reviewed AI output labeling and owned-video reporting scope.
                "backend/app/assets/ai_generated_label.png",
                "backend/scripts/generate_ai_label.swift",
                "tools/ci/test_video_ai_label.py",
                "backend/app/alembic/versions/5f8c1d2e3a4b_video_task_reports.py",
                "backend/app/api/routes/admin_video_reports.py",
                "backend/app/api/routes/admin_video_tasks.py",
                "backend/app/api/routes/app_generations.py",
                "backend/app/alembic/versions/6a9e4c2d1b7f_output_delivery_review.py",
                "backend/app/alembic/versions/7b0f3c4d5e6a_input_upload_review.py",
                "backend/app/alembic/versions/8c1d2e3f4a5b_upload_effect_scope.py",
                "backend/app/api/routes/admin_uploads.py",
                "backend/tests/api/routes/test_input_upload_review.py",
                "backend/tests/api/routes/test_generation_acceptance.py",
                "backend/tests/api/routes/test_internal_acceptance.py",
                # Reviewed single-image creative model candidate and its
                # exact provider schema; no effect is published by these files.
                "backend/app/services/replicate_video.py",
                "backend/app/services/effect_validation.py",
                "backend/tests/services/test_replicate_video.py",
                "backend/tests/services/test_effect_validation.py",
                "frontend/src/routes/_layout/upload-reviews.tsx",
                # Protected admin intake queue for user-initiated deletion;
                # the browser has no completion or destructive action.
                "frontend/src/routes/_layout/account-deletion.tsx",
                "frontend/src/components/Sidebar/AppSidebar.tsx",
                "frontend/src/routeTree.gen.ts",
                "backend/app/services/coin_wallet.py",
                # API review endpoints regenerate the checked-in frontend client;
                # CI packaging fixes scope vendored text and generated assets.
                "frontend/src/client/index.ts",
                "frontend/src/client/sdk.gen.ts",
                "frontend/src/client/types.gen.ts",
                "frontend/src/routes/_layout/video-tasks.tsx",
                "frontend/tests/video-tasks.spec.ts",
                "pyproject.toml",
            },
        )
        for path in ("h5/bun.lock",):
            with self.subTest(path=path):
                self.assertEqual(accepted(path), current(path))
        # The reviewed finite-pool change replaces this one expression only.
        # Preserve pre-ping, initialization, imports and the rest of the module.
        path = "backend/app/core/db.py"
        old, new = accepted(path), current(path)
        prior = "return create_engine(database_url, pool_pre_ping=True)"
        bounded = (
            "return create_engine(\n"
            "        database_url,\n"
            "        pool_pre_ping=True,\n"
            "        pool_size=settings.DATABASE_POOL_SIZE,\n"
            "        max_overflow=settings.DATABASE_POOL_MAX_OVERFLOW,\n"
            "        pool_timeout=settings.DATABASE_POOL_TIMEOUT_SECONDS,\n"
            "    )"
        )
        self.assertEqual(old.count(prior), 1)
        self.assertEqual(new.count(bounded), 1)
        self.assertEqual(old, new.replace(bounded, prior, 1))

    def test_all_accepted_browser_cases_remain_and_prelaunch_script_is_unchanged(self):
        path = "h5/tests/browser/vireal-v1.2.spec.ts"
        # Case bodies and fixture changes are separately reviewed. No original
        # test or dynamically generated scenario may disappear in this package.
        case = r"^\s*(?:test\(|for \(const scenario of).*"
        current_cases = iter(re.findall(case, current(path), re.M))
        for original_case in re.findall(case, accepted(path), re.M):
            self.assertIn(original_case, current_cases)
        old, new = (
            json.loads(accepted("h5/package.json")),
            json.loads(current("h5/package.json")),
        )
        self.assertEqual(old["dependencies"], new["dependencies"])
        self.assertEqual(old["devDependencies"], new["devDependencies"])
        for name, value in old["scripts"].items():
            self.assertEqual(new["scripts"][name], value)


if __name__ == "__main__":
    unittest.main()
