# Vireal

Vireal 是一个基于 FastAPI full-stack template 二次开发的 App 后端和后台管理系统。

## 当前能力

- H5 使用 Clerk 正式认证，支持邀请制邮箱验证码、Google 和 Apple；App 用户与后台管理员独立账号体系。
- App 用户资料修改，支持昵称和头像。
- 图片上传支持本地文件和私有 Cloudflare R2；R2 模式通过稳定应用 URL 加短期签名跳转提供访问，并可为 Replicate 生成独立签名 URL。
- 动态效果目录与视频闭环：MiniMax、Wan、Seedance 白名单，单双图效果、签名 Webhook、每日与并发额度、PostgreSQL Worker、私有 R2 播放和 24 小时清理。
- 服务端金币账户与不可变流水；管理员可发放或扣减金币，任务创建事务内扣币，确定失败或取消仅退款一次。
- 文字/图片动态发布、动态流和详情。
- Apple IAP、Google Play 订单与支付回调处理。
- 支付事件幂等处理，支持本地模式和 shared-secret 基础防护。
- 后台管理 App 用户、效果分类、效果变体、R2 运营媒体、金币调整、内容、订单、运营配置和操作日志。
- React 后台管理页面和 Playwright E2E 验收测试。

## 本地启动

```bash
cp .env.example .env
docker compose up -d db mailpit

cd backend
uv run alembic upgrade head
uv run python app/initial_data.py
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
```

生成结果转存和过期清理需要另开一个终端运行 Worker：

```bash
cd backend
uv run python -m app.workers.video_tasks
```

另开终端启动后台前端：

```bash
cd frontend
bun install
bun run dev --host 0.0.0.0
```

## 常用地址

```text
Backend API: http://localhost:8000
Swagger Docs: http://localhost:8000/docs
Frontend: http://localhost:5173
Mailpit: http://localhost:8025
PostgreSQL: localhost:5432
```

## H5 真实登录与 R2 实链路验证

生产 H5 源码位于 `h5/src/vireal-v1.2.html`，视觉基准是不可修改的 `h5/outputs/vireal-wan-video-h5/prototype/prototype_v1.2.html`。不要直接使用 `file://` 打开进行真实 API 验证；通过构建脚本注入 Clerk Publishable Key 和 API 地址：

```bash
cd h5
VIREAL_API_BASE_URL=https://api.example.com \
VITE_CLERK_PUBLISHABLE_KEY=pk_test_replace-me \
bash scripts/build-vireal-pages.sh
python3 -m http.server 5173 --directory dist/vireal-pages
```

然后访问：

```text
http://localhost:5173/
```

H5 使用 Clerk Session Token 调用 `/app/auth/session` 初始化本地用户，再动态读取目录、真实金币余额、每日额度与并发额度。客户端只提交 `effect_id + variant_id + upload_ids`；模型、价格、时长和提示词均由服务端解析。生产必须设置 `APP_AUTH_MODE=clerk`，此时设备登录接口返回 410。底部导航固定为“发现、作品、我的”，钱包从顶部余额进入，不提供 H5 充值套餐。

Clerk 的普通 Session Token 必须增加 `{"aud":"vireal-api"}` 自定义 claim。Railway 保存 `CLERK_SECRET_KEY`，Pages 只保存 `VITE_CLERK_PUBLISHABLE_KEY`，不得互换或下发服务端 Secret。管理台的登录、用户、Items 和 Vireal 管理接口在生产环境都要求 Cloudflare Access JWT；超级管理员密码是第二层验证。

H5 会轮询任务状态，作品列表由服务端恢复。成功后使用短期 R2 签名地址播放视频；签名密钥、提示词、对象 Key 和 Replicate Token 不会进入浏览器。

## Cloudflare R2

生产环境建议创建私有 Bucket `vireal-media-prod`，然后在 Cloudflare Dashboard 的 R2 API Tokens 中创建仅限该 Bucket 的 Object Read & Write 凭据。后端使用 S3 兼容 Endpoint：

