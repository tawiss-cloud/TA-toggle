"""Набор виджетов в стиле Windows 11 на чистом tkinter: карточки со скруглёнными углами, переключатели, ползунки,
кнопки, страницы с прокруткой, палитры светлой и тёмной темы.

Модуль не знает про настройки программы: тема передаётся в ui_palette(theme), тексты берутся через t(), который
основной файл подставляет через configure(t=...).
"""
import base64
import ctypes
import io
import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

try:
    import winreg
except ImportError:   # не Windows (например, тесты): тема «system» тогда просто тёмная
    winreg = None

t = lambda key, **kwargs: key   # перевод; основной файл подставляет настоящий через configure()


_DEPENDENCIES = {"t"}


def configure(**dependencies):
    """Подставляет зависимости из основного файла (сейчас только t)."""
    unknown = set(dependencies) - _DEPENDENCIES
    if unknown:
        raise TypeError(f"неизвестные зависимости: {sorted(unknown)}")
    globals().update(dependencies)


# ===================== СОВРЕМЕННЫЙ ИНТЕРФЕЙС (стиль Windows 11) =====================
# Лёгкий набор виджетов на чистом tkinter: карточки со скруглёнными углами, переключатели,
# ползунки, кнопки. Цвета берутся из светлой/тёмной темы Windows (AppsUseLightTheme).
UI_FONT = "Segoe UI"
UI_FONT_SEMIBOLD = "Segoe UI Semibold"

# Акцентный цвет интерфейса совпадает с цветом текста всплывающих уведомлений (show_notification).
NOTIFY_ACCENT = "#4CAF50"

_UI_PALETTES = {
    "dark": {"bg": "#202020", "card": "#2B2B2B", "border": "#383838", "divider": "#383838",
             "text": "#FFFFFF", "muted": "#A0A0A0", "accent": NOTIFY_ACCENT, "on_accent": "#000000",
             "field": "#333333", "field_border": "#4A4A4A", "hover": "#383838", "pressed": "#2F2F2F",
             "thumb": "#6B6B6B", "off": "#A0A0A0", "disabled": "#6A6A6A", "warn": "#FFB84D",
             "accent_hover": "#66BB6A", "button": "#363636", "button_hover": "#404040",
             "nav_selected": "#323232", "nav_hover": "#292929"},
    "light": {"bg": "#F3F3F3", "card": "#FFFFFF", "border": "#E3E3E3", "divider": "#EBEBEB",
              "text": "#1A1A1A", "muted": "#5F5F5F", "accent": NOTIFY_ACCENT, "on_accent": "#000000",
              "field": "#FFFFFF", "field_border": "#C9C9C9", "hover": "#F0F0F0", "pressed": "#E8E8E8",
              "thumb": "#BDBDBD", "off": "#5F5F5F", "disabled": "#A8A8A8", "warn": "#9D5D00",
              "accent_hover": "#43A047", "button": "#FBFBFB", "button_hover": "#F3F3F3",
              "nav_selected": "#E4E4E4", "nav_hover": "#ECECEC"},
}

def ui_palette(theme):
    """(палитра, это_тёмная_тема). Тема из настроек: «dark» (по умолчанию), «light» или «system»
    (по настройке «Режим приложений по умолчанию» в Windows)."""
    dark = True
    if theme == "light":
        dark = False
    elif theme == "system":
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                dark = winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except Exception:
            pass
    return _UI_PALETTES["dark" if dark else "light"], dark

def _colorref(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r

def ui_style_window(win, pal, dark):
    """Фон окна по палитре; тёмный/светлый заголовок и цвет шапки под фон (Windows 10 1809+ / 11)."""
    win.configure(bg=pal["bg"])
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        dwm = ctypes.windll.dwmapi
        def set_attr(attr, value):
            v = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v))
        set_attr(20, 1 if dark else 0)            # DWMWA_USE_IMMERSIVE_DARK_MODE
        set_attr(35, _colorref(pal["bg"]))        # DWMWA_CAPTION_COLOR (Windows 11)
        set_attr(36, _colorref(pal["text"]))      # DWMWA_TEXT_COLOR (Windows 11)
    except Exception:
        pass

