import copy
import json
import os
import subprocess
import sys
import tempfile

APP_NAME = 'LLMQuotaMeter'
APP_TITLE = 'AI 额度监控'
DATA_DIR = os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), APP_NAME)
CONFIG_PATH = os.path.join(DATA_DIR, 'config.json')
LOG_PATH = os.path.join(DATA_DIR, 'app.log')
SPEND_PATH = os.path.join(DATA_DIR, 'spend_history.json')

DEFAULT_TASKBAR_ITEMS = [
    {'id': 'kimi_code', 'enabled': True, 'window': 'session', 'label': 'Code'},
    {'id': 'kimi_work', 'enabled': True, 'window': 'monthly', 'label': 'Work'},
    {'id': 'glm', 'enabled': True, 'window': 'weekly', 'label': 'GLM'},
    {'id': 'minimax', 'enabled': True, 'window': 'weekly', 'label': 'MM'},
    {'id': 'deepseek', 'enabled': True, 'window': 'balance', 'label': 'DS'},
    {'id': 'workbuddy', 'enabled': True, 'window': 'credits', 'label': 'WB'},
]

DEFAULT_CONFIG = {
    'refresh_seconds': 120,
    'autostart': False,
    'embed_taskbar': True,
    'show_tray_icon': True,
    'taskbar_side': 'left',
    'taskbar_columns': 3,
    'taskbar_rows': 2,
    'taskbar_show_mode': 'used',
    'taskbar_offset': 0,
    'float_pos': None,
    'taskbar_items': DEFAULT_TASKBAR_ITEMS,
    'warn_percent': 60.0,
    'crit_percent': 85.0,
    'notify_enabled': True,
    'import_token_monitor': True,
    'scan_local_configs': True,
    'minimax_use_local_oauth': True,
    'minimax_api_mode': 'token-plan',
    'glm_region': 'auto',
    'minimax_region': 'auto',
    'workbuddy_user_id': '',
    'workbuddy_enterprise_id': '',
    'workbuddy_domain': '',
    'secrets': {
        'kimi_api_key': '',
        'kimi_web_token': '',
        'glm_api_key': '',
        'deepseek_api_key': '',
        'minimax_api_key': '',
        'workbuddy_access_token': '',
    },
}


def ensure_dirs():
    os.makedirs(DATA_DIR, exist_ok=True)


def _merge(default, incoming):
    out = copy.deepcopy(default)
    if isinstance(default, dict) and isinstance(incoming, dict):
        for k, v in incoming.items():
            if k in out:
                out[k] = _merge(out[k], v)
            else:
                out[k] = v
    else:
        out = copy.deepcopy(incoming)
    return out


def dpapi_encrypt(text: str) -> str:
    if not text:
        return ''
    import win32crypt
    blob = win32crypt.CryptProtectData(text.encode('utf-8'), APP_TITLE, None, None, None, 0)
    import base64
    return 'dpapi:' + base64.b64encode(blob).decode('ascii')


def dpapi_decrypt(stored: str) -> str:
    if not stored:
        return ''
    try:
        import base64
        import win32crypt
        if stored.startswith('dpapi:'):
            raw = base64.b64decode(stored[6:])
            _, data = win32crypt.CryptUnprotectData(raw, APP_TITLE, None, None, 0)
            return data.decode('utf-8')
        return stored
    except Exception:
        return ''


def load_config() -> dict:
    ensure_dirs()
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    try:
        if os.path.exists(CONFIG_PATH):
            with open(CONFIG_PATH, encoding='utf-8') as f:
                user = json.load(f)
            cfg = _merge(DEFAULT_CONFIG, user)
            # merge taskbar items by id preserving saved order and labels
            saved_items = {it.get('id'): it for it in cfg.get('taskbar_items', []) if isinstance(it, dict)}
            merged_items = []
            for d in DEFAULT_TASKBAR_ITEMS:
                merged = dict(d)
                if d['id'] in saved_items:
                    merged.update(saved_items[d['id']])
                merged_items.append(merged)
            known_ids = {x['id'] for x in merged_items}
            for extra in cfg.get('taskbar_items', []):
                if isinstance(extra, dict) and extra.get('id') not in known_ids:
                    merged_items.append(extra)
                    known_ids.add(extra['id'])
            cfg['taskbar_items'] = merged_items
    except Exception:
        pass
    try:
        cfg['refresh_seconds'] = max(30, min(3600, int(cfg.get('refresh_seconds', 120))))
    except Exception:
        cfg['refresh_seconds'] = 120
    cfg['taskbar_columns'] = max(2, min(6, int(cfg.get('taskbar_columns', 3) or 3)))
    cfg['taskbar_rows'] = max(1, min(3, int(cfg.get('taskbar_rows', 2) or 2)))
    return cfg


def save_config(cfg: dict):
    ensure_dirs()
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def get_secret(cfg: dict, key: str) -> str:
    return dpapi_decrypt((cfg.get('secrets') or {}).get(key, ''))


def set_secret(cfg: dict, key: str, plain: str):
    if 'secrets' not in cfg:
        cfg['secrets'] = {}
    cfg['secrets'][key] = dpapi_encrypt((plain or '').strip())


AUTOSTART_TASK_NAME = f'{APP_NAME}_AutoStart'


def _schtasks(args):
    return subprocess.run(
        ['schtasks', *args],
        capture_output=True,
        text=True,
        timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


def set_autostart(enable: bool, exe_path: str = None):
    import winreg
    if exe_path is None:
        if getattr(sys, 'frozen', False):
            cmd = f'"{sys.executable}"'
        else:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            script = os.path.join(root, 'LLMQuotaMeter.pyw')
            pyw = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
            cmd = f'"{pyw}" "{script}"'
    else:
        cmd = f'"{exe_path}"'

    if enable:
        result = _schtasks(['/Create', '/TN', AUTOSTART_TASK_NAME, '/SC', 'ONLOGON',
                            '/TR', cmd, '/IT', '/F'])
        if result.returncode != 0:
            raise OSError(result.stderr or result.stdout or '创建开机启动计划任务失败')
    else:
        result = _schtasks(['/Delete', '/TN', AUTOSTART_TASK_NAME, '/F'])
        if result.returncode != 0 and is_autostart():
            raise OSError(result.stderr or result.stdout or '删除开机启动计划任务失败')

    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Run',
                            0, winreg.KEY_SET_VALUE) as key:
        try:
            winreg.DeleteValue(key, APP_NAME)
        except FileNotFoundError:
            pass


def is_autostart() -> bool:
    try:
        return _schtasks(['/Query', '/TN', AUTOSTART_TASK_NAME]).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
