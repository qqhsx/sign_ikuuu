# sign_ikuuu

ikuuu 自动签到。

站点登录已启用极验点选验证码（按顺序点选图案），脚本模拟登录无法通过。
本项目改为 **Cookie 直连签到接口**：验证码只在登录环节出现，`/user/checkin`
接口本身不需要验证码，因此跳过登录即可自动签到，无需打码平台。

## 原理

- 浏览器手动登录一次，复制会话 Cookie（含 `PHPSESSID` / `uid` / `email` /
  `key` / `ip` / `expire_in` / `session_version`）
- 脚本带 Cookie 直接 POST `/user/checkin` 完成签到
- Cookie 失效时接口会提示登录类信息，推送会明确提醒重新登录更新
- 注意：Cookie 有效期由站点固定（实测约 7 天，`expire_in` 字段即到期时间），
  站点不会因活跃自动续期，失效后需重新登录更新 secret

## 使用步骤

### ✅ 第一步：Fork 本仓库

打开本项目页面 → 点击右上角 Fork 按钮（复制到你自己的 GitHub 账号下）

### ✅ 第二步：获取 Cookie

1. 浏览器登录 ikuuu 后，按 F12 打开开发者工具
2. 切到 Network 标签 → 刷新页面 → 点任意一个请求
3. 在 Request Headers 里复制整段 `Cookie` 的值

### ✅ 第三步：设置变量（多账号）

回到你的仓库 → Settings → Secrets and variables → Actions → New repository secret：

Name:

```
IKUUU_COOKIE
```

Secret：

```
PHPSESSID=xxxx; uid=xxxx; email=xxx%40qq.com; key=xxxx; ip=xxxx; expire_in=xxxx; session_version=0
PHPSESSID=yyyy; uid=yyyy; email=yyy%40qq.com; key=yyyy; ip=yyyy; expire_in=yyyy; session_version=0
```

一行一个账号的完整 Cookie，不要加空格行。

### Server酱消息推送（选填，推荐）

1. Name: `SC_SENDKEY` → 填你的 Server酱 SendKey（在 https://sct.ftqq.com 获取，`SCT` 开头）
2. 可选 Name: `SC_PUSH_LEVEL` → 填 `all` 表示成功也推送；不填默认仅失败时推送（fail_only）

### 下面为企业微信消息推送（选填）

1. Name: `WX_AGENTID` → 填你的企业微信应用ID
2. Name: `WX_CORPID` → 填你的企业微信ID
3. Name: `WX_CORPSECRET` → 填你的企业微信应用密钥

### ✅ 第四步：测试运行

点击上方 Actions → 首次 Fork 在 Actions 页面点击 Enable workflows 启用自动任务
→ 选择 Auto Sign-in for BBS → Run workflow 手动测试一次。

签到失败时脚本以非零退出码结束，Actions 运行会显示红色 X，便于观察。

### Cookie 失效怎么办

Cookie 有效期由站点固定（实测约 7 天），过期后接口返回"请登录"类提示并推送
提醒，重新浏览器登录一次，复制新 Cookie 更新 `IKUUU_COOKIE` 即可，其余步骤不变。
