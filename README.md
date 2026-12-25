# sign_ikuuu

ikuuu 自动签到，**Cookie 直连签到 + Telegram 一键登录全自动续期（可降级为企微手动转发）**。

签到接口 `/user/checkin` 本身不需要验证码，只在登录环节有极验点选验证码。由于 GitHub Actions 机房出口 IP 被极验风控标记，账号密码自动登录已难以稳定通过；本项目改用站点自带的 **Telegram 一键登录**（网页弹出 6 位数字 → 发给 `@iKuuuu_VPN_bot`），**完全不碰极验**。配置 `TG_SESSION` 后由 Telethon userbot 自动发数字，全程无人值守；未配置或发送失败时，自动降级为企业微信推送数字由你手动转发（不占用 Server酱免费额度）。

## 前提：Telegram 账号必须先在 ikuuu 绑定

Telegram 一键登录的 6 位数字，必须由**已绑定该 ikuuu 账号的 Telegram 账号**发给 `@iKuuuu_VPN_bot`。bot 靠发消息者的 Telegram 用户 ID 识别是哪个 ikuuu 账号，没绑定或绑错号会导致登录失败（一直等不到确认或提示数字无效）。配置前先确认：

1. 浏览器登录 ikuuu，打开左侧 **我的账号**（`https://ikuuu.top/user/profile`）
2. 看右侧 **绑定 Telegram 账号** 卡片：显示了具体用户名（如 `@Hsx1985`）就说明已绑定；未绑定或不是你要用的号，点卡片里的 **绑定其他账号**，按提示在 Telegram 里完成绑定
3. 确认无误后，后续所有与一键登录相关的配置都用这个 Telegram 号：
   - 手动降级模式：用这个号把企业微信推送的 6 位数字发给 `@iKuuuu_VPN_bot`
   - 全自动 userbot：`TG_API_ID` / `TG_API_HASH` / `TG_SESSION` 必须用这个号申请、生成（即下文「可选：开启全自动转发」）

## 工作原理：签到与续期解耦

每天北京时间 **07:17**（UTC 23:17，错峰避开整点）定时运行：

1. **Cookie 直连签到（主路径）**：带 `IKUUU_COOKIE` 直接 POST `/user/checkin`，快、稳、零验证码、零交互。
2. **到期/失效时 Telegram 一键登录续期**：`cookie_ttl_check.py` 发现剩余有效期 `< 20 小时`，或直连签到失败时：
   - `tg_login.py` 请求 `/auth/login`，解析出本次的 `token` 与 6 位数字；
   - 优先用 Telethon userbot（`TG_API_ID` / `TG_API_HASH` / `TG_SESSION`）自动把数字发给 **@iKuuuu_VPN_bot**；未配置或失败时降级为企业微信推送数字由你手动转发；
   - bot 确认后完成登录（数字有效期很短，不要发到群里）；
   - CI 每 3 秒轮询 `/auth/qrcode_check`，确认后 POST `/auth/qrcode_login`（附带 `remember=1`）取得新 Cookie；
   - 用 `GH_PAT` + PyNaCl `SealedBox` 加密写回 `IKUUU_COOKIE` secret，并推送 `[ikuuu] Telegram 登录续期成功`（含新 Cookie 到期时间）；若当天尚未签到则立即签到并推送。
3. **未完成提醒**：若 10 分钟内未收到确认，推送「Telegram 登录续期未完成」提醒，可手动重新触发获取新数字。

### 关于 Cookie 有效期

- 通过 GitHub Actions 的 Telegram 登录，服务端下发会话约 **24 小时**（实测 23.97 小时），因此基本**每天需要续期一次**；开启 userbot 后全自动完成，降级模式下才需要你转发 6 位数字。
- 手动在常用浏览器登录并勾选 **Remember Me**，通常可拿到 6~7 天长会话；若想减少交互频率，仍可手动更新一次 `IKUUU_COOKIE`。
- 签到不会刷新 `expire_in`，会话时长由登录那一刻服务端按风险等级下发。

### 相关文件

| 文件 | 作用 |
|---|---|
| `sign_ikuuu.py` | Cookie 直连签到 + 企业微信推送 |
| `tg_login.py` | Telegram 一键登录（生成数字 → userbot 自动发或企微降级 → 轮询确认 → 写回 secret 并推送续期成功通知 → 可选签到） |
| `tg_session.py` | 一次性生成 Telegram userbot 的 `StringSession` 并写回 Secrets |
| `cookie_ttl_check.py` | 检查 Cookie 剩余有效期，输出 `need_renew` |
| `login_solve.py` | 旧版账号密码过极验登录（已勾选 Remember Me，保留备用，主流程不再调用） |
| `.github/workflows/sign_ikuuu.yml` | 定时签到 + Telegram 续期 + 未完成提醒 |
| `.github/workflows/tg_renew.yml` | 手动触发 Telegram 登录续期（支持 `tg_token`/`tg_number` 联调参数） |
| `.github/workflows/tg_session.yml` | 一次性初始化 `TG_SESSION`（两步：`send_code` → `sign_in`） |

