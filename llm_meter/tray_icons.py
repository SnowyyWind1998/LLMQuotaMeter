import ctypes
import logging
import os
import sys
import winreg
import win32gui
import win32con
import win32api

log = logging.getLogger('llm_meter.tray_icons')

# Isolated Win32 handles with private argtypes (never clobber shared win32 DLL objects)
_u = ctypes.WinDLL('user32', use_last_error=True)
_g = ctypes.WinDLL('gdi32', use_last_error=True)
_k = ctypes.WinDLL('kernel32', use_last_error=True)
_sh = ctypes.WinDLL('shell32', use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)

WS_POPUP = 0x80000000
WM_APP = 0x8000
WM_TRAYICON = WM_APP + 30
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4

TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008

HOST_CLASS = 'LLMQuotaTrayHostWnd'


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [('cbSize', ctypes.c_uint), ('style', ctypes.c_uint), ('lpfnWndProc', WNDPROC),
                ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int), ('hInstance', ctypes.c_void_p),
                ('hIcon', ctypes.c_void_p), ('hCursor', ctypes.c_void_p), ('hbrBackground', ctypes.c_void_p),
                ('lpszMenuName', ctypes.c_wchar_p), ('lpszClassName', ctypes.c_wchar_p), ('hIconSm', ctypes.c_void_p)]


class _RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long), ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', ctypes.c_ulong), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                ('biPlanes', ctypes.c_ushort), ('biBitCount', ctypes.c_ushort), ('biCompression', ctypes.c_ulong),
                ('biSizeImage', ctypes.c_ulong), ('biXPelsPerMeter', ctypes.c_long), ('biYPelsPerMeter', ctypes.c_long),
                ('biClrUsed', ctypes.c_ulong), ('biClrImportant', ctypes.c_ulong)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', _BITMAPINFOHEADER), ('bmiColors', ctypes.c_ulong * 3)]


class _ICONINFO(ctypes.Structure):
    _fields_ = [('fIcon', ctypes.c_int), ('xHotspot', ctypes.c_ulong), ('yHotspot', ctypes.c_ulong),
                ('hbmMask', ctypes.c_void_p), ('hbmColor', ctypes.c_void_p)]


class _NOTIFYICONIDENTIFIER(ctypes.Structure):
    _fields_ = [('cbSize', ctypes.c_ulong), ('hWnd', ctypes.c_void_p), ('uID', ctypes.c_ulong),
                ('guidItem', ctypes.c_byte * 16)]


_u.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
_u.DefWindowProcW.restype = LRESULT
_u.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
_u.RegisterClassExW.restype = ctypes.c_ushort
_u.UnregisterClassW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p]
_u.CreateWindowExW.argtypes = [ctypes.c_ulong, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_ulong,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
_u.CreateWindowExW.restype = ctypes.c_void_p
_u.DestroyWindow.argtypes = [ctypes.c_void_p]
_u.SetTimer.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_void_p]
_u.KillTimer.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
_u.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_u.LoadCursorW.restype = ctypes.c_void_p
_u.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_u.GetMessageW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
_u.TranslateMessage.argtypes = [ctypes.c_void_p]
_u.DispatchMessageW.argtypes = [ctypes.c_void_p]
_u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
_u.FindWindowW.restype = ctypes.c_void_p
_u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
_u.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
_u.CreatePopupMenu.restype = ctypes.c_void_p
_u.AppendMenuW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_wchar_p]
_u.DestroyMenu.argtypes = [ctypes.c_void_p]
_u.TrackPopupMenu.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
_u.RegisterWindowMessageW.argtypes = [ctypes.c_wchar_p]
_u.RegisterWindowMessageW.restype = ctypes.c_uint
_u.DestroyIcon.argtypes = [ctypes.c_void_p]
_u.CreateIconIndirect.argtypes = [ctypes.POINTER(_ICONINFO)]
_u.CreateIconIndirect.restype = ctypes.c_void_p

_g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint]
_g.CreateDIBSection.restype = ctypes.c_void_p
_g.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
_g.CreateBitmap.restype = ctypes.c_void_p
_g.DeleteObject.argtypes = [ctypes.c_void_p]
_k.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
_k.GetModuleHandleW.restype = ctypes.c_void_p

_sh.Shell_NotifyIconGetRect.argtypes = [ctypes.POINTER(_NOTIFYICONIDENTIFIER), ctypes.POINTER(_RECT)]
_sh.Shell_NotifyIconGetRect.restype = ctypes.c_long

