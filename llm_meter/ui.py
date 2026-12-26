import copy
import logging
import os
import time
import webbrowser
import tkinter as tk

import win32gui
import win32con

from . import APP_TITLE, __version__
from .config import get_secret, set_secret, DATA_DIR
from .models import STATUS_LABELS
from .parse_util import fmt_dt, fmt_reset_short

log = logging.getLogger('llm_meter.ui')

BG = '#16181d'
CARD = '#21242b'
CARD_ALT = '#282c35'
BORDER = '#323742'
FG = '#e8eaed'
MUTED = '#9aa0aa'
ACCENT = '#4c8dff'
OK = '#3fb950'
WARN = '#d29922'
CRIT = '#f85149'
TRACK = '#363b46'
BTN = '#2e333e'
BTN_HOV = '#3c4352'

FONT = 'Microsoft YaHei UI'


def _status_color(status):
    return {
        'ok': OK, 'warn': WARN, 'crit': CRIT,
        'unauthorized': CRIT, 'rate_limited': WARN,
        'unavailable': WARN, 'stale': WARN, 'not_configured': MUTED,
    }.get(status, MUTED)


def _window_color(w, warn_pct, crit_pct):
    if w.unlimited or w.used_percent is None:
        return ACCENT
    if w.used_percent >= crit_pct:
        return CRIT
    if w.used_percent >= warn_pct:
        return WARN
    return OK


def make_toolwindow(win, no_activate=False):
    try:
        win.update_idletasks()
        hwnd = win.winfo_id()
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        style = (style & ~win32con.WS_EX_APPWINDOW) | win32con.WS_EX_TOOLWINDOW
        if no_activate:
            style |= win32con.WS_EX_NOACTIVATE
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, style)
        win32gui.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                              win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOZORDER |
                              win32con.SWP_NOACTIVATE | win32con.SWP_FRAMECHANGED)
    except Exception:
        pass


def make_button(parent, text, command, bg=BTN, fg=FG, width=None, font_size=9, pady=4):
    b = tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                  activebackground=BTN_HOV, activeforeground=fg,
                  relief='flat', bd=0, highlightthickness=0, cursor='hand2',
                  font=(FONT, font_size), padx=10, pady=pady)
    if width:
        b.config(width=width)
    return b


def dark_entry(parent, var, width=28, show=None):
    return tk.Entry(parent, textvariable=var, width=width, show=show, bg=CARD_ALT, fg=FG,
                    insertbackground=FG, relief='flat', highlightthickness=1,
                    highlightbackground=BORDER, highlightcolor=ACCENT, font=(FONT, 9))


