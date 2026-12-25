# -*- coding: utf-8 -*-
"""iKuuu Telegram 一键登录（全自动 / 企微降级，纯 HTTP + Telethon，不碰极验）

流程：
1) GET /auth/login，从 base64 编码的 originBody 中提取 token 与 6 位 number
2) 若配置了 TG_API_ID / TG_API_HASH / TG_SESSION，用 Telethon userbot 自动把
   6 位数字发给 @iKuuuu_VPN_bot；否则企业微信推送数字由用户手动转发
3) 轮询 /auth/qrcode_check 直到 ret > 0（-1 表示数字过期）
4) POST /auth/qrcode_login 取得 Set-Cookie，整理成 IKUUU_COOKIE
5) 用 GH_PAT 写回 IKUUU_COOKIE secret，并推送「续期成功」通知
6) 默认立即签到并推送；RENEW_ONLY=1 时只写回 Cookie 不重复签到（仍推送续期成功）

联调/救急：设置 TG_TOKEN 与 TG_NUMBER 可跳过 1~2 步，直接轮询指定登录码。
"""
import asyncio
import base64
import os
import re
import time

import requests

BASE = 'https://ikuuu.top'
WANTED = {'PHPSESSID', 'uid', 'email', 'key', 'ip', 'expire_in', 'session_version'}
WAIT_MINUTES = int(os.environ.get('TG_WAIT_MINUTES', '10'))
INTERVAL = 3
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0.0.0 Safari/537.36'
)


def log(msg):
    print(msg, flush=True)


def wx_push(content):
    """企业微信应用消息推送（不占用 Server酱每日额度）"""
    corpid = os.environ.get('WX_CORPID', '')
    corpsecret = os.environ.get('WX_CORPSECRET', '')
    agentid = os.environ.get('WX_AGENTID', '')
    if not (corpid and corpsecret and agentid):
        log('未配置企业微信 WX_CORPID/WX_CORPSECRET/WX_AGENTID，跳过推送')
        return False
    try:
        token = requests.get(
            'https://qyapi.weixin.qq.com/cgi-bin/gettoken',
            params={'corpid': corpid, 'corpsecret': corpsecret}, timeout=15,
        ).json().get('access_token')
        if not token:
            raise RuntimeError('未取得 access_token')
        r = requests.post(
            f'https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token={token}',
            json={
                'touser': '@all',
                'msgtype': 'text',
                'agentid': agentid,
                'text': {'content': content},
            },
            timeout=15,
        ).json()
        log(f'企业微信推送: errcode={r.get("errcode")} errmsg={r.get("errmsg")}')
        return r.get('errcode') == 0
    except Exception as e:
        log(f'企业微信推送异常: {type(e).__name__}: {e}')
        return False


def tg_send_code(num):
    """用 Telethon 用户账号自动把 6 位数字发给 @iKuuuu_VPN_bot

    未配置凭据或发送失败时返回 False，由调用方降级到企业微信手动推送。
    """
    api_id = os.environ.get('TG_API_ID', '').strip()
    api_hash = os.environ.get('TG_API_HASH', '').strip()
    session_str = os.environ.get('TG_SESSION', '').strip()
    if not (api_id and api_hash and session_str):
        log('未配置 TG_API_ID/TG_API_HASH/TG_SESSION，使用企业微信手动推送')
        return False
    async def _send():
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        async with TelegramClient(
            StringSession(session_str), int(api_id), api_hash,
            connection_retries=2, timeout=20,
        ) as client:
            await client.send_message('@iKuuuu_VPN_bot', num)

    try:
        asyncio.run(_send())
        log('已通过 Telegram userbot 自动把登录码发给 @iKuuuu_VPN_bot')
        return True
    except Exception as e:
        log(f'Telegram 自动发送失败: {type(e).__name__}: {e}')
        return False


def fetch_code(session):
    """从登录页提取本次 token 与 6 位数字"""
    for attempt in range(4):
        try:
            r = session.get(BASE + '/auth/login', timeout=20)
            r.raise_for_status()
            m = re.search(r'var originBody\s*=\s*"([^"]+)"', r.text)
            if not m:
                raise RuntimeError('originBody not found')
            page = base64.b64decode(m.group(1)).decode('utf-8', 'replace')
            tok = re.search(r'token:\s*"([^"]+)"', page).group(1)
            num = re.search(r'number:\s*"([^"]+)"', page).group(1)
            return tok, num
        except Exception as e:
            log(f'获取登录页失败({attempt + 1}/4): {type(e).__name__}: {e}')
            time.sleep(2)
    raise RuntimeError('无法获取登录页')


def poll_and_login(session, tok, num):
    """轮询确认状态，成功后兑换登录 Cookie"""
    deadline = time.time() + WAIT_MINUTES * 60
    last = None
    while time.time() < deadline:
        try:
            r = session.post(
                BASE + '/auth/qrcode_check',
                data={'token': tok, 'number': num},
                headers={'X-Requested-With': 'XMLHttpRequest'},
                timeout=20,
            )
            ret = r.json().get('ret')
            if ret != last:
                log(f'qrcode_check: ret={ret}')
                last = ret
            if ret == -1:
                raise RuntimeError('登录数字已过期，需要重新生成')
            if ret is not None and ret > 0:
                r2 = session.post(
                    BASE + '/auth/qrcode_login',
                    data={'token': tok, 'number': num, 'remember': '1'},
                    headers={'X-Requested-With': 'XMLHttpRequest'},
                    timeout=20,
                )
                log(f'qrcode_login: {r2.status_code} {r2.text[:200]}')
                cookie = extract_cookie(r2)
                if not cookie:
                    raise RuntimeError('登录成功但未取得 Cookie')
                return cookie
        except RuntimeError:
            raise
        except Exception as e:
            log(f'轮询异常: {type(e).__name__}: {e}')
        time.sleep(INTERVAL)
    raise TimeoutError(f'等待 {WAIT_MINUTES} 分钟仍未收到 Telegram 确认')


