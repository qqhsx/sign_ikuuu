# -*- coding: utf-8 -*-
"""
检查 IKUUU_COOKIE 中 expire_in 的剩余有效期，用于「提前宽松续期」。

设计意图：
- 不等 Cookie 失效才登录续期（失效当天必须一次过，验证有概率 + 风控，风险集中）
- 而是在 Cookie 还剩一定缓冲时（默认 20 小时）就提前、低频、单次地过验证登录续期
- 续期失败零代价：旧 Cookie 仍能正常签到，留到次日再试，不会密集冲验证码

输出（同时写入 GITHUB_OUTPUT）：
  need_renew=true|false   # 剩余有效期 < 阈值（或无法解析 expire_in）时为 true
  remaining_hours=float   # 剩余小时数，已失效为负数
"""
import os
import re
import time

THRESHOLD_H = float(os.environ.get('RENEW_THRESHOLD_HOURS', '20'))
ck = os.environ.get('IKUUU_COOKIE', '')

m = re.search(r'expire_in=(\d+)', ck)
if not m:
    remaining = -1.0
    print('COOKIE_VALID=false (未找到 expire_in)')
else:
    exp = int(m.group(1))
    remaining = (exp - time.time()) / 3600.0
    print(f'COOKIE_VALID={str(remaining > 0).lower()}')

need = remaining < THRESHOLD_H
print(f'REMAINING_HOURS={remaining:.2f}')
print(f'THRESHOLD_HOURS={THRESHOLD_H:.2f}')
print(f'NEED_RENEW={str(need).lower()}')

out = os.environ.get('GITHUB_OUTPUT')
if out:
    with open(out, 'a', encoding='utf-8') as f:
        f.write(f'need_renew={str(need).lower()}\n')
        f.write(f'remaining_hours={remaining:.2f}\n')