def ui_setup_ttk(win, pal):
    """Стили ttk для выпадающих списков и полосы прокрутки (остальное рисуют свои виджеты)."""
    style = ttk.Style(win)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("W11.TCombobox", fieldbackground=pal["field"], background=pal["field"],
                    foreground=pal["text"], arrowcolor=pal["text"], bordercolor=pal["field_border"],
                    lightcolor=pal["field"], darkcolor=pal["field"], padding=(8, 5),
                    selectbackground=pal["field"], selectforeground=pal["text"])
    style.map("W11.TCombobox",
              fieldbackground=[("readonly", pal["field"]), ("disabled", pal["card"])],
              foreground=[("disabled", pal["disabled"])],
              bordercolor=[("focus", pal["accent"]), ("active", pal["accent"])],
              selectbackground=[("readonly", pal["field"])],
              selectforeground=[("readonly", pal["text"])],
              arrowcolor=[("disabled", pal["disabled"])])
    win.option_add("*TCombobox*Listbox.background", pal["card"])
    win.option_add("*TCombobox*Listbox.foreground", pal["text"])
    win.option_add("*TCombobox*Listbox.selectBackground", pal["accent"])
    win.option_add("*TCombobox*Listbox.selectForeground", pal["on_accent"])
    win.option_add("*TCombobox*Listbox.font", (UI_FONT, 10))
    style.layout("W11.Vertical.TScrollbar",
                 [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
                     ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("W11.Vertical.TScrollbar", troughcolor=pal["bg"], background=pal["thumb"],
                    bordercolor=pal["bg"], lightcolor=pal["thumb"], darkcolor=pal["thumb"],
                    relief="flat", width=8, gripcount=0)
    style.map("W11.Vertical.TScrollbar", background=[("active", pal["muted"])],
              lightcolor=[("active", pal["muted"])], darkcolor=[("active", pal["muted"])])

def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


# Pillow нужен программе и для значка в трее, поэтому импортируется безусловно. Сглаживание использует
# rounded_rectangle (Pillow 8.2+): на более старой версии один раз отключаем его и рисуем примитивами canvas.
from PIL import Image as _PILImage, ImageDraw as _PILDraw
if not hasattr(_PILDraw.ImageDraw, "rounded_rectangle"):
    _PILImage = None

_AA_SCALE = 4
_aa_cache = {}


def _aa_image(w, h, bg, shapes, cache=True):
    """Изображение w×h со сглаживанием: фигуры рисуются в 4-кратном размере и уменьшаются. None – старый Pillow.
    Фигуры: ("rrect", x1, y1, x2, y2, r, fill, outline), ("circle", cx, cy, r, fill, outline),
    ("line", x1, y1, x2, y2, width, fill)."""
    if _PILImage is None or w < 1 or h < 1:
        return None
    key = (w, h, bg, tuple(shapes))
    photo = _aa_cache.get(key)
    if photo is not None:
        return photo
    try:
        s = _AA_SCALE
        img = _PILImage.new("RGB", (w * s, h * s), bg)
        draw = _PILDraw.Draw(img)
        for sh in shapes:
            if sh[0] == "rrect":
                _, x1, y1, x2, y2, r, fill, outline = sh
                draw.rounded_rectangle([x1 * s, y1 * s, x2 * s - 1, y2 * s - 1], radius=r * s,
                                       fill=fill or None, outline=outline or None, width=s)
            elif sh[0] == "circle":
                _, cx, cy, r, fill, outline = sh
                draw.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s - 1, (cy + r) * s - 1],
                             fill=fill or None, outline=outline or None, width=s)
            elif sh[0] == "arc":
                _, cx, cy, r, a0, a1, width, color = sh
                draw.arc([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s], start=a0, end=a1,
                         fill=color, width=int(width * s))
            elif sh[0] == "poly":
                _, pts, fill = sh
                draw.polygon([c * s for c in pts], fill=fill)
                # Лёгкое скругление углов: обводка той же краской с круглым соединением.
                draw.line([c * s for c in pts] + [pts[0] * s, pts[1] * s], fill=fill, width=int(1.6 * s), joint="curve")
            elif sh[0] == "line":
                _, x1, y1, x2, y2, width, fill = sh
                draw.line([x1 * s, y1 * s, x2 * s, y2 * s], fill=fill, width=int(width * s))
                rr = width * s / 2
                for px, py in ((x1, y1), (x2, y2)):
                    draw.ellipse([px * s - rr, py * s - rr, px * s + rr, py * s + rr], fill=fill)
        resample = getattr(_PILImage, "Resampling", _PILImage).LANCZOS
        img = img.resize((w, h), resample)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        photo = tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode("ascii"))
    except Exception:
        return None
    if cache and w * h <= 30000:
        if len(_aa_cache) > 400:
            _aa_cache.clear()
        _aa_cache[key] = photo
    return photo


