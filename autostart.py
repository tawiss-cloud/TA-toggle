"""Автозапуск с Windows: ярлык в папке автозагрузки пользователя (shell:startup), права администратора не нужны.

Ярлык создаётся напрямую через COM (IShellLinkW) – без PowerShell и сторонних модулей. Источник истины – сама папка
автозагрузки: файл можно удалить вручную или отключить в «Диспетчере задач → Автозагрузка».

Путь программы и рабочая папка приходят из основного файла (configure(script_path=..., app_dir=...)): в этом модуле
__file__ был бы путём модуля, а не программы. Состояние – autostart_target («программа|аргументы», для которых создан
ярлык: видно, что exe переименовали или перенесли) – входит в файл настроек через load_settings / settings_data.
"""
import ctypes
import ctypes.wintypes
import os
import sys

try:
    import winreg
except ImportError:   # не Windows (тесты): реестр подставляют заглушкой
    winreg = None

# ----- зависимости: значения по умолчанию ничего не делают; основной файл подставляет настоящие через configure()
log = lambda message: None
save_settings = lambda: None
script_path = ""   # основной файл программы (для запуска из скрипта)
app_dir = ""       # рабочая папка ярлыка

_DEPENDENCIES = {"log", "save_settings", "script_path", "app_dir"}


def configure(**dependencies):
    unknown = set(dependencies) - _DEPENDENCIES
    if unknown:
        raise TypeError(f"неизвестные зависимости: {sorted(unknown)}")
    globals().update(dependencies)


autostart_target = ""   # «программа|аргументы», для которых создан ярлык


def load_settings(data):
    global autostart_target
    if isinstance(data.get('autostart_target'), str):
        autostart_target = data['autostart_target']


def settings_data():
    return {'autostart_target': autostart_target}


AUTOSTART_LINK_NAME = "TA-toggle.lnk"
# Ярлык прежних версий: учитываем его и при сохранении заменяем новым (иначе программа стартовала бы дважды).
LEGACY_AUTOSTART_LINK_NAME = "Monitor Mode Switcher.lnk"
# Сюда «Диспетчер задач» записывает включение/выключение элементов папки автозагрузки.
_STARTUP_APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder"

_CLSID_SHELL_LINK = "{00021401-0000-0000-C000-000000000046}"
_IID_ISHELLLINK_W = "{000214F9-0000-0000-C000-000000000046}"
_IID_IPERSIST_FILE = "{0000010B-0000-0000-C000-000000000046}"
_CLSCTX_INPROC_SERVER = 1

class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.wintypes.DWORD), ("Data2", ctypes.wintypes.WORD),
                ("Data3", ctypes.wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

_ole32 = None

def _get_ole32():
    """ole32 с прототипами; создаётся при первом обращении, чтобы модуль импортировался и без Windows (тесты)."""
    global _ole32
    if _ole32 is None:
        lib = ctypes.WinDLL("ole32", use_last_error=True)
        lib.CoInitialize.argtypes = [ctypes.c_void_p]
        lib.CoInitialize.restype = ctypes.c_long
        lib.CoUninitialize.argtypes = []
        lib.CoUninitialize.restype = None
        lib.CLSIDFromString.argtypes = [ctypes.wintypes.LPCWSTR, ctypes.c_void_p]
        lib.CLSIDFromString.restype = ctypes.c_long
        lib.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD,
                                         ctypes.c_void_p, ctypes.c_void_p]
        lib.CoCreateInstance.restype = ctypes.c_long
        _ole32 = lib
    return _ole32

def _guid(text):
    g = _GUID()
    hr = _get_ole32().CLSIDFromString(text, ctypes.byref(g))
    if hr != 0:
        raise OSError(f"CLSIDFromString: 0x{hr & 0xFFFFFFFF:08X}")
    return g

