import datetime
import time

from ..config import get_secret
from ..creds import tm_data, workbuddy_local_sessions
from ..http_util import http_json, FetchError
from ..models import ProviderResult, QuotaWindow
from ..parse_util import to_num, to_epoch, fmt_dt

PERSONAL_PATH = '/v2/billing/meter/get-user-resource'
ENTERPRISE_PATH = '/v2/billing/meter/get-enterprise-user-usage'


def _endpoints(realm, enterprise=False):
    ep = 'https://www.workbuddy.ai' if realm == 'ai' else 'https://copilot.tencent.com'
    p = ENTERPRISE_PATH if enterprise else PERSONAL_PATH
    paths = [p]
    if realm == 'ai':
        paths.insert(0, p[3:])
    return [ep + x for x in paths]


def _headers(s):
    h = {'Accept': 'application/json', 'Content-Type': 'application/json'}
    if s.get('access_token'):
        h['Authorization'] = f'Bearer {s["access_token"]}'
    if s.get('user_id'):
        h['X-User-Id'] = s['user_id']
    if s.get('enterprise_id'):
        h['X-Enterprise-Id'] = s['enterprise_id']
        h['X-Tenant-Id'] = s['enterprise_id']
    dom = s.get('domain')
    if dom:
        h['X-Domain'] = dom
    di = s.get('department_info')
    if di and all(32 <= ord(c) <= 126 for c in di):
        h['X-Department-Info'] = di
    h['Accept-Language'] = 'zh-CN'
    return h


def _body(now):
    fmt = lambda t: time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(t))
    return {
        'PageNumber': 1, 'PageSize': 100, 'ProductCode': 'p_tcaca', 'Status': [0, 3],
        'PackageEndTimeRangeBegin': fmt(now),
        'PackageEndTimeRangeEnd': fmt(now + 101 * 365 * 86400),
    }


def _pick_path(obj, paths):
    for p in paths:
        cur = obj
        for k in p:
            if not isinstance(cur, dict) or k not in cur:
                cur = None
                break
            cur = cur[k]
        if isinstance(cur, list):
            return cur
    return None


def _pick(obj, keys):
    if not isinstance(obj, dict):
        return None
    for k in keys:
        v = obj.get(k)
        if v is not None and v != '':
            return v
    return None


def parse_personal(body):
    rows = _pick_path(body, [
        ['data', 'Response', 'Data', 'Accounts'],
        ['data', 'Accounts'],
        ['data', 'data', 'Accounts'],
        ['Accounts'],
        ['Response', 'Data', 'Accounts'],
        ['data', 'response', 'data', 'accounts'],
    ])
    if rows is None:
        raise FetchError('unavailable', 'WorkBuddy 返回中缺少资源包列表')
    tot = rem = used = 0.0
    valid = 0
    candidates = 0
    ends = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        st = to_num(_pick(r, ['Status', 'status']))
        if st is not None and st != 0:
            continue
        candidates += 1
        t = to_num(_pick(r, ['CycleCapacitySizePrecise', 'cycleCapacitySizePrecise', 'CycleCapacitySize']))
        l = to_num(_pick(r, ['CycleCapacityRemainPrecise', 'cycleCapacityRemainPrecise', 'CycleCapacityRemain']))
        if t is None or l is None or t < 0 or l < 0:
            continue
        u_raw = to_num(_pick(r, ['CycleCapacityUsedPrecise', 'CycleCapacityUsed']))
        t_safe = t
        l_safe = min(t, l)
        u_safe = min(t_safe, max(0.0, u_raw)) if u_raw is not None else max(0.0, t_safe - l_safe)
        tot += t_safe
        rem += l_safe
        used += u_safe
        valid += 1
        ce = r.get('CycleEndTime') or r.get('ExpiredTime')
        ep = to_epoch(ce)
        if ep is None and isinstance(ce, str):
            try:
                ep = datetime.datetime.strptime(ce[:19], '%Y-%m-%d %H:%M:%S').timestamp()
            except Exception:
                ep = None
        if ep and ep > time.time() and l_safe > 0:
            ends.append(ep)

    used_pct = (used / tot * 100.0) if tot > 0 else 0.0
    detail = f'剩余 {rem:,.2f} / 总额 {tot:,.0f} Credits'
    w = QuotaWindow(key='credits', label='额度包（Credits）', metric='credits', used_percent=used_pct,
                    used=used, remaining=rem, limit=tot, currency='CREDITS', detail=detail)
    lines = [f'生效资源包：{valid} 个']
    if ends:
        lines.append(f'最近周期结束：{fmt_dt(min(ends), "%m-%d %H:%M")}（各资源包独立到期）')
    return [w], lines


