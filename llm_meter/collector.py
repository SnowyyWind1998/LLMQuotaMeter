import copy
import logging
import time

log = logging.getLogger('llm_meter.collector')
from concurrent.futures import ThreadPoolExecutor, as_completed

from .models import ProviderResult
from .parse_util import fmt_dt
from .spend import SpendTracker
from .providers.kimi import fetch_kimi_code, fetch_kimi_work
from .providers.glm import fetch_glm
from .providers.deepseek import fetch_deepseek
from .providers.minimax import fetch_minimax_all
from .providers.workbuddy import fetch_workbuddy

ORDER = ['kimi_code', 'kimi_work', 'glm', 'deepseek', 'minimax', 'minimax_api', 'workbuddy']


class Collector:
    def __init__(self):
        self.spend = SpendTracker()
        self.last_good = {}
        self.alert_levels = {}
        self.last_refresh_started = 0.0
        self.last_refresh_finished = 0.0

    def refresh(self, cfg, timeout=28.0) -> dict:
        self.last_refresh_started = time.time()
        results = {}

        def spend_cb(provider, key, cur, direction, value):
            return self.spend.record(provider, key, cur, direction, value)

        jobs = {
            'kimi_code': lambda: [fetch_kimi_code(cfg)],
            'kimi_work': lambda: [fetch_kimi_work(cfg)],
            'glm': lambda: [fetch_glm(cfg, spend_cb)],
            'deepseek': lambda: [fetch_deepseek(cfg, spend_cb)],
            'minimax': lambda: fetch_minimax_all(cfg),
            'workbuddy': lambda: [fetch_workbuddy(cfg)],
        }

        pool = ThreadPoolExecutor(max_workers=len(jobs))
        futs = {pool.submit(fn): name for name, fn in jobs.items()}
        try:
            for fut in as_completed(futs, timeout=timeout):
                name = futs[fut]
                try:
                    items = fut.result(timeout=1)
                    if items:
                        for it in items:
                            if isinstance(it, ProviderResult):
                                results[it.id] = it
                except Exception as e:
                    results[name] = ProviderResult(id=name, name=name, short=name, status='unavailable',
                                                   error=f'采集异常：{str(e)[:100]}')
        except Exception:
            pass
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

        warn = float(cfg.get('warn_percent', 80))
        crit = float(cfg.get('crit_percent', 95))
        ordered = {}
        for cid in ORDER:
            if cid not in results:
                continue
            r = results[cid]
            r.compute_status(warn, crit)
            if r.status in ('unauthorized', 'unavailable', 'rate_limited') and not r.windows:
                prev = self.last_good.get(cid)
                if prev and time.time() - prev.updated_at < 6 * 3600:
                    cached = copy.deepcopy(prev)
                    cached.stale = True
                    cached.status = 'stale'
                    cached.error = f'{r.error}（显示 {fmt_dt(prev.updated_at, "%H:%M:%S")} 缓存）'
                    ordered[cid] = cached
                    continue
            if r.status in ('ok', 'warn', 'crit') and r.windows:
                self.last_good[cid] = copy.deepcopy(r)
            if r.status not in ('ok',) and r.error:
                log.warning('provider %s status=%s stale=%s error=%s', cid, r.status, r.stale, r.error[:180])
            ordered[cid] = r

        self.last_refresh_finished = time.time()
        return ordered

    def check_alerts(self, results: dict, cfg: dict) -> list:
        events = []
        if not cfg.get('notify_enabled', True):
            return events
        warn = float(cfg.get('warn_percent', 80))
        crit = float(cfg.get('crit_percent', 95))
        for cid, r in results.items():
            if r.stale:
                continue
            for w in r.windows:
                if w.used_percent is None or w.unlimited or w.metric == 'money':
                    continue
                level = 2 if w.used_percent >= crit else (1 if w.used_percent >= warn else 0)
                reset_mark = int(w.resets_at or 0)
                k = (cid, w.key)
                prev = self.alert_levels.get(k)
                if prev is None:
                    self.alert_levels[k] = (level, reset_mark)
                    continue
                p_level, p_reset = prev
                if reset_mark != p_reset or level < p_level:
                    p_level = level
                if level > p_level:
                    if level == 2:
                        events.append((f'{r.name} 额度告急',
                                       f'{w.label} 已用 {w.used_percent:.1f}%（剩余不足 {100 - w.used_percent:.1f}%）'))
                    else:
                        events.append((f'{r.name} 额度预警',
                                       f'{w.label} 已用 {w.used_percent:.1f}%，已超过预警线 {warn:.0f}%'))
                self.alert_levels[k] = (level, reset_mark)
        return events