def _com_method(ptr, index, *argtypes):
    """Метод COM-интерфейса по номеру в таблице виртуальных методов. Ошибочный HRESULT -> OSError."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)
    func = proto(vtbl[index])
    return lambda *args: func(ptr, *args)

def _com_release(ptr):
    if not ptr.value:
        return
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(ptr)

def _create_shortcut(link_path, target, arguments, working_dir, description):
    init_hr = _get_ole32().CoInitialize(None)
    need_uninit = init_hr in (0, 1)   # S_OK / S_FALSE; иначе (например, другая модель потоков) не трогаем
    shell_link = ctypes.c_void_p()
    persist_file = ctypes.c_void_p()
    try:
        hr = _get_ole32().CoCreateInstance(ctypes.byref(_guid(_CLSID_SHELL_LINK)), None, _CLSCTX_INPROC_SERVER,
                                     ctypes.byref(_guid(_IID_ISHELLLINK_W)), ctypes.byref(shell_link))
        if hr != 0:
            raise OSError(f"CoCreateInstance: 0x{hr & 0xFFFFFFFF:08X}")
        _com_method(shell_link, 20, ctypes.wintypes.LPCWSTR)(target)        # SetPath
        _com_method(shell_link, 11, ctypes.wintypes.LPCWSTR)(arguments)     # SetArguments
        _com_method(shell_link, 9, ctypes.wintypes.LPCWSTR)(working_dir)    # SetWorkingDirectory
        _com_method(shell_link, 7, ctypes.wintypes.LPCWSTR)(description)    # SetDescription
        _com_method(shell_link, 0, ctypes.c_void_p, ctypes.c_void_p)(       # QueryInterface(IPersistFile)
            ctypes.byref(_guid(_IID_IPERSIST_FILE)), ctypes.byref(persist_file))
        _com_method(persist_file, 6, ctypes.wintypes.LPCWSTR, ctypes.wintypes.BOOL)(link_path, True)  # Save
    finally:
        _com_release(persist_file)
        _com_release(shell_link)
        if need_uninit:
            _get_ole32().CoUninitialize()

def _autostart_link_path(name=AUTOSTART_LINK_NAME):
    startup = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                           "Start Menu", "Programs", "Startup")
    return os.path.join(startup, name)

def _autostart_target():
    """(программа, аргументы): для exe – он сам, для скрипта – pythonw.exe (без консольного окна) + путь к скрипту."""
    if getattr(sys, 'frozen', False):
        return sys.executable, ""
    interpreter = sys.executable
    pythonw = os.path.join(os.path.dirname(interpreter), "pythonw.exe")
    if os.path.basename(interpreter).lower() == "python.exe" and os.path.exists(pythonw):
        interpreter = pythonw
    return interpreter, f'"{os.path.abspath(script_path)}"'

def _delete_reg_value(key_path, value_name):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, value_name)
    except FileNotFoundError:
        pass   # ключа или значения и так нет

def _startup_approved_disabled(name=AUTOSTART_LINK_NAME):
    """True, если ярлык отключён в «Диспетчере задач → Автозагрузка» (первый байт значения нечётный)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _STARTUP_APPROVED_KEY, 0, winreg.KEY_READ) as key:
            data, _ = winreg.QueryValueEx(key, name)
        return bool(data) and (data[0] & 1) == 1
    except OSError:
        return False

def _remove_autostart_link(name):
    try:
        os.remove(_autostart_link_path(name))
    except FileNotFoundError:
        pass
    _delete_reg_value(_STARTUP_APPROVED_KEY, name)

def is_enabled():
    try:
        for name in (AUTOSTART_LINK_NAME, LEGACY_AUTOSTART_LINK_NAME):
            if os.path.exists(_autostart_link_path(name)):
                return not _startup_approved_disabled(name)
        return False
    except Exception as e:
        log(f"Ошибка проверки автозапуска: {e}")
        return False

def set_enabled(enabled):
    """Включает/выключает автозапуск. Возвращает (успех, текст_ошибки).
    При включении ярлык всегда пересоздаётся с текущим путём – так автозапуск не указывает на
    старый файл, если программу переименовали или перенесли. Ярлык прежней версии удаляется."""
    global autostart_target
    try:
        if enabled:
            link_path = _autostart_link_path()
            target, arguments = _autostart_target()
            os.makedirs(os.path.dirname(link_path), exist_ok=True)
            _create_shortcut(link_path, target, arguments, app_dir, "TA-toggle")
            log(f"Автозапуск включён: {link_path} -> {target} {arguments}".rstrip())
            _delete_reg_value(_STARTUP_APPROVED_KEY, AUTOSTART_LINK_NAME)   # снимаем «отключено в диспетчере задач»
            _remove_autostart_link(LEGACY_AUTOSTART_LINK_NAME)
            autostart_target = f"{target}|{arguments}"
        else:
            _remove_autostart_link(AUTOSTART_LINK_NAME)
            _remove_autostart_link(LEGACY_AUTOSTART_LINK_NAME)
            autostart_target = ""
            log("Автозапуск выключен")
        return True, ""
    except Exception as e:
        log(f"Ошибка изменения автозапуска: {e}")
        return False, str(e)

def migrate_legacy():
    """Прежняя версия создавала ярлык «Monitor Mode Switcher». Если автозапуск у пользователя был включён –
    заменяем его ярлыком TA-toggle; если был отключён в диспетчере задач – просто убираем прежний ярлык."""
    try:
        legacy = _autostart_link_path(LEGACY_AUTOSTART_LINK_NAME)
        if not os.path.exists(legacy):
            return
        if os.path.exists(_autostart_link_path()) or _startup_approved_disabled(LEGACY_AUTOSTART_LINK_NAME):
            _remove_autostart_link(LEGACY_AUTOSTART_LINK_NAME)
        else:
            if set_enabled(True)[0]:
                save_settings()
    except Exception as e:
        log(f"Ошибка переноса прежнего автозапуска: {e}")

def refresh_link():
    """При запуске: автозапуск включён, но ярлык создан для другого пути (exe переименовали или перенесли) –
    пересоздаём его, иначе переключатель в настройках показывал бы «Вкл», а программа не стартовала бы.
    Ярлык, отключённый в диспетчере задач или удалённый вручную, не трогаем (is_enabled() = False).
    Пока путь тот же, ярлык не перезаписывается."""
    try:
        if not is_enabled():
            return
        target, arguments = _autostart_target()
        if autostart_target == f"{target}|{arguments}":
            return
        log("Автозапуск: путь программы изменился – ярлык пересоздаётся")
        if set_enabled(True)[0]:
            save_settings()
    except Exception as e:
        log(f"Ошибка обновления ярлыка автозапуска: {e}")
