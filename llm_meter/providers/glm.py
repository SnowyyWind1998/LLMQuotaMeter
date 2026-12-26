from ..config import get_secret
from ..creds import tm_data, local_keys
from ..http_util import http_json, FetchError
from ..models import ProviderResult, QuotaWindow
from ..parse_util import to_num, to_epoch, pick_num

BASES = {
    'bigmodel-cn': 'https://open.bigmodel.cn',
    'global': 'https://api.z.ai',
}
DASHBOARDS = {
    'bigmodel-cn': 'https://bigmodel.cn/coding-plan/personal/usage',
    'global': 'https://z.ai/manage-apikey/coding-plan/personal/my-plan',
}


def _region_norm(raw):
    s = str(raw or '').strip().lower()
    if s in ('bigmodel-cn', 'bigmodel', 'cn', 'china') or 'bigmodel.cn' in s:
        return 'bigmodel-cn'
    if s in ('global', 'en', 'intl', 'z.ai') or 'api.z.ai' in s:
        return 'global'
    return None


def zai_window_minutes(unit, number):
    n = to_num(number)
    u = to_num(unit)
    if n is None or n <= 0 or u is None:
        return None
    if u == 5:
        return n
    if u == 3:
        return n * 60
    if u == 1:
        return n * 1440
    if u == 6:
        return n * 10080
    return None


def zai_used_percent(l):
    p = to_num(l.get('percentage'))
    if p is not None:
        return max(0.0, min(100.0, p))
    p = to_num(l.get('usedPercent'))
    if p is not None:
        return max(0.0, min(100.0, p))
    total = to_num(l.get('usage'))
    rem = to_num(l.get('remaining'))
    cur = pick_num(l, ['currentValue', 'current_value'])
    if total is not None and total > 0:
        u = None
        if rem is not None:
            u = total - rem
        if cur is not None:
            u = cur if u is None else max(u, cur)
        if u is not None:
            return max(0.0, min(100.0, u / total * 100.0))
    return None


def _fetch_zai_json(path, key, region):
    url = BASES[region] + path
    try:
        b = http_json('GET', url, headers={'Authorization': f'Bearer {key}'}, timeout=12)
    except FetchError as e:
        if e.http_status in (401, 403):
            b = http_json('GET', url, headers={'Authorization': key}, timeout=12)
        else:
            raise
    if isinstance(b, dict) and b.get('code') in (401, 403):
        raise FetchError('unauthorized', b.get('msg') or 'GLM 凭证无效')
    if isinstance(b, dict) and b.get('code') not in (None, 0, 200) and not (b.get('data')):
        raise FetchError('unavailable', b.get('msg') or f"GLM 业务码 {b.get('code')}")
    return b


def parse_zai_quota(body):
    data = body.get('data') or {}
    limits = data.get('limits') or []
    token_limits = []
    time_limit = None
    for l in limits:
        if not isinstance(l, dict):
            continue
        t = str(l.get('type') or l.get('limit_type') or '').upper()
        p = zai_used_percent(l)
        if p is None:
            continue
        if t in ('TOKENS_LIMIT', 'CREDIT_LIMIT'):
            mins = zai_window_minutes(l.get('unit'), l.get('number'))
            token_limits.append((mins if mins is not None else 10 ** 9, p, l))
        elif t == 'TIME_LIMIT':
            time_limit = (p, l)

    token_limits.sort(key=lambda x: x[0])
    windows = []
    if token_limits:
        first = token_limits[0]
        last = token_limits[-1]
        if len(token_limits) >= 2 or first[0] <= 360:
            w1 = first[2]
            windows.append(QuotaWindow(
                key='session', label='5小时', used_percent=first[1],
                remaining=to_num(w1.get('remaining')), used=to_num(w1.get('currentValue')),
                limit=to_num(w1.get('usage')),
                resets_at=to_epoch(w1.get('nextResetTime')),
            ))
            if len(token_limits) >= 2:
                w2 = last[2]
                windows.append(QuotaWindow(
                    key='weekly', label='周', used_percent=last[1],
                    remaining=to_num(w2.get('remaining')), used=to_num(w2.get('currentValue')),
                    limit=to_num(w2.get('usage')),
                    resets_at=to_epoch(w2.get('nextResetTime')),
                ))
        else:
            w1 = first[2]
            windows.append(QuotaWindow(
                key='weekly', label='周', used_percent=first[1],
                remaining=to_num(w1.get('remaining')), used=to_num(w1.get('currentValue')),
                limit=to_num(w1.get('usage')),
                resets_at=to_epoch(w1.get('nextResetTime')),
            ))
    if time_limit:
        p, l = time_limit
        windows.append(QuotaWindow(
            key='mcp', label='MCP/工具(月)', used_percent=p,
            remaining=to_num(l.get('remaining')), used=to_num(l.get('currentValue')),
            limit=to_num(l.get('usage')), resets_at=to_epoch(l.get('nextResetTime')),
        ))
    level = str(data.get('level') or '').strip()
    plan = f'GLM {level.upper()}' if level else ''
    return windows, plan


