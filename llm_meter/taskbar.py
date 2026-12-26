import ctypes
import logging
import os
from ctypes import wintypes
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont, ImageChops
import win32gui

log = logging.getLogger('llm_meter.taskbar')

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CLIPSIBLINGS = 0x04000000

WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020

WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_DESTROY = 0x0002
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEMOVE = 0x0200
WM_MOUSELEAVE = 0x02A3
WM_LBUTTONDBLCLK = 0x0203
WM_TIMER = 0x0113
WM_NULL = 0x0000
WM_APP = 0x8000
WM_TRAYICON = WM_APP + 20

SW_HIDE = 0
SW_SHOW = 5
SW_SHOWNOACTIVATE = 4
SWP_NOACTIVATE = 0x0010
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1

LWA_ALPHA = 0x2
ULW_ALPHA = 2
SRCCOPY = 0x00CC0020
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
TME_LEAVE = 0x00000002
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.UINT), ('style', wintypes.UINT), ('lpfnWndProc', WNDPROC),
        ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE),
        ('hIcon', wintypes.HICON), ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
        ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR), ('hIconSm', wintypes.HICON),
    ]


class RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long), ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


class POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [('cx', ctypes.c_long), ('cy', ctypes.c_long)]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [('hdc', wintypes.HDC), ('fErase', wintypes.BOOL), ('rcPaint', RECT),
                ('fRestore', wintypes.BOOL), ('fIncUpdate', wintypes.BOOL), ('rgbReserved', wintypes.BYTE * 32)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                ('hwndTrack', wintypes.HWND), ('dwHoverTime', wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [('BlendOp', ctypes.c_ubyte), ('BlendFlags', ctypes.c_ubyte),
                ('SourceConstantAlpha', ctypes.c_ubyte), ('AlphaFormat', ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', ctypes.c_long), ('biHeight', ctypes.c_long),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', ctypes.c_long), ('biYPelsPerMeter', ctypes.c_long),
                ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', BITMAPINFOHEADER), ('bmiColors', wintypes.DWORD * 3)]


user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = [wintypes.HWND]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowExW.restype = wintypes.HWND
user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.BOOL]
user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.SetCapture.argtypes = [wintypes.HWND]
user32.SetCapture.restype = wintypes.HWND
user32.ReleaseCapture.restype = wintypes.BOOL
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
                                      wintypes.HDC, ctypes.POINTER(POINT), wintypes.DWORD,
                                      ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]

gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
                                  ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]

try:
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
except Exception:
    pass

GW_CHILD = 5
GW_HWNDNEXT = 2
GA_ROOT = 2

TASKBAR_CLASS = 'LLMQuotaMeterTaskbarWnd'
TRAY_CLASS = 'LLMQuotaMeterTrayWnd'

PALETTE = {
    'text': (236, 236, 240, 255),
    'muted': (160, 164, 172, 235),
    'track': (120, 126, 138, 95),
    'ok': (63, 185, 80, 255),
    'warn': (230, 170, 40, 255),
    'crit': (248, 81, 73, 255),
    'idle': (76, 141, 255, 255),
    'err': (170, 174, 182, 255),
}


@lru_cache(maxsize=64)
def _font(size: int, bold: bool = False):
    names = ('msyhbd.ttc', 'msyh.ttc') if bold else ('msyh.ttc', 'msyhbd.ttc')
    for name in names:
        p = os.path.join(r'C:\Windows\Fonts', name)
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _rect(hwnd):
    r = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (r.left, r.top, r.right, r.bottom)
    return None


def _direct_children(hwnd):
    out = []
    c = user32.GetWindow(hwnd, GW_CHILD)
    while c:
        out.append(c)
        c = user32.GetWindow(c, GW_HWNDNEXT)
    return out