def _track_focus(widget):
    """Кольцо фокуса рисуется только при переходе с клавиатуры (Tab). После щелчка мышью его нет:
    иначе обводка оставалась бы на последнем нажатом элементе, пока фокус не уйдёт на другой."""
    widget._ring = False
    widget._pointer = False

    def on_press(event):
        widget._pointer = True

    def on_in(event):
        widget._ring = not widget._pointer
        widget._pointer = False
        widget._draw()

    def on_out(event):
        widget._ring = False
        widget._pointer = False
        widget._draw()
    # Нажатие ловим на отдельном теге привязок, который идёт первым: собственный обработчик виджета может
    # вернуть "break", и тогда обычная привязка не сработала бы.
    tag = f"W11Focus{id(widget)}"
    widget.bindtags((tag,) + widget.bindtags())
    widget.bind_class(tag, "<ButtonPress-1>", on_press)
    widget.bind("<FocusIn>", on_in, add="+")
    widget.bind("<FocusOut>", on_out, add="+")


def _paint(canvas, w, h, bg, shapes, tag=None):
    """Рисует фигуры на canvas: сглаженным изображением, а без Pillow – примитивами canvas."""
    kw = {"tags": tag} if tag else {}
    photo = _aa_image(w, h, bg, shapes, cache=tag is None)
    if photo is not None:
        canvas._aa_photo = photo      # ссылка, чтобы изображение не удалил сборщик мусора
        canvas.create_image(0, 0, anchor="nw", image=photo, **kw)
        return
    for sh in shapes:
        if sh[0] == "rrect":
            _round_rect(canvas, sh[1], sh[2], sh[3], sh[4], sh[5], fill=sh[6] or "", outline=sh[7] or "", **kw)
        elif sh[0] == "circle":
            canvas.create_oval(sh[1] - sh[3], sh[2] - sh[3], sh[1] + sh[3], sh[2] + sh[3],
                               fill=sh[4] or "", outline=sh[5] or "", **kw)
        elif sh[0] == "arc":
            # В Tk углы идут против часовой стрелки, в Pillow – по часовой.
            canvas.create_arc(sh[1] - sh[3], sh[2] - sh[3], sh[1] + sh[3], sh[2] + sh[3], start=-sh[5],
                              extent=sh[5] - sh[4], style="arc", width=sh[6], outline=sh[7], **kw)
        elif sh[0] == "poly":
            canvas.create_polygon(*sh[1], fill=sh[2], outline=sh[2], **kw)
        elif sh[0] == "line":
            canvas.create_line(sh[1], sh[2], sh[3], sh[4], width=sh[5], fill=sh[6], capstyle="round", **kw)


class W11Toggle(tk.Canvas):
    """Переключатель как в Windows 11: включён – заливка акцентом и тёмный кружок справа."""
    def __init__(self, parent, pal, variable, command=None, bg=None):
        super().__init__(parent, width=46, height=24, bg=bg or pal["card"], highlightthickness=0,
                         bd=0, cursor="hand2", takefocus=1)
        self.pal, self.var, self.command, self.enabled = pal, variable, command, True
        self._bg = bg or pal["card"]
        self.bind("<Button-1>", self._click)
        self.bind("<space>", self._click)
        _track_focus(self)
        self._trace = variable.trace_add("write", lambda *a: self._draw())
        self.bind("<Destroy>", lambda e: self._untrace(), add="+")
        self._draw()

    def _untrace(self):
        try:
            self.var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _click(self, event=None):
        if not self.enabled:
            return "break"
        self.focus_set()
        self.var.set(not self.var.get())
        if self.command:
            self.command()
        return "break"

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.configure(cursor="hand2" if self.enabled else "arrow")
        self._draw()

    def _draw(self):
        p = self.pal
        self.delete("all")
        on = bool(self.var.get())
        if on:
            track = p["accent"] if self.enabled else p["disabled"]
            shapes = [("rrect", 1, 1, 45, 23, 11, track, None),
                      ("circle", 34, 12, 7, p["on_accent"] if self.enabled else self._bg, None)]
        else:
            line = p["off"] if self.enabled else p["disabled"]
            shapes = [("rrect", 1, 1, 45, 23, 11, self._bg, line), ("circle", 12, 12, 5, line, None)]
        if self._ring and self.enabled:
            shapes.append(("rrect", 0, 0, 46, 24, 12, None, p["text"]))
        _paint(self, 46, 24, self._bg, shapes)


