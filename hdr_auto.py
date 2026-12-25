"""Авто-HDR для игр: список недавних игр, HDR-сессии, быстрый наблюдатель за запуском процессов, запомненная
игра для меню трея.

Для игр из списка с включённым переключателем HDR включается при запуске игры и возвращается в прежнее
состояние после её закрытия. HDR включает быстрый наблюдатель за процессами (launch_watcher, ещё до окна игры)
или, если он не успел, шаг step() основного цикла по окну. Всё это идёт под game_state_lock, поэтому с режимами
монитора не конфликтует: пока HDR-сессия активна, игровой режим не применяется (в HDR монитор блокирует эти
настройки). Запомненная игра для меню трея (current_game) ведётся тем же шагом.

Модуль не вызывает Windows напрямую: всё нужное приходит снаружи через configure() (основной файл подставляет
свои функции, а в тестах – заглушки), поэтому логика проверяется тестами на любой системе.
"""
import os
import threading
import time

# ----- зависимости: значения по умолчанию ничего не делают; основной файл подставляет настоящие через configure()
log = lambda message: None
t = lambda key, **kwargs: key
save_settings = lambda: None
show_notification = lambda message, error=False: None
normalize_process_name = lambda name: name
game_state_lock = threading.Lock()                     # общая блокировка решений о режиме и HDR
is_stopping = lambda: False                            # программа закрывается
get_process_name = lambda hwnd: None
is_game_window = lambda hwnd, ignore_custom=False, process_name=None: False
is_media_player_name = lambda name: False
list_windowed_processes = lambda: []
is_hdr_enabled = lambda force_refresh=False, method=None: "error"   # "hdr" / "ok" / "error"
is_hdr_blocked = lambda force_refresh=False: (False, "")
hdr_cache_lock = threading.Lock()
hdr_method_cache = {}
reset_confirmed_hdr = lambda: None
apply_mode_settings = lambda index: None
get_current_mode_index = lambda: 0
dc_set_hdr = lambda enable, verify: (False, "не настроено")   # включить/выключить HDR; verify(enable) ждёт смену состояния
tray_refresh = lambda: None                            # пересобрать меню трея
is_custom_excluded = lambda key: False                 # игра в своих исключениях (если они включены)
custom_exclusions_enabled = lambda: False
excluded_names = lambda: []                            # имена процессов из своих исключений
GAME_THRESHOLD = 2                                     # сколько секунд подряд игра в фокусе, чтобы считаться запущенной
winapi = None                                          # winapi_games (в тестах – заглушка)
icons = None                                           # icon_cache.IconCache

_DEPENDENCIES = {"log", "t", "save_settings", "show_notification", "normalize_process_name", "game_state_lock",
                 "is_stopping", "get_process_name", "is_game_window", "is_media_player_name",
                 "list_windowed_processes", "is_hdr_enabled", "is_hdr_blocked", "hdr_cache_lock",
                 "hdr_method_cache", "reset_confirmed_hdr", "apply_mode_settings", "get_current_mode_index",
                 "dc_set_hdr", "tray_refresh", "is_custom_excluded", "custom_exclusions_enabled", "excluded_names",
                 "GAME_THRESHOLD", "winapi", "icons"}


def configure(**dependencies):
    """Подставляет зависимости из основного файла (имена – из _DEPENDENCIES)."""
    unknown = set(dependencies) - _DEPENDENCIES
    if unknown:
        raise TypeError(f"неизвестные зависимости: {sorted(unknown)}")
    globals().update(dependencies)