class TaskbarWidget:
    """Rounded dockable status card anchored just above the taskbar.

    Uses a top-level layered WS_POPUP window with UpdateLayeredWindow per-pixel alpha.
    Never overlaps taskbar pixels, so clicking taskbar never buries it.
    """

    def __init__(self, cfg, event_cb, build_menu_cb):
        self.cfg = cfg
        self.event_cb = event_cb
        self.build_menu_cb = build_menu_cb
        self.hinstance = kernel32.GetModuleHandleW(None)
        self.hwnd = None
        self.results = {}
        self.mode = cfg.get('taskbar_show_mode', 'used')
        fp = cfg.get('float_pos')
        self._free_pos = tuple(fp) if isinstance(fp, (list, tuple)) and len(fp) == 2 else None
        self._last_rect = None
        self._pil_img = None
        self._pil_size = (0, 0)
        self._ulw_mem = None
        self._ulw_bmp = None
        self._ulw_old = None
        self._ulw_bits = ctypes.c_void_p()
        self._ulw_size = (0, 0)
        self._tracking_leave = False
        self._drag_start = None
        self._drag_orig = None
        self._drag_moved = False
        self.placement_note = ''
        self._alive = True
        self._visible_now = False
        self._cb = WNDPROC(self._wndproc)
        self._register_and_create()

    def _register_and_create(self):
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 3 | 8
        wc.lpfnWndProc = self._cb
        wc.hInstance = self.hinstance
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))
        wc.lpszClassName = TASKBAR_CLASS
        user32.RegisterClassExW(ctypes.byref(wc))

        self.hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            TASKBAR_CLASS, 'AI Quota Meter',
            WS_POPUP | WS_VISIBLE,
            20, 20, 380, 54, None, None, self.hinstance, None,
        )
        user32.SetTimer(self.hwnd, 1001, 1000, None)
        self.reposition(force_redraw=True)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_RBUTTONDOWN:
                return 0
            if msg == WM_PAINT:
                ps = PAINTSTRUCT()
                hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
                user32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_LBUTTONDOWN:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self._drag_start = (pt.x, pt.y)
                self._drag_orig = (self._last_rect[0], self._last_rect[1]) if self._last_rect else (pt.x, pt.y)
                self._drag_moved = False
                user32.SetCapture(hwnd)
                return 0
            if msg == WM_MOUSEMOVE:
                if self._drag_start and self._drag_orig:
                    pt = POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    dx = pt.x - self._drag_start[0]
                    dy = pt.y - self._drag_start[1]
                    if abs(dx) + abs(dy) > 5:
                        self._drag_moved = True
                    if self._drag_moved and self._pil_size != (0, 0):
                        nx = self._drag_orig[0] + dx
                        ny = self._drag_orig[1] + dy
                        sw = user32.GetSystemMetrics(0)
                        sh = user32.GetSystemMetrics(1)
                        nx = max(0, min(nx, sw - self._pil_size[0]))
                        ny = max(0, min(ny, sh - self._pil_size[1]))
                        self._free_pos = (nx, ny)
                        self._last_rect = (nx, ny, self._pil_size[0], self._pil_size[1])
                        self._push_layered()
                    return 0
                if not self._tracking_leave:
                    tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), TME_LEAVE, hwnd, 0)
                    user32.TrackMouseEvent(ctypes.byref(tme))
                    self._tracking_leave = True
                self.event_cb('taskbar_hover')
                return 0
            if msg == WM_LBUTTONUP:
                was_drag = False
                if self._drag_start is not None:
                    was_drag = self._drag_moved
                    self._drag_start = None
                    user32.ReleaseCapture()
                if was_drag:
                    self.event_cb('taskbar_moved', self._free_pos)
                else:
                    self.event_cb('taskbar_left')
                return 0
            if msg == WM_LBUTTONDBLCLK:
                self.event_cb('taskbar_double')
                return 0
            if msg == WM_RBUTTONUP:
                self._show_menu()
                return 0
            if msg == WM_MOUSELEAVE:
                self._tracking_leave = False
                self.event_cb('taskbar_hover_leave')
                return 0
            if msg == WM_TIMER and wparam == 1001:
                if self._drag_start is None:
                    self.reposition()
                return 0
            if msg == WM_APP + 50:
                self.event_cb('show_panel')
                return 0
        except Exception:
            log.exception('taskbar wndproc error')
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _enabled_items(self):
        return [it for it in self.cfg.get('taskbar_items', []) if it.get('enabled', True)]

    def compute_content_width(self):
        rows = max(1, min(int(self.cfg.get('taskbar_rows', 2)), 3))
        cols = max(1, min(int(self.cfg.get('taskbar_columns', 3)), 6))
        s = self._dpi_scale()
        fsz = max(10, int(round(11 * s)))
        f_lbl = _font(fsz, False)
        f_val = _font(fsz, True)
        dummy = ImageDraw.Draw(Image.new('RGB', (4, 4)))
        max_cell = int(round(116 * s))
        items = self._enabled_items()
        for it in items[:cols * rows]:
            r = self.results.get(it['id'])
            val = self._value_str(r, it) if r else '…'
            lbl = (it.get('label') or (r.short if r else it['id']))[:8]
            w = dummy.textlength(lbl, font=f_lbl) + dummy.textlength(val, font=f_val) + 28 * s
            max_cell = max(max_cell, int(w))
        return min(cols * max_cell + int(14 * s), 1400)

    def _dpi_scale(self):
        try:
            tray = user32.FindWindowW('Shell_TrayWnd', None)
            dpi = user32.GetDpiForWindow(tray) if tray else 96
            return max(0.85, min(2.5, (dpi or 96) / 96.0))
        except Exception:
            return 1.0

    def _value_str(self, r, it):
        if r is None:
            return '…'
        if r.status == 'not_configured':
            return '未配'
        if r.status == 'unauthorized':
            return '过期'
        if r.status in ('unavailable', 'rate_limited') and not r.windows:
            return '!'
        w = r.pick_window(it.get('window', 'auto'))
        if not w:
            return '—'
        val = w.compact_value(self.mode)
        if r.stale:
            val = val + '~'
        return val

    def render(self, width, height):
        s = self._dpi_scale()
        img = Image.new('RGBA', (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([0, 0, width - 1, height - 1], radius=int(10 * s),
                               fill=(27, 30, 37, 246), outline=(70, 78, 94, 255), width=1)

        items = self._enabled_items()
        cols = max(1, min(int(self.cfg.get('taskbar_columns', 3)), 6))
        rows = max(1, min(int(self.cfg.get('taskbar_rows', 2)), 3))
        inner_pad = 8 * s
        grid_w = width - 2 * inner_pad
        grid_h = height - 2 * inner_pad
        cell_w = grid_w / float(cols)
        cell_h = grid_h / float(rows)
        mode = self.mode
        warn_p = float(self.cfg.get('warn_percent', 80))
        crit_p = float(self.cfg.get('crit_percent', 95))

        base_fsz = int(round((11 if rows >= 2 else 12) * s))
        f_lbl = _font(max(9, base_fsz), False)
        f_val = _font(max(9, base_fsz), True)
        f_tag = _font(max(9, base_fsz - 1), False)

        for idx in range(min(len(items), cols * rows)):
            it = items[idx]
            col_i = idx % cols
            row_i = idx // cols
            x0 = inner_pad + col_i * cell_w
            y0 = inner_pad + row_i * cell_h
            r = self.results.get(it['id'])
            lbl = (it.get('label') or (r.short if r else it['id']))[:8]
            val = self._value_str(r, it)
            w = r.pick_window(it.get('window', 'auto')) if r and r.windows else None
            tag = w.tag_text() if w and val not in ('未配', '过期', '!', '—') else ''

            if r is None or r.status == 'not_configured':
                vcol = PALETTE['err']
            elif r.status in ('unauthorized', 'unavailable', 'rate_limited') and not r.windows:
                vcol = PALETTE['crit']
            elif w and w.used_percent is not None and not w.unlimited:
                if w.used_percent >= crit_p:
                    vcol = PALETTE['crit']
                elif w.used_percent >= warn_p:
                    vcol = PALETTE['warn']
                else:
                    vcol = PALETTE['ok']
            elif r.status == 'warn':
                vcol = PALETTE['warn']
            elif r.status == 'crit':
                vcol = PALETTE['crit']
            elif r.status == 'stale':
                vcol = PALETTE['warn']
            else:
                vcol = PALETTE['idle']

            pad_x = 6 * s
            right_pad = 10 * s
            avail = cell_w - pad_x - right_pad - 4 * s

            cur_lbl_f, cur_tag_f, cur_val_f = f_lbl, f_tag, f_val
            while True:
                vw = draw.textlength(val, font=cur_val_f)
                lw = draw.textlength(lbl, font=cur_lbl_f)
                tw = draw.textlength(tag, font=cur_tag_f) + 7 * s if tag else 0
                if lw + tw + vw + 6 * s <= avail or (not tag and cur_lbl_f.size <= 9):
                    break
                if tag:
                    tag = ''
                elif cur_lbl_f.size > 9:
                    cur_lbl_f = _font(cur_lbl_f.size - 1, False)
                    cur_val_f = _font(max(9, cur_val_f.size - 1), True)
                else:
                    lbl = lbl[:-1]

            lw = draw.textlength(lbl, font=cur_lbl_f)
            vw = draw.textlength(val, font=cur_val_f)
            th = cur_lbl_f.size + 2
            bar_h = max(2, int(round(3 * s)))
            text_y = y0 + max(0, (cell_h - th - bar_h - 4 * s) / 2)
            draw.text((x0 + pad_x, text_y), lbl, font=cur_lbl_f, fill=PALETTE['text'])
            if tag:
                draw.text((x0 + pad_x + lw + 6 * s, text_y + (cur_lbl_f.size - cur_tag_f.size) * 0.45),
                          tag, font=cur_tag_f, fill=PALETTE['muted'])
            draw.text((x0 + cell_w - right_pad - vw, text_y), val, font=cur_val_f, fill=vcol)

            bx0 = x0 + pad_x
            bx1 = x0 + cell_w - right_pad
            by0 = text_y + cur_lbl_f.size + 5 * s
            by0 = min(y0 + cell_h - bar_h - 2 * s, by0)
            by1 = by0 + bar_h
            rad = bar_h / 2
            draw.rounded_rectangle([bx0, by0, bx1, by1], radius=rad, fill=(80, 86, 100, 150))
            if w is not None:
                if w.unlimited:
                    frac, bc = 1.0, PALETTE['ok']
                elif w.used_percent is not None:
                    frac = max(0.025 if w.used_percent > 0 else 0.0, min(1.0, w.bar_fraction(mode)))
                    bc = vcol
                else:
                    frac, bc = 0.35, PALETTE['idle']
                if frac > 0:
                    fill_x1 = bx0 + max(bar_h, (bx1 - bx0) * frac)
                    draw.rounded_rectangle([bx0, by0, min(bx1, fill_x1), by1], radius=rad, fill=bc)

        self._pil_img = img
        self._pil_size = (width, height)
        self._push_layered()

    def _push_layered(self):
        if not self.hwnd or not self._pil_img:
            return
        w, h = self._pil_size
        r, g, b, a = self._pil_img.split()
        rp = ImageChops.multiply(r, a)
        gp = ImageChops.multiply(g, a)
        bp = ImageChops.multiply(b, a)
        bgra = Image.merge('RGBA', (bp, gp, rp, a)).tobytes()

        if self._ulw_size != (w, h) or self._ulw_mem is None:
            self._free_ulw()
            hdc_s = user32.GetDC(None)
            self._ulw_mem = gdi32.CreateCompatibleDC(hdc_s)
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0
            self._ulw_bmp = gdi32.CreateDIBSection(hdc_s, ctypes.byref(bmi), 0, ctypes.byref(self._ulw_bits), None, 0)
            self._ulw_old = gdi32.SelectObject(self._ulw_mem, self._ulw_bmp)
            user32.ReleaseDC(None, hdc_s)
            self._ulw_size = (w, h)

        ctypes.memmove(self._ulw_bits, bgra, len(bgra))
        x, y = (self._last_rect[0], self._last_rect[1]) if self._last_rect else (0, 0)
        pt_dst = POINT(int(x), int(y))
        sz = SIZE(w, h)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        ok = user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pt_dst), ctypes.byref(sz),
                                        self._ulw_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
        if not ok:
            log.warning('UpdateLayeredWindow failed')
        self._visible_now = True

    def _free_ulw(self):
        try:
            if self._ulw_mem and self._ulw_old:
                gdi32.SelectObject(self._ulw_mem, self._ulw_old)
            if self._ulw_bmp:
                gdi32.DeleteObject(self._ulw_bmp)
            if self._ulw_mem:
                gdi32.DeleteDC(self._ulw_mem)
        except Exception:
            pass
        self._ulw_mem = self._ulw_bmp = self._ulw_old = None
        self._ulw_size = (0, 0)

    def update_data(self, results, cfg=None):
        self.results = results or {}
        if cfg is not None:
            self.cfg = cfg
            self.mode = cfg.get('taskbar_show_mode', 'used')
            fp = cfg.get('float_pos')
            self._free_pos = tuple(fp) if isinstance(fp, (list, tuple)) and len(fp) == 2 else None
        self.reposition(force_redraw=True)

    def reset_dock(self):
        self._free_pos = None
        self.reposition(force_redraw=True)

    def reposition(self, force_redraw=False):
        if not self.hwnd or not self._alive:
            return
        if not self.cfg.get('embed_taskbar', True):
            user32.ShowWindow(self.hwnd, SW_HIDE)
            self._visible_now = False
            self.placement_note = '已关闭小组件显示（可从托盘图标重新打开）'
            return

        tray = user32.FindWindowW('Shell_TrayWnd', None)
        tb = _rect(tray) if tray else None
        sh = user32.GetSystemMetrics(1)
        sw = user32.GetSystemMetrics(0)
        if not tb:
            tb = (0, sh - 48, sw, sh)

        th_bar = tb[3] - tb[1]
        s = self._dpi_scale()
        rows = max(1, min(int(self.cfg.get('taskbar_rows', 2)), 3))
        h = max(40, int(round(52 * s))) if rows >= 2 else int(round(36 * s))
        want_w = min(self.compute_content_width(), sw - 20)
        offset = int(self.cfg.get('taskbar_offset', 0) or 0)

        if self._free_pos is not None:
            x, y = int(self._free_pos[0]), int(self._free_pos[1])
            x = max(0, min(x, sw - want_w))
            y = max(0, min(y, sh - h))
            width = want_w
            self.placement_note = f'自由位置 ({x},{y}) · {width}×{h}（拖动可移动，右键可恢复贴靠任务栏）'
        else:
            side = self.cfg.get('taskbar_side', 'left')
            width = want_w
            if side == 'right':
                x = tb[2] - width - 8 + offset
            else:
                x = tb[0] + 8 + offset
            x = max(4, min(x, sw - width - 4))
            # Anchor flush just above the taskbar top edge; never overlap taskbar pixels.
            y = tb[1] - h - 4
            self.placement_note = f'贴靠任务栏上沿 {"左侧" if side == "left" else "右侧"} · {width}×{h} @ ({x},{y})（不与任务栏重叠，点击任务栏不会被盖住）'

        target = (x, y, width, h)
        size_changed = self._pil_size != (width, h) or self._pil_img is None
        if force_redraw or size_changed:
            self._last_rect = target
            self.render(width, h)
            self._last_rect = target
        elif self._last_rect != target:
            self._last_rect = target
            self._push_layered()
        if not user32.IsWindowVisible(self.hwnd):
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    def _show_menu(self):
        items = self.build_menu_cb() if self.build_menu_cb else []
        hmenu = user32.CreatePopupMenu()
        for entry in items:
            if entry is None:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            else:
                cid, label, checked = entry
                user32.AppendMenuW(hmenu, MF_STRING | (MF_CHECKED if checked else 0), cid, label)
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)
        if cmd:
            self.event_cb('menu', int(cmd))

    def destroy(self):
        self._alive = False
        if self.hwnd:
            user32.KillTimer(self.hwnd, 1001)
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        self._free_ulw()
        user32.UnregisterClassW(TASKBAR_CLASS, self.hinstance)