def _plan_from_sub(sub_body):
    rows = (sub_body or {}).get('data')
    if not isinstance(rows, list) or not rows:
        return ''
    valid = [r for r in rows if isinstance(r, dict)]
    pick = next((r for r in valid if r.get('inCurrentPeriod') is True and r.get('status') == 'VALID'), None)
    if not pick:
        pick = next((r for r in valid if r.get('inCurrentPeriod') is True), valid[0] if valid else None)
    return str(pick.get('productName') or pick.get('product_name') or '').strip() if pick else ''


def fetch_glm(cfg, spend_tracker=None):
    candidates = []
    manual = get_secret(cfg, 'glm_api_key')
    if manual:
        candidates.append((manual, _region_norm(cfg.get('glm_region')), '手动 API Key'))
    tm = tm_data(cfg)
    if tm.get('zai_api_key'):
        candidates.append((tm['zai_api_key'], tm.get('zai_region'), 'Token Monitor Key'))
    for ev in ('ZAI_API_KEY', 'Z_AI_API_KEY', 'GLM_API_KEY', 'ZHIPU_API_KEY'):
        if __import__('os').environ.get(ev):
            reg = _region_norm(__import__('os').environ.get('ZAI_API_REGION')) or _region_norm(cfg.get('glm_region'))
            candidates.append((__import__('os').environ[ev].strip(), reg, f'环境变量 {ev}'))
            break
    for k, reg in local_keys(cfg).get('glm', []):
        candidates.append((k, reg, '本地配置 Key'))

    seen = set()
    last_err = None
    last_kind = 'unavailable'
    preferred_region = _region_norm(cfg.get('glm_region'))
    for key, region_hint, source in candidates:
        key = (key or '').strip()
        if not key:
            continue
        reg_list = [region_hint] if region_hint else []
        for r in ([preferred_region] if preferred_region else []) + ['bigmodel-cn', 'global']:
            if r not in reg_list:
                reg_list.append(r)
        for region in reg_list:
            tag = (key, region)
            if tag in seen:
                continue
            seen.add(tag)
            try:
                quota_body = _fetch_zai_json('/api/monitor/usage/quota/limit', key, region)
                windows, plan = parse_zai_quota(quota_body)
                lines = []
                if windows:
                    try:
                        sub = _fetch_zai_json('/api/biz/subscription/list', key, region)
                        sp = _plan_from_sub(sub)
                        if sp:
                            plan = sp
                    except Exception:
                        pass
                    try:
                        rep = _fetch_zai_json('/api/biz/account/query-customer-account-report', key, region)
                        d = rep.get('data') or {}
                        avail = to_num(d.get('availableBalance')) or 0.0
                        tot_spent = to_num(d.get('totalSpendAmount')) or 0.0
                        if avail > 0 or tot_spent > 0:
                            cur = '¥' if region == 'bigmodel-cn' else '$'
                            lines.append(f'按量现金余额：{cur}{avail:.2f}')
                            if spend_tracker and tot_spent > 0:
                                sp = spend_tracker('glm', key, 'CNY' if region == 'bigmodel-cn' else 'USD', 'increase', tot_spent)
                                lines.append(f"按量消费：今日 {cur}{sp['today']:.2f} · 本月 {cur}{sp['month']:.2f}（本地统计）")
                    except Exception:
                        pass
                    r = ProviderResult(id='glm', name='GLM', short='GLM', plan=plan or 'GLM Coding Plan',
                                       source=source + ('（国内站）' if region == 'bigmodel-cn' else '（国际站）'),
                                       windows=windows, lines=lines, dashboard_url=DASHBOARDS[region])
                    r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
                    return r
            except FetchError as e:
                last_err, last_kind = str(e), e.kind
            except Exception as e:
                last_err, last_kind = str(e)[:120], 'unavailable'

    if not candidates:
        return ProviderResult(id='glm', name='GLM', short='GLM', status='not_configured',
                              dashboard_url=DASHBOARDS['bigmodel-cn'],
                              error='未找到 GLM API Key。可在设置中填入 bigmodel.cn / z.ai 的 Coding Plan Key。')
    return ProviderResult(id='glm', name='GLM', short='GLM', status=last_kind or 'unavailable',
                          error=last_err or 'GLM 额度查询失败', dashboard_url=DASHBOARDS['bigmodel-cn'])