# ----- состояние и настройки
# ===== Авто-HDR для игр =====
HDR_GAMES_MAX = 20                 # сколько недавних игр хранится в списке
HDR_RELEASE_GRACE = 3.0            # сколько секунд ждать, если у живой игры пропали все окна (её окно могло пересоздаваться)
HDR_RESTART_WAIT = 1.0             # сколько секунд ждать после закрытия игры: вдруг это перезапуск процесса
HDR_VERIFY_TIMEOUT = 6.0           # сколько секунд ждать, пока Windows применит смену HDR
HDR_NOTE_SAVE_INTERVAL = 3600      # повторный запуск уже первой в списке игры пишем в файл не чаще, чем раз в час
hdr_auto_enabled = False           # главный переключатель (по умолчанию выключен)
# Недавние игры, новые сверху: [{"name": "game.exe", "hdr": False, "last_seen": unix-время}]. Хранится в настройках.
hdr_games = []
hdr_games_lock = threading.RLock()
# True, пока HDR включили мы и ещё не вернули: хранится в настройках, чтобы после сбоя или завершения процесса
# программа при следующем запуске вернула HDR, а не оставила его включённым навсегда.
hdr_owned = False
hdr_recovery_pending = False       # при запуске в настройках был hdr_owned – разобраться в первом шаге цикла
hdr_session = None                 # активная HDR-сессия: {"hwnd", "pid", "name", "we_enabled", "lost_since"}
hdr_failed_hwnd = None             # окно, для которого включить HDR не удалось: для него работает обычная логика режимов
hdr_trigger = {"hwnd": None, "count": 0, "noted": None}
HDR_LAUNCH_POLL = 0.25             # как часто быстрый наблюдатель смотрит, не появился ли процесс игры из списка
HDR_IDLE_POLL = 1.0                # а так он ждёт, пока авто-HDR выключен или ни у одной игры HDR не выбран
HDR_START_WINDOW_TIMEOUT = 120.0   # сессия, начатая по процессу, ждёт первое окно игры не дольше стольких секунд
hdr_launch_seen = None             # pid процессов, уже виденных наблюдателем; None – наблюдение не идёт
# Запущенная сейчас игра для меню трея (в том числе уже добавленная в свои исключения): {"name": ключ (имя exe в нижнем
# регистре), "display": имя как у процесса, "hwnd", "pid", "lost_since", "hbitmap": значок для меню или None}.
# Хранится, пока процесс жив: при клике по трею активно окно панели задач, а не игры.
current_game = None


def _sanitize_hdr_games(raw):
    """Список недавних игр из файла настроек: только корректные записи, без повторов, с тем же пределом, что в _trim_list."""
    result, seen = [], set()
    for item_ in raw:
        if not isinstance(item_, dict):
            continue
        name = normalize_process_name(item_.get("name"))
        if not name or name in seen:
            continue
        seen.add(name)
        last = item_.get("last_seen")
        result.append({
            "name": name,
            "hdr": item_.get("hdr") is True,
            "last_seen": float(last) if isinstance(last, (int, float)) and not isinstance(last, bool) else None,
        })
    _trim_list(result)
    return result


def launch_watcher():
    """Поток быстрого наблюдателя за запуском игр (см. launch_watch_step)."""
    while not is_stopping():
        watching = False
        try:
            watching = launch_watch_step()
        except Exception as e:
            log(f"HDR-авто: ошибка наблюдателя: {e}")
        time.sleep(HDR_LAUNCH_POLL if watching else HDR_IDLE_POLL)


def _pid_alive(pid, name=None):
    """Жив ли процесс pid (и тот ли это exe, если передано name – ключ вида "game.exe"), по снимку списка процессов.
    Процесс игры не открываем: ни хэндла, ни прав доступа. Процесс без потоков – уже завершившийся, которого пока
    держит чей-то хэндл. Пустой снимок (сбой) – «не знаю»: считаем живым, чтобы не вернуть HDR зря."""
    table = winapi.process_table_cached()
    if not table:
        return True
    entry = table.get(pid)
    if entry is None or entry[1] == 0:
        return False
    return name is None or normalize_process_name(entry[0]) == name

def _hdr_entry(name):
    """Запись списка недавних игр по имени процесса (нижний регистр) или None."""
    if not name:
        return None
    with hdr_games_lock:
        for g in hdr_games:
            if g["name"] == name:
                return g
    return None

def note_launch(name):
    """Запоминает запуск игры: она становится первой в списке недавних. True, если список стоит сохранить в файл."""
    now = time.time()
    with hdr_games_lock:
        position = next((i for i, g in enumerate(hdr_games) if g["name"] == name), None)
        if position is None:
            entry = {"name": name, "hdr": False, "last_seen": now}
            changed = True
        else:
            entry = hdr_games.pop(position)
            changed = position != 0 or (now - (entry.get("last_seen") or 0)) >= HDR_NOTE_SAVE_INTERVAL
            entry["last_seen"] = now
        hdr_games.insert(0, entry)
        if _trim_games():
            changed = True
    return changed

def _trim_list(games):
    """Держит список в пределах HDR_GAMES_MAX, вытесняя самые давние игры без HDR. Игры с включённым HDR не удаляются
    никогда, самая свежая (индекс 0) тоже – поэтому список бывает длиннее предела. True, если что-то вытеснено."""
    trimmed = False
    for i in range(len(games) - 1, 0, -1):
        if len(games) <= HDR_GAMES_MAX:
            break
        if not games[i]["hdr"]:
            del games[i]
            trimmed = True
    return trimmed