from PIL import Image, ImageDraw, ImageFont

PROVIDER_UIDS = {
    'kimi_code': 7101,
    'kimi_work': 7102,
    'glm': 7103,
    'minimax': 7104,
    'deepseek': 7105,
    'workbuddy': 7106,
}
UID_TO_PROVIDER = {v: k for k, v in PROVIDER_UIDS.items()}

COL_OK = (63, 185, 80)
COL_WARN = (225, 165, 35)
COL_CRIT = (240, 81, 73)
COL_INFO = (76, 141, 255)
COL_MUTED = (150, 156, 168)

_font_cache = {}


def _font(size):
    if size not in _font_cache:
        for p in (r'C:\Windows\Fonts\msyhbd.ttc', r'C:\Windows\Fonts\arialbd.ttf'):
            if os.path.exists(p):
                try:
                    _font_cache[size] = ImageFont.truetype(p, size)
                    break
                except Exception:
                    pass
        else:
            _font_cache[size] = ImageFont.load_default()
    return _font_cache[size]


def _pil_to_hicon(img):
    w, h = img.size
    r, g, b, a = img.split()
    bgra = Image.merge('RGBA', (b, g, r, a)).tobytes()
    bi = _BITMAPINFO()
    bi.bmiHeader.biSize = 40
    bi.bmiHeader.biWidth = w
    bi.bmiHeader.biHeight = -h
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0
    bits = ctypes.c_void_p()
    hbm_color = _g.CreateDIBSection(None, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, bgra, len(bgra))
    stride = ((w + 31) // 32) * 4
    hbm_mask = _g.CreateBitmap(w, h, 1, 1, b'\x00' * (stride * h))
    info = _ICONINFO(1, 0, 0, hbm_mask, hbm_color)
    hicon = _u.CreateIconIndirect(ctypes.byref(info))
    _g.DeleteObject(hbm_color)
    _g.DeleteObject(hbm_mask)
    return hicon


def render_provider_icon(r, item_cfg, show_mode, warn_p, crit_p):
    """Render a crisp 32x32 tray icon showing live number + progress bar."""
    img = Image.new('RGBA', (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    status = r.status if r else 'unavailable'
    w = r.pick_window(item_cfg.get('window', 'auto')) if r and r.windows else None
    frac = 0.0
    if r is None or status in ('unavailable', 'rate_limited'):
        txt, col, frac = '--', COL_MUTED, 0.0
    elif status == 'not_configured':
        txt, col, frac = '×', COL_MUTED, 0.0
    elif status == 'unauthorized':
        txt, col, frac = '!', COL_CRIT, 1.0
    elif w is not None:
        val = w.compact_value(show_mode)
        if val == '∞':
            txt, col, frac = '∞', COL_OK, 1.0
        elif val.startswith('¥') or val.startswith('$'):
            # DeepSeek / money balance: show integer amount (up to 3 chars) without symbol
            sym_stripped = val[1:]
            txt = sym_stripped if len(sym_stripped) <= 3 else str(int(float(sym_stripped)))
            txt = txt[:3]
            col = COL_INFO
            frac = 0.45
        elif val.endswith('%'):
            num_s = val[:-1].replace('<', '')
            try:
                fval = float(num_s)
                txt = str(int(round(fval)))
                if '<' in val and int(round(fval)) == 0:
                    txt = '0'
            except Exception:
                txt = num_s[:3]
            col = COL_CRIT if (w.used_percent or 0) >= crit_p else (COL_WARN if (w.used_percent or 0) >= warn_p else COL_OK)
            frac = max(0.03 if (w.used_percent or 0) > 0 else 0.0, min(1.0, (w.used_percent or 0) / 100.0))
        else:
            txt = val[:3]
            col = COL_INFO
            frac = 0.4
    else:
        txt, col, frac = '--', COL_MUTED, 0.0

    if r is not None and r.stale and col != COL_CRIT:
        col = COL_WARN

    border_col = tuple(max(0, c - 10) for c in col)
    d.rounded_rectangle([0, 0, 31, 31], radius=6, fill=(28, 30, 37, 255), outline=border_col + (255,), width=1)

    n_chars = len(txt)
    fsz = 18 if n_chars <= 2 else (14 if n_chars == 3 else 12)
    fnt = _font(fsz)
    tw = d.textlength(txt, font=fnt)
    bbox = fnt.getbbox(txt)
    ty = max(1.0, 12.0 - (bbox[1] + bbox[3]) / 2.0)
    d.text(((32 - tw) / 2, ty), txt, font=fnt, fill=(244, 246, 250, 255))

    # bottom status / progress bar
    bx0, bx1, by0, by1 = 4, 28, 26, 29
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=1, fill=(68, 73, 84, 255))
    fw = int((bx1 - bx0) * frac)
    if fw > 0 or frac > 0:
        d.rounded_rectangle([bx0, by0, bx0 + max(2, fw), by1], radius=1, fill=col + (255,))
    else:
        d.rectangle([bx0 + 9, by0, bx0 + 15, by1], fill=col + (255,))
    return img


def _current_exe_path():
    return os.path.abspath(sys.executable)


def _promote_keys_for_current_exe(uids, set_promoted=True):
    base = r'Control Panel\NotifyIconSettings'
    exe_l = _current_exe_path().lower()
    exe_base = os.path.basename(exe_l)
    uids = set(uids)
    matched = 0
    already_promoted = 0
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base, 0, winreg.KEY_READ) as rtop:
            names = [winreg.EnumKey(rtop, i) for i in range(winreg.QueryInfoKey(rtop)[0])]
    except OSError:
        return 0, 0
    for sub in names:
        full = base + '\\' + sub
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, full, 0, winreg.KEY_READ | (winreg.KEY_SET_VALUE if set_promoted else 0)) as sk:
                ep = str(winreg.QueryValueEx(sk, 'ExecutablePath')[0]).lower()
                uid = int(winreg.QueryValueEx(sk, 'UID')[0])
                if uid not in uids:
                    continue
                if ep != exe_l and not ep.endswith('\\' + exe_base):
                    continue
                matched += 1
                try:
                    val = winreg.QueryValueEx(sk, 'IsPromoted')[0]
                except OSError:
                    val = 0
                if val == 1:
                    already_promoted += 1
                if set_promoted and val != 1:
                    winreg.SetValueEx(sk, 'IsPromoted', 0, winreg.REG_DWORD, 1)
        except OSError:
            pass
    return matched, already_promoted


