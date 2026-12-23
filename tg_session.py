# -*- coding: utf-8 -*-
"""一次性生成 Telegram userbot 的 StringSession，并写回仓库 Secrets

分两步运行（通过 .github/workflows/tg_session.yml 手动触发）：
  TG_MODE=send_code：发送登录验证码，输出 phone_code_hash，并保存本次 auth key
                     到 TG_SESSION（第二步必须复用同一 auth key，否则 hash 失效）
  TG_MODE=sign_in  ：用验证码（及可选两步验证密码）登录，保存已授权 StringSession
                     并自动写回 TG_API_ID / TG_API_HASH / TG_SESSION
"""
import asyncio
import os

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

import tg_login


def mask(value):
    """在 GitHub Actions 日志中遮罩敏感值"""
    if value:
        print('::add-mask::' + value, flush=True)


def output(name, value):
    path = os.environ.get('GITHUB_OUTPUT')
    if path:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(f'{name}={value}\n')
    print(f'{name}={value}', flush=True)


async def run(mode, phone, api_id, api_hash, code, pch, password, init_session):
    client = TelegramClient(
        StringSession(init_session), int(api_id), api_hash,
        connection_retries=2, timeout=20,
    )
    await client.connect()

    if mode == 'send_code':
        sent = await client.send_code_request(phone)
        # phone_code_hash 与当前 auth key 绑定，必须把本次 session 保存下来供第二步复用
        auth_session = client.session.save()
        output('phone_code_hash', sent.phone_code_hash)
        await client.disconnect()
        return None, auth_session

    if mode != 'sign_in':
        raise RuntimeError(f'未知 TG_MODE: {mode}')
    if not (code and pch):
        raise RuntimeError('TG_CODE 与 TG_PHONE_CODE_HASH 不能为空')

    try:
        await client.sign_in(phone, code, phone_code_hash=pch)
    except SessionPasswordNeededError:
        if not password:
            raise RuntimeError('账号开启了两步验证，请在 TG_PASSWORD 填入密码后重跑')
        await client.sign_in(password=password)

    bot = await client.get_entity('@iKuuuu_VPN_bot')
    print(f'已确认可访问 @iKuuuu_VPN_bot (id={bot.id})', flush=True)

    session_str = client.session.save()
    await client.disconnect()
    return session_str, None


def main():
    mode = os.environ.get('TG_MODE', 'send_code').strip()
    phone = os.environ.get('TG_PHONE', '').strip()
    api_id = os.environ.get('TG_API_ID', '').strip()
    api_hash = os.environ.get('TG_API_HASH', '').strip()
    code = os.environ.get('TG_CODE', '').strip()
    pch = os.environ.get('TG_PHONE_CODE_HASH', '').strip()
    password = os.environ.get('TG_PASSWORD', '').strip()
    init_session = os.environ.get('TG_SESSION', '').strip()

    for v in (phone, api_hash, code, password):
        mask(v)

    if not (phone and api_id and api_hash):
        raise RuntimeError('TG_PHONE / TG_API_ID / TG_API_HASH 均不能为空')

    session_str, auth_session = asyncio.run(
        run(mode, phone, api_id, api_hash, code, pch, password, init_session)
    )
    if mode == 'send_code':
        mask(auth_session)
        if not tg_login.update_secret('TG_SESSION', auth_session):
            raise RuntimeError('保存临时 auth key 失败，请检查 GH_PAT 权限')
        print('验证码已发送到 Telegram，请把收到的验证码填入第二次运行。', flush=True)
        return

    mask(session_str)
    ok = True
    for name, value in (('TG_API_ID', api_id), ('TG_API_HASH', api_hash), ('TG_SESSION', session_str)):
        ok = tg_login.update_secret(name, value) and ok
    if not ok:
        raise RuntimeError('写回 Secrets 失败，请检查 GH_PAT 权限')
    print('完成！请删除本 workflow 的历史 run 日志以清除输入记录。', flush=True)


if __name__ == '__main__':
    main()
