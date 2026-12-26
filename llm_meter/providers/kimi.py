import base64
import json
import os
import time

from ..config import get_secret
from ..creds import tm_data, kimi_code_local_token, kimi_web_token_candidates, local_keys
from ..http_util import http_json, FetchError, BROWSER_UA
from ..models import ProviderResult, QuotaWindow, clamp_pct
from ..parse_util import to_num, to_epoch, pct_of, fmt_dt

CODE_USAGES_URL = 'https://api.kimi.com/coding/v1/usages'
CODE_USAGE_FALLBACK_URL = 'https://api.kimi.com/coding/v1/usage'
WEB_USAGES_URL = 'https://www.kimi.com/apiv2/kimi.gateway.billing.v1.BillingService/GetUsages'
WEB_STATS_URL = 'https://www.kimi.com/apiv2/kimi.gateway.membership.v2.MembershipService/GetSubscriptionStats'


def _window_minutes(duration, unit):
    amount = to_num(duration)
    if amount is None or amount <= 0:
        return None
    u = str(unit or '').upper()
    if 'MIN' in u:
        return amount
    if 'HOUR' in u:
        return amount * 60
    if 'DAY' in u:
        return amount * 1440
    if 'WEEK' in u:
        return amount * 10080
    return None


def _detail_pct(d):
    if not isinstance(d, dict):
        return None
    p = pct_of(d.get('used'), d.get('limit'), d.get('remaining'))
    if p is not None:
        return p
    for k in ('percent', 'percentage', 'usedPercent', 'used_percent'):
        n = to_num(d.get(k))
        if n is not None:
            return max(0.0, min(100.0, n))
    ratio = to_num(d.get('used_ratio'))
    if ratio is None:
        ratio = to_num(d.get('usedRatio'))
    if ratio is not None and ratio >= 0:
        return max(0.0, min(100.0, ratio * 100.0))
    return None


def parse_kimi_usage(raw_body):
    body = raw_body.get('data') if isinstance(raw_body.get('data'), dict) else raw_body
    windows = []
    seen = set()

    usage = body.get('usage')
    if isinstance(usage, dict):
        p = _detail_pct(usage)
        if p is not None:
            name = str(usage.get('name') or usage.get('label') or '').lower()
            kind = 'session' if any(x in name for x in ('hour', '小时')) else 'weekly'
            seen.add(kind)
            windows.append(QuotaWindow(
                key=kind, label='5小时' if kind == 'session' else '周',
                used_percent=p, used=to_num(usage.get('used')), limit=to_num(usage.get('limit')),
                remaining=to_num(usage.get('remaining')),
                resets_at=to_epoch(usage.get('resetTime') or usage.get('reset_time') or usage.get('resetAt')),
            ))

    limits = body.get('limits') or []
    entries = []
    for entry in limits:
        if not isinstance(entry, dict):
            continue
        d = entry.get('detail') or entry.get('usage') or entry.get('quota') or entry
        p = _detail_pct(d)
        if p is None:
            continue
        wobj = entry.get('window') or entry.get('period') or entry
        mins = _window_minutes(wobj.get('duration') or wobj.get('windowDuration'), wobj.get('timeUnit') or wobj.get('unit'))
        kind = 'session' if (mins is not None and mins <= 360) else 'weekly'
        entries.append((mins if mins is not None else 100000, kind, p, d))
    entries.sort(key=lambda x: x[0])
    for _, kind, p, d in entries:
        if kind in seen:
            continue
        seen.add(kind)
        windows.append(QuotaWindow(
            key=kind, label='5小时' if kind == 'session' else '周',
            used_percent=p, used=to_num(d.get('used')), limit=to_num(d.get('limit')),
            remaining=to_num(d.get('remaining')),
            resets_at=to_epoch(d.get('resetTime') or d.get('reset_time')),
        ))

    pools = body.get('usages') if isinstance(body.get('usages'), dict) else {}
    if 'session' not in seen and isinstance(pools.get('limit_5h'), dict):
        r = to_num(pools['limit_5h'].get('used_ratio'))
        if r is not None:
            seen.add('session')
            windows.append(QuotaWindow(key='session', label='5小时', used_percent=clamp_pct(r * 100),
                                       resets_at=to_epoch(pools['limit_5h'].get('reset_time'))))

    order = {'session': 0, 'weekly': 1}
    windows.sort(key=lambda w: order.get(w.key, 2))
    return windows, body