class W11Slider(tk.Canvas):
    """Ползунок: заполненная часть дорожки – акцентом, на бегунке акцентная точка. Работает и с клавиатурой."""
    PAD = 11

    def __init__(self, parent, pal, variable, from_=0, to=100, width=210, command=None, bg=None):
        super().__init__(parent, width=width, height=26, bg=bg or pal["card"], highlightthickness=0,
                         bd=0, cursor="hand2", takefocus=1)
        self.pal, self.var, self.lo, self.hi, self.command = pal, variable, from_, to, command
        self._bg = bg or pal["card"]
        self.enabled = True
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._mouse)
        self.bind("<B1-Motion>", self._mouse)
        for key, delta in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1),
                           ("<Prior>", 10), ("<Next>", -10)):
            self.bind(key, lambda e, d=delta: self._nudge(d))
        _track_focus(self)
        self._trace = variable.trace_add("write", lambda *a: self._draw())
        self.bind("<Destroy>", lambda e: self._untrace(), add="+")

    def _untrace(self):
        try:
            self.var.trace_remove("write", self._trace)
        except Exception:
            pass

    def _value(self):
        try:
            return max(self.lo, min(self.hi, int(self.var.get())))
        except (tk.TclError, ValueError):
            return self.lo

    def _set(self, value):
        value = max(self.lo, min(self.hi, int(value)))
        if value != self._value():
            self.var.set(value)
            if self.command:
                self.command()

    def _mouse(self, event):
        if not self.enabled:
            return
        self.focus_set()
        span = max(1, (self.winfo_width() or int(self["width"])) - 2 * self.PAD)
        self._set(round(self.lo + (event.x - self.PAD) / span * (self.hi - self.lo)))

    def _nudge(self, delta):
        if self.enabled:
            self._set(self._value() + delta)
        return "break"

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.configure(cursor="hand2" if self.enabled else "arrow")
        self._draw()

    def _draw(self):
        p = self.pal
        self.delete("all")
        actual = self.winfo_width()   # до показа окна winfo_width() равен 1 – берём заданную ширину
        w = max(2 * self.PAD + 2, actual if actual > 1 else int(self["width"]))
        span = max(1, w - 2 * self.PAD)
        x = self.PAD + span * (self._value() - self.lo) / (self.hi - self.lo)
        cy = 13
        accent = p["accent"] if self.enabled else p["disabled"]
        ring = p["text"] if (self._ring and self.enabled) else p["field_border"]
        shapes = [("line", self.PAD, cy, w - self.PAD, cy, 4, p["thumb"] if self.enabled else p["field_border"])]
        if x > self.PAD:
            shapes.append(("line", self.PAD, cy, x, cy, 4, accent))
        shapes += [("circle", x, cy, 9, p["field"], ring), ("circle", x, cy, 5, accent, None)]
        _paint(self, w, 26, self._bg, shapes)


class W11Button(tk.Canvas):
    """Кнопка со скруглёнными углами. kind: 'accent' (главная) или 'default'."""
    def __init__(self, parent, pal, text, command, kind="default", bg=None, padx=18, pady=7, min_width=0):
        self.pal, self.command, self.kind, self._text = pal, command, kind, text
        self._bg = bg or pal["card"]
        self.font = tkfont.Font(family=UI_FONT, size=10)
        self.padx, self.pady, self.min_width = padx, pady, min_width
        w, h = self._size()
        super().__init__(parent, width=w, height=h, bg=bg or pal["card"], highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self._state = "normal"
        self.enabled = True
        self.bind("<Enter>", lambda e: self._set_state("hover"))
        self.bind("<Leave>", lambda e: self._set_state("normal"))
        self.bind("<ButtonPress-1>", lambda e: (self.focus_set(), self._set_state("pressed")))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Return>", lambda e: self._invoke())
        self.bind("<space>", lambda e: self._invoke())
        _track_focus(self)
        self._draw()

    def _size(self):
        return (max(self.min_width, self.font.measure(self._text) + 2 * self.padx),
                self.font.metrics("linespace") + 2 * self.pady)

    def set_text(self, text):
        self._text = text
        w, h = self._size()
        self.configure(width=w, height=h)
        self._draw()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.configure(cursor="hand2" if self.enabled else "arrow")
        self._draw()

    def _set_state(self, state):
        if self._state != state:
            self._state = state
            self._draw()

    def _release(self, event):
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self._set_state("hover" if inside else "normal")
        if inside:
            self._invoke()

    def _invoke(self):
        if self.enabled and self.command:
            self.command()

    def _draw(self):
        p = self.pal
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        if self.kind == "accent":
            fill = {"normal": p["accent"], "hover": p["accent_hover"], "pressed": p["accent"]}[self._state]
            outline, fg = fill, p["on_accent"]
        else:
            fill = {"normal": p["button"], "hover": p["button_hover"], "pressed": p["pressed"]}[self._state]
            outline, fg = p["field_border"], p["text"]
        if not self.enabled:
            fill, outline, fg = p["card"], p["field_border"], p["disabled"]
        elif self._ring:
            outline = p["text"]
        _paint(self, w, h, self._bg, [("rrect", 0, 0, w, h, 6, fill, outline)])
        self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self.font)