## 使用步骤

### 第一步：Fork 本仓库

打开项目页面 → 右上角 Fork 到自己的 GitHub 账号。

### 第二步：设置 Secrets

Settings → Secrets and variables → Actions → New repository secret：

| Name | 必填 | 说明 |
|---|---|---|
| `GH_PAT` | **必填** | 用于把新 Cookie 写回 secret 的 GitHub Token，需具备本仓库 Actions secrets 读写权限（classic token 勾选 `repo`；fine-grained token 需 Actions secrets: Read and write） |
| `WX_AGENTID` / `WX_CORPID` / `WX_CORPSECRET` | **必填** | 企业微信应用消息参数，用于推送 6 位登录数字、签到结果和未完成提醒（不占用 Server酱额度） |
| `IKUUU_COOKIE` | 建议 | 会话 Cookie，可先留空由 Telegram 登录生成；也可填一份现有 Cookie 起步 |
| `TG_API_ID` / `TG_API_HASH` / `TG_SESSION` | 选填 | 全自动转发所需：Telegram 用户账号凭据与 StringSession，配齐后自动发 6 位数字给 bot；不配则降级企微手动转发 |
| `SC_SENDKEY` | 选填 | Server酱 SendKey，主流程已不再调用 |

`IKUUU_COOKIE` 格式（含 `expire_in` 字段供 TTL 检查）：

```
PHPSESSID=xxxx; uid=xxxx; email=xxx%40qq.com; key=xxxx; ip=xxxx; expire_in=xxxx; session_version=0
```

> 使用自己的 Telegram 账号提前添加并对话 `@iKuuuu_VPN_bot`，并确认该号已在 ikuuu「我的账号 → 绑定 Telegram 账号」中绑定（见上文「前提：Telegram 账号必须先在 ikuuu 绑定」）。

### 可选：开启全自动转发（Telegram userbot）

1. 到 https://my.telegram.org/apps 用绑定 ikuuu 的那个 Telegram 号申请 `api_id` 与 `api_hash`。
2. Actions → **iKuuu Telegram Session 初始化（一次性）** → Run workflow，选 `send_code` 填入手机号、`api_id`、`api_hash`；运行日志会得到 `phone_code_hash`。
3. 再次运行该 workflow，选 `sign_in`，填入同样的手机号/`api_id`/`api_hash`、上一步的 `phone_code_hash` 以及 Telegram 发来的验证码（若开了两步验证再填 `password`）。成功后脚本会自动写回 `TG_API_ID` / `TG_API_HASH` / `TG_SESSION` 三个 secret。
4. 删除该初始化 workflow 的历史 run 日志以清除输入记录。之后续期时由 CI 自动把 6 位数字发给 bot，无需任何操作；若 Telegram 风控导致 session 失效，会自动降级为企业微信推送数字。

> 注意：bot 通过发消息者的 Telegram 用户 ID 识别 ikuuu 账号，因此必须使用已绑定 ikuuu 的那个 Telegram 号；`TG_SESSION` 等同该账号的访问凭据，请妥善保管。如收不到确认，先回 ikuuu「我的账号」核对绑定的是否就是这个 TG 号。

### 第三步：启用并测试

Actions → 首次 Fork 点击 Enable workflows → 选择 **Auto Sign-in for BBS** → Run workflow 手动测试一次。

- `force_login`：勾上则忽略现有 Cookie，强制走 Telegram 一键登录并签到。
- 也可单独触发 **iKuuu Telegram 登录续期**（`tg_renew.yml`），`checkin_after` 控制登录后是否立即签到。

## 常见问题

- **弹窗显示 "Bot domain invalid"**：只是 Telegram 网页挂件的回调域名配置失效，不影响「手动给 `@iKuuuu_VPN_bot` 发 6 位数字」这条路径。
- **提示「数字无效」**：数字过期或发错了组。请只发企业微信最新推送的那 6 位数字，并及时发送；过期后重新触发工作流获取新数字。
- **收到「Telegram 登录续期未完成」**：10 分钟内未收到 bot 确认，Cookie 未更新；手动触发 `tg_renew` 重新获取数字即可。
- **userbot 自动发送失败**：会看到「Telegram 自动发送失败」并自动降级为企业微信推送数字；若频繁出现，重新跑一次 `tg_session.yml` 刷新 `TG_SESSION`。
- **my.telegram.org 提示 Too many attempts**：多为出口 IP 限流，与账号无关；此时无需自建应用，仓库已预置可用的 `TG_API_ID` / `TG_API_HASH`，直接跑 `tg_session.yml` 即可（两步需复用同一次 auth key，脚本已自动处理）。

## 推送与退出码

- 签到失败时脚本以非零退出码结束，Actions 运行显示红色 X，便于观察。
- Telegram 续期失败会标红并额外推送提醒，不会静默掩盖 Cookie 过期。
- 续期成功时无论后面是否补签到，都会推送一条 `[ikuuu] Telegram 登录续期成功`：新 Cookie 已写回 secret、剩余小时数与到期时间（北京时间），以及本次是否跳过重复签到，方便确认续期确实发生。
