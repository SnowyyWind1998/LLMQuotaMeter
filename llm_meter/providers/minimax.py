import os
import time

from ..config import get_secret
from ..creds import minimax_oauth_sessions
from ..http_util import http_json, FetchError
from ..models import ProviderResult, QuotaWindow
from ..parse_util import to_num, to_epoch, fmt_dt

AGENT_HOSTS = {'cn': 'https://agent.minimax.cn', 'en': 'https://agent.minimax.io'}
PLATFORM_HOSTS = {'cn': 'https://www.minimaxi.com', 'en': 'https://platform.minimax.io'}
API_HOSTS = {'cn': 'https://api.minimaxi.com', 'en': 'https://api.minimax.io'}


def _check_base_resp(body):
    if not isinstance(body, dict):
        raise FetchError('unavailable', '返回格式异常')
    br = body.get('base_resp')
    if isinstance(br, dict):
        code = to_num(br.get('status_code'))
        if code is not None and code not in (0, 2062):
            kind = 'unauthorized' if code == 1004 else 'unavailable'
            raise FetchError(kind, f"MiniMax 错误({int(code)}): {br.get('status_msg') or ''}")


def _parse_code_plan(body):
    rows = body.get('model_remains')
    if not isinstance(rows, list) and isinstance(body.get('data'), dict):
        rows = body['data'].get('model_remains')
    if not isinstance(rows, list):
        return []
    general = next((r for r in rows if r.get('model_name') == 'general'), None)
    if not general:
        general = next((r for r in rows if 'video' not in str(r.get('model_name', '')).lower()), None)
    if not general:
        return []
    windows = []
    for prefix, key, label, reset_f in (
        ('current_interval', 'session', '5小时', 'end_time'),
        ('current_weekly', 'weekly', '周', 'weekly_end_time'),
    ):
        st = to_num(general.get(f'{prefix}_status'))
        used = to_num(str(general.get(f'{prefix}_used_percent', '')).replace('%', '').strip())
        total = to_num(str(general.get(f'{prefix}_total_percent', '100')).replace('%', '').strip())
        if total is None or total <= 0:
            total = 100.0
        reset_at = to_epoch(general.get(reset_f))
        if st == 3:
            windows.append(QuotaWindow(key=key, label=label, unlimited=True, used_percent=0.0,
                                       resets_at=reset_at, detail='不限量'))
        elif used is not None:
            windows.append(QuotaWindow(key=key, label=label, used_percent=max(0.0, min(100.0, used / total * 100.0)),
                                       resets_at=reset_at))
    return windows


def _fetch_minimax_oauth(cfg):
    if not cfg.get('minimax_use_local_oauth', True):
        return None
    sessions = minimax_oauth_sessions()
    last_err = None
    last_kind = 'unavailable'
    for s in sessions[:2]:
        region = s['region'] if s['region'] in AGENT_HOSTS else 'cn'
        agent = AGENT_HOSTS[region]
        platform = PLATFORM_HOSTS[region]
        at = s['access_token']
        hdrs = {'Authorization': f'Bearer {at}', 'Content-Type': 'application/json'}
        try:
            extra = http_json('POST', f'{agent}/matrix/api/v1/user/get_user_extra_info', headers=hdrs, body={}, timeout=12)
            _check_base_resp(extra)
            ws_list = extra.get('workspaces') or []
            ws = next((w for w in ws_list if w.get('workspace_type') == 0), ws_list[0] if ws_list else {})
            ws_id = ws.get('workspace_id')
            group_id = ws.get('op_group_id')
            mem = http_json('POST', f'{agent}/matrix/api/v1/commerce/get_membership_info', headers=hdrs,
                            body={'workspace_id': ws_id if ws_id is not None else 0}, timeout=12)
            _check_base_resp(mem)

            tier = ws.get('token_plan_tier') or mem.get('token_plan_tier') or ''
            plan_name = str(tier) if tier and not str(tier).isdigit() else (mem.get('plan_name') or 'Token Plan')
            has_plan = bool(ws.get('has_token_plan') or mem.get('has_token_plan') or tier)
            credits = to_num(((mem.get('op_credit_summary') or {}).get('total_remaining_amount')))
            if credits is None:
                credits = to_num(mem.get('opcredit_balance')) or to_num(ws.get('opcredit_balance'))

            windows = []
            if group_id and has_plan:
                ph = dict(hdrs)
                ph['X-Group-Id'] = str(group_id)
                try:
                    plan_body = http_json('GET', f'{platform}/backend/account/token_plan/remains_percent',
                                          headers=ph, timeout=12)
                    br = plan_body.get('base_resp') or {}
                    if to_num(br.get('status_code')) not in (2062,) or plan_body.get('model_remains'):
                        windows.extend(_parse_code_plan(plan_body))
                except FetchError as e:
                    if e.kind == 'unauthorized':
                        raise
            if credits is not None:
                windows.append(QuotaWindow(key='credits', label='积分（Credits）', metric='credits',
                                           remaining=credits, currency='CREDITS',
                                           detail=f'剩余可用积分 {credits:,.0f}'))
            lines = []
            exp_ms = mem.get('token_plan_expires_at') or ws.get('token_plan_expires_at')
            exp_s = to_epoch(exp_ms)
            if exp_s:
                lines.append(f'套餐有效期至：{fmt_dt(exp_s, "%Y-%m-%d %H:%M")}')

            if not windows:
                raise FetchError('unavailable', '未获取到 MiniMax 套餐额度窗口')

            r = ProviderResult(id='minimax', name='MiniMax', short='MM', plan=str(plan_name),
                               source=f'MiniMax 本地登录（{"国内" if region == "cn" else "国际"}站）',
                               windows=windows, lines=lines,
                               dashboard_url='https://agent.minimax.cn/' if region == 'cn' else 'https://agent.minimax.io/')
            r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
            return r
        except FetchError as e:
            last_err, last_kind = str(e), e.kind
        except Exception as e:
            last_err, last_kind = str(e)[:120], 'unavailable'

    if not sessions:
        return ProviderResult(id='minimax', name='MiniMax', short='MM', status='not_configured',
                              dashboard_url='https://agent.minimax.cn/',
                              error='未检测到 MiniMax 本地登录（~/.minimax）。可登录 MiniMax Code 或在设置中填入 Token Plan API Key。')
    return ProviderResult(id='minimax', name='MiniMax', short='MM', status=last_kind,
                          error=last_err or 'MiniMax 查询失败', dashboard_url='https://agent.minimax.cn/')