class W11NavItem(tk.Canvas):
    """Пункт бокового меню: выбранный отмечен плашкой и акцентной полоской слева, как в Параметрах Windows 11."""
    def __init__(self, parent, pal, text, command, bg=None):
        super().__init__(parent, height=40, bg=bg or pal["bg"], highlightthickness=0, bd=0,
                         cursor="hand2", takefocus=1)
        self.pal, self.command, self._text = pal, command, text
        self._bg = bg or pal["bg"]
        self.font = tkfont.Font(family=UI_FONT, size=11)
        self.selected = False
        self.hover = False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: (self.focus_set(), self.command()))
        self.bind("<Return>", lambda e: self.command())
        self.bind("<space>", lambda e: self.command())
        _track_focus(self)

    def _set_hover(self, value):
        self.hover = value
        self._draw()

    def set_selected(self, value):
        self.selected = bool(value)
        self._draw()

    def _draw(self):
        p = self.pal
        self.delete("all")
        actual = self.winfo_width()
        w = max(20, actual if actual > 1 else 200)
        shapes = []
        if self.selected or self.hover:
            shapes.append(("rrect", 4, 3, w - 4, 37, 6, p["nav_selected"] if self.selected else p["nav_hover"], None))
        if self.selected:
            shapes.append(("line", 8, 12, 8, 28, 3, p["accent"]))
        if self._ring:
            shapes.append(("rrect", 4, 3, w - 4, 37, 6, None, p["muted"]))
        _paint(self, w, 40, self._bg, shapes)
        self.create_text(24, 20, text=self._text, anchor="w", font=self.font, fill=p["text"])


class W11Icon(tk.Canvas):
    """Маленький значок 28×28: 'refresh' (проверка обновлений), 'warn' (треугольник с восклицательным знаком)
    или 'report' (облачко с восклицательным знаком).
    С command ведёт себя как кнопка с подсветкой при наведении."""
    SIZE = 28
    _ring = False

    def __init__(self, parent, pal, icon, command=None, bg=None, size=None):
        size = size or self.SIZE   # размер задаётся только для значка 'report'; остальные нарисованы под 28
        super().__init__(parent, width=size, height=size, bg=bg or pal["bg"], highlightthickness=0,
                         bd=0, cursor="hand2" if command else "arrow", takefocus=1 if command else 0)
        self.size = size
        self.pal, self.icon, self.command, self._bg = pal, icon, command, bg or pal["bg"]
        self.hover = False
        self.busy = False
        if command:
            self.bind("<Enter>", lambda e: self._set_hover(True))
            self.bind("<Leave>", lambda e: self._set_hover(False))
            self.bind("<Button-1>", lambda e: self._invoke())
            self.bind("<Return>", lambda e: self._invoke())
            self.bind("<space>", lambda e: self._invoke())
            _track_focus(self)
        self._draw()

    def _set_hover(self, value):
        self.hover = value
        self._draw()

    def set_busy(self, busy):
        self.busy = bool(busy)
        self._draw()

    def _invoke(self):
        if self.command and not self.busy:
            self.command()

    def _draw(self):
        p = self.pal
        self.delete("all")
        shapes = []
        if self.command and (self.hover or self._ring) and not self.busy:
            shapes.append(("rrect", 0, 0, self.size, self.size, 6, p["nav_hover"], None))
        if self.icon == "refresh":
            color = p["disabled"] if self.busy else (p["text"] if self.hover else p["muted"])
            cx = cy = 14
            r, a1 = 6.5, 320
            shapes.append(("arc", cx, cy, r, 30, a1, 2, color))
            t_ = math.radians(a1)
            px, py = cx + r * math.cos(t_), cy + r * math.sin(t_)       # конец дуги
            tx, ty = -math.sin(t_), math.cos(t_)                         # касательная (по часовой)
            nx, ny = math.cos(t_), math.sin(t_)                          # радиус наружу
            tip = (px + tx * 4.2, py + ty * 4.2)
            b1 = (px - tx * 0.6 + nx * 3.6, py - ty * 0.6 + ny * 3.6)
            b2 = (px - tx * 0.6 - nx * 3.6, py - ty * 0.6 - ny * 3.6)
            shapes.append(("poly", (tip[0], tip[1], b1[0], b1[1], b2[0], b2[1]), color))
        elif self.icon == "report":   # облачко с «!»; знак рисуем цветом фона, чтобы он выглядел вырезом
            color = p["text"] if self.hover else p["muted"]
            cut = p["nav_hover"] if self.hover else self._bg
            # Рисунок задан на сетке 24×24 так, чтобы границы знака «!» попадали точно на пиксели (ось x=12, толщина 2):
            # при дробных координатах тонкий вырез получал размытые края и лишние светлые пиксели.
            k = self.size / 24.0
            shapes.append(("rrect", 2 * k, 3 * k, 22 * k, 19 * k, 5 * k, color, None))
            shapes.append(("poly", (6 * k, 17 * k, 6 * k, 22.5 * k, 12 * k, 17 * k), color))
            shapes.append(("rrect", 11 * k, 7 * k, 13 * k, 12 * k, 0.5 * k, cut, None))   # палочка «!»
            shapes.append(("rrect", 11 * k, 14 * k, 13 * k, 16 * k, 0.5 * k, cut, None))  # точка «!»
        else:   # warn: треугольник и восклицательный знак рисуем фигурами (шрифтовой «!» выходил за основание)
            shapes.append(("poly", (14, 4.5, 24.5, 22.5, 3.5, 22.5), p["warn"]))
            shapes.append(("line", 14, 10.6, 14, 15.6, 2.2, "#000000"))
            shapes.append(("circle", 14, 18.9, 1.35, "#000000", None))
        _paint(self, self.size, self.size, self._bg, shapes)


