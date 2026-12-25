"""Вызовы Windows для авто-HDR и меню трея: список процессов, окна процесса, путь к exe, значки.

Модуль работает только в Windows. Всё, что зависит от ctypes и GDI, собрано здесь, чтобы остальной код
(hdr_auto.py, icon_cache.py) не знал про Windows и проверялся тестами на любой системе.
Процессы игр здесь не открываются, кроме одного вызова process_full_path с самым слабым правом
PROCESS_QUERY_LIMITED_INFORMATION (путь к exe для значка, один раз на игру).
"""
import ctypes
import ctypes.wintypes
import os
import sys
import threading
import time

from PIL import Image

import icon_cache

if sys.platform != "win32":
    raise ImportError("winapi_games работает только в Windows")

log = lambda message: None   # основной файл подставляет сюда свой журнал

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

kernel32.OpenProcess.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE
kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
kernel32.CloseHandle.restype = ctypes.wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD, ctypes.wintypes.LPWSTR,
    ctypes.POINTER(ctypes.wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL


# ----- процессы
class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.wintypes.DWORD), ("cntUsage", ctypes.wintypes.DWORD),
                ("th32ProcessID", ctypes.wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", ctypes.wintypes.DWORD), ("cntThreads", ctypes.wintypes.DWORD),
                ("th32ParentProcessID", ctypes.wintypes.DWORD), ("pcPriClassBase", ctypes.wintypes.LONG),
                ("dwFlags", ctypes.wintypes.DWORD), ("szExeFile", ctypes.wintypes.WCHAR * 260)]

kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = ctypes.wintypes.BOOL
kernel32.Process32NextW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
kernel32.Process32NextW.restype = ctypes.wintypes.BOOL
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

def process_table():
    """Все запущенные процессы одним снимком (несколько миллисекунд): {pid: (имя exe в нижнем регистре, число потоков)}.
    Только перечисление: процессы не открываются. При сбое снимка – пустой словарь."""
    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)   # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == _INVALID_HANDLE_VALUE:
        return {}
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        result = {}
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            result[entry.th32ProcessID] = (entry.szExeFile.lower(), entry.cntThreads)
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        return result
    finally:
        kernel32.CloseHandle(snapshot)

_process_table_cache = (0.0, {})
_process_table_lock = threading.Lock()

def process_table_cached(max_age=0.5):
    """Снимок процессов не старше max_age секунд: проверки «жива ли игра» идут раз в секунду из двух мест, а снимок
    нужен один. Пустой снимок (сбой) заново не кэшируем."""
    global _process_table_cache
    with _process_table_lock:
        stamp, table = _process_table_cache
        if not table or time.time() - stamp > max_age:
            table = process_table()
            _process_table_cache = (time.time(), table)
        return table

def running_processes():
    """{pid: имя exe в нижнем регистре} по свежему снимку (для быстрого наблюдателя за запуском игр)."""
    return {pid: name for pid, (name, threads) in process_table().items() if threads}   # без потоков – уже завершён

def is_window(hwnd):
    return bool(user32.IsWindow(hwnd))

def window_pid(hwnd):
    try:
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value or None
    except Exception:
        return None

def pid_windows(pid):
    """Видимые окна верхнего уровня процесса pid (свёрнутые тоже считаются видимыми)."""
    found = []
    enum_proc_type = ctypes.WINFUNCTYPE(ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)

    def callback(hwnd, lparam):
        try:
            if user32.IsWindowVisible(hwnd) and window_pid(hwnd) == pid:
                found.append(hwnd)
        except Exception:
            pass
        return True
    user32.EnumWindows(enum_proc_type(callback), 0)
    return found

def process_full_path(hwnd):
    """Полный путь к exe процесса окна или None."""
    try:
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == 0:
            return None
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = ctypes.wintypes.DWORD(len(buffer))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return buffer.value
        finally:
            kernel32.CloseHandle(handle)
    except Exception as e:
        log(f"Не удалось получить путь к процессу: {e}")
    return None


