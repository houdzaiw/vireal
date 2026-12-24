# H5 单条宠物视频收款接入方案（待商户和效果验收）

## 约束和当前状态

- 首个候选商品是用户上传一张有权使用的猫狗照片，生成一条 5 秒、768p、无音轨且带 AI 标识的短视频。只有真实模型、输入/输出审核、成本与失败处理验收通过后，才能把它列为可购买商品。
- Paddle 客服确认大陆个人可申请，单条数字视频可提交审核；这不是 Vireal 的账号、域名或商品批准。现有 PayPal 商户已停用，生产收款继续关闭。
- Paddle 的公开规则禁止储值和商店余额。因此商品必须是一笔支付对应一条视频，不得把既有 PayPal 金币包换成 Paddle 价格，也不得把内部测试币展示成购买所得。
- 实际标价、币种本地化、交付时限和失败退款文字需要在商户申请前确定。价格 ID、商户 API 密钥和 webhook 密钥只能通过服务端环境变量配置；公开页面只读取非密钥的商品说明与经服务端确认的价格信息。

## 购买与交付

1. 已登录用户先上传照片，确认使用权，并等待输入审核通过。审核被拒绝的照片不能创建结算交易。上传服务、真人肖像限制、地区、资源预算和效果目录仍由服务端核验。
2. 用户选择固定的宠物 5 秒效果。服务端创建一条**单条视频购买意向**，绑定用户、已审核上传、效果与变体、报价版本和请求幂等键。数据库唯一约束限制同一幂等键及同一提供商交易的重复绑定。
3. 服务端按固定的一次性 Paddle price ID 创建交易，数量为 1，保存返回的交易 ID；H5 只用该 ID 打开 Paddle Checkout。前端成功回调只刷新状态，不授予生成资格。
4. 服务端核验 Paddle-Signature、时间戳及 event ID，并核对 `transaction.completed` 对应的交易、商品、数量、金额/币种和购买意向。重复或乱序 webhook 不会再次生成。必要时向 Paddle API 复核交易。只有已完成交易能获得**一次**视频生成资格。
5. 生成任务使用购买意向的一次性资格，不走金币余额和扣币。任务与购买意向是一对一关联；任务、资源预算和提供商提交均有独立幂等/并发保护。支付成功但暂时无法提交时保留待履约状态，由后台重试或人工处理，不能默默丢单。
6. 输出审核通过后交付下载；失败、审核拒绝、超时及内容无法交付进入退款/人工处理队列。退款使用原交易的 Paddle adjustment，保存申请和最终批准状态。退款不能只靠本地标记推断到账。
7. 客户页面显示订单、生成、审核、交付或退款的真实状态与客服入口。客服处理争议和删除/保留期限与公开条款一致。

## 数据和安全边界

- 新建独立的直接购买记录与 webhook 事件记录；不复用 `AppOrder.coin_quantity`、PayPal 捕获 ID 或 `AppCoinLedger`。历史金币、订单和退款流程保持原样。
- 新表迁移须与支付路由一起评审，并在单独备份及迁移授权后部署。当前服务的启动校验要求数据库 revision 与代码 head 精确一致；在宠物模型复测前单独增加迁移会阻断关闭态预发布的后续部署。
- 购买记录保存用户、上传、效果/变体、价格快照、Paddle 交易 ID、状态、任务 ID、退款 ID 与关键时间；敏感卡资料不落库。设置交易 ID、任务 ID、事件 ID 唯一约束，并在状态转移时使用数据库锁。
- 支付、地区、上传、生成分别有默认关闭的开关。商户 sandbox/live 配置不得混用；webhook 端点按环境使用独立密钥。不能从浏览器回调、查询参数或未签名地区头授予资格。
- 全球市场名单只包含商户允许结算的买家地区、已完成当地合规核查且能运营支持的地区。名单默认空；中国大陆可以在完成相同核查后显式列入。

## 验收顺序

1. 宠物模型的真实预发布样本、成本、版权/内容审核、AI 标识和下载验收。
2. 明确价格、交付时限、退款规则与法律页面；准备自有 HTTPS 域名及可到达的客服邮箱，完成 Paddle 个人账号、身份、银行卡、商品和域名审核。
3. Sandbox 验证创建交易、完成支付、签名校验、重复/乱序 webhook、任务一次性、失败退款、拒付、对账和断网恢复；不对真实用户开闸。
4. 真实小额支付及退款验收，确认到账/对账；再按逐国名单和运营值守能力决定公开 H5 开放范围。

官方依据：[Paddle 一次性数字商品](https://developer.paddle.com/get-started/how-paddle-works/digital-products/)、[创建交易](https://developer.paddle.com/build/transactions/create-transaction/)、[webhook 签名](https://developer.paddle.com/webhooks/about/signature-verification/)、[事件去重](https://developer.paddle.com/webhooks/about/how-webhooks-work/)、[退款 adjustment](https://developer.paddle.com/api-reference/adjustments/create-adjustment/)、[域名审核](https://www.paddle.com/help/start/account-verification/what-is-domain-verification)、[可接受使用规则](https://www.paddle.com/help/start/intro-to-paddle/what-am-i-not-allowed-to-sell-on-paddle)。
