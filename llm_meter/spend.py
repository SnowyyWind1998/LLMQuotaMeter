import hashlib
import json
import os
import tempfile
import threading
import time

from .config import SPEND_PATH, DATA_DIR, ensure_dirs


class SpendTracker:
    def __init__(self, path=SPEND_PATH):
        self.path = path
        self.lock = threading.Lock()
        self.data = {'version': 1, 'accounts': {}}
        self._load()

    def _load(self):
        try:
            if os.path.exists(self.path):
                d = json.load(open(self.path, encoding='utf-8'))
                if isinstance(d.get('accounts'), dict):
                    self.data = d
        except Exception:
            pass

    def _save(self):
        ensure_dirs()
        fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def record(self, provider: str, secret_or_id: str, currency: str, direction: str, value: float):
        """direction: 'decrease' for balance, 'increase' for cumulative spend."""
        if value is None:
            return {'today': 0.0, 'month': 0.0, 'since_days': 0}
        key = hashlib.sha256(f'{provider}|{currency}|{secret_or_id}'.encode('utf-8')).hexdigest()[:20]
        now = time.time()
        lt = time.localtime(now)
        today_key = time.strftime('%Y-%m-%d', lt)
        month_prefix = today_key[:7]
        with self.lock:
            accts = self.data.setdefault('accounts', {})
            ent = accts.get(key)
            if not isinstance(ent, dict):
                ent = {'last': value, 'daily': {}, 'since': now}
                accts[key] = ent
            last = ent.get('last')
            if last is not None and value != last:
                if direction == 'decrease':
                    delta = last - value
                else:
                    delta = value - last
                if delta > 0.0001:
                    ent['daily'][today_key] = round(float(ent['daily'].get(today_key, 0.0)) + delta, 4)
            ent['last'] = value
            cutoff = time.strftime('%Y-%m-%d', time.localtime(now - 45 * 86400))
            ent['daily'] = {d: a for d, a in (ent.get('daily') or {}).items() if d >= cutoff}
            daily = ent['daily']
            today = float(daily.get(today_key, 0.0))
            month = sum(float(v) for k, v in daily.items() if k.startswith(month_prefix))
            since_days = max(0, int((now - float(ent.get('since') or now)) / 86400))
            try:
                self._save()
            except Exception:
                pass
            return {'today': round(today, 2), 'month': round(month, 2), 'since_days': since_days}