class _ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", ctypes.wintypes.BOOL), ("xHotspot", ctypes.wintypes.DWORD),
                ("yHotspot", ctypes.wintypes.DWORD), ("hbmMask", ctypes.wintypes.HBITMAP),
                ("hbmColor", ctypes.wintypes.HBITMAP)]

class _BITMAP(ctypes.Structure):
    _fields_ = [("bmType", ctypes.wintypes.LONG), ("bmWidth", ctypes.wintypes.LONG),
                ("bmHeight", ctypes.wintypes.LONG), ("bmWidthBytes", ctypes.wintypes.LONG),
                ("bmPlanes", ctypes.wintypes.WORD), ("bmBitsPixel", ctypes.wintypes.WORD),
                ("bmBits", ctypes.c_void_p)]

class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.wintypes.DWORD), ("biWidth", ctypes.wintypes.LONG),
                ("biHeight", ctypes.wintypes.LONG), ("biPlanes", ctypes.wintypes.WORD),
                ("biBitCount", ctypes.wintypes.WORD), ("biCompression", ctypes.wintypes.DWORD),
                ("biSizeImage", ctypes.wintypes.DWORD), ("biXPelsPerMeter", ctypes.wintypes.LONG),
                ("biYPelsPerMeter", ctypes.wintypes.LONG), ("biClrUsed", ctypes.wintypes.DWORD),
                ("biClrImportant", ctypes.wintypes.DWORD)]

shell32.ExtractIconExW.argtypes = [ctypes.wintypes.LPCWSTR, ctypes.c_int,
                                         ctypes.POINTER(ctypes.wintypes.HICON),
                                         ctypes.POINTER(ctypes.wintypes.HICON), ctypes.wintypes.UINT]
shell32.ExtractIconExW.restype = ctypes.wintypes.UINT
user32.GetIconInfo.argtypes = [ctypes.wintypes.HICON, ctypes.POINTER(_ICONINFO)]
user32.GetIconInfo.restype = ctypes.wintypes.BOOL
user32.DestroyIcon.argtypes = [ctypes.wintypes.HICON]
user32.DestroyIcon.restype = ctypes.wintypes.BOOL
user32.GetDC.argtypes = [ctypes.wintypes.HWND]
user32.GetDC.restype = ctypes.wintypes.HDC
user32.ReleaseDC.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
gdi32.GetObjectW.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [ctypes.wintypes.HDC, ctypes.wintypes.HBITMAP, ctypes.wintypes.UINT,
                                  ctypes.wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.UINT]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.CreateDIBSection.argtypes = [ctypes.wintypes.HDC, ctypes.c_void_p, ctypes.wintypes.UINT,
                                         ctypes.POINTER(ctypes.c_void_p), ctypes.wintypes.HANDLE,
                                         ctypes.wintypes.DWORD]
gdi32.CreateDIBSection.restype = ctypes.wintypes.HBITMAP
gdi32.DeleteObject.argtypes = [ctypes.wintypes.HANDLE]
gdi32.DeleteObject.restype = ctypes.wintypes.BOOL

def _dib_header(width, height):
    """Заголовок 32-битного DIB «сверху вниз» (отрицательная высота)."""
    return _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)

def _read_icon_pixels(hicon):
    """(ширина, высота, BGRA цвета, BGRA маски) значка или None."""
    info = _ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        return None
    try:
        if not info.hbmColor:
            return None   # чёрно-белые значки не поддерживаем
        bm = _BITMAP()
        if not gdi32.GetObjectW(info.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm)):
            return None
        width, height = bm.bmWidth, abs(bm.bmHeight)
        if not (0 < width <= 64 and 0 < height <= 64):
            return None
        hdc = user32.GetDC(None)
        if not hdc:
            return None
        try:
            header = _dib_header(width, height)
            size = width * height * 4
            color = (ctypes.c_ubyte * size)()
            mask = (ctypes.c_ubyte * size)()
            if gdi32.GetDIBits(hdc, info.hbmColor, 0, height, color, ctypes.byref(header), 0) != height:
                return None
            if info.hbmMask:
                gdi32.GetDIBits(hdc, info.hbmMask, 0, height, mask, ctypes.byref(_dib_header(width, height)), 0)
            return width, height, bytes(color), bytes(mask)
        finally:
            user32.ReleaseDC(None, hdc)
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)