def _trim_games():
    """_trim_list для списка недавних игр. Вызывать под hdr_games_lock."""
    return _trim_list(hdr_games)

def find_unreal_exe(path):
    """Игры на Unreal: exe в корне – только запускатель, а работает <Игра>\\Binaries\\Win64\\*-Shipping.exe.
    Возвращает такие файлы рядом с выбранным exe (пустой список – это не Unreal). Смотрим только имена в папках."""
    def entries(folder):
        try:
            return {name.lower(): os.path.join(folder, name) for name in os.listdir(folder)}
        except OSError:
            return {}
    top = entries(os.path.dirname(path))
    if "engine" not in top:      # без папки Engine рядом не гадаем: это может быть общая папка с разными играми
        return []
    found = []
    for name, folder in sorted(top.items()):
        if name == "engine":     # там служебные программы движка
            continue
        for platform in ("win64", "wingdk"):
            binaries = entries(entries(entries(folder).get("binaries", folder + os.sep + "-")).get(platform, folder + os.sep + "-")) \
                if os.path.isdir(folder) else {}
            found += [full for exe, full in sorted(binaries.items()) if exe.endswith("-shipping.exe")]
    return found

def add_game(name, hdr=True):
    """Добавляет игру в список вручную (из окна настроек) наверх; даты запуска у неё нет. Если игра уже есть, меняет
    только переключатель HDR. True, если список изменился."""
    with hdr_games_lock:
        entry = _hdr_entry(name)
        if entry is not None:
            changed = entry["hdr"] != bool(hdr)
            entry["hdr"] = bool(hdr)
            return changed
        hdr_games.insert(0, {"name": name, "hdr": bool(hdr), "last_seen": None})
        _trim_games()
        return True

def claims(hwnd):
    """True, если HDR для этого окна ведёт авто-HDR (сессия идёт, или игра из списка с включённым HDR ждёт запуска
    сессии): режимы монитора тогда не применяем. Окно, для которого HDR включить не удалось, не считается."""
    if hdr_session is not None:
        return True
    if not hdr_auto_enabled or not hwnd or hwnd == hdr_failed_hwnd or not _hdr_watched_names():
        return False   # ни у одной игры HDR не выбран: процесс окна ради этого не открываем
    entry = _hdr_entry(normalize_process_name(get_process_name(hwnd) or ""))
    return bool(entry and entry["hdr"])

def _hdr_cache_invalidate():
    """После смены HDR прежние результаты проверки недействительны."""
    with hdr_cache_lock:
        hdr_method_cache.clear()

def _hdr_state_now():
    """Свежее состояние HDR: "hdr" / "ok" / "error"."""
    _hdr_cache_invalidate()
    return is_hdr_enabled(force_refresh=True, method="windows")

def _hdr_wait_for(enable):
    """Ждёт, пока Windows применит смену HDR (она занимает секунду-две). True, если состояние стало нужным."""
    want = "hdr" if enable else "ok"
    deadline = time.time() + HDR_VERIFY_TIMEOUT
    while True:
        time.sleep(0.5)
        if _hdr_state_now() == want:
            return True
        if time.time() >= deadline:
            return False

def _hdr_reapply_mode_later():
    """После выключения HDR монитору нужно время вернуться в SDR; затем повторяем запись текущего режима –
    так же, как это делается после сохранения настроек."""
    def worker():
        time.sleep(1.5)
        try:
            with game_state_lock:
                if hdr_session is not None:
                    return
                blocked, _ = is_hdr_blocked(force_refresh=True)
                if not blocked:
                    apply_mode_settings(get_current_mode_index())
        except Exception as e:
            log(f"HDR-авто: не удалось повторно применить режим: {e}")
    threading.Thread(target=worker, daemon=True).start()

