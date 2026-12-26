from dataclasses import dataclass, field
from typing import Optional
import time

STATUS_LABELS = {
    'ok': '正常',
    'warn': '需要关注',
    'crit': '额度告急',
    'unauthorized': '凭证失效',
    'not_configured': '未配置',
    'unavailable': '暂不可用',
    'rate_limited': '查询限流',
    'stale': '缓存数据',
}

TAG_MAP = {
    'session': '5h',
    'weekly': '周',
    'monthly': '月',
    'monthly_total': '月',
    'monthly_non_code': '月',
    'work': '额',
    'mcp': 'MCP',
    'daily': '日',
    'credits': '包',
    'balance': '',
}


def clamp_pct(v: Optional[float]) -> Optional[float]:
    if v is None:
        return None
    return max(0.0, min(100.0, float(v)))


def fmt_compact_amount(v: float) -> str:
    if abs(v) >= 1_000_000:
        return f'{v / 1_000_000:.1f}M'
    if abs(v) >= 10_000:
        return f'{v / 1_000:.1f}k'
    return f'{v:,.0f}'


@dataclass
class QuotaWindow:
    key: str
    label: str
    used_percent: Optional[float] = None
    remaining: Optional[float] = None
    used: Optional[float] = None
    limit: Optional[float] = None
    resets_at: Optional[float] = None
    currency: str = ''
    metric: str = 'percent'
    detail: str = ''
    unlimited: bool = False

    def compact_value(self, mode: str = 'used') -> str:
        if self.unlimited:
            return '∞'
        if self.metric == 'money' or (self.key == 'balance' and self.used_percent is None and self.remaining is not None):
            sym = '¥' if self.currency != 'USD' else '$'
            r = self.remaining or 0.0
            return f'{sym}{r:.0f}' if r >= 100 else f'{sym}{r:.1f}'
        if self.used_percent is not None:
            p = self.used_percent if mode != 'remaining' else max(0.0, 100.0 - self.used_percent)
            if 0.05 <= p < 0.95:
                return '<1%'
            return f'{p:.0f}%'
        if self.remaining is not None:
            return fmt_compact_amount(self.remaining)
        return '—'

    def bar_fraction(self, mode: str = 'used') -> float:
        if self.unlimited:
            return 0.0
        if self.used_percent is not None:
            p = self.used_percent if mode != 'remaining' else max(0.0, 100.0 - self.used_percent)
            return max(0.0, min(1.0, p / 100.0))
        return 0.0

    def tag_text(self) -> str:
        if self.metric == 'money' or self.key == 'balance':
            return ''
        return TAG_MAP.get(self.key, '')


@dataclass
class ProviderResult:
    id: str
    name: str
    short: str
    plan: str = ''
    status: str = 'ok'
    source: str = ''
    windows: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    dashboard_url: str = ''
    error: str = ''
    updated_at: float = field(default_factory=time.time)
    stale: bool = False

    def compute_status(self, warn_pct: float = 80.0, crit_pct: float = 95.0) -> str:
        if self.status in ('not_configured', 'unauthorized', 'unavailable', 'rate_limited'):
            return self.status
        if not self.windows:
            return self.status if self.status != 'ok' else 'unavailable'
        level = 'ok'
        for w in self.windows:
            if w.unlimited or w.used_percent is None:
                continue
            if w.used_percent >= crit_pct:
                level = 'crit'
            elif w.used_percent >= warn_pct and level != 'crit':
                level = 'warn'
        self.status = level
        return level

    def pick_window(self, selector: str = 'auto'):
        if not self.windows:
            return None
        if selector and selector != 'auto':
            for w in self.windows:
                if w.key == selector:
                    return w
            for w in self.windows:
                if selector == 'monthly' and w.key.startswith('monthly'):
                    return w
                if selector == w.key:
                    return w
        candidates = [w for w in self.windows if w.used_percent is not None and not w.unlimited]
        if candidates:
            return max(candidates, key=lambda w: w.used_percent)
        return self.windows[0]
