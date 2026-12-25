"""Кэш значков игр: PNG-файлы на диске.

Модуль не знает про Windows: достать значок из exe умеет функция extract_png, которую передаёт вызывающий.
Значок достаётся один раз и хранится max_age секунд; пока файл свежий, процесс игры не открывается
и значок из exe не извлекается.
"""
import os
import re
import time

DEFAULT_MAX_AGE = 30 * 24 * 3600   # раз в 30 дней значок обновляем (игра могла получить новый)
DEFAULT_SIZE = 32                  # сторона квадрата в кэше; в меню и настройках значок уменьшается
FRESH_FILE_GRACE = 60              # файлы моложе стольких секунд очистка не трогает


def straight_rgba(color, mask):
    """BGRA цветной части значка и маски (32 бита на пиксель; в маске непрозрачному пикселю соответствует чёрный)
    -> RGBA с обычным (не предумноженным) альфа-каналом. Если у значка есть собственный альфа-канал, берём его,
    иначе строим прозрачность по маске."""
    out = bytearray(len(color))
    has_alpha = any(color[i] for i in range(3, len(color), 4))
    for i in range(0, len(color) - 3, 4):
        if has_alpha:
            a = color[i + 3]
        else:
            a = 0 if (mask[i] or mask[i + 1] or mask[i + 2]) else 255
        out[i], out[i + 1], out[i + 2], out[i + 3] = color[i + 2], color[i + 1], color[i], a
    return bytes(out)


def premultiply_bgra(bgra):
    """BGRA с обычным альфа-каналом -> BGRA с предумноженным (так Windows рисует прозрачность в меню)."""
    out = bytearray(len(bgra))
    for i in range(0, len(bgra) - 3, 4):
        a = bgra[i + 3]
        out[i] = bgra[i] * a // 255
        out[i + 1] = bgra[i + 1] * a // 255
        out[i + 2] = bgra[i + 2] * a // 255
        out[i + 3] = a
    return bytes(out)


class IconCache:
    """Кэш значков в папке directory.

    extract_png(exe_path, png, size) -> bool сохраняет значок exe в png.
    exe_path_for(handle) -> путь к exe процесса (вызывается, только если кэш не свежий).
    """

    def __init__(self, directory, extract_png=None, exe_path_for=None, log=None,
                 max_age=DEFAULT_MAX_AGE, size=DEFAULT_SIZE):
        self.directory = directory
        self.size = size
        self.max_age = max_age
        self._extract_png = extract_png
        self._exe_path_for = exe_path_for
        self._log = log or (lambda message: None)
        self._failed = set()   # ключи, для которых значок достать не вышло: в этом запуске заново не пробуем

    def file(self, key):
        """Файл кэша значка игры; key – имя процесса в нижнем регистре."""
        return os.path.join(self.directory, re.sub(r"[^\w.\-]", "_", key) + ".png")

    def _fresh(self, png):
        try:
            return time.time() - os.path.getmtime(png) < self.max_age
        except OSError:
            return False

    def get(self, key, handle=None):
        """Путь к PNG со значком игры в кэше или None. Пока файл свежий, процесс игры не открываем и значок не
        извлекаем. Если обновить не вышло, а старый файл есть, остаётся он."""
        png = self.file(key)
        if self._fresh(png):
            return png
        if key not in self._failed and handle and self._extract_png and self._exe_path_for:
            saved = False
            try:
                exe_path = self._exe_path_for(handle)
                saved = bool(exe_path) and bool(self._extract_png(exe_path, png, self.size))
            except Exception as e:
                self._log(f"Не удалось сохранить значок игры {key}: {e}")
            if not saved:
                self._failed.add(key)
        return png if os.path.isfile(png) else None

    def put(self, key, *exe_paths):
        """Сохраняет значок игры из указанного exe (игра не запущена). Пути пробуются по порядку. True, если вышло."""
        for exe_path in exe_paths:
            try:
                if self._extract_png and self._extract_png(exe_path, self.file(key), self.size):
                    self._failed.discard(key)
                    return True
            except Exception as e:
                self._log(f"Не удалось сохранить значок игры {key}: {e}")
        return False

    def cleanup(self, keep_keys):
        """Удаляет из кэша значки игр, которых нет в keep_keys (имена процессов), и недокачанные .tmp. Файлы моложе
        минуты не трогаем: значок мог только что сохраниться для игры, которую ещё не успели записать в список.
        Чужие файлы (не .png и не .png.tmp) тоже остаются. Возвращает число удалённых файлов."""
        try:
            names = os.listdir(self.directory)
        except OSError:
            return 0
        keep = {os.path.basename(self.file(key)) for key in keep_keys}
        removed = 0
        for name in names:
            if name in keep or not name.endswith((".png", ".png.tmp")):
                continue
            path = os.path.join(self.directory, name)
            try:
                if time.time() - os.path.getmtime(path) < FRESH_FILE_GRACE:
                    continue
                os.remove(path)
                removed += 1
            except OSError:
                pass
        return removed
