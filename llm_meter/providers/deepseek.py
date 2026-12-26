import os

from ..config import get_secret
from ..creds import tm_data, local_keys
from ..http_util import http_json, FetchError
from ..models import ProviderResult, QuotaWindow
from ..parse_util import to_num

BALANCE_URL = 'https://api.deepseek.com/user/balance'
DASHBOARD = 'https://platform.deepseek.com/usage'


def _select_row(infos):
    rows = []
    for r in infos or []:
        total = to_num(r.get('total_balance'))
        paid = to_num(r.get('topped_up_balance'))
        granted = to_num(r.get('granted_balance'))
        cur = str(r.get('currency') or '').upper() or 'CNY'
        if total is not None:
            rows.append((total, paid or 0.0, granted or 0.0, cur))
    if not rows:
        return None
    funded = [r for r in rows if r[0] > 0]
    if funded:
        funded.sort(key=lambda r: (r[0], 1 if r[3] == 'CNY' else 0), reverse=True)
        return funded[0]
    return next((r for r in rows if r[3] == 'CNY'), rows[0])


def fetch_deepseek(cfg, spend_tracker=None):
    candidates = []
    manual = get_secret(cfg, 'deepseek_api_key')
    if manual:
        candidates.append((manual, '手动 API Key'))
    tm = tm_data(cfg).get('deepseek_api_key')
    if tm:
        candidates.append((tm, 'Token Monitor Key'))
    for ev in ('DEEPSEEK_API_KEY', 'DEEPSEEK_KEY'):
        if os.environ.get(ev):
            candidates.append((os.environ[ev].strip(), f'环境变量 {ev}'))
    for k in local_keys(cfg).get('deepseek', []):
        candidates.append((k, '本地配置 Key'))

    seen = set()
    last_err = None
    last_kind = 'unavailable'
    for key, source in candidates:
        key = (key or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            body = http_json('GET', BALANCE_URL, headers={'Authorization': f'Bearer {key}'}, timeout=12)
            row = _select_row(body.get('balance_infos'))
            if not row:
                raise FetchError('unavailable', '未找到余额信息')
            total, paid, granted, cur = row
            symbol = '¥' if cur == 'CNY' else '$'
            lines = []
            if abs(granted) > 0.001 or abs(paid - total) > 0.001:
                lines.append(f'充值 {symbol}{paid:.2f} · 赠送 {symbol}{granted:.2f}')
            if spend_tracker:
                sp = spend_tracker('deepseek', key, cur, 'decrease', total)
                lines.append(f"消费：今日 {symbol}{sp['today']:.2f} · 本月 {symbol}{sp['month']:.2f}（本地统计）")
            w = QuotaWindow(key='balance', label='账户余额', metric='money', remaining=total,
                            used=total, currency=cur)
            r = ProviderResult(id='deepseek', name='DeepSeek', short='DS', plan='按量计费',
                               source=source, windows=[w], lines=lines, dashboard_url=DASHBOARD)
            r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
            if total < 2:
                r.status = 'crit'
                r.lines.append('账户余额低于 2，建议及时充值')
            elif total < 10:
                r.status = 'warn'
                r.lines.append('账户余额低于 10，请注意用量')
            return r
        except FetchError as e:
            last_err, last_kind = str(e), e.kind
        except Exception as e:
            last_err, last_kind = str(e)[:120], 'unavailable'

    if not candidates:
        return ProviderResult(id='deepseek', name='DeepSeek', short='DS', status='not_configured',
                              plan='按量计费', dashboard_url=DASHBOARD,
                              error='未找到 DeepSeek API Key。可在设置中填入 platform.deepseek.com 的 API Key。')
    return ProviderResult(id='deepseek', name='DeepSeek', short='DS', plan='按量计费',
                          status=last_kind or 'unavailable', error=last_err or 'DeepSeek 余额查询失败',
                          dashboard_url=DASHBOARD)
