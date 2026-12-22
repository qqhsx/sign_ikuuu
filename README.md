# sign_ikuuu

ikuuu 自动签到，**账号密码自动过极验登录 + Cookie 自动续期**，无需手动更换 Cookie。

站点登录启用了极验点选验证码（按顺序点选图案），因此早期版本只能靠手动复制到期 Cookie。现在通过
[LeapYa/geetest-captcha-solver](https://github.com/LeapYa/geetest-captcha-solver) 自动识别验证码完成登录，
登录成功后把新 Cookie 加密写回 `IKUUU_COOKIE` secret，实现自愈续期。签到接口 `/user/checkin` 本身不需要验证码。

## 工作原理：签到与续期解耦

每天北京时间 **07:17**（UTC 23:17，错峰避开整点）定时运行，按以下顺序执行：

1. **Cookie 直连签到（主路径）**：带 `IKUUU_COOKIE` 直接 POST `/user/checkin`，快、稳、零验证码。
2. **提前宽松续期**：`cookie_ttl_check.py` 检查 Cookie 的 `expire_in`，若剩余有效期 **< 20 小时**（Cookie 实测有效期约 32 小时，即提前约一天），就温和地过验证登录一次，**仅把新 Cookie 写回 secret，不重复签到推送**。
   - 单次 `ATTEMPTS=2`、`continue-on-error: true`：验证码没过也不标红、不影响当天签到、不密集重试；失败零代价，留到次日再试。
3. **失效兜底（最后防线）**：只有 Cookie 真的失效（直连签到失败）才强制登录（`ATTEMPTS=3`）并签到、写回新 Cookie。

这样把"验证有概率 + 密集会触发极验风控"的风险从"失效当天必须一次过"摊薄到平时低频尝试，
平时靠 Cookie 直连，临近到期提前保鲜，永远不走到断签悬崖。

登录成功后由 `login_solve.py` 用 `GH_PAT` + PyNaCl `SealedBox` 加密调用 GitHub API 写回 `IKUUU_COOKIE`，
因此 Cookie 过期能自动续期，无需人工搬运。

### 相关文件

| 文件 | 作用 |
|---|---|
| `sign_ikuuu.py` | Cookie 直连签到 + 企业微信 / Server酱推送 |
| `login_solve.py` | 账号过验证登录 → 写回 `IKUUU_COOKIE` secret → 签到（`RENEW_ONLY=1` 时只写回） |
| `cookie_ttl_check.py` | 检查 Cookie 剩余有效期，输出 `need_renew` |
| `.github/workflows/sign_ikuuu.yml` | 定时签到 + 提前宽松续期 + 失效兜底 |
| `.github/workflows/login-solve.yml` | 单独手动触发完整过验证登录续期 |

## 使用步骤

### 第一步：Fork 本仓库

打开项目页面 → 右上角 Fork 到自己的 GitHub 账号。

### 第二步：设置 Secrets

Settings → Secrets and variables → Actions → New repository secret：

**账号与自动续期（必填）**

| Name | 说明 |
|---|---|
| `IKUUU_EMAIL` | ikuuu 登录邮箱 |
| `IKUUU_PASSWORD` | ikuuu 登录密码 |
| `GH_PAT` | 用于把新 Cookie 写回 secret 的 GitHub Token，需具备本仓库 Actions secrets 读写权限（classic token 勾选 `repo`；fine-grained token 需 Actions secrets: Read and write） |
| `IKUUU_COOKIE` | 会话 Cookie，可先留空由自动登录生成，也可填一份现有 Cookie 起步；之后脚本会自动续期覆盖 |

`IKUUU_COOKIE` 格式（一行一个账号，多账号换行，含 `expire_in` 字段供 TTL 检查）：

```
PHPSESSID=xxxx; uid=xxxx; email=xxx%40qq.com; key=xxxx; ip=xxxx; expire_in=xxxx; session_version=0
```

**消息推送（选填）**

- Server酱：Name `SC_SENDKEY` → SendKey（https://sct.ftqq.com，`SCT` 开头）；可选 `SC_PUSH_LEVEL=all` 表示成功也推送，默认仅失败推送。
- 企业微信：`WX_AGENTID`（应用ID）、`WX_CORPID`（企业ID）、`WX_CORPSECRET`（应用密钥）。

### 第三步：启用并测试

Actions → 首次 Fork 点击 Enable workflows → 选择 **Auto Sign-in for BBS** → Run workflow 手动测试一次。

可选输入 `force_login`：勾上则忽略现有 Cookie，强制走账号过验证登录并签到，用于首次初始化或排查。

也可单独触发 **Login Solve** 手动执行一次完整过验证登录续期，支持 `attempts` 输入（浏览器会话数，每个会话最多 6 轮验证码，默认 3）。

## 关于极验风控

极验点选验证码有识别概率，且短时间密集请求会触发出口 IP 风控（面板冻结 / 提交静默拒绝）。
因此本项目刻意采用**低频、提前、单次**的续期策略，请勿频繁手动触发 `force_login` 或 `Login Solve`，
等风控冷却后再跑成功率更高。日常完全无需干预。

## 推送与退出码

- 签到失败时脚本以非零退出码结束，Actions 运行显示红色 X，便于观察。
- 提前宽松续期因 `continue-on-error` 不会标红，登录失败只需看日志，不影响当天签到。