def _kimi_code_url(base):
    return f'{base.rstrip("/")}/usages'


def fetch_kimi_code(cfg):
    base_url = os.environ.get('KIMI_CODE_BASE_URL') or 'https://api.kimi.com/coding/v1'
    candidates = []
    manual = get_secret(cfg, 'kimi_api_key')
    if manual:
        candidates.append((manual, '手动 API Key'))
    oauth = None
    try:
        oauth = kimi_code_local_token()
    except Exception:
        oauth = None
    if oauth:
        candidates.append((oauth['token'], oauth['source']))
    tm = tm_data(cfg).get('kimi_api_key')
    if tm:
        candidates.append((tm, 'Token Monitor Key'))
    for ev in ('KIMI_CODE_API_KEY', 'KIMI_CODING_API_KEY'):
        if os.environ.get(ev):
            candidates.append((os.environ[ev].strip(), f'环境变量 {ev}'))

    seen = set()
    last_err = None
    last_kind = 'unavailable'
    for key, source in candidates:
        key = (key or '').strip()
        if not key or key in seen:
            continue
        seen.add(key)
        try:
            try:
                raw = http_json('GET', f'{base_url.rstrip("/")}/usages',
                                headers={'Authorization': f'Bearer {key}', 'User-Agent': 'KimiCLI/1.6'}, timeout=12)
            except FetchError as e:
                if e.http_status == 404:
                    raw = http_json('GET', f'{base_url.rstrip("/")}/usage',
                                    headers={'Authorization': f'Bearer {key}', 'User-Agent': 'KimiCLI/1.6'}, timeout=12)
                else:
                    raise
            windows, body = parse_kimi_usage(raw)
            if windows:
                lines = []
                bw = body.get('booster_wallet') if isinstance(body.get('booster_wallet'), dict) else {}
                left = to_num(((bw.get('combinedMoneyLeft') or {}).get('priceInCents')))
                total = to_num(((bw.get('combinedMoneyTotal') or {}).get('priceInCents')))
                if left is None and isinstance(bw.get('balance'), dict):
                    b = bw['balance']
                    amt_left = to_num(b.get('amountLeft'))
                    if amt_left is not None and b.get('unit') == 'UNIT_CURRENCY':
                        left = amt_left / 1e7 if amt_left > 1e8 else None
                if left is not None:
                    s = f'加油包余额：¥{left / 100:.2f}'
                    if total:
                        s += f'（共 ¥{total / 100:.2f}）'
                    lines.append(s)
                r = ProviderResult(id='kimi_code', name='Kimi Code', short='Code',
                                   source=source, windows=windows, lines=lines,
                                   dashboard_url='https://www.kimi.com/code/console')
                r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
                return r
        except FetchError as e:
            last_err, last_kind = str(e), e.kind
        except Exception as e:
            last_err, last_kind = str(e)[:120], 'unavailable'

    # Web session fallback using GetUsages(FEATURE_CODING)
    for token, source in kimi_web_token_candidates(cfg):
        try:
            hdrs = kimi_web_headers(token)
            body = http_json('POST', WEB_USAGES_URL, headers=hdrs, body={'scope': ['FEATURE_CODING']}, timeout=12)
            for item in body.get('usages') or []:
                if item.get('scope') == 'FEATURE_CODING':
                    windows, _ = parse_kimi_usage({'usage': item.get('detail'), 'limits': item.get('limits')})
                    if windows:
                        r = ProviderResult(id='kimi_code', name='Kimi Code', short='Code', source=source + ' 网页兜底',
                                           windows=windows, dashboard_url='https://www.kimi.com/code/console')
                        r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
                        return r
        except FetchError as e:
            last_err, last_kind = str(e), e.kind
        except Exception as e:
            last_err, last_kind = str(e)[:120], 'unavailable'

    if not candidates and not kimi_web_token_candidates(cfg):
        return ProviderResult(id='kimi_code', name='Kimi Code', short='Code', status='not_configured',
                              dashboard_url='https://www.kimi.com/code/console',
                              error='未找到 Kimi Code 登录或 API Key。请先登录 Kimi Code，或在“设置-账号凭证”中填入。')
    return ProviderResult(id='kimi_code', name='Kimi Code', short='Code', status=last_kind or 'unavailable',
                          error=last_err or '暂时无法获取 Kimi Code 额度', dashboard_url='https://www.kimi.com/code/console')