def extract_cookie(resp):
    parts = []
    for line in resp.raw.headers.getlist('Set-Cookie'):
        kv = line.split(';', 1)[0]
        k, _, v = kv.partition('=')
        if k in WANTED:
            parts.append(f'{k}={v}')
    return '; '.join(parts)


def cookie_expire_ts(cookie_str):
    m = re.search(r'(?:^|;\s*)expire_in=(\d+)', cookie_str)
    return int(m.group(1)) if m else None


def log_cookie_ttl(cookie_str):
    exp = cookie_expire_ts(cookie_str)
    if exp is not None:
        log(f'Cookie expire_in={exp}，剩余约 {(exp - time.time()) / 3600:.2f} 小时')


def update_secret(name, value):
    """用 GH_PAT 把指定值写回仓库 Actions secret"""
    pat = os.environ.get('GH_PAT', '')
    repo = os.environ.get('GITHUB_REPOSITORY', 'qqhsx/sign_ikuuu')
    if not pat:
        log('未配置 GH_PAT，跳过写回 secret')
        return False
    try:
        from nacl.public import SealedBox, PublicKey
        from nacl.encoding import RawEncoder
        base = f'https://api.github.com/repos/{repo}/actions/secrets'
        headers = {
            'Authorization': f'Bearer {pat}',
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
        }
        pk_info = requests.get(base + '/public-key', headers=headers, timeout=20).json()
        pk = PublicKey(base64.b64decode(pk_info['key']), encoder=RawEncoder())
        sealed = SealedBox(pk).encrypt(value.encode())
        r = requests.put(
            base + '/' + name,
            headers=headers,
            json={'encrypted_value': base64.b64encode(sealed).decode(), 'key_id': pk_info['key_id']},
            timeout=20,
        )
        r.raise_for_status()
        log(f'已写回 {name} secret')
        return True
    except Exception as e:
        log(f'写回 {name} secret 失败: {type(e).__name__}: {e}')
        return False


def update_cookie_secret(cookie_str):
    """用 GH_PAT 把新 Cookie 写回 IKUUU_COOKIE secret"""
    return update_secret('IKUUU_COOKIE', cookie_str)


def checkin(cookie_str):
    if os.environ.get('RENEW_ONLY') == '1':
        log('RENEW_ONLY=1，跳过本次签到')
        return True
    try:
        import sign_ikuuu
        msg = sign_ikuuu.checkin_one(cookie_str)
        log('签到结果: ' + msg)
        sign_ikuuu.send_wx('[ikuuu] Telegram 登录续期签到：\n' + msg)
        return not msg.startswith('❌')
    except Exception as e:
        log(f'签到/推送异常: {type(e).__name__}: {e}')
        return False


def main():
    session = requests.Session()
    session.headers.update({
        'User-Agent': UA,
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    })
    tok = os.environ.get('TG_TOKEN', '').strip()
    num = os.environ.get('TG_NUMBER', '').strip()

    if tok and num:
        log(f'使用指定登录码 {num}（跳过推送）')
    else:
        tok, num = fetch_code(session)
        log(f'已生成 Telegram 登录码: {num}')
        if tg_send_code(num):
            log('自动发送成功，等待 @iKuuuu_VPN_bot 确认')
        else:
            ok = wx_push(
                f'[ikuuu] 请在 Telegram 给 @iKuuuu_VPN_bot 发送这 6 位数字：\n\n'
                f'{num}\n\n'
                f'数字有效期很短，请尽快发送（不要发到群里）。\n'
                f'发完后会自动完成登录、写回 Cookie 并签到。'
            )
            if not ok:
                log('警告：企业微信推送失败，仍继续等待确认')

    cookie = poll_and_login(session, tok, num)
    log('取得新 Cookie，长度=' + str(len(cookie)))
    log_cookie_ttl(cookie)
    if not update_cookie_secret(cookie):
        raise RuntimeError('写回 secret 失败')
    # 续期成功通知：无论后面是否补签到都推送，避免「没收到消息」被误判为没续期
    try:
        exp = cookie_expire_ts(cookie)
        ttl_txt = ''
        if exp is not None:
            hours = (exp - time.time()) / 3600
            exp_txt = time.strftime('%m-%d %H:%M', time.gmtime(exp + 8 * 3600))
            ttl_txt = f'\n新 Cookie 剩余约 {hours:.1f} 小时（至 {exp_txt} 北京时间）'
        if os.environ.get('RENEW_ONLY') == '1':
            tail = '今日签到已在直连步骤完成，本次不重复签到。'
        else:
            tail = '接下来用新 Cookie 补签到，结果另发。'
        wx_push(f'[ikuuu] Telegram 登录续期成功：新 Cookie 已写回 secret{ttl_txt}\n{tail}')
    except Exception as e:
        log(f'续期成功推送异常: {type(e).__name__}: {e}')
    checkin(cookie)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log(f'FAILED: {type(e).__name__}: {e}')
        raise