def parse_enterprise(body):
    u = None
    for cand in ((body.get('data') or {}).get('data') if isinstance(body.get('data'), dict) else None,
                 body.get('data'), body.get('Data'), body):
        if isinstance(cand, dict) and not isinstance(cand, list):
            u = cand
            break
    limit = to_num(_pick(u, ['limitNum', 'limit_num']))
    credit = to_num(_pick(u, ['credit', 'used', 'usedNum', 'used_num']))
    if limit is None or credit is None:
        raise FetchError('unavailable', 'WorkBuddy 企业额度字段缺失')
    reset = to_epoch(_pick(u, ['cycleResetTime', 'cycle_reset_time']))
    if limit == -1:
        return [QuotaWindow(key='credits', label='企业 Credits', metric='credits', unlimited=True,
                            used=credit, resets_at=reset, detail=f'已用 {credit:,.2f}（不限量）')], []
    used_pct = credit / limit * 100.0 if limit > 0 else 0.0
    rem = max(0.0, limit - credit)
    return [QuotaWindow(key='credits', label='企业 Credits', metric='credits', used_percent=used_pct,
                        used=credit, remaining=rem, limit=limit, resets_at=reset,
                        detail=f'剩余 {rem:,.2f} / 总额 {limit:,.0f} Credits')], []


def _candidates(cfg):
    out = []
    manual_at = get_secret(cfg, 'workbuddy_access_token')
    if manual_at:
        out.append({
            'access_token': manual_at, 'user_id': cfg.get('workbuddy_user_id') or '',
            'enterprise_id': cfg.get('workbuddy_enterprise_id') or '',
            'domain': cfg.get('workbuddy_domain') or '',
            'department_info': '', 'realm': 'cn', 'label': '手动配置',
        })
    for s in workbuddy_local_sessions():
        out.append(s)
    for s in tm_data(cfg).get('workbuddy') or []:
        out.append(s)
    return out


def fetch_workbuddy(cfg):
    cands = _candidates(cfg)
    seen = set()
    last_err, last_kind = None, 'unavailable'
    for s in cands:
        tok = s.get('access_token') or ''
        if not tok or tok in seen:
            continue
        seen.add(tok)
        realm = s.get('realm') if s.get('realm') in ('cn', 'ai') else 'cn'
        ent = bool(s.get('enterprise_id'))
        urls = _endpoints(realm, ent)
        body = {} if ent else _body(time.time())
        hdrs = _headers(s)
        for i, url in enumerate(urls):
            try:
                b = http_json('POST', url, headers=hdrs, body=body, timeout=12)
                code = to_num(b.get('code')) if isinstance(b, dict) else None
                if code is not None and code not in (0, 200):
                    kind = 'unauthorized' if code in (401, 403) else ('rate_limited' if code == 429 else 'unavailable')
                    raise FetchError(kind, str(b.get('msg') or f'业务码 {int(code)}'))
                if ent:
                    wins, lines = parse_enterprise(b)
                else:
                    wins, lines = parse_personal(b)
                plan = '企业版' if ent else ('个人版' if realm == 'cn' else '国际版')
                name = s.get('account_name') or ''
                if name:
                    plan = f'{plan} · {name}'[:28]
                r = ProviderResult(id='workbuddy', name='WorkBuddy', short='WB', plan=plan,
                                   source=s.get('label') or '本机会话', windows=wins, lines=lines,
                                   dashboard_url='https://www.workbuddy.cn/' if realm == 'cn' else 'https://www.workbuddy.ai/')
                r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
                return r
            except FetchError as e:
                if e.http_status == 404 and i < len(urls) - 1:
                    continue
                last_err, last_kind = str(e), e.kind
            except Exception as e:
                last_err, last_kind = str(e)[:120], 'unavailable'

    if not cands:
        return ProviderResult(id='workbuddy', name='WorkBuddy', short='WB', status='not_configured',
                              dashboard_url='https://www.workbuddy.cn/',
                              error='未找到 WorkBuddy 可用会话（本地凭证加密或未登录）。可登录代码助手或手动填入 Token。')
    if last_kind == 'unauthorized':
        last_err = 'WorkBuddy 会话已过期，请重新登录 WorkBuddy / 代码助手后点击刷新'
    return ProviderResult(id='workbuddy', name='WorkBuddy', short='WB', status=last_kind,
                          error=last_err or 'WorkBuddy 查询失败', dashboard_url='https://www.workbuddy.cn/')