```env
APP_IMAGE_STORAGE_BACKEND=r2
R2_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com
R2_ACCESS_KEY_ID=<R2_ACCESS_KEY_ID>
R2_SECRET_ACCESS_KEY=<R2_SECRET_ACCESS_KEY>
R2_BUCKET_NAME=vireal-media-prod
R2_OBJECT_PREFIX=vireal
R2_DOWNLOAD_URL_EXPIRE_SECONDS=300
R2_REPLICATE_URL_EXPIRE_SECONDS=3600
R2_VIDEO_PLAYBACK_URL_EXPIRE_SECONDS=300
APP_MEDIA_RETENTION_HOURS=24
```

R2 模式下，上传接口返回 `upload_id`、过期时间和稳定的应用内 URL。登录用户读取该 URL 时由后端鉴权；提交 Replicate 时生成 1 小时有效的独立签名地址。密钥只配置在 API 和 Worker 环境变量中。

在 Bucket 的 `Settings > Object Lifecycle Rules` 添加规则：Prefix 设为 `vireal/`，对象年龄达到 1 天后删除。生命周期删除可能在到期后继续延迟最多约 24 小时；若产品要求精确到 24 小时，应另外运行应用侧定时清理任务。

## Replicate 模型白名单与任务额度

保持 `REPLICATE_ENABLED=False` 完成无费用测试。公网 HTTPS API 和无重定向 Webhook 就绪后，再补齐并启用：

```env
REPLICATE_ENABLED=True
REPLICATE_API_TOKEN=<server-side-token>
REPLICATE_STANDARD_MODEL=minimax/video-01
REPLICATE_ADVANCED_MODEL=wan-video/wan-2.7-r2v
REPLICATE_R2V_MODEL=wan-video/wan-2.7-r2v
REPLICATE_WEBHOOK_URL=https://api.usevireal.com/api/v1/webhooks/replicate
REPLICATE_WEBHOOK_SIGNING_SECRET=whsec_<signing-secret>
REPLICATE_REQUEST_TIMEOUT_SECONDS=30
REPLICATE_WEBHOOK_TOLERANCE_SECONDS=300
APP_USER_DAILY_REAL_SUBMISSIONS=5
APP_USER_MAX_CONCURRENT_VIDEO_TASKS=1
APP_WAN_DAILY_GLOBAL_SUBMISSIONS=3
LOCAL_DEMO_ENABLED=False
LOCAL_DEMO_FFMPEG_PATH=/usr/bin/ffmpeg
LOCAL_DEMO_TIMEOUT_SECONDS=180
REPLICATE_POC_MAX_SUBMISSIONS=0
```

效果变体只允许 `minimax/video-01`、`wan-video/wan-2.7-r2v` 和 `bytedance/seedance-2.0`。正式环境必须保持 `LOCAL_DEMO_ENABLED=False`，避免额度或服务商异常时返回模拟生成；`REPLICATE_POC_MAX_SUBMISSIONS=0` 表示关闭历史累计 PoC 上限。每日额度、单用户并发额度和 Wan 全站额度仍会生效。任何 `submission_unknown` 都不得自动退款或重提，必须先核对服务商状态。

### Fal 宠物单图候选（默认关闭）

`FAL_ENABLED=False` 是默认值。代码仅接受 `minimax/h3-max-turbo/image-to-video` 的单张图、5 秒、768P 队列请求；生成结果仍由 Worker 转成无音轨的竖屏交付视频。准备受控验收时，在 API 与 Worker 同时设置 `FAL_ENABLED=True`、服务器端 `FAL_API_KEY`、`FAL_REQUEST_TIMEOUT_SECONDS=30` 和按批准额度填写的正整数 `FAL_POC_MAX_SUBMISSIONS`；零值不能与启用开关同时使用。必须使用 R2 图片存储，`R2_REPLICATE_URL_EXPIRE_SECONDS` 至少为 900 秒；正式环境保持 `LOCAL_DEMO_ENABLED=False`。不要把 API 密钥放入 H5。

新效果变体的 `provider` 为 `fal`，`model` 为上述固定模型，`model_type` 为 `image-to-video`。预算价格键是 `video:minimax/h3-max-turbo/image-to-video:5:768P:image-only`，来源为 `fal`；在预算窗口录入该来源的实际花费、未报告上界及对应价格证据后才可开启新任务。该模型的目录展示随 `FAL_ENABLED` 关闭。发布效果、放入 `APP_LAUNCH_EFFECT_SLUGS`、开放注册和支付仍分别受现有发布门禁控制。