def _jwt_payload(token):
    try:
        p = token.split('.')[1]
        p += '=' * (-len(p) % 4)
        return json.loads(base64.urlsafe_b64decode(p).decode('utf-8'))
    except Exception:
        return {}


def kimi_web_headers(token):
    hdrs = {
        'Authorization': f'Bearer {token}',
        'Cookie': f'kimi-auth={token}',
        'Origin': 'https://www.kimi.com',
        'Referer': 'https://www.kimi.com/code/console',
        'connect-protocol-version': '1',
        'x-language': 'zh-CN',
        'x-msh-platform': 'web',
        'r-timezone': 'Asia/Shanghai',
        'User-Agent': BROWSER_UA,
    }
    pl = _jwt_payload(token)
    if pl.get('device_id'):
        hdrs['x-msh-device-id'] = str(pl['device_id'])
    if pl.get('ssid'):
        hdrs['x-msh-session-id'] = str(pl['ssid'])
    if pl.get('sub'):
        hdrs['x-traffic-id'] = str(pl['sub'])
    return hdrs


def _plan_from_claim(pl):
    m = pl.get('membership')
    if isinstance(m, str) and m.strip():
        return f'会员 {m}'
    if isinstance(m, dict):
        for k in ('name', 'title', 'level', 'tier', 'plan'):
            v = m.get(k)
            if isinstance(v, str) and v.strip():
                return v
    return ''


def _fetch_kimi_work_with_token(token, cfg):
    hdrs = kimi_web_headers(token)
    windows = []
    plan = _plan_from_claim(_jwt_payload(token))

    work_raw = http_json('POST', WEB_USAGES_URL, headers=hdrs, body={'scope': ['FEATURE_WORK']}, timeout=12)
    work_found = False
    for item in work_raw.get('usages') or []:
        if item.get('scope') == 'FEATURE_WORK':
            if isinstance(item.get('detail'), dict):
                d = item['detail']
                p = _detail_pct(d)
                if p is not None:
                    windows.append(QuotaWindow(key='work', label='Work 额度', used_percent=p,
                                               remaining=to_num(d.get('remaining')), limit=to_num(d.get('limit')),
                                               used=to_num(d.get('used')),
                                               resets_at=to_epoch(d.get('resetTime')),
                                               detail=f"总额 {_fmt_num(d.get('limit'))} · 剩余 {_fmt_num(d.get('remaining'))}"))
                    work_found = True
            for w in parse_kimi_usage({'limits': item.get('limits')})[0]:
                w.key = 'session'
                windows.append(w)
    if not work_found and isinstance(work_raw.get('totalQuota'), dict):
        q = work_raw['totalQuota']
        limit = to_num(q.get('limit'))
        rem = to_num(q.get('remaining'))
        used = to_num(q.get('used'))
        if used is None and limit is not None and rem is not None:
            used = max(0.0, limit - rem)
        p = pct_of(used, limit)
        if p is not None or rem is not None:
            windows.insert(0, QuotaWindow(key='work', label='Work 额度', used_percent=p,
                                          used=used, limit=limit, remaining=rem,
                                          detail=f'额度总量 {_fmt_num(limit)} · 已用 {_fmt_num(used)} · 剩余 {_fmt_num(rem)}'))

    stats_ok = False
    try:
        st = http_json('POST', WEB_STATS_URL, headers=hdrs, body={}, timeout=8)
        stats_ok = True
        sb = st.get('subscriptionBalance') if isinstance(st.get('subscriptionBalance'), dict) else None
        if sb:
            amt = to_num(sb.get('amountUsedRatio'))
            code = to_num(sb.get('kimiCodeUsedRatio'))
            if amt is not None:
                code_v = code or 0.0
                non_code = max(0.0, amt - code_v) * 100.0
                total_pct = amt * 100.0
                detail = f'月度总池已用 {total_pct:.2f}%（其中 Code {code_v * 100:.2f}%）'
                windows.append(QuotaWindow(
                    key='monthly_non_code', label='月度共享池(非Code)', used_percent=clamp_pct(non_code),
                    resets_at=to_epoch(sb.get('expireTime')), detail=detail,
                ))
    except Exception:
        pass

    if not windows:
        raise FetchError('unavailable', 'Kimi Work 额度接口未返回可用额度数据')
    r = ProviderResult(id='kimi_work', name='Kimi Work', short='Work',
                       plan=plan, source='', windows=windows,
                       dashboard_url='https://www.kimi.com/')
    if not stats_ok:
        r.lines.append('月度共享池统计暂未获取')
    r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
    return r


