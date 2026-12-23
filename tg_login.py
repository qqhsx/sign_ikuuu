# -*- coding: utf-8 -*-
"""iKuuu Telegram 一键登录（半自动，纯 HTTP，不碰极验）

流程：
1) GET /auth/login，从 base64 编码的 originBody 中提取 token 与 6 位 number
2) 企业微信把 6 位数字推送给用户，用户转发给 @iKuuuu_VPN_bot
3) 轮询 /auth/qrcode_check 直到 ret > 0（-1 表示数字过期）
4) POST /auth/qrcode_login 取得 Set-Cookie，整理成 IKUUU_COOKIE
5) 用 GH_PAT 写回 IKUUU_COOKIE secret
6) 默认立即签到并推送；RENEW_ONLY=1 时只写回 Cookie 不重复签到

联调/救急：设置 TG_TOKEN 与 TG_NUMBER 可跳过 1~2 步，直接轮询指定登录码。
"""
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


def log_cookie_ttl(cookie_str):
    m = re.search(r'(?:^|;\s*)expire_in=(\d+)', cookie_str)
    if m:
        exp = int(m.group(1))
        log(f'Cookie expire_in={exp}，剩余约 {(exp - time.time()) / 3600:.2f} 小时')


def update_cookie_secret(cookie_str):
    """用 GH_PAT 把新 Cookie 写回 IKUUU_COOKIE secret"""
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
        sealed = SealedBox(pk).encrypt(cookie_str.encode())
        r = requests.put(
            base + '/IKUUU_COOKIE',
            headers=headers,
            json={'encrypted_value': base64.b64encode(sealed).decode(), 'key_id': pk_info['key_id']},
            timeout=20,
        )
        r.raise_for_status()
        log('已写回 IKUUU_COOKIE secret')
        return True
    except Exception as e:
        log(f'写回 secret 失败: {type(e).__name__}: {e}')
        return False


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
    checkin(cookie)


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log(f'FAILED: {type(e).__name__}: {e}')
        raise