提交请求关闭服务商自动重试，并将启动等待限制为 600 秒。队列 ID 持久化后由后台轮询对账；响应不明确的任务保留 `submission_unknown`，不得自动退款或重提。若队列显示完成但结果 URL 已过期，先人工核查服务商账单及任务，再决定客户处理。上线前需在受控环境用自有或获授权图片验证 API、Worker、R2 交付和人工对账，核对真实成本与输出质量。

### 五人受邀试运行（需另行批准配置及发布）

`APP_GLOBAL_MAX_CONCURRENT_VIDEO_TASKS=1` 将所有用户、模型和日期的在途真实任务合计限制为一个。检查与预留共用数据库事务锁，可约束多个 API 进程；`submission_unknown` 和输出保存／交付中的任务继续占位，不能只按 Worker 数量或单用户并发判断。已有每日预算及幂等、扣费和退款规则继续生效。

`APP_PILOT_ENABLED` 默认 `False`，`APP_PILOT_INVITED_EMAILS` 默认空列表。实际试运行须在 API／Worker 使用一致的已批准配置，设置最多五个不重复的 ASCII 受邀邮箱（JSON 数组，大小写不敏感），保留 `APP_PUBLIC_REGISTRATION_ENABLED=False`，并使用正确的 Clerk 实例、签名地区检查及全站并发一。此模式与旧特殊验收、免费模拟生成和管理员公开注册互斥；不会自动启用充值、上传或生成。

`/?pilot=1#register` 仅显示受邀注册界面，链接本身不授予权限。后端按 Clerk 验证过的主邮箱绑定业务身份，序列化同邮箱的首次登录；非名单账号不能初始化新业务身份或提交新付款、上传、生成。新业务操作重新核对当前身份，名单移除后保留历史钱包／订单／交付访问，已付款后台处理继续运行。名单不会出现在公共配置响应中。

这里限制的是应用业务准入，不代表已限制 Clerk 控制台外所有供应商账号的创建，也不代替邮件邀请发送。真实受邀邮箱、邀请投递方式、预算和值守安排须在开放前确认。代码整合、离线测试及本机构建均不表示线上配置或商业开放已经通过。

部署前必须替换默认的 `SECRET_KEY`、PostgreSQL 密码和管理员密码。若 H5 与 API 不同源，把完整 H5 Origin 以 JSON 数组配置到 `BACKEND_CORS_ORIGINS`，例如 `["https://h5.example.com"]`。Webhook URL 不得发生 HTTP→HTTPS 或尾斜杠重定向。

Compose 已包含 `video-worker` 服务。部署时先运行 migration，再启动 API 和 Worker：

```bash
docker compose run --rm backend bash scripts/prestart.sh
docker compose up -d backend video-worker
```

## 国际版云部署

当前 FastAPI、PostgreSQL 队列 Worker 和私有 R2 实现推荐使用混合部署：H5 放 Cloudflare Pages，API 和 Worker 放 Railway，数据库放 Neon，Cloudflare 继续负责 DNS、代理和 R2。

完整资源创建、环境变量、域名、无重定向 Webhook 和双模式受控验收步骤见 [`deployment-cloudflare-railway.md`](deployment-cloudflare-railway.md)。Railway 变量模板位于 [`deploy/railway-variables.example`](deploy/railway-variables.example)，公网验收脚本位于 [`scripts/verify-production.sh`](scripts/verify-production.sh)。

## 验证

```bash
cd backend
uv run ruff check app tests
uv run mypy app
uv run python -m compileall app tests
uv run pytest

cd ../frontend
bun run lint
bun run build
bunx playwright test tests/app-admin.spec.ts --project=chromium
```

## 说明

现有 Apple/Google 订单接口继续保留，但本期不兑换金币，也不新增 H5 支付入口。生产切换前须在预发布环境分别完成 MiniMax、Wan、Seedance 的真实生成验收；`submission_unknown` 不会自动退款或重新创建 prediction，以避免重复计费与补偿。