def _fmt_num(v):
    n = to_num(v)
    if n is None:
        return '—'
    return f'{n:,.0f}' if n == int(n) else f'{n:,.2f}'


def fetch_kimi_work(cfg):
    from ..creds import kimi_desktop_web_token
    cands = list(kimi_web_token_candidates(cfg))
    last_err = None
    last_kind = 'unavailable'
    tried = 0
    seen = set()
    idx = 0
    while idx < len(cands):
        token, source = cands[idx]
        idx += 1
        if not token or token in seen:
            continue
        seen.add(token)
        tried += 1
        try:
            r = _fetch_kimi_work_with_token(token, cfg)
            r.source = source
            # Show Moonshot PAYG balance as optional info if >0
            for mk in local_keys(cfg).get('moonshot', [])[:1]:
                try:
                    b = http_json('GET', 'https://api.moonshot.cn/v1/users/me/balance',
                                  headers={'Authorization': f'Bearer {mk}'}, timeout=6)
                    av = to_num((b.get('data') or {}).get('available_balance'))
                    if av and av > 0:
                        r.lines.append(f'Moonshot 开放平台按量余额：¥{av:.2f}')
                except Exception:
                    pass
            return r
        except FetchError as e:
            last_err, last_kind = str(e), e.kind
        except Exception as e:
            last_err, last_kind = str(e)[:120], 'unavailable'
        # Local desktop token may have rotated in leveldb; rescan once for a fresher token.
        if source == '本机 Kimi 桌面版登录' and idx < 4:
            fresh = kimi_desktop_web_token(force=True)
            if fresh and fresh not in seen:
                cands.append((fresh, '本机 Kimi 桌面版登录(最新)'))

    desktop_dir = os.path.join(os.environ.get('APPDATA') or '', 'kimi-desktop')
    if not cands:
        if os.path.isdir(desktop_dir):
            return ProviderResult(id='kimi_work', name='Kimi Work', short='Work', status='unavailable',
                                  dashboard_url='https://www.kimi.com/',
                                  error='Kimi 桌面版正在刷新登录态，稍后自动恢复（也可在设置中手动填入 Kimi Web Token）')
        return ProviderResult(id='kimi_work', name='Kimi Work', short='Work', status='not_configured',
                              dashboard_url='https://www.kimi.com/',
                              error='未获取到 Kimi 网页登录凭证。请保持 Kimi 桌面版登录，或在设置中填入 Kimi Web Token。')
    if last_kind == 'unauthorized':
        last_err = 'Kimi 网页凭证正在轮换，稍后自动恢复（也可在设置中手动填入有效 Token）'
        last_kind = 'unavailable'
    return ProviderResult(id='kimi_work', name='Kimi Work', short='Work', status=last_kind or 'unavailable',
                          error=last_err or 'Kimi Work 查询失败', dashboard_url='https://www.kimi.com/')