class W11Row:
    """Строка внутри карточки: слева заголовок и пояснение, справа элемент управления (self.right)."""
    def __init__(self, wrap, left, right, title_label, desc_label):
        self.wrap, self.left, self.right = wrap, left, right
        self.title_label, self.desc_label = title_label, desc_label

    def show(self):
        self.wrap.grid()

    def hide(self):
        self.wrap.grid_remove()

    def set_visible(self, visible):
        self.show() if visible else self.hide()

    def set_dim(self, dim, pal):
        """Приглушает заголовок строки (когда её элемент отключён)."""
        if self.title_label is not None:
            self.title_label.configure(fg=pal["disabled"] if dim else pal["text"])


class W11Card(tk.Canvas):
    """Карточка со скруглёнными углами и рамкой. Строки добавляются через add_row()."""
    INSET = 3

    def __init__(self, parent, pal):
        super().__init__(parent, bg=pal["bg"], highlightthickness=0, bd=0, height=10)
        self.pal = pal
        self.body = tk.Frame(self, bg=pal["card"])
        self.body.columnconfigure(0, weight=1)
        self._win = self.create_window(self.INSET, self.INSET, window=self.body, anchor="nw")
        self._rows = 0
        self.bind("<Configure>", self._on_canvas)
        self.body.bind("<Configure>", self._on_body)

    def _on_canvas(self, event):
        self.itemconfigure(self._win, width=max(1, event.width - 2 * self.INSET))
        self._redraw()

    def _on_body(self, event):
        self.configure(height=event.height + 2 * self.INSET)

    def _redraw(self):
        self.delete("bg")
        w, h = self.winfo_width(), self.winfo_height()
        if w > 4 and h > 4:
            _paint(self, w, h, self.pal["bg"], [("rrect", 0, 0, w, h, 8, self.pal["card"], self.pal["border"])], tag="bg")
            self.tag_lower("bg")

    def reorder(self, wraps):
        """Переставляет готовые строки без пересоздания виджетов: ничего не мигает."""
        for n, wrap in enumerate(wraps):
            wrap.grid_configure(row=n)
            if n:
                wrap.divider.pack(fill="x", before=wrap.inner)
            else:
                wrap.divider.pack_forget()

    def add_row(self, title=None, desc=None, desc_color=None):
        p = self.pal
        n, self._rows = self._rows, self._rows + 1
        wrap = tk.Frame(self.body, bg=p["card"])
        wrap.grid(row=n, column=0, sticky="ew")
        wrap.divider = tk.Frame(wrap, height=1, bg=p["divider"])   # черта над строкой; у первой скрыта
        if n > 0:
            wrap.divider.pack(fill="x")
        wrap.inner = inner = tk.Frame(wrap, bg=p["card"])
        inner.pack(fill="x", padx=16, pady=9)
        right = tk.Frame(inner, bg=p["card"])
        right.pack(side="right", padx=(16, 0))
        left = tk.Frame(inner, bg=p["card"])
        left.pack(side="left", fill="x", expand=True)
        title_label = desc_label = None
        if title:
            title_label = tk.Label(left, text=title, bg=p["card"], fg=p["text"], font=(UI_FONT, 10),
                                   anchor="w", justify="left", wraplength=300)
            title_label.pack(anchor="w")
        if desc:
            desc_label = tk.Label(left, text=desc, bg=p["card"], fg=desc_color or p["muted"],
                                  font=(UI_FONT, 9), anchor="w", justify="left", wraplength=300)
            desc_label.pack(anchor="w", pady=(2, 0))
        if title_label or desc_label:
            labels = [lbl for lbl in (title_label, desc_label) if lbl is not None]
            left.bind("<Configure>", lambda e, ls=labels: [l.configure(wraplength=max(120, e.width - 4)) for l in ls])
        return W11Row(wrap, left, right, title_label, desc_label)