def _make_dib_bitmap(width, height, data):
    hdc = user32.GetDC(None)
    if not hdc:
        return None
    try:
        bits = ctypes.c_void_p()
        hbitmap = gdi32.CreateDIBSection(hdc, ctypes.byref(_dib_header(width, height)), 0,
                                               ctypes.byref(bits), None, 0)
        if not hbitmap or not bits.value:
            return None
        ctypes.memmove(bits.value, data, len(data))
        return hbitmap
    finally:
        user32.ReleaseDC(None, hdc)

def extract_icon_png(exe_path, png, size):
    """Достаёт большой значок exe и сохраняет его PNG-файлом png размером size x size. True, если файл сохранён."""
    large = ctypes.wintypes.HICON()
    if not (shell32.ExtractIconExW(exe_path, 0, ctypes.byref(large), None, 1) and large):
        return False
    try:
        pixels = _read_icon_pixels(large)
    finally:
        user32.DestroyIcon(large)
    if not pixels:
        return False
    width, height, color, mask = pixels
    image = Image.frombytes("RGBA", (width, height), icon_cache.straight_rgba(color, mask))
    if (width, height) != (size, size):
        image = image.resize((size, size), getattr(Image, "Resampling", Image).LANCZOS)
    os.makedirs(os.path.dirname(png), exist_ok=True)
    temp = png + ".tmp"
    image.save(temp, "PNG")
    os.replace(temp, png)
    return True

def menu_bitmap_from_png(png):
    """HBITMAP со значком из PNG для пункта меню трея (размер маленького значка при текущем масштабе экрана).
    Исключения не глотает: вызывающий решает, что делать без значка."""
    size = max(16, user32.GetSystemMetrics(49))   # SM_CXSMICON
    image = Image.open(png).convert("RGBA")
    if image.size != (size, size):
        image = image.resize((size, size), getattr(Image, "Resampling", Image).LANCZOS)
    return _make_dib_bitmap(size, size, icon_cache.premultiply_bgra(image.tobytes("raw", "BGRA")))

_menu_font_handle = None
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 5 + [ctypes.wintypes.DWORD] * 8 + [ctypes.wintypes.LPCWSTR]
gdi32.CreateFontW.restype = ctypes.wintypes.HANDLE
gdi32.SelectObject.argtypes = [ctypes.wintypes.HDC, ctypes.wintypes.HANDLE]
gdi32.SelectObject.restype = ctypes.wintypes.HANDLE
gdi32.GetTextExtentPoint32W.argtypes = [ctypes.wintypes.HDC, ctypes.wintypes.LPCWSTR, ctypes.c_int,
                                              ctypes.POINTER(ctypes.wintypes.SIZE)]
gdi32.GetTextExtentPoint32W.restype = ctypes.wintypes.BOOL

def menu_text_width(text):
    """Ширина текста шрифтом меню Windows (Segoe UI) или None, если измерить не удалось. Важны только отношения
    ширин, поэтому размер шрифта и масштаб экрана значения не имеют."""
    global _menu_font_handle
    try:
        hdc = user32.GetDC(None)
        if not hdc:
            return None
        try:
            if not _menu_font_handle:
                _menu_font_handle = gdi32.CreateFontW(-12, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
            previous = gdi32.SelectObject(hdc, _menu_font_handle)
            size = ctypes.wintypes.SIZE()
            ok = gdi32.GetTextExtentPoint32W(hdc, text, len(text), ctypes.byref(size))
            gdi32.SelectObject(hdc, previous)
            return size.cx if ok else None
        finally:
            user32.ReleaseDC(None, hdc)
    except Exception:
        return None
