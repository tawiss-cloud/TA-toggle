"""Реестр простых настроек программы: флаги, числа с диапазоном и выбор из списка.

Каждая настройка объявляется одной строкой в SPECS: имя, значение по умолчанию и, если нужно, допустимые значения.
Загрузка из файла (с проверкой), запись, сброс к умолчанию и защита от опечаток в имени получаются автоматически.
Добавить новую простую настройку = одна строка здесь + переменная в окне настроек + подписи в TRANSLATIONS.

Сложные настройки (режимы монитора, горячая клавиша, привязка монитора, списки) сюда не входят: у них своя логика
загрузки в основном файле.

Значения читают и меняют как атрибуты: cfg.auto_switch_enabled, cfg.media_delay_seconds = 5.
"""

NOTIFICATION_STYLES = ("win10", "win11", "off")   # стиль всплывающего окна: прямые углы / скруглённые / не показывать
THEMES = ("dark", "light", "system")              # тема окон

_INVALID = object()


class Setting:
    """Описание одной настройки. Тип проверки выбирается по значению по умолчанию: bool -> только True/False,
    int -> целое в границах minimum..maximum, choices -> одно из перечисленных значений."""

    __slots__ = ("name", "default", "minimum", "maximum", "choices")

    def __init__(self, name, default, minimum=None, maximum=None, choices=None):
        self.name, self.default, self.minimum, self.maximum, self.choices = name, default, minimum, maximum, choices

    def parse(self, value):
        """Проверенное значение или _INVALID."""
        if self.choices is not None:
            return value if value in self.choices else _INVALID
        if isinstance(self.default, bool):
            return value if isinstance(value, bool) else _INVALID
        if isinstance(self.default, int):
            if isinstance(value, bool) or not isinstance(value, int):
                return _INVALID
            if (self.minimum is not None and value < self.minimum) or (self.maximum is not None and value > self.maximum):
                return _INVALID
            return value
        return _INVALID


SPECS = (
    Setting("auto_switch_enabled", True),                              # автоматическое переключение по играм
    Setting("media_players_enabled", True),                            # учитывать медиаплееры
    Setting("media_delay_seconds", 2, minimum=1, maximum=60),          # через сколько секунд плеер считается запущенным
    Setting("icon_color_enabled", False),                              # цвет центра значка в трее зависит от режима
    Setting("notification_style", "win10", choices=NOTIFICATION_STYLES),
    Setting("ui_theme", "dark", choices=THEMES),
    Setting("advanced_settings_enabled", False),                       # показывать страницу «Дополнительно»
    Setting("debug_enabled", False),                                   # журнал в консоль и в файл
    Setting("halo_enabled", False),                                    # Halo Control: общий переключатель обоих режимов
    Setting("custom_exclusions_enabled", False),                       # свои исключения действуют
)


class Settings:
    """Значения настроек из SPECS. Неизвестное имя при чтении или записи – ошибка (ловит опечатки)."""

    def __init__(self, specs=SPECS):
        object.__setattr__(self, "_specs", {spec.name: spec for spec in specs})
        object.__setattr__(self, "_values", {spec.name: spec.default for spec in specs})
        # name -> функция без аргументов: значение для настроек старой версии, где этого ключа ещё не было
        object.__setattr__(self, "legacy", {})

    def __getattr__(self, name):
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(f"неизвестная настройка: {name}") from None

    def __setattr__(self, name, value):
        if name not in self._specs:
            raise AttributeError(f"неизвестная настройка: {name}")
        self._values[name] = value

    def names(self):
        return list(self._specs)

    def load(self, data):
        """Читает значения из словаря файла настроек. Неверное или отсутствующее значение не меняет текущее, кроме
        настроек с запасным значением в legacy: для них берётся оно."""
        for name, spec in self._specs.items():
            parsed = spec.parse(data.get(name))
            if parsed is not _INVALID:
                self._values[name] = parsed
            elif name in self.legacy:
                self._values[name] = self.legacy[name]()

    def dump(self):
        """Словарь для файла настроек."""
        return dict(self._values)

    def reset(self):
        """Все настройки реестра – к значениям по умолчанию."""
        for name, spec in self._specs.items():
            self._values[name] = spec.default
