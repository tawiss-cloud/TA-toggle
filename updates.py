"""Проверка обновлений через GitHub: сравнение версий, запрос самой свежей версии, автопроверка раз в 14 дней.

Состояние (включена ли автопроверка, время последней проверки, найденная новая версия) хранится здесь и входит в
файл настроек через load_settings(data) / settings_data(). Основной файл подставляет свои функции и константы
через configure(); запрос в сеть можно заменить (github_get), поэтому логика проверяется тестами без интернета.
"""
import json
import re
import time
import urllib.error
import urllib.request

CHECK_INTERVAL = 14 * 24 * 3600   # автоматическая проверка – раз в 14 дней

# ----- зависимости: значения по умолчанию ничего не делают; основной файл подставляет настоящие через configure()
log = lambda message: None
t = lambda key, **kwargs: key
save_settings = lambda: None
show_notification = lambda message, error=False: None
app_version = "0.0"
github_repo = ""
github_get = None   # необязательная: github_get(путь) -> разобранный JSON; None – обычный запрос к api.github.com (в тестах подменяется)

_DEPENDENCIES = {"log", "t", "save_settings", "show_notification", "app_version", "github_repo"}   # основной файл передаёт все
_OPTIONAL = {"github_get"}


def configure(**dependencies):
    unknown = set(dependencies) - _DEPENDENCIES - _OPTIONAL
    if unknown:
        raise TypeError(f"неизвестные зависимости: {sorted(unknown)}")
    globals().update(dependencies)


# ----- состояние и настройки
auto_check = False    # автоматическая проверка обновлений (по умолчанию выключена)
last_check = 0.0      # время последней проверки (unix-секунды)
info = None           # {"version": ..., "url": ...} – найденная новая версия, пока она новее установленной


def parse_version(text):
    m = re.search(r"\d+(?:\.\d+)+", text or "")
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def version_newer(candidate, current):
    a, b = parse_version(candidate), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def load_settings(data):
    """Читает свои ключи из словаря настроек; повреждённые значения пропускает."""
    global auto_check, last_check, info
    auto_check = bool(data.get('auto_update_check', False))
    if isinstance(data.get('last_update_check'), (int, float)):
        last_check = float(data['last_update_check'])
    found = data.get('update_info')
    if (isinstance(found, dict) and isinstance(found.get('version'), str)
            and isinstance(found.get('url'), str) and version_newer(found['version'], app_version)):
        info = {'version': found['version'], 'url': found['url']}
    else:
        info = None


def settings_data():
    """Свои ключи для файла настроек."""
    return {'auto_update_check': auto_check, 'last_update_check': last_check, 'update_info': info}


def reset():
    global auto_check, last_check, info
    auto_check = False
    last_check = 0.0
    info = None


def set_auto_check(enabled):
    global auto_check
    auto_check = bool(enabled)


# ----- запрос и проверка
def _github_get(path):
    if github_get is not None:
        return github_get(path)
    req = urllib.request.Request(f"https://api.github.com/repos/{github_repo}{path}",
                                 headers={"User-Agent": f"TA-toggle/{app_version}",
                                          "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.load(resp)


def fetch_latest_version():
    """(версия, ссылка на страницу версии) самой свежей версии на GitHub; None, если версий там нет.
    Сначала смотрим опубликованные релизы, а если их нет – теги репозитория."""
    try:
        data = _github_get("/releases/latest")
        version = parse_version(data.get("tag_name", ""))
        if version:
            url = data.get("html_url") or f"https://github.com/{github_repo}/releases/tag/{data.get('tag_name')}"
            return ".".join(str(x) for x in version), url
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    best = None
    for tag in _github_get("/tags?per_page=50"):
        name = tag.get("name", "")
        if parse_version(name) and (best is None or version_newer(name, best)):
            best = name
    if best is None:
        return None
    return ".".join(str(x) for x in parse_version(best)), f"https://github.com/{github_repo}/releases/tag/{best}"


def check_for_update():
    """Сравнивает установленную версию с последней на GitHub и запоминает результат в настройках.
    Возвращает ("available", версия, ссылка), ("latest",) или ("error", текст)."""
    global last_check, info
    try:
        found = fetch_latest_version()
    except Exception as e:
        log(f"Проверка обновлений не удалась: {e}")
        return ("error", str(e))
    last_check = time.time()
    if found is None:   # в репозитории пока нет ни релизов, ни тегов – новее установленной ничего нет
        info = None
        save_settings()
        return ("latest",)
    version, url = found
    if version_newer(version, app_version):
        info = {"version": version, "url": url}
        save_settings()
        return ("available", version, url)
    info = None
    save_settings()
    return ("latest",)


def check_and_notify():
    """Проверка обновлений с всплывающим уведомлением, если найдена новая версия (для автопроверки)."""
    result = check_for_update()
    if result[0] == "available":
        show_notification(t("notif_update_available", version=result[1]))
    return result


def maybe_auto_check():
    """Автопроверка при запуске: если включена и с прошлой проверки прошло 14 дней. Нашли новую версию – уведомление."""
    if not auto_check:
        return
    elapsed = time.time() - last_check
    if 0 <= elapsed < CHECK_INTERVAL:
        return
    check_and_notify()