class TrayQuotaBar:
    """Native per-provider tray icons docked inside Windows notification area."""

    def __init__(self, cfg, event_cb, build_menu_cb, add_window_message_cb=None):
        self.cfg = cfg
        self.event_cb = event_cb
        self.build_menu_cb = build_menu_cb
        self.results = {}
        self.hinstance = _k.GetModuleHandleW(None)
        self.hwnd = None
        self._icons = {}        # uid -> hicon (only for currently NIM_ADDed icons)
        self._tips = {}
        self._closed = False
        self._hover_uid = None
        self._cb = WNDPROC(self._wndproc)
        self._taskbar_created_msg = _u.RegisterWindowMessageW('TaskbarCreated')
        self.placement_note = '在任务栏右下角通知区显示实时额度图标'
        self._register_and_create(add_window_message_cb)

    def _register_and_create(self, add_window_message_cb=None):
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._cb
        wc.hInstance = self.hinstance
        wc.hCursor = _u.LoadCursorW(None, ctypes.c_void_p(32512))
        wc.lpszClassName = HOST_CLASS
        _u.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = _u.CreateWindowExW(0, HOST_CLASS, 'AI Quota Tray Host', 0, 0, 0, 0, 0,
                                      None, None, self.hinstance, None)
        _u.SetTimer(ctypes.c_void_p(self.hwnd), 2001, 150, None)
        if add_window_message_cb:
            add_window_message_cb(self._taskbar_created_msg, lambda: self.event_cb('tray_explorer_restarted'))

    def _items_to_show(self):
        # use enabled items in taskbar_items order (or all core providers default)
        mapping = {it['id']: it for it in self.cfg.get('taskbar_items', [])}
        order = []
        for cid in ('kimi_code', 'kimi_work', 'glm', 'minimax', 'deepseek', 'workbuddy'):
            it = mapping.get(cid)
            if it is None or it.get('enabled', True):
                order.append(it or {'id': cid, 'enabled': True, 'window': 'auto', 'label': cid})
        return order

    def _tip_for(self, r, provider_id):
        names = {'kimi_code': 'Kimi Code', 'kimi_work': 'Kimi Work', 'glm': 'GLM',
                 'minimax': 'MiniMax', 'deepseek': 'DeepSeek', 'workbuddy': 'WorkBuddy'}
        name = r.name if r else names.get(provider_id, provider_id)
        if not r or not r.windows:
            return f'{name} 正在获取…'
        parts = []
        for w in r.windows[:3]:
            if w.unlimited:
                parts.append(f'{w.label} ∞')
            elif w.used_percent is not None:
                parts.append(f'{w.label} {w.used_percent:.0f}%')
            elif w.remaining is not None:
                parts.append(w.compact_value('used'))
        return f"{name}：{' · '.join(parts)}（左键详情/右键菜单）"[:125]

    def update(self, results, cfg=None):
        if cfg is not None:
            self.cfg = cfg
        self.results = results or {}
        items = self._items_to_show()
        warn_p = float(self.cfg.get('warn_percent', 80))
        crit_p = float(self.cfg.get('crit_percent', 95))
        show_mode = self.cfg.get('taskbar_show_mode', 'used')

        desired = {}
        for it in items:
            uid = PROVIDER_UIDS.get(it['id'])
            if not uid:
                continue
            pil = render_provider_icon(self.results.get(it['id']), it, show_mode, warn_p, crit_p)
            desired[uid] = (_pil_to_hicon(pil), self._tip_for(self.results.get(it['id']), it['id']))

        # Remove icons no longer desired
        for uid in list(self._icons.keys()):
            if uid not in desired:
                self._del_icon(uid)

        # Update already-present icons in place with NIM_MODIFY (keeps tray position & promotion)
        for uid, (hicon, tip) in desired.items():
            if uid in self._icons:
                old_h = self._icons[uid]
                try:
                    win32gui.Shell_NotifyIcon(NIM_MODIFY, (self.hwnd, uid, NIF_MESSAGE | NIF_ICON | NIF_TIP,
                                                          WM_TRAYICON, hicon, tip))
                except Exception as e:
                    log.warning('NIM_MODIFY failed: %s', e)
                self._icons[uid] = hicon
                self._tips[uid] = tip
                self._safe_destroy_icon(old_h)

        # Add brand-new icons in reverse order so left-to-right visual order matches `items`
        for uid in reversed(list(desired.keys())):
            if uid not in self._icons:
                hicon, tip = desired[uid]
                try:
                    win32gui.Shell_NotifyIcon(NIM_ADD, (self.hwnd, uid, NIF_MESSAGE | NIF_ICON | NIF_TIP,
                                                       WM_TRAYICON, hicon, tip))
                    self._icons[uid] = hicon
                    self._tips[uid] = tip
                except Exception as e:
                    log.warning('NIM_ADD failed for uid %s: %s', uid, e)
                    self._safe_destroy_icon(hicon)
            elif uid in desired and uid in self._icons and self._icons[uid] != desired[uid][0]:
                pass

        # Destroy unreferenced freshly rendered handles
        for uid, (hicon, _t) in desired.items():
            if self._icons.get(uid) is not hicon:
                self._safe_destroy_icon(hicon)

    def initialize_and_promote(self):
        """Add icons and ensure IsPromoted=1 so they show directly on taskbar, not in ^ overflow."""
        uids = [PROVIDER_UIDS[it['id']] for it in self._items_to_show()]
        matched, already = _promote_keys_for_current_exe(uids, set_promoted=True)
        self.update(self.results, self.cfg)
        if not (matched >= len(uids) and already >= len(uids)):
            def second_pass():
                try:
                    import time
                    time.sleep(1.6)
                    _promote_keys_for_current_exe(uids, set_promoted=True)
                    self.event_cb('tray_repromote')
                except Exception:
                    log.exception('second pass promotion failed')
            import threading
            threading.Thread(target=second_pass, daemon=True).start()

    def repromote(self):
        for uid in list(self._icons.keys()):
            self._del_icon(uid)
        uids = [PROVIDER_UIDS[it['id']] for it in self._items_to_show()]
        _promote_keys_for_current_exe(uids, set_promoted=True)
        self.update(self.results, self.cfg)

    def _del_icon(self, uid):
        try:
            win32gui.Shell_NotifyIcon(NIM_DELETE, (self.hwnd, uid))
        except Exception:
            pass
        h = self._icons.pop(uid, None)
        if h:
            self._safe_destroy_icon(h)

    def _safe_destroy_icon(self, hicon):
        try:
            if hicon:
                _u.DestroyIcon(ctypes.c_void_p(hicon))
        except Exception:
            pass

    def re_add_all_after_explorer_restart(self):
        self._icons.clear()
        self.update(self.results, self.cfg)

    def icon_rect(self, uid):
        nid = _NOTIFYICONIDENTIFIER(ctypes.sizeof(_NOTIFYICONIDENTIFIER), self.hwnd, uid, (ctypes.c_byte * 16)())
        r = _RECT()
        hr = _sh.Shell_NotifyIconGetRect(ctypes.byref(nid), ctypes.byref(r))
        if hr == 0:
            return (r.left, r.top, r.right, r.bottom)
        return None

    def anchor_rect(self):
        # rect of TrayNotifyWnd for panel placement above system tray
        u = _u
        try:
            u.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            u.FindWindowW.restype = ctypes.c_void_p
            u.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
            u.FindWindowExW.restype = ctypes.c_void_p
            u.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_RECT)]
            tray = u.FindWindowW('Shell_TrayWnd', None)
            tn = u.FindWindowExW(tray, None, 'TrayNotifyWnd', None) if tray else None
            if tn:
                r = _RECT()
                u.GetWindowRect(tn, ctypes.byref(r))
                return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        return (1400, 1032, 1920, 1080)

    def _is_over_any_icon(self):
        pt = _POINT()
        _u.GetCursorPos(ctypes.byref(pt))
        for uid in list(self._icons.keys()):
            r = self.icon_rect(uid)
            if r and r[0] <= pt.x <= r[2] and r[1] <= pt.y <= r[3]:
                return uid
        return None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAYICON:
                uid = int(wparam)
                ev = int(lparam)
                pid = UID_TO_PROVIDER.get(uid)
                if ev == WM_MOUSEMOVE:
                    self._hover_uid = uid
                    self.event_cb('tray_hover', pid)
                elif ev == WM_LBUTTONUP:
                    self.event_cb('tray_left', pid)
                elif ev == WM_LBUTTONDBLCLK:
                    self.event_cb('tray_double', pid)
                elif ev == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                return 0
            if msg == WM_TIMER and wparam == 2001:
                over = self._is_over_any_icon()
                if over is None and self._hover_uid is not None:
                    self._hover_uid = None
                    self.event_cb('tray_hover_leave')
                elif over is not None and over != self._hover_uid:
                    self._hover_uid = over
                return 0
            if msg == self._taskbar_created_msg:
                self.event_cb('tray_explorer_restarted')
                return 0
            if msg == WM_APP + 50:
                self.event_cb('show_panel')
                return 0
            if msg == WM_CLOSE:
                self.destroy()
                return 0
        except Exception:
            log.exception('tray host wndproc error')
        return _u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self, hwnd):
        items = self.build_menu_cb() if self.build_menu_cb else []
        hmenu = _u.CreatePopupMenu()
        for entry in items:
            if entry is None:
                _u.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            else:
                cid, label, checked = entry
                _u.AppendMenuW(hmenu, MF_STRING | (MF_CHECKED if checked else 0), cid, label)
        pt = _POINT()
        _u.GetCursorPos(ctypes.byref(pt))
        _u.SetForegroundWindow(ctypes.c_void_p(hwnd))
        cmd = _u.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, None)
        _u.PostMessageW(ctypes.c_void_p(hwnd), 0x0000, 0, 0)
        _u.DestroyMenu(hmenu)
        if cmd:
            self.event_cb('menu', int(cmd))

    def start_mouse_watch(self):
        _u.SetTimer(ctypes.c_void_p(self.hwnd), 2001, 150, None)

    def destroy(self):
        if self._closed:
            return
        self._closed = True
        for uid in list(self._icons.keys()):
            try:
                win32gui.Shell_NotifyIcon(NIM_DELETE, (self.hwnd, uid))
            except Exception:
                pass
        for uid in list(self._icons.keys()):
            self._safe_destroy_icon(self._icons[uid])
        self._icons.clear()
        _u.KillTimer(ctypes.c_void_p(self.hwnd), 2001)
        if self.hwnd:
            _u.DestroyWindow(ctypes.c_void_p(self.hwnd))
            self.hwnd = None
        _u.UnregisterClassW(HOST_CLASS, self.hinstance)