class W11Page(tk.Frame):
    """Колонка страницы: заголовки разделов и карточки (через grid, чтобы блоки можно было скрывать и показывать)."""
    def __init__(self, parent, pal):
        super().__init__(parent, bg=pal["bg"])
        self.pal = pal
        self.columnconfigure(0, weight=1)
        self._n = 0

    def _place(self, widget, pady):
        widget.grid(row=self._n, column=0, sticky="ew", pady=pady)
        self._n += 1
        return widget

    def title(self, text):
        return self._place(tk.Label(self, text=text, bg=self.pal["bg"], fg=self.pal["text"],
                                    font=(UI_FONT_SEMIBOLD, 20), anchor="w"), (0, 12))

    def section(self, text):
        return self._place(tk.Label(self, text=text, bg=self.pal["bg"], fg=self.pal["text"],
                                    font=(UI_FONT_SEMIBOLD, 11), anchor="w"), (14, 6))

    def card(self):
        return self._place(W11Card(self, self.pal), (0, 0))

    def gap(self, px=16):
        return self._place(tk.Frame(self, height=px, bg=self.pal["bg"]), 0)

    def holder(self):
        """Пустой контейнер на всю ширину страницы: в нём содержимое можно пересобирать (например, список)."""
        frame = tk.Frame(self, bg=self.pal["bg"])
        frame.columnconfigure(0, weight=1)
        return self._place(frame, 0)


def ui_entry(parent, pal, textvariable=None, width=8, justify="left"):
    return tk.Entry(parent, textvariable=textvariable, width=width, justify=justify, bg=pal["field"],
                    fg=pal["text"], insertbackground=pal["text"], relief="flat", bd=0,
                    highlightthickness=1, highlightbackground=pal["field_border"],
                    highlightcolor=pal["accent"], disabledbackground=pal["card"],
                    disabledforeground=pal["disabled"], selectbackground=pal["accent"],
                    selectforeground=pal["on_accent"], font=(UI_FONT, 10))

def ui_combo(parent, values, variable, width=22):
    combo = ttk.Combobox(parent, style="W11.TCombobox", textvariable=variable, values=values,
                         state="readonly", width=width, font=(UI_FONT, 10))

    def release_focus(event):
        # После выбора значения фокус возвращается окну: рамка фокуса и подсветка текста не остаются на списке.
        event.widget.selection_clear()
        event.widget.winfo_toplevel().focus_set()
    combo.bind("<<ComboboxSelected>>", release_focus, add="+")
    return combo

def ui_label(parent, pal, text, muted=False, bold=False, size=10, bg=None, **kw):
    return tk.Label(parent, text=text, bg=bg or pal["card"], fg=pal["muted"] if muted else pal["text"],
                    font=(UI_FONT_SEMIBOLD if bold else UI_FONT, size), **kw)

def ui_toggle(parent, pal, variable, command=None, bg=None):
    """Переключатель с подписью «Вкл/Выкл» справа, как в Параметрах Windows 11."""
    frame = tk.Frame(parent, bg=bg or pal["card"])
    state_var = tk.StringVar()

    def refresh(*_):
        state_var.set(t("toggle_on") if variable.get() else t("toggle_off"))
    label = tk.Label(frame, textvariable=state_var, bg=bg or pal["card"], fg=pal["text"],
                     font=(UI_FONT, 10), width=5, anchor="w")
    toggle = W11Toggle(frame, pal, variable, command=command, bg=bg)
    label.pack(side="right", padx=(8, 0))
    toggle.pack(side="right")
    trace = variable.trace_add("write", refresh)
    frame.bind("<Destroy>", lambda e: _safe_untrace(variable, trace), add="+")
    refresh()
    frame.toggle = toggle
    return frame

def _safe_untrace(variable, trace):
    try:
        variable.trace_remove("write", trace)
    except Exception:
        pass

_FRAME_MS = 15      # пауза между кадрами плавной прокрутки
_EASE = 0.35        # какую долю оставшегося пути проходим за кадр

def _page_size(canvas):
    """(высота содержимого, высота видимой части) в пикселях."""
    box = canvas.bbox("all")
    return (box[3] - box[1] if box else 0), canvas.winfo_height()

