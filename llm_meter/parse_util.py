import datetime
import re
import time


def to_num(v, strip_pct=False):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        try:
            f = float(v)
            return f if f == f and abs(f) != float('inf') else None
        except Exception:
            return None
    if isinstance(v, str):
        s = v.strip().replace(',', '')
        if strip_pct:
            s = s.replace('%', '').strip()
        if not s:
            return None
        try:
            return float(s)
        except Exception:
            return None
    return None


def pick_num(obj, keys):
    if not isinstance(obj, dict):
        return None
    for k in keys:
        n = to_num(obj.get(k))
        if n is not None:
            return n
    return None


def to_epoch(v) -> float | None:
    if v is None or v == '':
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and re.fullmatch(r'\d+(\.\d+)?', v.strip())):
        n = float(v)
        if n <= 0:
            return None
        if n > 1e14:
            n /= 1e6
        elif n > 1e11:
            n /= 1e3
        return n
    if isinstance(v, str):
        s = v.strip()
        try:
            if s.endswith('Z'):
                s = s[:-1] + '+00:00'
            dt = datetime.datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.astimezone()
            return dt.timestamp()
        except Exception:
            return None
    return None


def fmt_dt(epoch, fmt='%m-%d %H:%M') -> str:
    if not epoch:
        return ''
    return time.strftime(fmt, time.localtime(epoch))


def fmt_reset_short(epoch, now=None) -> str:
    if not epoch:
        return ''
    now = now or time.time()
    diff = epoch - now
    if diff <= 60:
        return '即将重置'
    if diff < 3600:
        return f'{max(1, int(diff // 60))}分钟后重置'
    if diff < 48 * 3600:
        h = int(diff // 3600)
        m = int((diff % 3600) // 60)
        return f'{h}小时{m}分后重置' if m else f'{h}小时后重置'
    d = int(diff // 86400)
    return f'{d}天后重置（{fmt_dt(epoch, "%m-%d")}）'


def pct_of(used, limit, remaining=None) -> float | None:
    used = to_num(used)
    limit = to_num(limit)
    remaining = to_num(remaining)
    if limit is not None and limit > 0:
        u = used
        if u is None and remaining is not None:
            u = limit - remaining
        if u is not None:
            return max(0.0, min(100.0, u / limit * 100.0))
    return None
