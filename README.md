# sign_ikuuu

ikuuu 自动签到，**Cookie 直连签到 + Telegram 一键登录半自动续期**。

签到接口 `/user/checkin` 本身不需要验证码，只在登录环节有极验点选验证码。由于 GitHub Actions 机房出口 IP 被极验风控标记，账号密码自动登录已难以稳定通过；本项目改用站点自带的 **Telegram 一键登录**（网页弹出 6 位数字 → 发给 `@iKuuuu_VPN_bot`），**完全不碰极验**，由企业微信应用消息把数字推送给你，你转发一条消息即可完成续期（不占用 Server酱免费额度）。

## 工作原理：签到与续期解耦

每天北京时间 **07:17**（UTC 23:17，错峰避开整点）定时运行：

1. **Cookie 直连签到（主路径）**：带 `IKUUU_COOKIE` 直接 POST `/user/checkin`，快、稳、零验证码、零交互。
2. **到期/失效时 Telegram 一键登录续期**：`cookie_ttl_check.py` 发现剩余有效期 `< 20 小时`，或直连签到失败时：
   - `tg_login.py` 请求 `/auth/login`，解析出本次的 `token` 与 6 位数字；
   - 通过企业微信应用消息把数字推送给你；
   - 你把这 6 位数字发给 Telegram 机器人 **@iKuuuu_VPN_bot**（有效期很短，请尽快发送，不要发到群里）；
   - CI 每 3 秒轮询 `/auth/qrcode_check`，确认后 POST `/auth/qrcode_login`（附带 `remember=1`）取得新 Cookie；
   - 用 `GH_PAT` + PyNaCl `SealedBox` 加密写回 `IKUUU_COOKIE` secret；若当天尚未签到则立即签到并推送。
3. **未完成提醒**：若 10 分钟内未收到确认，推送「Telegram 登录续期未完成」提醒，可手动重新触发获取新数字。

### 关于 Cookie 有效期

- 通过 GitHub Actions 的 Telegram 登录，服务端下发会话约 **24 小时**（实测 23.97 小时），因此基本**每天需要转发一次 6 位数字**，每次几秒钟。
- 手动在常用浏览器登录并勾选 **Remember Me**，通常可拿到 6~7 天长会话；若想减少交互频率，仍可手动更新一次 `IKUUU_COOKIE`。
- 签到不会刷新 `expire_in`，会话时长由登录那一刻服务端按风险等级下发。

### 相关文件

| 文件 | 作用 |
|---|---|
| `sign_ikuuu.py` | Cookie 直连签到 + 企业微信推送 |
| `tg_login.py` | Telegram 一键登录（生成/推送 6 位数字 → 轮询确认 → 写回 secret → 可选签到） |
| `cookie_ttl_check.py` | 检查 Cookie 剩余有效期，输出 `need_renew` |
| `login_solve.py` | 旧版账号密码过极验登录（已勾选 Remember Me，保留备用，主流程不再调用） |
| `.github/workflows/sign_ikuuu.yml` | 定时签到 + Telegram 续期 + 未完成提醒 |
| `.github/workflows/tg_renew.yml` | 手动触发 Telegram 登录续期（支持 `tg_token`/`tg_number` 联调参数） |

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
| `SC_SENDKEY` | 选填 | Server酱 SendKey，主流程已不再调用 |

`IKUUU_COOKIE` 格式（含 `expire_in` 字段供 TTL 检查）：

```
PHPSESSID=xxxx; uid=xxxx; email=xxx%40qq.com; key=xxxx; ip=xxxx; expire_in=xxxx; session_version=0
```

> 使用自己的 Telegram 账号提前添加并对话 `@iKuuuu_VPN_bot`，确保该 Telegram 账号已绑定你的 ikuuu 账号。

### 第三步：启用并测试

Actions → 首次 Fork 点击 Enable workflows → 选择 **Auto Sign-in for BBS** → Run workflow 手动测试一次。

- `force_login`：勾上则忽略现有 Cookie，强制走 Telegram 一键登录并签到。
- 也可单独触发 **iKuuu Telegram 登录续期**（`tg_renew.yml`），`checkin_after` 控制登录后是否立即签到。

## 常见问题

- **弹窗显示 "Bot domain invalid"**：只是 Telegram 网页挂件的回调域名配置失效，不影响「手动给 `@iKuuuu_VPN_bot` 发 6 位数字」这条路径。
- **提示「数字无效」**：数字过期或发错了组。请只发企业微信最新推送的那 6 位数字，并及时发送；过期后重新触发工作流获取新数字。
- **收到「Telegram 登录续期未完成」**：10 分钟内未收到 bot 确认，Cookie 未更新；手动触发 `tg_renew` 重新获取数字即可。

## 推送与退出码

- 签到失败时脚本以非零退出码结束，Actions 运行显示红色 X，便于观察。
- Telegram 续期失败会标红并额外推送提醒，不会静默掩盖 Cookie 过期。
