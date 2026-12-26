import json
import logging
from logging.handlers import RotatingFileHandler
import os
import queue
import sys
import threading
import time
import tkinter as tk

import win32api
import win32event

from . import APP_TITLE, __version__
from .config import load_config, save_config, is_autostart, set_autostart, LOG_PATH, ensure_dirs
from .collector import Collector
from . import creds
from .litemonitor_bridge import LiteMonitorBridge, open_running_panel
from .ui import DetailPanel, SettingsDialog, ToastManager


def setup_logging():
    ensure_dirs()
    logger = logging.getLogger('llm_meter')
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s')
    try:
        fh = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding='utf-8')
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass
    if sys.stderr is not None and not getattr(sys, 'frozen', False):
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    return logger


class App:
    def __init__(self, open_panel=False, open_settings=False):
        self.log = setup_logging()
        self.cfg = load_config()
        self.events = queue.Queue()
        self.collector = Collector()
        self.results = {}
        self.refreshing = False
        self.last_update = 0.0
        self._refresh_job = None
        self._quit = False
        self.settings_win = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_TITLE)

        self.bridge = LiteMonitorBridge(self.cfg, self._enqueue_ui)
        self.panel = DetailPanel(self.root, self)
        self.toasts = ToastManager(self.root, self.show_panel)

        self.root.after(40, self._poll_events)
        self.refresh_now()
        if open_panel:
            self.root.after(800, self.show_panel)
        if open_settings:
            self.root.after(800, self.open_settings)

    def _enqueue_ui(self, kind, arg=None):
        self.events.put((kind, arg))

    def _poll_events(self):
        if self._quit:
            return
        try:
            while True:
                kind, arg = self.events.get_nowait()
                self._handle_event(kind, arg)
        except queue.Empty:
            pass
        self.root.after(40, self._poll_events)

    def _handle_event(self, kind, arg):
        if kind == 'show_panel':
            self.panel.show()
        elif kind == 'show_settings':
            self.open_settings()
        elif kind == 'refresh_done':
            results, error_text = arg
            self.refreshing = False
            self.last_update = time.time()
            if results is not None:
                self.results = results
            self.bridge.update(self.results, self.cfg)
            self.panel.on_results(self.results, self.cfg, False, self.last_update)
            if results is not None:
                for title, msg in self.collector.check_alerts(results, self.cfg):
                    self.toasts.push(title, msg)
            has_err = bool(results) and any(
                r.status in ('unavailable', 'unauthorized') and not r.stale for r in results.values()
            )
            self._schedule_next(45 if has_err else None)

    def _schedule_next(self, override_seconds=None):
        if self._refresh_job:
            try:
                self.root.after_cancel(self._refresh_job)
            except Exception:
                pass
        secs = override_seconds or max(30, int(self.cfg.get('refresh_seconds', 120)))
        self._refresh_job = self.root.after(secs * 1000, self.refresh_now)

    def refresh_now(self):
        if self.refreshing or self._quit:
            return
        self.refreshing = True
        self.panel.on_results(self.results, self.cfg, True, self.last_update)
        cfg_snapshot = dict(self.cfg)

        def worker():
            try:
                res = self.collector.refresh(cfg_snapshot)
                self.events.put(('refresh_done', (res, None)))
            except Exception as e:
                self.log.exception('refresh failed')
                self.events.put(('refresh_done', (None, str(e))))

        threading.Thread(target=worker, daemon=True, name='quota-refresh').start()

    def show_panel(self):
        self.panel.show()

    def toggle_mode(self):
        self.cfg['taskbar_show_mode'] = 'remaining' if self.cfg.get('taskbar_show_mode') == 'used' else 'used'
        save_config(self.cfg)
        self.bridge.update(self.results, self.cfg)
        self.panel.refresh_view(self.results, self.cfg, self.refreshing, self.last_update)

    def open_settings(self):
        if self.settings_win is not None:
            try:
                if self.settings_win.win.winfo_exists():
                    self.settings_win.win.lift()
                    self.settings_win.win.focus_force()
                    return
            except Exception:
                pass
        self.settings_win = SettingsDialog(self.root, self)

    def apply_settings(self, new_cfg):
        self.cfg = new_cfg
        save_config(self.cfg)
        try:
            set_autostart(bool(self.cfg.get('autostart')))
        except Exception as e:
            self.log.warning('autostart failed: %s', e)
        self.bridge.update(self.results, self.cfg)
        self.panel.refresh_view(self.results, self.cfg, self.refreshing, self.last_update)
        creds.clear_cache()
        self.refresh_now()

    def rescan_credentials(self):
        creds.clear_cache()
        if self.settings_win is not None:
            try:
                if self.settings_win.win.winfo_exists() and hasattr(self.settings_win, '_acc_scan_status'):
                    self.settings_win._acc_scan_status.set('已清除缓存并重新扫描本机凭证，正在触发额度查询…')
            except Exception:
                pass
        self.refresh_now()

    def get_taskbar_window_rect(self):
        return self.bridge.taskbar_rect()

    def get_taskbar_note(self):
        return '由 LiteMonitor 原生任务栏插件显示 6 个平台；后台数据接口仅监听 127.0.0.1:17863。再次运行 LLMQuotaMeter.exe 可打开详情。'

    def get_taskbar_top(self):
        rect = self.bridge.taskbar_rect()
        return rect[1] if rect else self.root.winfo_screenheight() - 48

    def run(self):
        self.log.info('%s v%s starting in LiteMonitor plugin mode (pid=%d)', APP_TITLE, __version__, os.getpid())
        self.root.mainloop()

    def quit(self):
        if self._quit:
            return
        self._quit = True
        if self._refresh_job:
            try:
                self.root.after_cancel(self._refresh_job)
            except Exception:
                pass
        try:
            self.bridge.destroy()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--panel', action='store_true', help='启动后打开详情面板')
    parser.add_argument('--settings', action='store_true', help='启动后打开设置窗口')
    parser.add_argument('--probe', action='store_true', help='仅运行一次额度探测并输出结果')
    parser.add_argument('--no-single-instance', action='store_true')
    args = parser.parse_args()

    if args.probe:
        logging.basicConfig(level=logging.INFO)
        from .config import DATA_DIR
        c = Collector()
        cfg = load_config()
        res = c.refresh(cfg)
        summary = {
            cid: {
                'status': r.status, 'source': r.source, 'error': r.error,
                'windows': [{'key': w.key, 'used_percent': w.used_percent, 'remaining': w.remaining} for w in r.windows],
            } for cid, r in res.items()
        }
        with open(os.path.join(DATA_DIR, 'probe_last.json'), 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        if sys.stdout is not None:
            for cid, d in summary.items():
                print(cid, d['status'], d['source'], d['error'])
        return

    if not args.no_single_instance:
        _ = win32event.CreateMutex(None, False, 'Local\\LLMQuotaMeter_SingleInstance_Mutex')
        if win32api.GetLastError() == 183:
            try:
                open_running_panel(settings=args.settings)
            except Exception:
                pass
            return

    app = App(open_panel=args.panel, open_settings=args.settings)
    app.run()