def _hdr_restore(quiet=False):
    """Возвращает HDR, который включили мы. True – после этого HDR на нашей совести больше нет.
    Если пользователь сам успел выключить HDR, не трогаем его."""
    global hdr_owned
    state = _hdr_state_now()
    if state == "ok":
        log("HDR-авто: HDR уже выключен (скорее всего, вручную) – не трогаем")
        done = True
    elif state == "hdr":
        ok, detail = dc_set_hdr(False, _hdr_wait_for)
        if ok:
            log(f"HDR-авто: HDR выключен ({detail})")
            if not quiet:
                show_notification(t("notif_hdr_auto_off"))
                _hdr_reapply_mode_later()
            done = True
        else:
            log(f"HDR-авто: не удалось выключить HDR ({detail})")
            if not quiet:
                show_notification(t("notif_hdr_auto_off_failed"), error=True)
            done = False
    else:
        log("HDR-авто: состояние HDR прочитать не удалось – оставляем как есть")
        done = False
    if done and hdr_owned:
        hdr_owned = False
        save_settings()
    _hdr_cache_invalidate()
    reset_confirmed_hdr()
    return done

def _hdr_session_start(hwnd, key, name, pid=None):
    """Игра из списка запущена: включаем HDR и открываем сессию. Вызывать под game_state_lock.
    Если игру заметили по процессу, ещё до окна (быстрый наблюдатель), hwnd=None и передан pid."""
    global hdr_session, hdr_failed_hwnd, hdr_owned
    session = {"hwnd": hwnd, "pid": pid or (winapi.window_pid(hwnd) if hwnd else None), "name": key,
               "we_enabled": False, "lost_since": None, "had_window": hwnd is not None}
    # Процессы с тем же именем, уже идущие рядом с игрой (фоновые помощники), её перезапуском не считаются.
    session["others"] = {p for p, n in winapi.running_processes().items()
                         if p != session["pid"] and normalize_process_name(n) == key}
    state = _hdr_state_now()
    log(f"HDR-авто: игра {name} из списка, HDR сейчас: {state}")
    if state == "hdr":
        # Уже включён: вручную или нами до перезапуска. В первом случае не трогаем, во втором вернём после игры.
        session["we_enabled"] = hdr_owned
        hdr_session = session
        log("HDR-авто: HDR уже включён – " + ("вернём после закрытия игры" if hdr_owned else "не трогаем"))
        return
    if state != "ok":
        hdr_failed_hwnd = hwnd
        log("HDR-авто: состояние HDR прочитать не удалось – HDR для этой игры не включаем")
        show_notification(t("notif_hdr_auto_failed", name=name), error=True)
        return
    # Флаг «HDR включили мы» пишем до самого включения: если программа упадёт между ними, при следующем запуске
    # она всё равно вернёт HDR.
    hdr_owned = True
    save_settings()
    ok, detail = dc_set_hdr(True, _hdr_wait_for)
    _hdr_cache_invalidate()
    if ok:
        session["we_enabled"] = True
        hdr_session = session
        reset_confirmed_hdr()
        log(f"HDR-авто: HDR включён для {name} ({detail})")
        show_notification(t("notif_hdr_auto_on", name=name))
    else:
        hdr_owned = False
        save_settings()
        hdr_failed_hwnd = hwnd
        log(f"HDR-авто: не удалось включить HDR для {name} ({detail})")
        show_notification(t("notif_hdr_auto_failed", name=name), error=True)

def _hdr_session_end(reason):
    """Закрывает сессию и, если HDR включили мы, возвращает его. Вызывать под game_state_lock."""
    global hdr_session
    session, hdr_session = hdr_session, None
    if session is None:
        return
    log(f"HDR-авто: сессия {session['name']} завершена ({reason})")
    if session["we_enabled"]:
        _hdr_restore()

_GAME_CLOSED = "игра закрыта"

def _tracked_gone_reason(s):
    """None, пока игра из записи s (сессия или запомненная игра) на месте; иначе причина, по которой её больше нет.
    Если её окно пересоздали, переходим на новое; если у живого процесса пропали все окна, ждём HDR_RELEASE_GRACE секунд."""
    pid = s["pid"]
    # Пока окно игры на месте, она жива: список процессов не нужен. Окно проверяем вместе с владельцем: номера окон
    # Windows переиспользует, и чужое окно с тем же номером не должно считаться игрой.
    hwnd_ok = bool(s["hwnd"] and winapi.is_window(s["hwnd"]) and (not pid or winapi.window_pid(s["hwnd"]) == pid))
    if hwnd_ok:
        s["lost_since"] = None
        s["had_window"] = True
        return None
    alive = bool(pid) and _pid_alive(pid, s["name"])
    if alive:
        windows = winapi.pid_windows(pid)
        if windows:
            s["hwnd"] = windows[0]
            s["lost_since"] = None
            s["had_window"] = True
            return None
    else:
        return _GAME_CLOSED
    # Сессию, начатую по появлению процесса (до окна), окно может ждать долго: игра ещё грузится.
    grace = HDR_RELEASE_GRACE if s.get("had_window", True) else HDR_START_WINDOW_TIMEOUT
    now = time.time()
    if s["lost_since"] is None:
        s["lost_since"] = now
        return None
    if now - s["lost_since"] >= grace:
        return "у игры не осталось окон" if s.get("had_window", True) else "игра так и не показала окно"
    return None

