import threading
import requests

BROWSER_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

_thread_local = threading.local()


def get_session() -> requests.Session:
    s = getattr(_thread_local, 'session', None)
    if s is None:
        s = requests.Session()
        s.headers.update({'User-Agent': BROWSER_UA, 'Accept': 'application/json'})
        _thread_local.session = s
    return s


class FetchError(Exception):
    def __init__(self, kind: str, message: str, http_status: int = 0, payload=None):
        super().__init__(message)
        self.kind = kind
        self.http_status = http_status
        self.payload = payload


def classify_http(status: int) -> str:
    if status in (401, 403):
        return 'unauthorized'
    if status == 429:
        return 'rate_limited'
    return 'unavailable'


def short_server_msg(body, fallback: str) -> str:
    if isinstance(body, dict):
        for k in ('message', 'msg', 'error_description'):
            v = body.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()[:120]
        err = body.get('error')
        if isinstance(err, dict) and isinstance(err.get('message'), str):
            return err['message'][:120]
        elif isinstance(err, str) and err.strip():
            return err[:120]
        base = body.get('base_resp')
        if isinstance(base, dict) and isinstance(base.get('status_msg'), str) and base['status_msg']:
            return f"{base['status_msg']}"[:120]
    return fallback


def http_json(method: str, url: str, headers: dict = None, body=None, timeout: float = 12.0,
              expected_statuses=(200,)) -> dict:
    hdrs = {'Accept': 'application/json'}
    if headers:
        hdrs.update(headers)
    try:
        resp = get_session().request(method, url, headers=hdrs, json=body, timeout=(5.0, timeout))
    except requests.Timeout:
        raise FetchError('unavailable', '请求超时')
    except requests.ConnectionError as e:
        msg = str(e)
        if 'ProxyError' in msg or 'proxy' in msg.lower():
            raise FetchError('unavailable', '代理连接失败，请检查网络/代理设置')
        raise FetchError('unavailable', '网络连接失败')
    except Exception:
        raise FetchError('unavailable', '请求异常中断')

    payload = None
    try:
        payload = resp.json()
    except Exception:
        payload = None

    if resp.status_code not in expected_statuses:
        raise FetchError(classify_http(resp.status_code),
                         short_server_msg(payload, f'HTTP {resp.status_code}'),
                         resp.status_code, payload)
    if payload is None:
        raise FetchError('unavailable', '接口返回非 JSON 数据', resp.status_code, None)
    return payload
