# -*- coding: utf-8 -*-
"""
ikuuu 自动签到（Cookie 版）

站点登录已启用极验点选验证码，模拟登录（填账号密码 + 点验证按钮）无法通过。
改为直接使用浏览器 Cookie 调 /user/checkin：
- 验证码只在登录环节出现，签到接口本身不需要验证码
- Cookie 从浏览器复制（含 PHPSESSID/uid/email/key/ip/expire_in/session_version）
- 环境变量 IKUUU_COOKIE：一行一个账号的完整 Cookie
- 可选：企业微信应用消息推送签到结果（WX_CORPID / WX_CORPSECRET / WX_AGENTID）

Cookie 失效后重新浏览器登录一次，更新 IKUUU_COOKIE 即可。
"""
import os
from urllib.parse import unquote

import requests

CHECKIN_URL = 'https://ikuuu.top/user/checkin'

USER_AGENT = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/120.0.0.0 Safari/537.36'
)

# 企业微信配置（选填）
corpid = os.environ.get('WX_CORPID') or ''
corpsecret = os.environ.get('WX_CORPSECRET') or ''
agentid = os.environ.get('WX_AGENTID') or ''


# ─────────────────────────────
# 邮箱脱敏
# ─────────────────────────────
def mask_email(email):
    """
    abc123@gmail.com -> a****3@gmail.com
    """
    if '@' not in email:
        return email

    name, domain = email.split('@', 1)

    if len(name) <= 1:
        masked = name
    elif len(name) == 2:
        masked = name[0] + '*'
    else:
        masked = name[0] + '*' * (len(name) - 2) + name[-1]

    return f'{masked}@{domain}'


def account_name(cookie_str):
    """从 Cookie 里取 email 字段作为账号名。"""
    for item in cookie_str.split(';'):
        if '=' in item:
            k, v = item.split('=', 1)
            if k.strip() == 'email':
                return unquote(v.strip())
    return '未知账号'


# ─────────────────────────────
# 单账号签到（Cookie 直连，无登录）
# ─────────────────────────────
def checkin_one(cookie_str):

    name = mask_email(account_name(cookie_str))

    header = {
        'origin': 'https://ikuuu.top',
        'referer': 'https://ikuuu.top/user',
        'x-requested-with': 'XMLHttpRequest',
        'accept': 'application/json, text/javascript, */*; q=0.01',
        'user-agent': USER_AGENT,
        'cookie': cookie_str.strip(),
    }

    try:
        result = requests.post(
            url=CHECKIN_URL,
            headers=header,
            timeout=30
        ).json()

        ret = result.get('ret')
        msg = result.get('msg', '未知结果')

        if ret == 1:
            return f'✅ {name} -> {msg}'

        if ret == 0 and ('签到' in msg):
            return f'✅ {name} -> {msg}'

        if ('登录' in msg) or ('login' in msg.lower()):
            return f'❌ {name} -> Cookie 已失效，请重新登录并更新 IKUUU_COOKIE'

        return f'❌ {name} -> {msg}'

    except ValueError:
        return f'❌ {name} -> 返回非 JSON 内容，接口可能变化或会话失效'

    except requests.RequestException as e:
        return f'❌ {name} -> 请求异常 {type(e).__name__}: {str(e)}'


# ─────────────────────────────
# 企业微信推送
# ─────────────────────────────
def send_wx(content):

    if not (corpid and corpsecret and agentid):
        return

    try:
        token = requests.get(
            url='https://qyapi.weixin.qq.com/cgi-bin/gettoken',
            params={'corpid': corpid, 'corpsecret': corpsecret},
            timeout=15
        ).json().get('access_token')

        requests.post(
            url=f'https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token={token}',
            json={
                'touser': '@all',
                'msgtype': 'text',
                'agentid': agentid,
                'text': {'content': content}
            },
            timeout=15
        )

    except Exception as e:
        print(f'企业微信推送失败: {e}')


# ─────────────────────────────
# 主函数
# ─────────────────────────────
def handler(event=None, context=None):

    cookies_str = os.environ.get('IKUUU_COOKIE', '').strip()

    if not cookies_str:
        print('未配置 IKUUU_COOKIE 环境变量')
        send_wx('[ikuuu] 签到失败：未配置 IKUUU_COOKIE')
        return '未配置 IKUUU_COOKIE'

    cookies = [
        line.strip()
        for line in cookies_str.splitlines()
        if line.strip()
    ]

    print(f'共发现 {len(cookies)} 个账号（Cookie 模式，无登录验证码）')

    results = [checkin_one(c) for c in cookies]
    final_msg = '\n'.join(results)

    print('\n最终结果：')
    print(final_msg)

    send_wx(f'[ikuuu] 签到结果：\n{final_msg}')

    return final_msg


if __name__ == '__main__':
    handler()