def _hdr_session_check():
    """Раз в секунду, пока HDR-сессия идёт: жива ли игра."""
    session = hdr_session
    reason = _tracked_gone_reason(session)
    if reason == _GAME_CLOSED:
        # Игра могла перезапустить свой процесс: если процесс с тем же именем есть (или появится за
        # HDR_RESTART_WAIT), сессия переходит на него и HDR не переключается.
        pid = next((p for p, n in winapi.running_processes().items()
                    if p != session["pid"] and p not in session["others"]
                    and normalize_process_name(n) == session["name"]), None)
        if pid:
            session.update(pid=pid, hwnd=None, had_window=False, lost_since=None, dead_since=None)
            log(f"HDR-авто: {session['name']} перезапущена (pid {pid}) – HDR не переключаем")
            return
        now = time.time()
        if session.get("dead_since") is None:
            session["dead_since"] = now
        if now - session["dead_since"] < HDR_RESTART_WAIT:
            return
    if reason:
        _hdr_session_end(reason)

def _current_game_check():
    """Сбрасывает запомненную игру, когда она закрылась."""
    global current_game
    game = current_game
    if game is None:
        return
    reason = _tracked_gone_reason(game)
    if reason:
        log(f"Игра {game['display']} больше не запущена ({reason}) – убрана из меню трея")
        current_game = None
        tray_refresh()

def _current_game_set(hwnd, key, name):
    """Запоминает подтверждённую игру для меню трея. Меню пересобираем, только когда игра сменилась."""
    global current_game
    pid = winapi.window_pid(hwnd)
    game = current_game
    if game is not None and game["name"] == key and game["pid"] == pid:
        if game["hwnd"] != hwnd:
            game["hwnd"], game["lost_since"] = hwnd, None
        return
    hbitmap = None
    try:
        hbitmap = _game_menu_bitmap(key, hwnd)
    except Exception as e:
        log(f"Не удалось получить значок игры: {e}")
    current_game = {"name": key, "display": name, "hwnd": hwnd, "pid": pid, "lost_since": None, "hbitmap": hbitmap}
    log(f"Запущена игра: {name}")
    tray_refresh()

def toggle_game(key):
    """Переключает авто-HDR у игры (записи в списке при необходимости создаётся). Возвращает новое значение."""
    with hdr_games_lock:
        entry = _hdr_entry(key)
        if entry is None:
            note_launch(key)
            entry = _hdr_entry(key)
        entry["hdr"] = not entry["hdr"]
        value = entry["hdr"]
    save_settings()
    # Выключили у игры, которая сейчас идёт: HDR надо вернуть (отдельный поток: берёт game_state_lock).
    threading.Thread(target=settings_changed, daemon=True).start()
    return value

# ----- тексты и состояние пунктов меню трея
def tray_has_game():
    return current_game is not None

def _center_title(title, ref_texts, measure):
    """Добавляет название игры пробелы слева, чтобы оно стояло по центру строки шириной с самый широкий пункт меню.
    Меню Windows выравнивает текст только по левому краю, поэтому это приближение. Не вышло измерить – название как есть."""
    try:
        title_width = measure(title)
        space_width = measure(" ")
        widest = max((measure(text) or 0) for text in ref_texts)
        if not title_width or not space_width or widest <= title_width:
            return title
        count = min(60, int(round((widest - title_width) / 2 / space_width)))
        return " " * count + title
    except Exception:
        return title

def tray_game_title():
    game = current_game
    if game is None:
        return ""
    title = game["display"] if game.get("hbitmap") else "\U0001F3AE " + game["display"]
    others = [t("menu_about"), t("menu_settings"), t("menu_exit"), tray_hdr_text()]
    if tray_exclusion_visible():
        others.append(tray_exclusion_text())
    title = _center_title(title, others, winapi.menu_text_width)
    return title.replace("&", "&&")   # & в тексте меню Windows означает подчёркнутую клавишу

