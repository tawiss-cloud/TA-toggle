"""Иконка трея на pystray с двумя доработками меню для Windows: значок игры у пункта (через hbmpItem) и отложенная
пересборка меню, пока оно открыто. Отдельный модуль, потому что опирается на внутренние методы pystray."""
import pystray

log = lambda message: None   # основной файл подставляет свой журнал


class TrayIcon(pystray.Icon):
    """pystray.Icon с доработками меню: значок игры у пункта (через hbmpItem) и отложенная пересборка меню, пока оно
    открыто (иначе DestroyMenu сработал бы по показанному меню). Если внутренности pystray другие, доработки просто
    не срабатывают, меню остаётся обычным."""
    _menu_open = False
    _menu_dirty = False

    def _create_menu_item(self, *args, **kwargs):
        menu_item = super()._create_menu_item(*args, **kwargs)
        try:
            descriptor = args[0] if args else kwargs.get("descriptor")
            getter = getattr(descriptor, "menu_bitmap", None)
            hbitmap = getter() if getter else None
            if hbitmap:
                menu_item.fMask |= 0x00000080   # MIIM_BITMAP
                menu_item.hbmpItem = hbitmap
        except Exception as e:
            log(f"Не удалось добавить значок в пункт меню: {e}")
        return menu_item

    def _on_notify(self, wparam, lparam):
        if lparam != 0x0205:   # WM_RBUTTONUP: показ меню
            return super()._on_notify(wparam, lparam)
        self._menu_open = True
        try:
            return super()._on_notify(wparam, lparam)
        finally:
            self._menu_open = False
            if self._menu_dirty:
                self._menu_dirty = False
                try:
                    super().update_menu()
                except Exception as e:
                    log(f"Не удалось обновить меню трея: {e}")

    def update_menu(self):
        if self._menu_open:
            self._menu_dirty = True
            return
        super().update_menu()