def _parse_api_tiers(body):
    rows = body.get('model_remains')
    if not isinstance(rows, list) and isinstance(body.get('data'), dict):
        rows = body['data'].get('model_remains')
    if not isinstance(rows, list):
        return []
    item = next((r for r in rows if r.get('model_name') == 'general'), None)
    if not item:
        return []
    out = []
    for prefix, key, label, rf in (('current_interval', 'session', '5小时', 'end_time'),
                                   ('current_weekly', 'weekly', '周', 'weekly_end_time')):
        rem = to_num(item.get(f'{prefix}_remaining_percent'))
        st = to_num(item.get(f'{prefix}_status'))
        if rem is None or (st == 3 and rem >= 100):
            continue
        out.append(QuotaWindow(key=key, label=label, used_percent=max(0.0, min(100.0, 100.0 - rem)),
                               resets_at=to_epoch(item.get(rf))))
    return out


def _fetch_minimax_api_key(cfg):
    from ..config import get_secret as gs
    key = gs(cfg, 'minimax_api_key') or os.environ.get('MINIMAX_CODING_API_KEY') or os.environ.get('MINIMAX_API_KEY')
    if not key:
        return None
    key = key.strip()
    reg_setting = str(cfg.get('minimax_region') or 'auto').lower()
    regions = ['cn'] if reg_setting in ('cn', 'china') else (['en'] if reg_setting in ('en', 'intl', 'global') else ['cn', 'en'])
    mode = 'api' if str(cfg.get('minimax_api_mode')) == 'api' else 'token-plan'
    last_err, last_kind = None, 'unavailable'

    for region in regions:
        host = API_HOSTS[region]
        hdrs = {'Authorization': f'Bearer {key}'}
        cur = 'CNY' if region == 'cn' else 'USD'
        sym = '¥' if cur == 'CNY' else '$'
        urls = [f'{host}/account/query_balance'] if mode == 'api' else [
            f'{host}/v1/token_plan/remains',
            f'{host}/v1/api/openplatform/coding_plan/remains',
        ]
        for url in urls:
            try:
                body = http_json('GET', url, headers=hdrs, timeout=10)
                _check_base_resp(body)
                if mode == 'api':
                    amt = to_num(body.get('available_amount'))
                    if amt is None:
                        continue
                    w = [QuotaWindow(key='balance', label='按量余额', metric='money', remaining=amt, currency=cur)]
                    lines = []
                else:
                    w = _parse_api_tiers(body)
                    if not w:
                        continue
                    lines = []
                r = ProviderResult(id='minimax_api', name='MiniMax API', short='MM-API',
                                   plan='按量计费' if mode == 'api' else 'Token Plan',
                                   source=f'API Key（{"国内" if region == "cn" else "国际"}站）',
                                   windows=w, lines=lines,
                                   dashboard_url=f'https://{"platform.minimaxi.com" if region == "cn" else "platform.minimax.io"}/')
                r.compute_status(float(cfg.get('warn_percent', 80)), float(cfg.get('crit_percent', 95)))
                return r
            except FetchError as e:
                last_err, last_kind = str(e), e.kind
                if e.kind == 'unauthorized':
                    break
            except Exception as e:
                last_err, last_kind = str(e)[:120], 'unavailable'

    return ProviderResult(id='minimax_api', name='MiniMax API', short='MM-API',
                          status=last_kind or 'unavailable', error=last_err or 'MiniMax API 查询失败',
                          dashboard_url='https://platform.minimaxi.com/')


def fetch_minimax_all(cfg):
    results = []
    oauth_r = _fetch_minimax_oauth(cfg)
    api_r = _fetch_minimax_api_key(cfg)
    if oauth_r is not None:
        results.append(oauth_r)
    if api_r is not None:
        results.append(api_r)
    if not results:
        results.append(ProviderResult(id='minimax', name='MiniMax', short='MM', status='not_configured',
                                      error='未配置 MiniMax 数据源', dashboard_url='https://agent.minimax.cn/'))
    return results