def tray_game_bitmap():
    game = current_game
    return game.get("hbitmap") if game else None

def tray_hdr_text():
    game = current_game
    if game is None:
        return ""
    if is_custom_excluded(game["name"]):
        return t("tray_game_hdr_excluded")
    if not hdr_auto_enabled:
        return t("tray_game_hdr_off")
    return t("tray_game_hdr")

def tray_hdr_enabled():
    game = current_game
    return bool(game) and hdr_auto_enabled and not is_custom_excluded(game["name"])

def tray_hdr_checked():
    game = current_game
    entry = _hdr_entry(game["name"]) if game else None
    return bool(entry and entry["hdr"])

def tray_exclusion_visible():
    game = current_game
    return bool(game) and custom_exclusions_enabled()

def tray_exclusion_text():
    game = current_game
    if game is not None and is_custom_excluded(game["name"]):
        return t("tray_game_unexclude")
    return t("tray_game_exclude")

def tray_menu_items(menu_item, menu, on_hdr, on_exclusion):
    """Пункты меню трея про запущенную игру: название со значком (по клику ничего не происходит), линия, авто-HDR,
    исключения, линия. menu_item и menu – классы pystray. Когда игры нет, все пункты скрыты, а лишние линии
    pystray убирает сам."""
    header = menu_item(lambda tray_item: tray_game_title(), None, visible=lambda tray_item: tray_has_game())
    header.menu_bitmap = tray_game_bitmap
    return [
        header,
        menu.SEPARATOR,
        menu_item(lambda tray_item: tray_hdr_text(), on_hdr,
                  checked=lambda tray_item: tray_hdr_checked(),
                  enabled=lambda tray_item: tray_hdr_enabled(),
                  visible=lambda tray_item: tray_has_game()),
        menu_item(lambda tray_item: tray_exclusion_text(), on_exclusion,
                  visible=lambda tray_item: tray_exclusion_visible()),
        menu.SEPARATOR,
    ]

def _hdr_recover_after_restart():
    """Программу запустили после того, как она включила HDR и не успела вернуть (сбой, завершение процесса).
    Если игра из списка ещё запущена, оставляем HDR: его вернёт обычная сессия. Иначе возвращаем сразу."""
    if not hdr_owned:
        return
    if hdr_auto_enabled:
        running = {normalize_process_name(n) for n, _title in list_windowed_processes()}
        with hdr_games_lock:
            still_running = [g["name"] for g in hdr_games if g["hdr"] and g["name"] in running]
        if still_running:
            log(f"HDR-авто: после прошлого запуска HDR включён, игра {still_running[0]} ещё запущена – оставляем")
            return
    log("HDR-авто: после прошлого запуска HDR остался включённым – возвращаем")
    _hdr_restore()

def step(hwnd):
    """Раз в секунду из monitor_loop под game_state_lock. Запоминает запущенную игру для меню трея, записывает запуски
    в список недавних, открывает HDR-сессию для игры из списка с включённым HDR, ведёт и закрывает её.
    Ошибка здесь не должна останавливать основной цикл."""
    global hdr_recovery_pending, hdr_failed_hwnd
    if is_stopping():
        return   # программа закрывается: HDR уже вернул shutdown(), заново включать его нельзя
    try:
        if hdr_failed_hwnd is not None and not winapi.is_window(hdr_failed_hwnd):
            hdr_failed_hwnd = None   # номера окон Windows переиспользует: пометка действует, пока живо само окно
        if hdr_recovery_pending:
            hdr_recovery_pending = False
            _hdr_recover_after_restart()
        _current_game_check()
        name = key = None
        if hwnd:
            name = get_process_name(hwnd)
            # Медиаплееры идут своим путём (проверка HDR по яркости), в этот список не попадают. Свои исключения
            # здесь не учитываем: добавленная в них игра остаётся в меню трея, откуда её можно убрать из исключений.
            if name and not is_media_player_name(name) and is_game_window(hwnd, ignore_custom=True, process_name=name):
                key = normalize_process_name(name)
        confirmed = False
        if not key:
            hdr_trigger["hwnd"], hdr_trigger["count"] = None, 0
        else:
            # Игру считаем подтверждённой так же, как в monitor_loop: GAME_THRESHOLD секунд подряд в фокусе.
            if hdr_trigger["hwnd"] != hwnd:
                hdr_trigger["hwnd"], hdr_trigger["count"] = hwnd, 0
            hdr_trigger["count"] += 1
            confirmed = hdr_trigger["count"] >= GAME_THRESHOLD
        if confirmed:
            _current_game_set(hwnd, key, name)
            if not is_custom_excluded(key):
                # Запуск игры = новый процесс: по pid, а не по окну (окно игра может пересоздавать, а номер окна
                # Windows переиспользует).
                launch_id = winapi.window_pid(hwnd) or hwnd
                if hdr_trigger["noted"] != launch_id:
                    hdr_trigger["noted"] = launch_id
                    if note_launch(key):
                        save_settings()
        if hdr_session is not None:
            _hdr_session_check()
            return
        if not hdr_auto_enabled or not _hdr_watched_names():
            return   # авто-HDR выключен или ни у одной игры не выбран: дальше проверять нечего
        # Сессию открываем для игры в фокусе или для запомненной (её могли свернуть, или HDR у неё включили
        # из меню трея, когда активным было окно панели задач).
        target = None
        if confirmed and not is_custom_excluded(key):
            target = (hwnd, key, name)
        elif current_game is not None and not is_custom_excluded(current_game["name"]):
            target = (current_game["hwnd"], current_game["name"], current_game["display"])
        if target is None or target[0] == hdr_failed_hwnd:
            return
        entry = _hdr_entry(target[1])
        if entry and entry["hdr"]:
            _hdr_session_start(*target)
    except Exception as e:
        log(f"HDR-авто: ошибка: {e}")