class DetailPanel:
    def __init__(self, root, app):
        self.root = root
        self.app = app
        self.win = tk.Toplevel(root)
        self.win.title(APP_TITLE)
        self.win.configure(bg=BG)
        self.win.protocol('WM_DELETE_WINDOW', self.hide)
        self.win.bind('<Escape>', lambda e: self.hide())
        self.win.minsize(860, 560)
        self.win.resizable(False, False)
        self._visible = False
        self._last_sig = None
        self._build_shell()
        self.win.withdraw()

    def _build_shell(self):
        header = tk.Frame(self.win, bg=BG)
        header.pack(fill='x', padx=18, pady=(14, 8))

        title_box = tk.Frame(header, bg=BG)
        title_box.pack(side='left')
        tk.Label(title_box, text=APP_TITLE, bg=BG, fg=FG, font=(FONT, 15, 'bold')).pack(anchor='w')
        self.sub_var = tk.StringVar(value='正在读取数据…')
        tk.Label(title_box, textvariable=self.sub_var, bg=BG, fg=MUTED, font=(FONT, 8)).pack(anchor='w', pady=(2, 0))

        btns = tk.Frame(header, bg=BG)
        btns.pack(side='right', anchor='center')
        self.btn_refresh = make_button(btns, '立即刷新', self.app.refresh_now, pady=5)
        self.btn_refresh.pack(side='left', padx=3)
        self.mode_var = tk.StringVar(value='')
        self.btn_mode = make_button(btns, '显示：已用%', self.app.toggle_mode, pady=5)
        self.btn_mode.pack(side='left', padx=3)
        make_button(btns, '设置', self.app.open_settings, pady=5).pack(side='left', padx=3)
        make_button(btns, '关闭', self.hide, pady=5).pack(side='left', padx=3)
        make_button(btns, '退出后台监控', self.app.quit, pady=5).pack(side='left', padx=3)

        self.body = tk.Frame(self.win, bg=BG)
        self.body.pack(fill='both', expand=True, padx=18, pady=(2, 10))

        footer = tk.Frame(self.win, bg=BG)
        footer.pack(fill='x', padx=18, pady=(0, 10))
        tk.Label(footer, text='绿=充足   黄=预警   红=告急   ·   额度百分比为“已使用”占比   ·   数据仅存本机',
                 bg=BG, fg=MUTED, font=(FONT, 8)).pack(side='left')

    def is_visible(self):
        return self._visible

    def show(self):
        self.refresh_view(self.app.results, self.app.cfg, self.app.refreshing, self.app.last_update)
        self.win.attributes('-topmost', True)
        self.win.deiconify()
        self._position()
        self.win.lift()
        self.win.focus_force()
        make_toolwindow(self.win)
        self._visible = True
        self.win.after(120, lambda: self.win.lift() if self._visible else None)

    def hide(self):
        try:
            self.win.attributes('-topmost', False)
        except Exception:
            pass
        self.win.withdraw()
        self._visible = False

    def toggle(self):
        if self._visible:
            self.hide()
        else:
            self.show()

    def _position(self):
        try:
            if not self._visible and self.win.state() == 'withdrawn':
                return
            self.win.update_idletasks()
            self.win.update_idletasks()
            frame_hwnd = int(self.win.frame(), 16)
            l, t, r, b = win32gui.GetWindowRect(frame_hwnd)
            tw, th = r - l, b - t
            sw = self.win.winfo_screenwidth()
            taskbar_top = self.app.get_taskbar_top()
            tb = self.app.get_taskbar_window_rect()
            x = max(12, min((int(tb[0] - tw * 0.55) if tb else (sw - tw) // 2), sw - tw - 12))
            y = max(8, taskbar_top - th - 8)
            # Move-only SetWindowPos on outer frame: never resizes inner Tk widgets
            win32gui.SetWindowPos(frame_hwnd, 0, int(x), int(y), 0, 0,
                                  win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        except Exception:
            pass

    def on_results(self, results, cfg, refreshing=False, last_update=0):
        if not self._visible:
            return
        self.refresh_view(results, cfg, refreshing, last_update)

    def refresh_view(self, results=None, cfg=None, refreshing=False, last_update=0):
        results = results if results is not None else self.app.results
        cfg = cfg or self.app.cfg
        self.btn_mode.config(text='显示：剩余%' if cfg.get('taskbar_show_mode') == 'remaining' else '显示：已用%')
        if refreshing:
            self.sub_var.set('正在后台刷新各平台额度…')
        elif last_update:
            self.sub_var.set(f'上次刷新 {time.strftime("%H:%M:%S", time.localtime(last_update))} · 下次自动刷新间隔 {cfg.get("refresh_seconds", 120)} 秒')
        else:
            self.sub_var.set('正在首次采集…')

        sig = (last_update, bool(refreshing), cfg.get('taskbar_show_mode'),
               tuple((cid, r.status, round(r.updated_at, 1)) for cid, r in results.items()))
        if sig == self._last_sig and self.body.winfo_children():
            return
        self._last_sig = sig

        for w in self.body.winfo_children():
            w.destroy()

        warn_pct = float(cfg.get('warn_percent', 80))
        crit_pct = float(cfg.get('crit_percent', 95))
        order = ['kimi_code', 'kimi_work', 'glm', 'deepseek', 'minimax', 'minimax_api', 'workbuddy']
        items = [results[k] for k in order if k in results]
        for extra_k, extra_r in results.items():
            if extra_k not in order:
                items.append(extra_r)

        cols = 2
        for idx, r in enumerate(items):
            card = tk.Frame(self.body, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
            card.grid(row=idx // cols, column=idx % cols, sticky='nsew', padx=6, pady=5)
            self.body.grid_columnconfigure(idx % cols, weight=1, uniform='cards')
            self.body.grid_rowconfigure(idx // cols, weight=1)
            self._fill_card(card, r, warn_pct, crit_pct)

    def _fill_card(self, card, r, warn_pct, crit_pct):
        top = tk.Frame(card, bg=CARD)
        top.pack(fill='x', padx=12, pady=(10, 2))
        tk.Label(top, text=r.name, bg=CARD, fg=FG, font=(FONT, 11, 'bold')).pack(side='left')
        if r.plan:
            tk.Label(top, text=r.plan, bg=CARD, fg=ACCENT, font=(FONT, 8)).pack(side='left', padx=(8, 0))

        st_col = _status_color(r.status)
        st_txt = STATUS_LABELS.get(r.status, r.status)
        pill_bg = st_col if r.status != 'not_configured' else CARD_ALT
        pill_fg = '#ffffff' if r.status in ('ok', 'warn', 'crit', 'unauthorized') else st_col
        tk.Label(top, text=f' {st_txt} ', bg=pill_bg, fg=pill_fg, font=(FONT, 8, 'bold')).pack(side='right')

        sub = tk.Frame(card, bg=CARD)
        sub.pack(fill='x', padx=12, pady=(0, 4))
        src_txt = f'来源：{r.source}' if r.source else '来源：—'
        if r.updated_at:
            src_txt += f' · {time.strftime("%H:%M:%S", time.localtime(r.updated_at))}'
        tk.Label(sub, text=src_txt, bg=CARD, fg=MUTED, font=(FONT, 8)).pack(side='left')
        if r.dashboard_url:
            make_button(sub, '控制台 ↗', lambda u=r.dashboard_url: webbrowser.open(u), bg=CARD, fg=ACCENT, font_size=8, pady=0).pack(side='right')

        for w in r.windows:
            row = tk.Frame(card, bg=CARD)
            row.pack(fill='x', padx=12, pady=(2, 0))
            lbl = tk.Label(row, text=w.label, bg=CARD, fg=FG, font=(FONT, 9))
            lbl.pack(side='left')
            if w.unlimited:
                right_txt = '不限量'
            elif w.used_percent is not None:
                right_txt = f'已用 {w.used_percent:.1f}%（剩 {max(0.0, 100 - w.used_percent):.1f}%）'
            elif w.remaining is not None:
                if w.metric == 'money':
                    sym = '¥' if w.currency != 'USD' else '$'
                    right_txt = f'可用 {sym}{w.remaining:,.2f}'
                else:
                    right_txt = f'剩余 {w.remaining:,.2f}' if w.remaining != int(w.remaining) else f'剩余 {w.remaining:,.0f}'
                    if w.currency == 'CREDITS':
                        right_txt += ' Credits'
            else:
                right_txt = '—'
            tk.Label(row, text=right_txt, bg=CARD, fg=_window_color(w, warn_pct, crit_pct), font=(FONT, 8, 'bold')).pack(side='right')

            if w.metric != 'money':
                track = tk.Frame(card, bg=TRACK, height=6)
                track.pack(fill='x', padx=12, pady=(2, 0))
                track.pack_propagate(False)
                frac = w.bar_fraction('used')
                if frac > 0 or w.used_percent == 0:
                    fill = tk.Frame(track, bg=_window_color(w, warn_pct, crit_pct))
                    fill.place(relx=0, rely=0, relwidth=max(frac, 0.004), relheight=1.0)

            info_txt = ''
            if w.detail:
                info_txt = w.detail
            reset_s = fmt_reset_short(w.resets_at)
            if reset_s:
                info_txt = (info_txt + '  ·  ' if info_txt else '') + reset_s
            elif w.resets_at:
                info_txt = (info_txt + '  ·  ' if info_txt else '') + f'重置 {fmt_dt(w.resets_at, "%m-%d %H:%M")}'
            if info_txt:
                tk.Label(card, text=info_txt, bg=CARD, fg=MUTED, font=(FONT, 8), anchor='w').pack(fill='x', padx=12, pady=(1, 0))

        for ln in r.lines:
            tk.Label(card, text=ln, bg=CARD, fg='#b8bec8', font=(FONT, 8), anchor='w').pack(fill='x', padx=12, pady=(2, 0))

        if r.error and (r.stale or r.status not in ('ok', 'warn', 'crit')):
            tk.Label(card, text=r.error, bg=CARD, fg=CRIT if r.status != 'not_configured' else MUTED,
                     font=(FONT, 8), wraplength=400, justify='left', anchor='w').pack(fill='x', padx=12, pady=(4, 2))

        if r.status == 'not_configured':
            make_button(card, '去设置配置凭证', self.app.open_settings, font_size=8, pady=2).pack(anchor='w', padx=12, pady=(4, 6))
        else:
            tk.Frame(card, bg=CARD, height=4).pack()


class HoverTip:
    def __init__(self, root):
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.title('')
        self.win.configure(bg='#1b1e25', highlightthickness=1, highlightbackground=BORDER)
        self.win.attributes('-topmost', True)
        self.win.withdraw()
        self.body = tk.Frame(self.win, bg='#1b1e25')
        self.body.pack(padx=12, pady=8)
        make_toolwindow(self.win, no_activate=True)
        self._shown_at = 0.0

    def show(self, results, cfg):
        for w in self.body.winfo_children():
            w.destroy()
        tk.Label(self.body, text='AI 额度速览（左键打开详情面板）', bg='#1b1e25', fg=FG, font=(FONT, 9, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 5))
        warn_pct = float(cfg.get('warn_percent', 80))
        crit_pct = float(cfg.get('crit_percent', 95))
        row_i = 1
        for cid in ('kimi_code', 'kimi_work', 'glm', 'deepseek', 'minimax', 'workbuddy'):
            r = results.get(cid)
            if not r:
                continue
            tk.Label(self.body, text=r.name, bg='#1b1e25', fg=FG, font=(FONT, 8, 'bold')).grid(row=row_i, column=0, sticky='w', padx=(0, 10), pady=1)
            parts = []
            for w in r.windows[:3]:
                if w.unlimited:
                    parts.append(f'{w.label} ∞')
                elif w.used_percent is not None:
                    parts.append(f'{w.label} {w.used_percent:.0f}%')
                elif w.remaining is not None:
                    parts.append(f'{w.compact_value()}')
            txt = '  ·  '.join(parts) if parts else STATUS_LABELS.get(r.status, r.status)
            tk.Label(self.body, text=txt, bg='#1b1e25', fg=_status_color(r.status) if r.status != 'ok' else '#cfd4dc',
                     font=(FONT, 8)).grid(row=row_i, column=1, sticky='w', pady=1)
            row_i += 1

        self.win.update_idletasks()
        import win32api
        mx, my = win32api.GetCursorPos()
        ww, wh = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        x = max(8, min(mx - ww // 2, sw - ww - 8))
        y = max(8, min(my - wh - 18, sh - wh - 56))
        self.win.geometry(f'+{x}+{y}')
        self.win.deiconify()
        self._shown_at = time.time()

    def hide(self):
        self.win.withdraw()


class SettingsDialog:
    WINDOW_OPTIONS = [
        ('auto', '自动（最紧张的额度项）'),
        ('session', '5小时窗口'),
        ('weekly', '周窗口'),
        ('monthly', '月度共享池'),
        ('work', 'Work 额度'),
        ('credits', 'Credits / 资源包'),
        ('balance', '账户余额'),
    ]

    def __init__(self, root, app):
        self.root = root
        self.app = app
        self.cfg = copy.deepcopy(app.cfg)
        self.win = tk.Toplevel(root)
        self.win.title(f'{APP_TITLE} - 设置')
        self.win.configure(bg=BG)
        self.win.minsize(780, 600)
        self.win.protocol('WM_DELETE_WINDOW', self.close)
        self.win.bind('<Escape>', lambda e: self.close())
        self.vars = {}
        self.secret_entries = {}
        self._build()
        self.win.update_idletasks()
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        ww, wh = 860, 660
        self.win.geometry(f'{ww}x{wh}+{(sw - ww) // 2}+{max(20, (sh - wh) // 2 - 20)}')
        self.win.lift()
        self.win.focus_force()

    def _var(self, key, default=None):
        if key not in self.vars:
            v = self.cfg.get(key, default)
            if isinstance(v, bool):
                self.vars[key] = tk.BooleanVar(value=v)
            elif isinstance(v, (int, float)):
                self.vars[key] = tk.DoubleVar(value=v)
            else:
                self.vars[key] = tk.StringVar(value=str(v))
        return self.vars[key]

    def _build(self):
        main = tk.Frame(self.win, bg=BG)
        main.pack(fill='both', expand=True)

        self.sidebar = tk.Frame(main, bg='#1b1d23', width=136)
        self.sidebar.pack(side='left', fill='y')
        self.sidebar.pack_propagate(False)

        self.content = tk.Frame(main, bg=BG)
        self.content.pack(side='left', fill='both', expand=True)

        self.pages = {}
        self.page_btns = {}
        for key, title in (('taskbar', '任务栏'), ('accounts', '账号与凭证'),
                           ('general', '告警与通用'), ('diag', '诊断信息')):
            b = tk.Button(self.sidebar, text=title, command=lambda k=key: self.show_page(k),
                          bg='#1b1d23', fg=FG, activebackground=CARD_ALT, activeforeground=ACCENT,
                          relief='flat', bd=0, anchor='w', padx=18, pady=12, font=(FONT, 10))
            b.pack(fill='x')
            self.page_btns[key] = b

        tk.Label(self.sidebar, text=f'v{__version__}', bg='#1b1d23', fg=MUTED, font=(FONT, 8)).pack(side='bottom', pady=12)

        self.pages['taskbar'] = self._page_taskbar(self.content)
        self.pages['accounts'] = self._page_accounts(self.content)
        self.pages['general'] = self._page_general(self.content)
        self.pages['diag'] = self._page_diag(self.content)

        bottom = tk.Frame(self.win, bg=BG)
        bottom.pack(fill='x', padx=16, pady=(0, 12))
        make_button(bottom, '取消', self.close, font_size=10, pady=6).pack(side='right', padx=4)
        make_button(bottom, '保存并应用', self.save, bg=ACCENT, fg='#ffffff', font_size=10, pady=6).pack(side='right', padx=4)

        self.show_page('taskbar')

    def show_page(self, key):
        for k, frame in self.pages.items():
            if k == key:
                frame.pack(fill='both', expand=True, padx=18, pady=14)
                self.page_btns[k].config(bg=CARD_ALT, fg=ACCENT)
            else:
                frame.pack_forget()
                self.page_btns[k].config(bg='#1b1d23', fg=FG)
        if key == 'diag':
            self._refresh_diag()

    def _check(self, parent, text, var):
        c = tk.Checkbutton(parent, text=text, variable=var, bg=BG, fg=FG, selectcolor=CARD_ALT,
                           activebackground=BG, activeforeground=FG, highlightthickness=0,
                           font=(FONT, 9), anchor='w')
        return c

    def _page_taskbar(self, parent):
        p = tk.Frame(parent, bg=BG)
        tk.Label(p, text='由 LiteMonitor 原生插件嵌入任务栏，与 CPU、温度等监控项使用同一显示区域',
                 bg=BG, fg=FG, font=(FONT, 9, 'bold'), anchor='w').pack(fill='x', pady=(0, 4))
        tk.Label(p, text='本程序只在后台采集数据，不创建悬浮条或托盘额度图标。显示顺序、单项隐藏、字号与布局可在 LiteMonitor 设置中调整。',
                 bg=BG, fg=MUTED, font=(FONT, 8), wraplength=640, justify='left').pack(fill='x', pady=(0, 10))

        row1 = tk.Frame(p, bg=BG)
        row1.pack(fill='x', pady=4)
        tk.Label(row1, text='任务栏数值口径：', bg=BG, fg=FG, font=(FONT, 9)).pack(side='left')
        tk.Radiobutton(row1, text='已用百分比（余额类显示金额）', variable=self._var('taskbar_show_mode'), value='used',
                       bg=BG, fg=FG, selectcolor=CARD_ALT, activebackground=BG, font=(FONT, 9)).pack(side='left', padx=(4, 10))
        tk.Radiobutton(row1, text='剩余百分比', variable=self._var('taskbar_show_mode'), value='remaining',
                       bg=BG, fg=FG, selectcolor=CARD_ALT, activebackground=BG, font=(FONT, 9)).pack(side='left')

        tk.Frame(p, bg=BORDER, height=1).pack(fill='x', pady=10)
        hdr = tk.Frame(p, bg=BG)
        hdr.pack(fill='x')
        tk.Label(hdr, text='平台', width=22, anchor='w', bg=BG, fg=MUTED, font=(FONT, 8)).pack(side='left')
        tk.Label(hdr, text='任务栏取哪个额度窗口', width=26, anchor='w', bg=BG, fg=MUTED, font=(FONT, 8)).pack(side='left')

        names = {'kimi_code': 'Kimi Code', 'kimi_work': 'Kimi Work', 'glm': 'GLM',
                 'deepseek': 'DeepSeek', 'minimax': 'MiniMax', 'workbuddy': 'WorkBuddy'}
        self.item_rows = []
        for it in self.cfg.get('taskbar_items', []):
            if it['id'] not in names:
                continue
            fr = tk.Frame(p, bg=BG)
            fr.pack(fill='x', pady=4)
            tk.Label(fr, text=names[it['id']], width=22, anchor='w', bg=BG, fg=FG, font=(FONT, 9)).pack(side='left')

            cur_key = it.get('window', 'auto')
            cur_label = next((lab for k, lab in self.WINDOW_OPTIONS if k == cur_key), self.WINDOW_OPTIONS[0][1])
            win_var = tk.StringVar(value=cur_label)
            menu = tk.OptionMenu(fr, win_var, *[lab for _, lab in self.WINDOW_OPTIONS])
            menu.config(bg=CARD_ALT, fg=FG, activebackground=BTN_HOV, relief='flat', highlightthickness=0, font=(FONT, 8), width=22)
            menu['menu'].config(bg=CARD_ALT, fg=FG, font=(FONT, 8))
            menu.pack(side='left')
            self.item_rows.append({'id': it['id'], 'enabled': it.get('enabled', True), 'label': it.get('label') or it['id'], 'window': win_var})

        tk.Label(p, text='再次运行 LLMQuotaMeter.exe 可打开完整详情与退出入口。显示名称、顺序与单项隐藏请在 LiteMonitor 的“监控项显示”中调整。',
                 bg=BG, fg=MUTED, font=(FONT, 8), wraplength=640, justify='left').pack(anchor='w', pady=(12, 0))
        return p

    def _scroll_frame(self, parent):
        outer = tk.Frame(parent, bg=BG)
        outer.pack(fill='both', expand=True)
        cv = tk.Canvas(outer, bg=BG, highlightthickness=0)
        sb = tk.Scrollbar(outer, orient='vertical', command=cv.yview,
                          bg='#2b303b', troughcolor=BG, activebackground='#3c4352',
                          relief='flat', highlightthickness=0, bd=0, width=10)
        inner = tk.Frame(cv, bg=BG)
        inner.bind('<Configure>', lambda e: cv.configure(scrollregion=cv.bbox('all')))
        win_id = cv.create_window((0, 0), window=inner, anchor='nw', width=680)
        cv.bind('<Configure>', lambda e: cv.itemconfigure(win_id, width=max(400, e.width)))
        cv.configure(yscrollcommand=sb.set)
        cv.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')

        def on_wheel(e):
            cv.yview_scroll(int(-1 * (e.delta / 120)), 'units')
        cv.bind('<Enter>', lambda e: cv.bind_all('<MouseWheel>', on_wheel))
        cv.bind('<Leave>', lambda e: cv.unbind_all('<MouseWheel>'))
        return inner

    def _secret_row(self, parent, skey, title, hint, extra_builder=None):
        box = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        box.pack(fill='x', pady=5)
        tk.Label(box, text=title, bg=CARD, fg=FG, font=(FONT, 9, 'bold')).pack(anchor='w', padx=10, pady=(6, 0))
        tk.Label(box, text=hint, bg=CARD, fg=MUTED, font=(FONT, 8), anchor='w', justify='left').pack(fill='x', padx=10)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill='x', padx=10, pady=(4, 6))
        var = tk.StringVar(value=get_secret(self.cfg, skey))
        ent = dark_entry(row, var, width=48, show='•')
        ent.pack(side='left')

        def toggle(ent=ent):
            cur = ent.cget('show')
            ent.config(show='' if cur else '•')
        make_button(row, '显示/隐藏', toggle, font_size=8, pady=2).pack(side='left', padx=6)
        self.secret_entries[skey] = var
        if extra_builder:
            extra_builder(box)
        return box

    def _page_accounts(self, parent):
        p = tk.Frame(parent, bg=BG)
        top = tk.Frame(p, bg=BG)
        top.pack(fill='x', pady=(0, 6))
        make_button(top, '重新扫描本机凭证', self.app.rescan_credentials, font_size=9).pack(side='left')
        self._acc_scan_status = tk.StringVar(value='自动读取本机登录态（Kimi Code / Kimi 桌面版 / MiniMax / 代码助手），无需手动填 Key。')
        tk.Label(top, textvariable=self._acc_scan_status, bg=BG, fg=MUTED, font=(FONT, 8), wraplength=430, justify='left').pack(side='left', padx=10)

        inner = self._scroll_frame(p)
        self._check(inner, '自动读取 Token Monitor 中保存的凭证作为补充', self._var('import_token_monitor')).pack(fill='x', pady=2)
        self._check(inner, '扫描本机其他工具配置文件中的 API Key 作为补充', self._var('scan_local_configs')).pack(fill='x', pady=2)
        self._check(inner, '自动使用 MiniMax 本地桌面登录态（无需 API Key）', self._var('minimax_use_local_oauth')).pack(fill='x', pady=2)

        def glm_extra(box):
            r = tk.Frame(box, bg=CARD)
            r.pack(anchor='w', padx=10, pady=(0, 8))
            tk.Label(r, text='站点区域：', bg=CARD, fg=FG, font=(FONT, 8)).pack(side='left')
            tk.Radiobutton(r, text='自动', variable=self._var('glm_region'), value='auto', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Radiobutton(r, text='国内 bigmodel.cn', variable=self._var('glm_region'), value='bigmodel-cn', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Radiobutton(r, text='国际 z.ai', variable=self._var('glm_region'), value='global', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')

        def mm_extra(box):
            r = tk.Frame(box, bg=CARD)
            r.pack(anchor='w', padx=10, pady=(0, 8))
            tk.Label(r, text='Key 类型：', bg=CARD, fg=FG, font=(FONT, 8)).pack(side='left')
            tk.Radiobutton(r, text='Token Plan 套餐', variable=self._var('minimax_api_mode'), value='token-plan', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Radiobutton(r, text='按量现金余额', variable=self._var('minimax_api_mode'), value='api', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Label(r, text='   站点：', bg=CARD, fg=FG, font=(FONT, 8)).pack(side='left')
            tk.Radiobutton(r, text='自动', variable=self._var('minimax_region'), value='auto', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Radiobutton(r, text='国内', variable=self._var('minimax_region'), value='cn', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')
            tk.Radiobutton(r, text='国际', variable=self._var('minimax_region'), value='intl', bg=CARD, fg=FG, selectcolor=CARD_ALT).pack(side='left')

        def wb_extra(box):
            r = tk.Frame(box, bg=CARD)
            r.pack(fill='x', padx=10, pady=(0, 8))
            tk.Label(r, text='User ID：', bg=CARD, fg=MUTED, font=(FONT, 8)).pack(side='left')
            dark_entry(r, self._var('workbuddy_user_id'), width=34).pack(side='left')
            tk.Label(r, text='  企业ID(选填)：', bg=CARD, fg=MUTED, font=(FONT, 8)).pack(side='left')
            dark_entry(r, self._var('workbuddy_enterprise_id'), width=20).pack(side='left')

        self._secret_row(inner, 'kimi_api_key', 'Kimi Code API Key', 'sk-kimi-...（留空时自动用本机 Kimi Code 登录态）。获取：https://www.kimi.com/code/console')
        self._secret_row(inner, 'kimi_web_token', 'Kimi Web Token（用于 Kimi Work）', '浏览器 www.kimi.com 的 kimi-auth Cookie 或 access_token。留空时自动读取 Kimi 桌面版本地登录态。')
        self._secret_row(inner, 'glm_api_key', 'GLM / Z.ai Coding Plan API Key', 'bigmodel.cn 或 z.ai 控制台获取，用于查询 5 小时 / 周 / MCP 额度。', glm_extra)
        self._secret_row(inner, 'deepseek_api_key', 'DeepSeek API Key', 'sk-...（platform.deepseek.com 开放平台按量余额）。DeepSeek 无速率窗口，按余额展示并统计本地消费增量。')
        self._secret_row(inner, 'minimax_api_key', 'MiniMax API Key（可选）', '配置后会额外显示 MiniMax API 卡片；本地 MiniMax Code 登录态仍自动监控。', mm_extra)
        self._secret_row(inner, 'workbuddy_access_token', 'WorkBuddy Access Token（通常留空）', '默认自动使用本机代码助手 / WorkBuddy / Token Monitor 会话，一般无需手动填写。', wb_extra)
        return p

    def _page_general(self, parent):
        p = tk.Frame(parent, bg=BG)
        rows = [
            ('自动刷新间隔（秒，最低 30）', 'refresh_seconds', 30, 3600),
            ('额度预警阈值（已用 %）', 'warn_percent', 50, 99),
            ('额度告急阈值（已用 %）', 'crit_percent', 60, 100),
        ]
        for label, key, lo, hi in rows:
            r = tk.Frame(p, bg=BG)
            r.pack(fill='x', pady=8)
            tk.Label(r, text=label, width=28, anchor='w', bg=BG, fg=FG, font=(FONT, 10)).pack(side='left')
            tk.Spinbox(r, from_=lo, to=hi, textvariable=self._var(key), width=8, bg=CARD_ALT, fg=FG, buttonbackground=CARD_ALT, relief='flat', font=(FONT, 10)).pack(side='left')

        self._check(p, '开机自动启动（当前用户登录计划任务，与 LiteMonitor 同时启动）', self._var('autostart')).pack(anchor='w', pady=8)
        self._check(p, '额度超过阈值时弹出桌面提醒（同一窗口周期内不重复打扰）', self._var('notify_enabled')).pack(anchor='w', pady=8)
        tk.Label(p, text='说明：DeepSeek 按量余额的“今日/本月消费”和 GLM 按量现金消费，是从启用本工具开始按余额变化增量在本机统计的，不涉及读取账单。',
                 bg=BG, fg=MUTED, font=(FONT, 8), wraplength=640, justify='left').pack(anchor='w', pady=(16, 0))
        return p

    def _page_diag(self, parent):
        p = tk.Frame(parent, bg=BG)
        self._diag_text = tk.Text(p, bg=CARD_ALT, fg=FG, relief='flat', font=('Consolas', 9), wrap='word', height=22)
        self._diag_text.pack(fill='both', expand=True, pady=(0, 10))
        r = tk.Frame(p, bg=BG)
        r.pack(fill='x')
        make_button(r, '复制诊断摘要（不含密钥）', self._copy_diag).pack(side='left')
        make_button(r, '打开配置与日志目录', lambda: os.startfile(DATA_DIR)).pack(side='left', padx=8)
        make_button(r, '打开运行日志', lambda: os.startfile(os.path.join(DATA_DIR, 'app.log'))).pack(side='left')
        return p

    def _diag_summary(self):
        lines = [f'{APP_TITLE} v{__version__}', f'任务栏状态: {self.app.get_taskbar_note()}', '']
        for cid, r in self.app.results.items():
            lines.append(f'{r.name}: status={r.status} source={r.source} stale={r.stale} time={time.strftime("%H:%M:%S", time.localtime(r.updated_at))}')
            for w in r.windows:
                lines.append(f'   {w.key}: used%={w.used_percent} rem={w.remaining} limit={w.limit}')
            if r.error:
                lines.append(f'   error: {r.error}')
        return '\n'.join(lines)

    def _refresh_diag(self):
        self._diag_text.config(state='normal')
        self._diag_text.delete('1.0', 'end')
        self._diag_text.insert('1.0', self._diag_summary())
        self._diag_text.config(state='disabled')

    def _copy_diag(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self._diag_summary())

    def save(self):
        cfg = self.cfg
        for k, var in self.vars.items():
            if isinstance(var, tk.BooleanVar):
                cfg[k] = bool(var.get())
            elif isinstance(var, tk.DoubleVar):
                try:
                    cfg[k] = var.get()
                except Exception:
                    pass
        cfg['refresh_seconds'] = max(30, min(3600, int(float(cfg.get('refresh_seconds', 120)))))
        cfg['warn_percent'] = max(1, min(99, float(cfg.get('warn_percent', 80))))
        cfg['crit_percent'] = max(cfg['warn_percent'], min(100, float(cfg.get('crit_percent', 95))))
        cfg['taskbar_columns'] = max(2, min(5, int(float(cfg.get('taskbar_columns', 3)))))
        cfg['taskbar_rows'] = max(1, min(3, int(float(cfg.get('taskbar_rows', 2)))))

        for skey, var in self.secret_entries.items():
            set_secret(cfg, skey, var.get())

        label_map = {lab: k for k, lab in self.WINDOW_OPTIONS}
        new_items = []
        for row in self.item_rows:
            new_items.append({
                'id': row['id'], 'enabled': bool(row['enabled']),
                'label': row['label'],
                'window': label_map.get(row['window'].get(), 'auto'),
            })
        # keep minimax_api item if not already in cfg defaults
        existing_ids = {x['id'] for x in new_items}
        for old in self.cfg.get('taskbar_items', []):
            if old['id'] not in existing_ids:
                new_items.append(old)
        if 'minimax_api' not in {x['id'] for x in new_items}:
            new_items.append({'id': 'minimax_api', 'enabled': False, 'window': 'auto', 'label': 'MM-API'})
        cfg['taskbar_items'] = new_items

        self.app.apply_settings(cfg)
        self.close()

    def close(self):
        try:
            self.win.destroy()
        except Exception:
            pass
        self.app.settings_win = None


class ToastManager:
    def __init__(self, root, on_click):
        self.root = root
        self.on_click = on_click
        self.toasts = []

    def push(self, title, message):
        self.toasts = [t for t in self.toasts if t.winfo_exists()]
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.configure(bg='#1f232b', highlightthickness=1, highlightbackground=WARN)
        win.attributes('-topmost', True)
        tk.Label(win, text=title, bg='#1f232b', fg=WARN, font=(FONT, 10, 'bold'), anchor='w').pack(fill='x', padx=14, pady=(10, 2))
        tk.Label(win, text=message, bg='#1f232b', fg=FG, font=(FONT, 9), wraplength=320, justify='left', anchor='w').pack(fill='x', padx=14, pady=(0, 12))
        make_toolwindow(win, no_activate=True)
        self.toasts.append(win)
        self._reposition_all()

        def clicked(_e=None):
            self._dismiss(win)
            self.on_click()
        for child in [win] + list(win.winfo_children()):
            child.bind('<Button-1>', clicked)
        win.after(7000, lambda: self._dismiss(win))

    def _dismiss(self, win):
        try:
            if win in self.toasts:
                self.toasts.remove(win)
            if win.winfo_exists():
                win.destroy()
        except Exception:
            pass
        self._reposition_all()

    def _reposition_all(self):
        sw = self.root.winfo_screenwidth()
        base_y = self.root.winfo_screenheight() - 48 - 14
        for i, t in enumerate(reversed(self.toasts)):
            try:
                t.update_idletasks()
                h = t.winfo_reqheight()
                w = t.winfo_reqwidth()
                y = base_y - i * (h + 8) - h
                t.geometry(f'+{sw - w - 18}+{y}')
            except Exception:
                pass
