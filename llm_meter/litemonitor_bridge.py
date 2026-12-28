import json
import logging
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import win32gui

log = logging.getLogger('llm_meter.litemonitor')

HOST = '127.0.0.1'
PORT = 17863
DATA_URL = f'http://{HOST}:{PORT}/quota'

PROVIDERS = ('kimi_code', 'kimi_work', 'glm', 'minimax', 'deepseek', 'workbuddy')


def open_running_panel(settings=False):
    path = '/control/settings' if settings else '/control/show'
    req = urllib.request.Request(f'http://{HOST}:{PORT}{path}', data=b'', method='POST')
    with urllib.request.urlopen(req, timeout=3) as response:
        response.read()


class LiteMonitorBridge:
    def __init__(self, cfg, event_cb):
        self.cfg = cfg
        self.event_cb = event_cb
        self.results = {}
        self._lock = threading.Lock()
        self._payload = self._make_payload()
        self._server = None
        self._thread = None
        self._start_server()

    def _start_server(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.split('?', 1)[0] != '/quota':
                    self.send_error(404)
                    return
                with bridge._lock:
                    body = bridge._payload
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                path = self.path.split('?', 1)[0]
                if path not in ('/control/show', '/control/settings'):
                    self.send_error(404)
                    return
                length = int(self.headers.get('Content-Length', '0') or 0)
                if length:
                    self.rfile.read(length)
                bridge.event_cb('show_settings' if path.endswith('/settings') else 'show_panel')
                self.send_response(204)
                self.end_headers()

            def log_message(self, fmt, *args):
                pass

        self._server = ThreadingHTTPServer((HOST, PORT), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True, name='litemonitor-local-api')
        self._thread.start()
        log.info('LiteMonitor local API listening on %s', DATA_URL)

    def _make_payload(self):
        mode = self.cfg.get('taskbar_show_mode', 'used')
        warn = float(self.cfg.get('warn_percent', 80))
        crit = float(self.cfg.get('crit_percent', 95))
        item_map = {it.get('id'): it for it in self.cfg.get('taskbar_items', [])}
        data = {'updated_at': '', 'provider': 'LLMQuotaMeter'}
        for cid in PROVIDERS:
            item = item_map.get(cid, {'id': cid, 'enabled': True, 'window': 'auto', 'label': cid})
            result = self.results.get(cid)
            value, color = self._display_value(cid, result, item, mode, warn, crit)
            data[cid] = value
            data[f'{cid}_label'] = item.get('label') or cid
            data[f'{cid}_color'] = color
        for cid in ('glm', 'minimax'):
            item = dict(item_map.get(cid, {'id': cid, 'enabled': True, 'label': cid}))
            item['window'] = 'session'
            value, color = self._display_value(cid, self.results.get(cid), item, mode, warn, crit)
            data[f'{cid}_session'] = value
            data[f'{cid}_session_label'] = item.get('label') or cid
            data[f'{cid}_session_color'] = color
        return json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    @staticmethod
    def _display_value(provider_id, result, item, mode, warn, crit):
        if not item.get('enabled', True):
            return '--', '0'
        if result is None:
            return '--', '1'
        if result.status == 'unauthorized':
            return '失效', '2'
        if result.status == 'not_configured':
            return '未配置', '1'
        selector = item.get('window', 'auto')
        window = result.pick_window(selector)
        if window is None:
            return '--', '1'
        if selector and selector != 'auto':
            matched = window.key == selector or (selector == 'monthly' and window.key.startswith('monthly'))
            if not matched:
                return '--', '1'
        if provider_id == 'workbuddy' and window.remaining is not None:
            value = f'{window.remaining:.0f}点'
        elif provider_id == 'deepseek' and window.remaining is not None:
            value = f'{window.remaining:.2f}元'
        elif window.used_percent is not None:
            percent = window.used_percent if mode != 'remaining' else max(0.0, 100.0 - window.used_percent)
            value = f'{percent:.1f}%' if 0 < percent < 1 else f'{percent:.0f}%'
            tag = window.tag_text()
            if tag:
                value = f'{tag} {value}'
        else:
            value = window.compact_value(mode)
        if result.stale:
            value += '·缓存'
        if result.status in ('unavailable', 'rate_limited') and not result.stale:
            color = '1'
        elif provider_id in ('deepseek', 'workbuddy') and window.remaining is not None:
            color = '2' if window.remaining < 30 else ('1' if window.remaining < 100 else '0')
        elif window.used_percent is not None and not window.unlimited:
            color = '2' if window.used_percent >= crit else ('1' if window.used_percent >= warn else '0')
        else:
            color = '0'
        return value, color

    def update(self, results, cfg=None):
        if cfg is not None:
            self.cfg = cfg
        self.results = results or {}
        payload = self._make_payload()
        with self._lock:
            self._payload = payload

    @staticmethod
    def taskbar_rect():
        try:
            hwnd = win32gui.FindWindow('Shell_TrayWnd', None)
            if hwnd:
                return win32gui.GetWindowRect(hwnd)
        except Exception:
            pass
        return None

    def destroy(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