def settings_changed():
    """После смены настроек, списка или исключений: если сессия больше не нужна (автоматика выключена, у игры выключен
    HDR, она удалена из списка или добавлена в исключения), закрываем её и возвращаем HDR. Вызывать из отдельного
    потока, не из UI и не из monitor_loop: берёт game_state_lock."""
    try:
        with game_state_lock:
            session = hdr_session
            if session is None:
                return
            entry = _hdr_entry(session["name"])
            if hdr_auto_enabled and entry and entry["hdr"] and not is_custom_excluded(session["name"]):
                return
            _hdr_session_end("отключено в настройках")
    except Exception as e:
        log(f"HDR-авто: ошибка при смене настроек: {e}")

def _hdr_watched_names():
    """Игры, для которых сейчас нужен авто-HDR: имена процессов (нижний регистр)."""
    with hdr_games_lock:
        return {g["name"] for g in hdr_games if g["hdr"] and not is_custom_excluded(g["name"])}

def launch_watch_step():
    """Один проход быстрого наблюдателя; True, если наблюдение идёт (есть что искать), иначе False – тогда поток
    ждёт дольше. Игра обычно определяет HDR при запуске, а по окну её подтверждают только
    через пару секунд – поздно. Поэтому за процессами игр из списка следим отдельно и включаем HDR, как только процесс
    появился (до окна). Процессы, уже идущие в момент начала наблюдения, запуском не считаются."""
    global hdr_launch_seen
    if is_stopping() or not hdr_auto_enabled:
        hdr_launch_seen = None
        return False
    watched = _hdr_watched_names()
    if not watched:
        hdr_launch_seen = None   # ни одной игры с HDR: список процессов не запрашиваем вообще
        return False
    processes = winapi.running_processes()   # {pid: имя в нижнем регистре}
    if hdr_launch_seen is None:
        hdr_launch_seen = set(processes)
        return True
    new = [(pid, name) for pid, name in processes.items() if pid not in hdr_launch_seen]
    hdr_launch_seen = set(processes)
    session = hdr_session
    if session is not None and session.get("dead_since") is not None:
        with game_state_lock:           # игра закрылась: ждём перезапуск чаще, чем раз в секунду
            if hdr_session is session:
                _hdr_session_check()
        return True
    if not new or hdr_session is not None:
        return True
    for pid, name in new:
        key = normalize_process_name(name)
        if key not in watched:
            continue
        with game_state_lock:
            if hdr_session is None and hdr_auto_enabled and not is_stopping():
                log(f"HDR-авто: запущен процесс {key} (pid {pid}) – включаем HDR до появления окна")
                _hdr_session_start(None, key, key, pid=pid)
        break
    return True

def shutdown():
    """Выход из программы: если HDR включили мы, возвращаем его (без уведомлений – программа закрывается)."""
    try:
        got = game_state_lock.acquire(timeout=5)
        try:
            if hdr_owned:
                log("HDR-авто: выход из программы – возвращаем HDR")
                _hdr_restore(quiet=True)
        finally:
            if got:
                game_state_lock.release()
    except Exception as e:
        log(f"HDR-авто: ошибка при выходе: {e}")