class TrayIcon:
    def __init__(self, event_cb, build_menu_cb):
        self.event_cb = event_cb
        self.build_menu_cb = build_menu_cb
        self.hinstance = kernel32.GetModuleHandleW(None)
        self.hwnd = None
        self.hicon = None
        self.icon_id = 1
        self._cb = WNDPROC(self._wndproc)
        self._create()

    def _create(self):
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._cb
        wc.hInstance = self.hinstance
        wc.lpszClassName = TRAY_CLASS
        user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(WS_EX_TOOLWINDOW, TRAY_CLASS, 'AI 额度监控托盘',
                                           WS_POPUP, 0, 0, 0, 0, None, None, self.hinstance, None)
        user32.ShowWindow(self.hwnd, SW_HIDE)
        self.hicon = self._make_icon()
        if self.hicon:
            win32gui.Shell_NotifyIcon(NIM_ADD, (self.hwnd, self.icon_id, NIF_MESSAGE | NIF_ICON | NIF_TIP,
                                               WM_TRAYICON, self.hicon, 'AI 额度监控'))

    def _make_icon(self):
        from .config import DATA_DIR, ensure_dirs
        ensure_dirs()
        p = os.path.join(DATA_DIR, 'icon.ico')
        img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(32, 35, 42, 255))
        d.rounded_rectangle([14, 32, 23, 50], radius=3, fill=(63, 185, 80, 255))
        d.rounded_rectangle([27, 22, 36, 50], radius=3, fill=(210, 153, 34, 255))
        d.rounded_rectangle([40, 14, 49, 50], radius=3, fill=(76, 141, 255, 255))
        img.save(p, sizes=[(16, 16), (20, 20), (24, 24), (32, 32), (48, 48), (64, 64)])
        return user32.LoadImageW(None, p, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)

    def set_tip(self, tip: str):
        if not self.hwnd or not self.hicon:
            return
        try:
            win32gui.Shell_NotifyIcon(NIM_MODIFY, (self.hwnd, self.icon_id, NIF_TIP,
                                                  WM_TRAYICON, self.hicon, tip[:120]))
        except Exception:
            pass

    def set_visible(self, visible: bool):
        if not self.hwnd or not self.hicon:
            return
        try:
            if visible:
                win32gui.Shell_NotifyIcon(NIM_ADD, (self.hwnd, self.icon_id, NIF_MESSAGE | NIF_ICON | NIF_TIP,
                                                   WM_TRAYICON, self.hicon, 'AI 额度监控'))
            else:
                win32gui.Shell_NotifyIcon(NIM_DELETE, (self.hwnd, self.icon_id))
        except Exception:
            pass

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAYICON:
                if lparam == WM_LBUTTONUP:
                    self.event_cb('tray_left')
                    return 0
                if lparam == WM_LBUTTONDBLCLK:
                    self.event_cb('taskbar_double')
                    return 0
                if lparam == WM_RBUTTONUP:
                    self._show_menu()
                    return 0
        except Exception:
            log.exception('tray wndproc error')
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self):
        items = self.build_menu_cb() if self.build_menu_cb else []
        hmenu = user32.CreatePopupMenu()
        for entry in items:
            if entry is None:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            else:
                cid, label, checked = entry
                user32.AppendMenuW(hmenu, MF_STRING | (MF_CHECKED if checked else 0), cid, label)
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(hmenu, TPM_RETURNCMD | TPM_RIGHTBUTTON, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)
        if cmd:
            self.event_cb('menu', int(cmd))

    def destroy(self):
        if self.hwnd:
            try:
                win32gui.Shell_NotifyIcon(NIM_DELETE, (self.hwnd, self.icon_id))
            except Exception:
                pass
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        user32.UnregisterClassW(TRAY_CLASS, self.hinstance)