def _scroll_later(canvas, steps):
    """Щелчки колеса сдвигают цель, а страница плавно доезжает до неё за несколько кадров."""
    total, view = _page_size(canvas)
    if total <= view:                       # всё помещается – крутить нечего (сам Tk такой сдвиг позволяет)
        _stop_scroll(canvas)
        canvas.yview_moveto(0)
        return
    target = getattr(canvas, "_scroll_target", None)
    start = round(canvas.yview()[0] * total) if target is None else target
    canvas._scroll_target = max(0, min(total - view, start + steps * max(1, view // 10)))   # шаг как у Tk
    if target is None:
        canvas._scroll_job = canvas.after(1, _scroll_frame, canvas)

def _scroll_frame(canvas):
    total, view = _page_size(canvas)
    if total <= view:
        _stop_scroll(canvas)
        canvas.yview_moveto(0)
        return
    target = min(canvas._scroll_target, total - view)
    current = round(canvas.yview()[0] * total)
    left = target - current
    step = int(left * _EASE) or (1 if left > 0 else -1)
    if abs(left) <= 1:
        step = left
    canvas.yview_moveto((current + step) / total)
    if step == left or round(canvas.yview()[0] * total) == current:    # доехали или дальше некуда
        canvas._scroll_target = None
    else:
        canvas._scroll_job = canvas.after(_FRAME_MS, _scroll_frame, canvas)

def _stop_scroll(canvas):
    if getattr(canvas, "_scroll_target", None) is not None:
        canvas.after_cancel(canvas._scroll_job)
        canvas._scroll_target = None

def _on_scrollbar(canvas, *args):
    if args[0] == "scroll" and args[2] == "units":
        _scroll_later(canvas, int(args[1]))
    else:                       # ползунок тащат мышью – идём за ним сразу, без доводки
        _stop_scroll(canvas)
        canvas.yview(*args)

def ui_bind_wheel(widget, canvas):
    """Прокрутка страницы колесом мыши над любым вложенным виджетом."""
    widget._wheel_canvas = canvas      # чтобы привязать колесо и к виджетам, созданным позже (ui_rebind_wheel)
    def on_wheel(event):
        _scroll_later(canvas, int(-event.delta / 120) or (-1 if event.delta > 0 else 1))
        return "break"
    widget.bind("<MouseWheel>", on_wheel, add="+")
    for child in widget.winfo_children():
        ui_bind_wheel(child, canvas)

def ui_rebind_wheel(widget):
    """Привязывает колесо к заново созданному виджету на уже настроенной странице."""
    parent = widget.master
    while parent is not None and not hasattr(parent, "_wheel_canvas"):
        parent = parent.master
    if parent is not None:
        ui_bind_wheel(widget, parent._wheel_canvas)

def _set_composited(widget, on):
    """WS_EX_COMPOSITED: Windows собирает окно со всеми вложенными виджетами в буфере и выводит целиком –
    без этого при прокрутке остаются полосы. Включаем только пока на странице есть полоса прокрутки."""
    try:
        user32 = ctypes.windll.user32
        user32.GetAncestor.restype = ctypes.c_void_p
        hwnd = ctypes.c_void_p(user32.GetAncestor(ctypes.c_void_p(widget.winfo_id()), 2))   # GA_ROOT
        style = user32.GetWindowLongW(hwnd, -20)                                            # GWL_EXSTYLE
        new = style | 0x02000000 if on else style & ~0x02000000
        if new != style:
            user32.SetWindowLongW(hwnd, -20, new)
    except AttributeError:   # не Windows
        pass

def ui_scrolled_page(window, pal, page_factory):
    """Прокручиваемая страница. Возвращает (page, canvas, update_scroll)."""
    holder = tk.Frame(window, bg=pal["bg"])
    holder.pack(side="top", fill="both", expand=True)
    canvas = tk.Canvas(holder, bg=pal["bg"], highlightthickness=0, bd=0)
    scrollbar = ttk.Scrollbar(holder, orient="vertical", style="W11.Vertical.TScrollbar",
                              command=lambda *args: _on_scrollbar(canvas, *args))
    canvas.configure(yscrollcommand=scrollbar.set)
    outer = tk.Frame(canvas, bg=pal["bg"])
    outer.columnconfigure(0, weight=1)
    win_id = canvas.create_window(0, 0, window=outer, anchor="nw")
    page = page_factory(outer)
    page.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 20))
    state = {"scroll": None}

    def update_scroll(event=None):
        canvas.configure(scrollregion=canvas.bbox("all"))
        need = outer.winfo_reqheight() > canvas.winfo_height() > 1
        if need != state["scroll"]:
            state["scroll"] = need
            _set_composited(canvas, need)
            if need:
                scrollbar.pack(side="right", fill="y")
            else:
                scrollbar.pack_forget()
                canvas.yview_moveto(0)
    canvas.pack(side="left", fill="both", expand=True)
    outer.bind("<Configure>", update_scroll)
    canvas.bind("<Configure>", lambda e: (canvas.itemconfigure(win_id, width=e.width), update_scroll()))
    return page, canvas, update_scroll, holder