def _game_menu_bitmap(key, hwnd):
    """HBITMAP со значком игры для пункта меню трея или None. Значок берётся из кэша на диске."""
    png = icons.get(key, hwnd)
    if not png:
        return None
    try:
        stamp = os.path.getmtime(png)
    except OSError:
        return None
    cached = _menu_bitmaps.get(key)
    if cached and cached[0] == stamp:
        return cached[1]
    result = None
    try:
        result = winapi.menu_bitmap_from_png(png)
    except Exception as e:
        log(f"Не удалось подготовить значок игры для меню: {e}")
    _menu_bitmaps[key] = (stamp, result)
    return result

_menu_bitmaps = {}   # ключ игры -> (время файла значка, HBITMAP или None). HBITMAP не освобождаем: он крошечный, а меню может ещё на него ссылаться.


def icon_cleanup():
    """Чистит кэш значков: остаются игры из списка недавних, из своих исключений (их значки нужны меню трея) и
    запущенная сейчас. Вызывать из отдельного потока (при запуске и после смены списка в настройках)."""
    try:
        with hdr_games_lock:
            keep = {g["name"] for g in hdr_games}
        keep.update(excluded_names())
        game = current_game
        if game is not None:
            keep.add(game["name"])
        removed = icons.cleanup(keep)
        if removed:
            log(f"Кэш значков: удалено неиспользуемых файлов: {removed}")
    except Exception as e:
        log(f"Кэш значков: не удалось очистить: {e}")


# ----- настройки и запуск (то, что основной файл вызывает целиком)
def _background(target):
    threading.Thread(target=target, daemon=True).start()


def snapshot_games():
    """Копия списка недавних игр (для окна настроек)."""
    with hdr_games_lock:
        return [dict(g) for g in hdr_games]


def is_enabled():
    return hdr_auto_enabled


def load_settings(data):
    """Читает свои ключи из словаря настроек; повреждённые значения пропускает."""
    global hdr_auto_enabled, hdr_owned, hdr_recovery_pending
    if isinstance(data.get('hdr_auto_enabled'), bool):
        hdr_auto_enabled = data['hdr_auto_enabled']
    if isinstance(data.get('hdr_games'), list):
        with hdr_games_lock:
            hdr_games[:] = _sanitize_hdr_games(data['hdr_games'])
    if data.get('hdr_owned') is True:
        hdr_owned = True
        hdr_recovery_pending = True


def settings_data():
    """Свои ключи для файла настроек."""
    return {'hdr_auto_enabled': hdr_auto_enabled, 'hdr_games': snapshot_games(), 'hdr_owned': hdr_owned}


def apply_ui_changes(enabled, flags, removed, added=()):
    """Применяет правки из окна настроек: enabled – главный переключатель, flags – {имя игры: HDR вкл/выкл},
    removed – имена игр, убранных из списка, added – имена игр, добавленных вручную. Затем закрывает ставшую ненужной
    HDR-сессию и чистит значки. За время, пока окно было открыто, список мог пополниться играми, поэтому
    меняется только то, что тронул пользователь."""
    global hdr_auto_enabled
    hdr_auto_enabled = bool(enabled)
    with hdr_games_lock:
        hdr_games[:] = [g for g in hdr_games if g["name"] not in removed]
        for g in hdr_games:
            if g["name"] in flags:
                g["hdr"] = bool(flags[g["name"]])
        for name in added:
            add_game(name, flags.get(name, True))
    _after_changes()


def reset():
    """Сброс настроек: автоматика выключена, список пуст."""
    global hdr_auto_enabled
    hdr_auto_enabled = False
    with hdr_games_lock:
        hdr_games.clear()


def _after_changes():
    _background(settings_changed)   # идущую HDR-сессию закроет, вернув HDR (берёт game_state_lock – не из UI-потока)
    _background(icon_cleanup)
    tray_refresh()                  # пункты игры в меню трея зависят от настроек


def after_settings_saved():
    """Основной файл зовёт после сброса настроек и других правок, которые могли сделать сессию или значки ненужными."""
    _background(settings_changed)
    _background(icon_cleanup)


def start_background():
    """Запускает фоновые потоки: быстрый наблюдатель за процессами и очистку кэша значков."""
    _background(launch_watcher)
    _background(icon_cleanup)
