import base64
import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .http_util import http_json, FetchError

KIMI_CODE_CLIENT_ID = '17e5f671-d194-4dfb-9706-5516cb48c098'
KIMI_DESKTOP_REFRESH_URL = 'https://auth.kimi.com/api/account.gateway.v1.AuthService/RefreshToken'
JWT_RE = re.compile(rb'eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}')

_cache = {}
_cache_lock = threading.Lock()


def _cached(key, ttl, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _cache_lock:
        _cache[key] = (now, val)
    return val


def clear_cache():
    with _cache_lock:
        _cache.clear()


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _decode_jwt_payload(token: str):
    try:
        part = token.split('.')[1]
        part += '=' * (-len(part) % 4)
        d = json.loads(base64.urlsafe_b64decode(part).decode('utf-8'))
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def tm_data(cfg):
    if not cfg.get('import_token_monitor', True):
        return {}
    base = os.path.join(os.environ.get('APPDATA') or '', 'Token Monitor')
    path = os.path.join(base, 'credentials.json')
    d = _read_json(path) or {}
    providers = ((d.get('credentials') or {}).get('providers') or {})
    out = {}

    def slot_values(name):
        vals = []
        for s in (providers.get(name) or {}).get('accountSlots') or []:
            if s.get('enabled') is False:
                continue
            v = s.get('values') or {}
            vals.append(v)
        return vals

    for v in slot_values('kimi'):
        if v.get('kimiApiKey') and not out.get('kimi_api_key'):
            out['kimi_api_key'] = v['kimiApiKey'].strip()
        if v.get('kimiWebAccessToken') and not out.get('kimi_web_token'):
            out['kimi_web_token'] = normalize_bearer(v['kimiWebAccessToken'])
    for v in slot_values('zai'):
        if v.get('zaiApiKey') and not out.get('zai_api_key'):
            out['zai_api_key'] = v['zaiApiKey'].strip()
            reg = str(v.get('zaiApiRegion') or '').lower()
            out['zai_region'] = 'bigmodel-cn' if ('cn' in reg or 'bigmodel' in reg) else 'global'
    for v in slot_values('deepseek'):
        if v.get('deepseekApiKey') and not out.get('deepseek_api_key'):
            out['deepseek_api_key'] = v['deepseekApiKey'].strip()
        if v.get('deepseekWebToken') and not out.get('deepseek_web_token'):
            out['deepseek_web_token'] = normalize_bearer(v['deepseekWebToken'])

    wb = []
    for s in (providers.get('workbuddy') or {}).get('accountSlots') or []:
        if s.get('enabled') is False:
            continue
        owner = s.get('owner') or {}
        cred = owner.get('credential') or {}
        meta = owner.get('metadata') or {}
        at = cred.get('accessToken')
        if isinstance(at, str) and at.strip():
            exp = cred.get('expiresAt') or 0
            if exp and exp < time.time() * 1000 + 30000:
                continue
            wb.append({
                'access_token': at.strip(),
                'user_id': str(meta.get('userId') or '').strip(),
                'enterprise_id': str(meta.get('enterpriseId') or '').strip(),
                'domain': str(cred.get('domain') or meta.get('domain') or '').strip(),
                'department_info': str(meta.get('departmentInfo') or '').strip(),
                'realm': meta.get('realm') or 'cn',
                'label': 'Token Monitor 账号',
                'account_name': meta.get('accountName') or '',
            })
    out['workbuddy'] = wb
    return out


def normalize_bearer(raw: str) -> str:
    s = (raw or '').strip()
    s = re.sub(r'^authorization\s*:\s*', '', s, flags=re.I)
    s = re.sub(r'^bearer\s+', '', s, flags=re.I).strip()
    m = re.match(r'^access_token\s*=\s*([^;\s\'"]+)$', s, re.I)
    if m:
        return m.group(1)
    m = re.search(r'(?:^|[;\s])kimi-auth=([^;\s\'"]+)', s)
    if m:
        return m.group(1)
    if ';' in s or '\n' in s:
        return ''
    return s


def kimi_code_local_token():
    home = os.path.expanduser('~')
    path = os.path.join(home, '.kimi-code', 'credentials', 'kimi-code.json')
    d = _read_json(path)
    if not d or not d.get('access_token'):
        return None
    now = time.time()
    exp = d.get('expires_at') or 0
    if exp > now + 60:
        return {'token': d['access_token'], 'source': '本机 Kimi Code 登录'}

    rt = d.get('refresh_token')
    if not rt:
        return None
    try:
        resp = http_json('POST', 'https://auth.kimi.com/api/oauth/token',
                         headers={'Content-Type': 'application/json'},
                         body={'client_id': KIMI_CODE_CLIENT_ID, 'grant_type': 'refresh_token', 'refresh_token': rt},
                         timeout=10)
    except FetchError:
        # Fall back to whatever is currently on disk (may have been refreshed concurrently).
        fresh = _read_json(path)
        if fresh and fresh.get('access_token') and fresh.get('expires_at', 0) > time.time() + 20:
            return {'token': fresh['access_token'], 'source': '本机 Kimi Code 登录'}
        return {'token': d['access_token'], 'source': '本机 Kimi Code 登录（临期）'}

    new_at = resp.get('access_token')
    if not new_at:
        return None
    expires_in = int(resp.get('expires_in') or 900)
    updated = dict(d)
    updated.update({
        'access_token': new_at,
        'refresh_token': resp.get('refresh_token') or rt,
        'expires_at': int(now) + expires_in,
        'expires_in': expires_in,
    })
    # Compare-and-swap: only write back if Kimi Code has not rotated the file meanwhile.
    try:
        current = _read_json(path) or {}
        if current.get('refresh_token') == rt:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(updated, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
    except Exception:
        pass
    return {'token': new_at, 'source': '本机 Kimi Code 登录（已续期）'}


def _refresh_kimi_desktop_access(refresh_token):
    response = http_json(
        'POST', KIMI_DESKTOP_REFRESH_URL,
        headers={
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'Connect-Protocol-Version': '1',
        },
        body={'refreshToken': refresh_token},
        timeout=12,
    )
    return response.get('accessToken') or response.get('access_token')


def kimi_desktop_web_token(force=False):
    now = time.time()
    if not force:
        with _cache_lock:
            ent = _cache.get('kimi_web_local')
            if ent and now - ent[0] < 25:
                return ent[1]

    home_appdata = os.environ.get('APPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Roaming')
    roots = [os.path.join(home_appdata, 'kimi-desktop', 'Local Storage', 'leveldb')]
    roots.extend(glob.glob(os.path.join(home_appdata, 'kimi-desktop', 'Partitions', '*', 'Local Storage', 'leveldb')))

    now = time.time()
    best = None
    best_exp = 0.0
    refresh_best = None
    refresh_best_exp = 0.0
    recent_expired = None
    recent_expired_exp = 0.0
    for root in roots:
        files = []
        for pat in ('*.log', '*.ldb'):
            files.extend(glob.glob(os.path.join(root, pat)))
        files.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0)
        for p in files:
            try:
                if os.path.getsize(p) > 64 * 1024 * 1024:
                    continue
                with open(p, 'rb') as f:
                    data = f.read()
            except OSError:
                continue
            for m in JWT_RE.finditer(data):
                tok = m.group(0).decode('ascii')
                pl = _decode_jwt_payload(tok)
                if not pl:
                    continue
                exp = pl.get('exp') or 0
                iat = pl.get('iat') or 0
                typ = str(pl.get('typ') or pl.get('token_type') or '').lower()
                if typ == 'refresh' or (exp - iat) > 7200:
                    if exp > now + 30 and exp > refresh_best_exp:
                        refresh_best_exp = exp
                        refresh_best = tok
                    continue
                if exp <= now + 15:
                    # Keep recently expired access token as fallback for the brief
                    # window while Kimi desktop writes the next rotated token.
                    if exp > now - 300 and exp > recent_expired_exp:
                        recent_expired_exp = exp
                        recent_expired = tok
                    continue
                if exp > best_exp:
                    best_exp = exp
                    best = tok
    if not best and refresh_best:
        try:
            best = _refresh_kimi_desktop_access(refresh_best)
        except Exception:
            best = None
    chosen = best or recent_expired
    with _cache_lock:
        _cache['kimi_web_local'] = (now, chosen)
    return chosen


def kimi_web_token_candidates(cfg):
    from .config import get_secret
    out = []
    manual = get_secret(cfg, 'kimi_web_token')
    if manual:
        out.append((normalize_bearer(manual), '手动 Web Token'))
    tm = tm_data(cfg).get('kimi_web_token')
    if tm:
        out.append((tm, 'Token Monitor Web Token'))
    local = kimi_desktop_web_token()
    if local:
        out.append((local, '本机 Kimi 桌面版登录'))
    return out


def _minimax_run_cli_refresh(data_dir, region_dir):
    candidates = []
    w = shutil.which('mcode') or shutil.which('mcode.cmd') or shutil.which('mcode.exe')
    if w:
        candidates.append(w)
    appdata = os.environ.get('APPDATA') or ''
    candidates.append(os.path.join(appdata, 'npm', 'mcode.cmd'))
    candidates.extend(glob.glob(os.path.join(os.path.expanduser('~'), '.minimax', 'bin', 'mcode*')))
    exe = next((p for p in candidates if p and os.path.isfile(p)), None)
    if not exe:
        return False
    env = dict(os.environ)
    env.update({'MINIMAX_DATA_DIR': data_dir, 'MAVIS_DATA_DIR': data_dir,
                'MAVIS_REGION': region_dir, 'MAVIS_BUILD_ENV': 'prod'})
    cmd = [exe, 'provider', 'list', '--json']
    try:
        subprocess.run(cmd, env=env, cwd=tempfile.gettempdir(), timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return True
    except Exception:
        return False


def minimax_oauth_sessions():
    def find():
        bases = []
        for ev in ('MINIMAX_DATA_DIR', 'MAVIS_DATA_DIR'):
            if os.environ.get(ev):
                bases.append(os.environ[ev])
        bases.append(os.path.join(os.path.expanduser('~'), '.minimax'))
        sessions = []
        now_ms = time.time() * 1000
        for base in bases:
            for region in ('cn', 'en'):
                d = os.path.join(base, 'auth', 'prod', region, 'mcode-public')
                auth_p = os.path.join(d, 'auth.json')
                state_p = os.path.join(d, 'auth-state.json')
                if not os.path.isfile(auth_p):
                    continue
                auth = _read_json(auth_p) or {}
                state = _read_json(state_p) or {}
                if state.get('status') in ('anonymous', 'logging_out', 'logout_pending', 'scope_upgrade_required'):
                    continue
                records = [r for r in (auth.get('records') or {}).values()
                           if isinstance(r, dict) and r.get('accessToken')
                           and r.get('clientId') == 'mcode-public' and r.get('audience') == 'agent-backend']
                if not records:
                    continue
                rec = records[0]
                if (rec.get('expiresAtMs') or 0) <= now_ms + 30000 or state.get('status') == 'expired':
                    _minimax_run_cli_refresh(base, region)
                    auth = _read_json(auth_p) or auth
                    state = _read_json(state_p) or state
                    records = [r for r in (auth.get('records') or {}).values()
                               if isinstance(r, dict) and r.get('accessToken')]
                    rec = records[0] if records else rec
                if rec.get('accessToken'):
                    sessions.append({'access_token': rec['accessToken'], 'region': region, 'base': base})
        return sessions
    return _cached('mm_oauth_sessions', 20, find)


def _inspect_wb_doc(doc, path, realm, label):
    if not isinstance(doc, dict):
        return None
    if os.path.exists(path + '.logged-out'):
        return None
    auth = doc.get('auth') or {}
    acct = doc.get('account') or {}
    at = auth.get('accessToken')
    if isinstance(at, dict) or not isinstance(at, str) or not at.strip():
        return None
    uid = str(acct.get('uid') or '').strip()
    if not uid:
        return None
    exp = auth.get('expiresAt')
    if exp and float(exp) < time.time() * 1000 + 30000:
        return None
    domain = str(auth.get('domain') or '').strip()
    return {
        'access_token': at.strip(),
        'user_id': uid,
        'enterprise_id': str(acct.get('enterpriseId') or '').strip(),
        'domain': domain,
        'department_info': str(acct.get('departmentFullName') or '').strip(),
        'realm': realm,
        'label': label,
        'account_name': acct.get('name') or acct.get('nickname') or '',
        'expires_at': exp,
    }


def workbuddy_local_sessions():
    def find():
        roots = [os.environ.get('LOCALAPPDATA'), os.environ.get('APPDATA')]
        out = []
        seen_tokens = set()
        specs = [
            ('workbuddy-desktop.info', 'cn', 'WorkBuddy 本机会话'),
            ('workbuddy-desktop-ai.info', 'ai', 'WorkBuddy 国际版本机会话'),
        ]
        fallback = [
            ('Tencent-Cloud.coding-copilot.info', 'cn', '本机代码助手会话'),
            ('Tencent-Cloud.genie-ide-cn@codebuddycn.info', 'cn', '本机代码助手会话'),
        ]
        for files, is_fallback in ((specs, False), (fallback, True)):
            for fn, realm, label in files:
                for root in roots:
                    if not root:
                        continue
                    p = os.path.join(root, 'CodeBuddyExtension', 'Data', 'Public', 'auth', fn)
                    if not os.path.isfile(p):
                        continue
                    doc = _read_json(p)
                    s = _inspect_wb_doc(doc, p, realm, label)
                    if s and s['access_token'] not in seen_tokens:
                        if is_fallback and s.get('domain', '').endswith('workbuddy.ai'):
                            continue
                        seen_tokens.add(s['access_token'])
                        out.append(s)
        return out
    return _cached('wb_local_sessions', 20, find)


def local_keys(cfg):
    if not cfg.get('scan_local_configs', True):
        return {'deepseek': [], 'glm': [], 'moonshot': []}
    return local_yaml_keys()


def local_yaml_keys():
    def find():
        out = {'deepseek': [], 'glm': [], 'moonshot': []}
        paths = [os.path.join(os.path.expanduser('~'), '.minimax', 'config.yaml')]
        for p in paths:
            try:
                if not os.path.isfile(p) or os.path.getsize(p) > 2 * 1024 * 1024:
                    continue
                txt = open(p, encoding='utf-8').read()
            except Exception:
                continue
            for m in re.finditer(r'(?i)api[_-]?key\s*[:=]\s*["\']?([^\s"\'#]{10,})', txt):
                key = m.group(1).strip()
                ctx = txt[max(0, m.start() - 500):m.start()]
                urls = re.findall(r'https?://[^\s"\']+', ctx)
                base = urls[-1].lower() if urls else ''
                if 'deepseek.com' in base and key not in out['deepseek']:
                    out['deepseek'].append(key)
                elif ('bigmodel.cn' in base or 'z.ai' in base) and key not in out['glm']:
                    region = 'global' if ('z.ai' in base and 'bigmodel' not in base) else 'bigmodel-cn'
                    out['glm'].append((key, region))
                elif ('moonshot.cn' in base or 'kimi.com' in base) and key not in out['moonshot']:
                    out['moonshot'].append(key)
        # DSH credential store: candidate sk- keys (validated lazily before use)
        dsh = os.path.join(os.path.expanduser('~'), '.dsh', '.credentials.yaml')
        try:
            if os.path.isfile(dsh):
                txt = open(dsh, encoding='utf-8').read()
                for m in re.finditer(r'sk-[A-Za-z0-9_-]{20,}', txt):
                    k = m.group(0)
                    if k not in out['deepseek']:
                        out['deepseek'].append(k)
        except Exception:
            pass
        return out
    return _cached('local_yaml_keys', 120, find)
