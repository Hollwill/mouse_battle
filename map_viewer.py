"""Графический просмотрщик карты из local/map.json (снимок раунда игры).

Запуск: python map_viewer.py [путь_к_json]
Карта автообновляется каждые 0.5 с; при ошибке чтения файла повтор через 0.1 с.
При ошибке обработки снимок сохраняется в error_map.json рядом с исходным файлом.
Клавиша F5 или кнопка «Обновить» — перечитать файл немедленно.
Колесо мыши или прокрутка двумя пальцами — масштаб от точки под курсором.
Перетаскивание левой кнопкой — сдвиг карты, «Сброс вида» — вернуть исходный вид.
Кнопка «Сохранить дамп» записывает текущий снимок в папку local/.
При гибели мыши или смене раунда снимок автоматически сохраняется в local/
с суффиксом _death или _round_end.
Координаты клетки под курсором показываются в правой панели.
При обновлении данных вид карты не сдвигается; смена раунда сбрасывает вид.
Миникарта в левом нижнем углу — всё поле раунда с подписью размера и нумерованными
маркерами мышей; её геометрия фиксируется на раунд; жёлтая рамка — область просмотра.
Зелёная метка «Э» на карте и миникарте — примерный выход для эвакуации (центр поля).
Слева — журнал событий команды из /api/logs.

Поддерживаемые элементы: cells, walls, visibleCells, visibleWalls, mice, enemy, cheese, coins,
boots, belts, armors, caps, bags, traps, trapMemory, trapEvents, moves, walkedPaths,
mouseNumbers, remembered, roles, deadEnds.
"""

import json
import sys
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk

LOCAL_DIR = Path(__file__).with_name("local")
DEFAULT_MAP = LOCAL_DIR / "map.json"
ROUND_METADATA_KEYS = {"roundId", "turnNo", "nextTurnIn"}
MOUSE_LOG_KEYS = {"mouseLogs", "mouseLogsUnavailable"}


def _round_ended(data: dict) -> bool:
    return data.keys() - MOUSE_LOG_KEYS == ROUND_METADATA_KEYS

MOUSE_COLORS = ["#e74c3c", "#3498db", "#2ecc71", "#f39c12", "#9b59b6",
                "#1abc9c", "#e84393", "#fdcb6e"]
FACING_VECTORS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}

# ключ списка в json -> (буква на значке, цвет, русское название)
EQUIP_KINDS = {
    "boots": ("Б", "#8d6e63", "ботинки"),
    "belts": ("П", "#d35400", "пояс"),
    "armors": ("Д", "#607d8b", "доспех"),
    "caps": ("К", "#8e44ad", "кепка"),
}

# роль из снимка (ключ roles) -> (буква рядом с номером мыши, русское название)
ROLE_NAMES = {"scout": "разведчик", "carrier": "грузчик", "tank": "танк", "adc": "стрелок"}
ROLE_LETTERS = {"scout": "Р", "carrier": "Г", "tank": "Т", "adc": "С"}

# тип ловушки -> (буква на значке, цвет, русское название)
TRAP_STYLES = {
    "ball": ("Ш", "#e67e22", "шар"),
    "hatch": ("Л", "#795548", "люк"),
    "teleport": ("Т", "#9b59b6", "телепорт"),
    "unknown": ("!", "#e74c3c", "неизвестная ловушка"),
}
TRAP_INACTIVE_COLOR = "#9e9e9e"
TRAP_REACTIVATION_DELAY = 6  # цикл N+6 (src/domain/traps.py); viewer standalone — формула дублируется сознательно

AUTO_REFRESH_MS = 500
RETRY_MS = 100
NOTICE_MS = 3000
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.2, 20.0, 1.15
TOUCHPAD_UNITS_PER_ZOOM_STEP = 12
DRAG_THRESHOLD_PX = 3
MINIMAP_SIZE = 180  # габарит миникарты, px
MINIMAP_MARGIN = 10
MINIMAP_STIPPLE = "gray75"  # лёгкая прозрачность: Tk не умеет альфу элементов
MINIMAP_FIELD = "#32324c"  # фон миникарты: неразведанная часть поля
CURSOR_IDLE = "Курсор: —"

BG = "#1e1e2e"
FLOOR = "#ffffff"
REMEMBERED_FLOOR = "#aeb3bd"
DEAD_END_FLOOR = "#e8a0a0"  # тупиковые клетки (R60): красноватый для видимых
DEAD_END_REMEMBERED = "#a06868"  # тупиковые клетки: тусклее для запомненных
FLOOR_LINE = "#c8c8d0"
WALL = "#000000"
REMEMBERED_WALL = "#494d59"
WALL_EDGE = "#000000"
TEXT = "#e0e0e8"
EXIT_COLOR = "#00e676"  # примерный выход для эвакуации (центр поля)

class MapViewer(tk.Tk):
    def __init__(self, path: Path):
        super().__init__()
        self.title(f"Карта — {path.name}")
        self.geometry("1100x750")
        self.configure(bg=BG)

        self.path = path
        self._map_snapshot: bytes | None = None
        self.data = {}
        self.selected = None  # (kind, obj) или None
        self._hit_items = {}  # canvas item id -> (kind, obj)
        self._list_entries = []  # (kind, obj) в порядке списка
        self.zoom = 1.0  # множитель к размеру «вписать карту в окно»
        self.pan_x = self.pan_y = 0.0  # сдвиг карты в пикселях
        self._view = None  # (x0, y0, cols, rows, size, ox, oy) последней отрисовки
        self._minimap_round = None  # roundId, для которого зафиксирована миникарта
        self._minimap_bounds = None  # (x0, y0, x1, y1) границ миникарты на раунд
        self._drag_start = None  # (x, y, pan_x, pan_y) на момент нажатия
        self._drag_moved = False
        self._notice = None  # временное сообщение в статусе
        self._notice_job = None

        self._build_ui()
        self.bind("<F5>", lambda _e: self.reload())
        self.canvas.bind("<Configure>", lambda _e: self.draw())
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda _e: self.coords.config(text=CURSOR_IDLE))
        window_system = self.tk.call("tk", "windowingsystem")
        self._wheel_units_per_step = 1 if tk.TkVersion < 9 and window_system == "aqua" else 120
        if tk.TkVersion >= 9:
            self.canvas.bind("<TouchpadScroll>", self._on_touchpad_scroll)
        elif window_system == "x11":
            self.canvas.bind("<Button-4>", self._on_wheel)
            self.canvas.bind("<Button-5>", self._on_wheel)
        try:
            self.reload()
        except Exception:
            self.report_callback_exception(*sys.exc_info())
        self.after(AUTO_REFRESH_MS, self._auto_refresh)

    def _build_ui(self):
        toolbar = tk.Frame(self, bg=BG)
        toolbar.pack(fill="x", padx=8, pady=(8, 0))
        ttk.Button(toolbar, text="Обновить (F5)", command=self.reload).pack(side="left")
        ttk.Button(toolbar, text="Сохранить дамп", command=self.save_dump).pack(
            side="left", padx=(8, 0))
        ttk.Button(toolbar, text="Сброс вида", command=self.reset_view).pack(
            side="left", padx=(8, 0))
        self.status = tk.Label(toolbar, text="", bg=BG, fg=TEXT, anchor="w")
        self.status.pack(side="left", padx=12)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=8, pady=8)

        logs = tk.Frame(body, bg=BG, width=280)
        logs.pack(side="left", fill="y", padx=(0, 8))
        logs.pack_propagate(False)
        tk.Label(logs, text="Журнал моих мышей", bg=BG, fg=TEXT,
                 anchor="w").pack(fill="x", pady=(0, 4))
        scrollbar = ttk.Scrollbar(logs, orient="vertical")
        scrollbar.pack(side="right", fill="y")
        self.mouse_logs = tk.Text(logs, bg="#2a2a3d", fg=TEXT, wrap="word",
                                  highlightthickness=0, state="disabled",
                                  yscrollcommand=scrollbar.set)
        self.mouse_logs.pack(fill="both", expand=True)
        scrollbar.config(command=self.mouse_logs.yview)

        self.canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        self.canvas.pack(side="left", fill="both", expand=True)

        side = tk.Frame(body, bg=BG, width=280)
        side.pack(side="right", fill="y", padx=(8, 0))
        side.pack_propagate(False)
        self.coords = tk.Label(side, text=CURSOR_IDLE, bg=BG, fg=TEXT,
                               anchor="w", font=("Menlo", 13))
        self.coords.pack(fill="x", pady=(0, 6))
        tk.Label(side, text="Мыши и враги (клик по карте или списку)", bg=BG,
                 fg=TEXT, anchor="w").pack(fill="x")
        self.mouse_list = tk.Listbox(side, bg="#2a2a3d", fg=TEXT, height=8,
                                     selectbackground="#50507a",
                                     highlightthickness=0, activestyle="none")
        self.mouse_list.pack(fill="x", pady=(4, 8))
        self.mouse_list.bind("<<ListboxSelect>>", self.on_list_select)
        self.details = tk.Text(side, bg="#2a2a3d", fg=TEXT, wrap="word", height=14,
                               highlightthickness=0, state="disabled")
        self.details.pack(fill="both", expand=True)

    # ---------- данные ----------

    def _auto_refresh(self):
        ok = self.reload()
        self.after(AUTO_REFRESH_MS if ok else RETRY_MS, self._auto_refresh)

    def _save_error_map(self, snapshot: bytes) -> None:
        error_path = self.path.with_name("error_map.json")
        try:
            error_path.write_bytes(snapshot)
        except OSError as exc:
            print(f"Не удалось сохранить {error_path}: {exc}", file=sys.stderr)

    def report_callback_exception(self, exc_type, exc_value, traceback):
        if self._map_snapshot is not None:
            self._save_error_map(self._map_snapshot)
        super().report_callback_exception(exc_type, exc_value, traceback)

    def save_dump(self):
        if self._map_snapshot is None:
            self._flash("Нет снимка для сохранения")
            return
        path = self._write_dump(self._map_snapshot, self.data)
        if path is not None:
            self._flash(f"Дамп сохранён: {path}")

    def _write_dump(self, snapshot: bytes, data: dict, suffix: str = "") -> Path | None:
        name = (f"map_r{data.get('roundId', 'x')}_t{data.get('turnNo', 'x')}_"
                f"{datetime.now():%Y%m%d_%H%M%S}{suffix}.json")
        path = LOCAL_DIR / name
        try:
            LOCAL_DIR.mkdir(parents=True, exist_ok=True)
            path.write_bytes(snapshot)
        except OSError as e:
            self._flash(f"Ошибка сохранения дампа: {e}")
            return None
        return path

    def _autosave(self, prev_data, prev_snapshot, data, snapshot):
        if prev_snapshot is None or not prev_data:
            return
        round_ended = _round_ended(data) and not _round_ended(prev_data)
        if data.get("roundId") != prev_data.get("roundId") or round_ended:
            # сохраняем последний снимок завершённого раунда, пока он не потерян
            if _round_ended(prev_data):
                return
            path = self._write_dump(prev_snapshot, prev_data, "_round_end")
            if path is not None:
                self._flash(f"Смена раунда, дамп сохранён: {path}")
            return
        gone = ({m["id"] for m in prev_data.get("mice", [])}
                - {m["id"] for m in data.get("mice", [])})
        if gone:
            path = self._write_dump(snapshot, data, "_death")
            if path is not None:
                self._flash(f"Мышь выбыла, дамп сохранён: {path}")

    def _flash(self, text):
        # сообщение переживает автообновление статуса в reload()
        self._notice = text
        self.status.config(text=text)
        if self._notice_job is not None:
            self.after_cancel(self._notice_job)
        self._notice_job = self.after(NOTICE_MS, self._clear_notice)

    def _clear_notice(self):
        self._notice = None
        self._notice_job = None
        self.reload()

    def reload(self) -> bool:
        try:
            snapshot = self.path.read_bytes()
        except OSError as e:
            self.status.config(text=f"Ошибка чтения {self.path.name}: {e}")
            return False
        try:
            data = json.loads(snapshot)
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            self._save_error_map(snapshot)
            self.status.config(text=f"Ошибка чтения {self.path.name}: {e}")
            return False
        prev_data, prev_snapshot = self.data, self._map_snapshot
        self._map_snapshot = snapshot
        d = data
        status = (f"Раунд {d.get('roundId', '?')}   ход {d.get('turnNo', '?')}   "
                  f"следующий ход через {d.get('nextTurnIn', '?')} c   "
                  f"мышей: {len(d.get('mice', []))}")
        if d.get("enemy"):
            status += f"   врагов: {len(d['enemy'])}"
        if d.get("traps"):
            status += f"   ловушек: {len(d['traps'])}"
        self.status.config(text=self._notice or status)
        if data == self.data:
            return True  # ничего не изменилось — не перерисовываем
        self._autosave(prev_data, prev_snapshot, data, snapshot)
        prev_selection = self.selected
        prev_view = self._view
        self.data = data
        self._show_mouse_logs(prev_data)
        if d.get("roundId") != prev_data.get("roundId"):
            self.zoom, self.pan_x, self.pan_y = 1.0, 0.0, 0.0
        else:
            self._keep_view(prev_view)

        self._list_entries = ([("mouse", m) for m in d.get("mice", [])]
                              + [("enemy", e) for e in d.get("enemy", [])])
        self.mouse_list.delete(0, "end")
        for i, (kind, m) in enumerate(self._list_entries):
            x, y = m["position"]
            if kind == "mouse":
                name = f"Мышь {self._mouse_number(m, i)}"
                role = self._role_of(m["id"])
                if role:
                    name += f" · {ROLE_NAMES.get(role, role)}"
            else:
                name = "Враг"
            self.mouse_list.insert("end", f"{name}  ({x}, {y})  hp {m['hp']}")
        self.selected = self._find_previous(prev_selection)
        if self.selected and self.selected[0] in ("mouse", "enemy"):
            idx = next(i for i, (k, o) in enumerate(self._list_entries)
                       if k == self.selected[0] and o is self.selected[1])
            self.mouse_list.selection_set(idx)
            self.mouse_list.see(idx)
        self.show_details(self.selected)
        self.draw()
        return True

    def _show_mouse_logs(self, prev_data):
        if (self.mouse_logs.index("end-1c") != "1.0"
                and all(prev_data.get(key) == self.data.get(key) for key in MOUSE_LOG_KEYS)):
            return
        top, bottom = self.mouse_logs.yview()
        lines = []
        if self.data.get("mouseLogsUnavailable"):
            lines.append("Не удалось обновить журнал.")
        entries = self.data.get("mouseLogs", [])
        lines.extend(f"{entry['time']}\n{entry['message']}" for entry in entries)
        if not lines:
            lines.append("Событий пока нет.")
        self.mouse_logs.config(state="normal")
        self.mouse_logs.delete("1.0", "end")
        self.mouse_logs.insert("1.0", "\n\n".join(lines))
        self.mouse_logs.config(state="disabled")
        if bottom >= 1:
            self.mouse_logs.see("end")
        else:
            self.mouse_logs.yview_moveto(top)

    def _keep_view(self, prev_view):
        # границы карты растут с новыми данными; компенсируем их изменение
        # через zoom/pan, чтобы клетки остались на прежних экранных позициях
        if prev_view is None:
            return
        bounds = self._bounds()
        if bounds is None:
            return
        x0, y0, _cols, _rows, size, ox, oy = prev_view
        nx0, ny0, nx1, ny1 = bounds
        ncols, nrows = nx1 - nx0 + 1, ny1 - ny0 + 1
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        base = min(w / ncols, h / nrows)
        if base <= 0:
            return
        self.zoom = size / base
        self.pan_x = ox + (nx0 - x0) * size - (w - size * ncols) / 2
        self.pan_y = oy + (ny0 - y0) * size - (h - size * nrows) / 2

    def _objects_of(self, kind):
        if kind == "remembered":
            return [dict(sighting, field=field)
                    for field, sightings in self.data.get("remembered", {}).items()
                    for sighting in sightings]
        key = {"mouse": "mice", "bag": "bags", "trap": "traps",
               "trapEvent": "trapEvents"}.get(kind, kind)
        return self.data.get(key, [])

    @staticmethod
    def _selection_key(kind, obj):
        if kind == "remembered":
            entity = obj["entity"]
            entity_id = entity.get("id") if isinstance(entity, dict) else None
            return obj["field"], entity_id if entity_id is not None else tuple(obj["position"])
        if kind in ("mouse", "enemy"):
            return obj["id"]
        if kind in ("bag", "trap", "trapEvent", "trapMemory"):
            return tuple(obj["position"])
        if kind in ("cheese", "coins"):
            return tuple(obj[:2])
        return tuple(obj)

    def _find_previous(self, prev):
        # сохраняем выбранный объект между автообновлениями, если он ещё на карте
        if prev is None:
            return None
        kind, obj = prev
        key = self._selection_key(kind, obj)
        for candidate in self._objects_of(kind):
            if self._selection_key(kind, candidate) == key:
                return kind, candidate
        return None

    def _mouse_number(self, m, index):
        # стабильный номер из снимка; старые снимки без mouseNumbers — позиционный
        return self.data.get("mouseNumbers", {}).get(m.get("id"), index + 1)

    def _actor_color(self, kind, obj):
        actors = self.data.get("mice", []) if kind == "mouse" else self.data.get("enemy", [])
        index = actors.index(obj)
        if kind == "mouse":
            index = self._mouse_number(obj, index) - 1
        return MOUSE_COLORS[index % len(MOUSE_COLORS)]

    def _role_of(self, mouse_id):
        return self.data.get("roles", {}).get(mouse_id)

    def _exit_center(self):
        # По правилам выход в центре поля: size // 2 (как ArenaMap.exit_center).
        size = self.data.get("size")
        if not size:
            return None
        return size[0] // 2, size[1] // 2

    def _moves_of(self, mouse_id):
        return [mv for mv in self.data.get("moves", []) if mv.get("mouseId") == mouse_id]

    # ---------- отрисовка ----------

    def _bounds(self):
        d = self.data
        points = (d.get("walls", []) + d.get("cells", [])
                  + [m["position"] for m in d.get("mice", [])]
                  + [m["position"] for m in d.get("enemy", [])]
                  + [b["position"] for b in d.get("bags", [])]
                  + [t["position"] for t in d.get("traps", [])]
                  + [t["position"] for t in d.get("trapMemory", [])]
                  + [t["position"] for t in d.get("trapEvents", [])]
                  + [mv["position"] for mv in d.get("moves", [])]
                  + [p for path in d.get("walkedPaths", {}).values() for p in path]
                  + [p[:2] for key in ("cheese", "coins") for p in d.get(key, [])]
                  + [p for key in EQUIP_KINDS for p in d.get(key, [])]
                  + [obj["position"] for obj in self._objects_of("remembered")])
        center = self._exit_center()
        if center is not None:
            points.append(center)  # выход виден во вписанном виде даже вдали от разведки
        if not points:
            return None
        xs, ys = zip(*points)
        return min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1

    def _register_hit(self, kind, obj, *items):
        for item in items:
            self._hit_items[item] = (kind, obj)

    def _is_selected(self, kind, obj):
        return (self.selected is not None and self.selected[0] == kind
                and self.selected[1] is obj)

    def draw(self):
        c = self.canvas
        c.delete("all")
        self._hit_items.clear()
        self._view = None
        if not self.data:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 2 or h < 2:
            return
        if _round_ended(self.data):
            c.create_text(w / 2, h / 2, text="Раунд завершен", fill=TEXT,
                          font=("Helvetica", 24, "bold"))
            return
        bounds = self._bounds()
        if bounds is None:
            c.create_text(w / 2, h / 2, text="Нет данных о карте", fill=TEXT,
                          font=("Helvetica", 24, "bold"))
            return
        x0, y0, x1, y1 = bounds
        cols, rows = x1 - x0 + 1, y1 - y0 + 1
        size = min(w / cols, h / rows) * self.zoom
        ox = (w - size * cols) / 2 + self.pan_x
        oy = (h - size * rows) / 2 + self.pan_y
        self._view = (x0, y0, cols, rows, size, ox, oy)

        def rect(x, y):
            px, py = ox + (x - x0) * size, oy + (y - y0) * size
            return px, py, px + size, py + size

        cells = self.data.get("cells", [])
        walls = self.data.get("walls", [])
        visible_cells = {tuple(point) for point in self.data.get("visibleCells", cells)}
        visible_walls = {tuple(point) for point in self.data.get("visibleWalls", walls)}
        dead_ends = {tuple(point) for point in self.data.get("deadEnds", [])}
        for x, y in cells:
            if (x, y) in dead_ends:
                fill = DEAD_END_FLOOR if (x, y) in visible_cells else DEAD_END_REMEMBERED
            else:
                fill = FLOOR if (x, y) in visible_cells else REMEMBERED_FLOOR
            c.create_rectangle(*rect(x, y), fill=fill, outline=FLOOR_LINE)
        for x, y in walls:
            fill = WALL if (x, y) in visible_walls else REMEMBERED_WALL
            c.create_rectangle(*rect(x, y), fill=fill, outline=WALL_EDGE)

        center = self._exit_center()
        if center is not None:
            self._draw_exit(center, rect, size)

        for ev in self.data.get("trapEvents", []):
            self._draw_trap_event(ev, rect, size)
        for entry in self.data.get("cheese", []):
            self._draw_cheese(entry, rect, size)
        for entry in self.data.get("coins", []):
            self._draw_coins(entry, rect, size)
        for key, (letter, color, _name) in EQUIP_KINDS.items():
            for pos in self.data.get(key, []):
                self._draw_equipment(key, pos, letter, color, rect, size)
        for bag in self.data.get("bags", []):
            self._draw_bag(bag, rect, size)
        for entry in self.data.get("trapMemory", []):
            self._draw_trap_memory(entry, rect, size)
        for trap in self.data.get("traps", []):
            self._draw_trap(trap, rect, size)

        for kind, key in (("mouse", "mice"), ("enemy", "enemy")):
            for i, m in enumerate(self.data.get(key, [])):
                self._draw_moves(m, kind, rect, size)
                self._draw_actor(m, kind, i, rect, size)

        self._draw_remembered(rect, size)
        self._draw_minimap(w, h, bounds, visible_cells, visible_walls)

    def _minimap_extent(self, bounds):
        # Геометрия миникарты фиксирована на раунд: всё поле из size,
        # а без size — границы первого снимка раунда.
        round_id = self.data.get("roundId")
        if self._minimap_bounds is None or self._minimap_round != round_id:
            size = self.data.get("size")
            self._minimap_bounds = (0, 0, size[0] - 1, size[1] - 1) if size else bounds
            self._minimap_round = round_id
        return self._minimap_bounds

    def _draw_minimap(self, w, h, bounds, visible_cells, visible_walls):
        c = self.canvas
        box = min(MINIMAP_SIZE, w / 3, h / 3)
        if box < 60:
            return
        x0, y0, x1, y1 = self._minimap_extent(bounds)
        cols, rows = x1 - x0 + 1, y1 - y0 + 1
        pad = 6
        scale = min((box - 2 * pad) / cols, (box - 2 * pad) / rows)
        mw, mh = cols * scale, rows * scale
        left, top = MINIMAP_MARGIN, h - MINIMAP_MARGIN - mh - 2 * pad
        c.create_rectangle(left, top, left + mw + 2 * pad, top + mh + 2 * pad,
                           fill=MINIMAP_FIELD, outline="#50507a", stipple=MINIMAP_STIPPLE)
        c.create_text(left, top - 4, anchor="sw", text=f"Поле {cols}×{rows}",
                      fill=TEXT, font=("Helvetica", 10))
        ox, oy = left + pad, top + pad

        def mrect(x, y):
            px, py = ox + (x - x0) * scale, oy + (y - y0) * scale
            return px, py, px + scale, py + scale

        def inside(x, y):
            return x0 <= x <= x1 and y0 <= y <= y1

        dead_ends = {tuple(point) for point in self.data.get("deadEnds", [])}
        for x, y in self.data.get("cells", []):
            if not inside(x, y):
                continue
            if (x, y) in dead_ends:
                fill = DEAD_END_FLOOR if (x, y) in visible_cells else DEAD_END_REMEMBERED
            else:
                fill = FLOOR if (x, y) in visible_cells else REMEMBERED_FLOOR
            c.create_rectangle(*mrect(x, y), fill=fill, outline="",
                               stipple=MINIMAP_STIPPLE)
        for x, y in self.data.get("walls", []):
            if not inside(x, y):
                continue
            fill = WALL if (x, y) in visible_walls else REMEMBERED_WALL
            c.create_rectangle(*mrect(x, y), fill=fill, outline="",
                               stipple=MINIMAP_STIPPLE)

        # рамка текущей области просмотра основного вида
        size, vox, voy = self._view[4:]
        bx0, by0 = self._view[:2]
        u0, v0 = max(x0, bx0 - vox / size), max(y0, by0 - voy / size)
        u1 = min(x1 + 1, bx0 + (w - vox) / size)
        v1 = min(y1 + 1, by0 + (h - voy) / size)
        if u1 > u0 and v1 > v0:
            c.create_rectangle(ox + (u0 - x0) * scale, oy + (v0 - y0) * scale,
                               ox + (u1 - x0) * scale, oy + (v1 - y0) * scale,
                               outline="#f1c40f", width=2)

        def marker_center(position):
            # за замороженными границами маркер прижимаем к краю миникарты
            x = min(max(position[0], x0), x1)
            y = min(max(position[1], y0), y1)
            px0, py0, px1, py1 = mrect(x, y)
            return (px0 + px1) / 2, (py0 + py1) / 2

        center = self._exit_center()
        if center is not None:
            cx, cy = marker_center(center)
            r = 4
            c.create_polygon(cx, cy - r, cx + r, cy, cx, cy + r, cx - r, cy,
                             fill=EXIT_COLOR, outline="#ffffff")
            c.create_text(cx + r + 2, cy, text="Э", anchor="w", fill=EXIT_COLOR,
                            font=("Helvetica", 7, "bold"))

        for i, m in enumerate(self.data.get("enemy", [])):
            cx, cy = marker_center(m["position"])
            r = max(2.5, scale * 0.35)
            body = c.create_rectangle(cx - r, cy - r, cx + r, cy + r,
                                      fill=MOUSE_COLORS[i % len(MOUSE_COLORS)],
                                      outline="#c0392b")
            self._register_hit("enemy", m, body)
        for i, m in enumerate(self.data.get("mice", [])):
            cx, cy = marker_center(m["position"])
            r = max(4.5, scale * 0.9)  # крупнее масштаба, чтобы мыши не терялись
            number = self._mouse_number(m, i)
            body = c.create_oval(cx - r, cy - r, cx + r, cy + r,
                                 fill=MOUSE_COLORS[(number - 1) % len(MOUSE_COLORS)],
                                 outline="#2c3e50",
                                 width=2 if self._is_selected("mouse", m) else 1)
            label = c.create_text(cx, cy, text=str(number), fill="white",
                                  font=("Helvetica", max(6, int(r)), "bold"))
            self._register_hit("mouse", m, body, label)

    def _draw_exit(self, center, rect, size):
        px0, py0, px1, py1 = rect(*center)
        inset = size * 0.08
        self.canvas.create_rectangle(px0 + inset, py0 + inset,
                                     px1 - inset, py1 - inset,
                                     outline=EXIT_COLOR, width=2, dash=(6, 3))
        self.canvas.create_text((px0 + px1) / 2, (py0 + py1) / 2, text="Э",
                                fill=EXIT_COLOR,
                                font=("Helvetica", max(8, int(size * 0.4)), "bold"))

    def _draw_remembered(self, rect, size):
        labels = {"enemy": "В", "coins": "М", "cheese": "С", "bags": "Д", "traps": "Л"}
        labels.update({key: letter for key, (letter, _, _) in EQUIP_KINDS.items()})
        by_position = {}
        for obj in self._objects_of("remembered"):
            by_position.setdefault(tuple(obj["position"]), []).append(obj)
        for position, objects in by_position.items():
            x0, y0, x1, y1 = rect(*position)
            width = (x1 - x0) / len(objects)
            for index, obj in enumerate(objects):
                left = x0 + index * width
                selected = (self.selected and self.selected[0] == "remembered"
                            and self._selection_key(*self.selected)
                            == self._selection_key("remembered", obj))
                color = TEXT if selected else "#9ba0b6"
                letter = labels.get(obj["field"], "?")
                if obj["field"] == "traps":
                    entity = obj["entity"]
                    if isinstance(entity, dict) and entity.get("type") == "ball":
                        letter = "Ш"
                frame = self.canvas.create_rectangle(
                    left + width * 0.1, y0 + size * 0.25,
                    left + width * 0.9, y1 - size * 0.10,
                    fill=REMEMBERED_FLOOR, outline=color, dash=(3, 2),
                )
                label = self.canvas.create_text(
                    left + width / 2, y0 + size * 0.575,
                    text=letter + "?", fill=color,
                    font=("Helvetica", max(6, int(min(width, size) * 0.24))),
                )
                self._register_hit("remembered", obj, frame, label)

    def _draw_actor(self, m, kind, index, rect, size):
        c = self.canvas
        x, y = m["position"]
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = (px0 + px1) / 2, (py0 + py1) / 2
        r = size * 0.30
        color = self._actor_color(kind, m)
        selected = self._is_selected(kind, m)

        if kind == "mouse":
            body = c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color,
                                 outline="#2c3e50" if selected else BG,
                                 width=3 if selected else 1)
            label_text = str(self._mouse_number(m, index))
            role = self._role_of(m.get("id"))
            if role:
                label_text += ROLE_LETTERS.get(role, role[:1].upper())
        else:
            body = c.create_rectangle(cx - r, cy - r, cx + r, cy + r, fill=color,
                                      outline="#2c3e50" if selected else "#c0392b",
                                      width=3 if selected else 2)
            label_text = f"В{index + 1}"

        # стрелка направления взгляда
        dx, dy = FACING_VECTORS.get(m.get("facing"), (0, -1))
        tip = (cx + dx * r * 1.35, cy + dy * r * 1.35)
        base = (cx + dx * r * 0.4, cy + dy * r * 0.4)
        perp = (-dy, dx)
        p1 = (base[0] + perp[0] * r * 0.45, base[1] + perp[1] * r * 0.45)
        p2 = (base[0] - perp[0] * r * 0.45, base[1] - perp[1] * r * 0.45)
        arrow = c.create_polygon(tip, p1, p2, fill="white")

        label = c.create_text(cx, cy, text=label_text, fill="white",
                              font=("Helvetica", max(8, int(r * 0.8)), "bold"))
        self._register_hit(kind, m, body, arrow, label)

        # полоска здоровья над мышью
        hp = max(0, min(100, m.get("hp", 0))) / 100
        bw = size * 0.7
        bx, by = cx - bw / 2, py0 + size * 0.06
        c.create_rectangle(bx, by, bx + bw, by + size * 0.07, fill="#555", outline="")
        c.create_rectangle(bx, by, bx + bw * hp, by + size * 0.07,
                           fill="#2ecc71" if hp > 0.5 else "#e67e22" if hp > 0.25
                           else "#e74c3c", outline="")

    def _draw_moves(self, m, kind, rect, size):
        path = (self.data.get("walkedPaths", {}).get(m.get("id"))
                if kind == "mouse" else m.get("walked"))
        if path:
            self._draw_walked_path(m, kind, path, rect, size)
            return
        if kind != "mouse":
            return  # врагу без walked линия не рисуется
        for mv in self._moves_of(m.get("id")):
            if mv["position"] == m["position"]:
                continue
            ax, ay = m["position"]
            bx, by = mv["position"]
            pa = rect(ax, ay)
            pb = rect(bx, by)
            line = self.canvas.create_line(
                (pa[0] + pa[2]) / 2, (pa[1] + pa[3]) / 2,
                (pb[0] + pb[2]) / 2, (pb[1] + pb[3]) / 2,
                fill=self._actor_color(kind, m), width=2, dash=(6, 4),
                arrow="last", arrowshape=(size * 0.2, size * 0.25, size * 0.08))
            self._register_hit(kind, m, line)

    def _draw_walked_path(self, m, kind, path, rect, size):
        points = []
        for x, y in path:
            px0, py0, px1, py1 = rect(x, y)
            points.extend(((px0 + px1) / 2, (py0 + py1) / 2))
        if len(points) < 4:
            return  # одна клетка — линию рисовать не из чего
        # stipple — механизм бледности: Tk не умеет альфу элементов
        line = self.canvas.create_line(
            *points, fill=self._actor_color(kind, m), width=2, dash=(6, 4),
            stipple="gray50", arrow="last",
            arrowshape=(size * 0.2, size * 0.25, size * 0.08))
        self._register_hit(kind, m, line)

    def _draw_cheese(self, entry, rect, size):
        x, y = entry[:2]
        amount = entry[2] if len(entry) > 2 else 1
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = px0 + size * 0.24, py1 - size * 0.28
        h = size * 0.13
        tri = self.canvas.create_polygon(cx - h, cy + h, cx + h, cy + h,
                                         cx + h * 0.3, cy - h,
                                         fill="#f1c40f", outline="#b7950b")
        text = self.canvas.create_text(cx, py1 - size * 0.07, text=str(amount),
                                       fill="#7d6608",
                                       font=("Helvetica", max(7, int(size * 0.13)), "bold"))
        self._register_hit("cheese", entry, tri, text)

    def _draw_coins(self, entry, rect, size):
        x, y = entry[:2]
        amount = entry[2] if len(entry) > 2 else 1
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = px1 - size * 0.24, py1 - size * 0.26
        r = size * 0.14
        coin = self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                       fill="#d4a017", outline="#9c7a10")
        text = self.canvas.create_text(cx, cy, text=str(amount), fill="white",
                                       font=("Helvetica", max(6, int(r * 0.9)), "bold"))
        self._register_hit("coins", entry, coin, text)

    def _draw_equipment(self, key, pos, letter, color, rect, size):
        x, y = pos
        px0, py0, _, _ = rect(x, y)
        # значки экипировки в ряд под полоской hp
        slot = list(EQUIP_KINDS).index(key)
        cx = px0 + size * (0.18 + 0.26 * slot)
        cy = py0 + size * 0.30
        h = size * 0.11
        badge = self.canvas.create_rectangle(cx - h, cy - h, cx + h, cy + h,
                                             fill=color, outline="")
        text = self.canvas.create_text(cx, cy, text=letter, fill="white",
                                       font=("Helvetica", max(6, int(h * 1.1)), "bold"))
        self._register_hit(key, pos, badge, text)

    def _draw_bag(self, bag, rect, size):
        x, y = bag["position"]
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = (px0 + px1) / 2, py1 - size * 0.20
        h = size * 0.13
        handle = self.canvas.create_arc(cx - h * 0.6, cy - h * 1.6,
                                        cx + h * 0.6, cy - h * 0.4,
                                        start=0, extent=180, style="arc",
                                        outline="#5d4037", width=max(1, size * 0.03))
        body = self.canvas.create_rectangle(cx - h, cy - h * 0.7, cx + h, cy + h,
                                            fill="#795548", outline="#5d4037")
        text = self.canvas.create_text(cx, cy + h * 0.15, text="С", fill="white",
                                       font=("Helvetica", max(6, int(h * 0.9)), "bold"))
        self._register_hit("bag", bag, body, text, handle)

    def _draw_trap(self, trap, rect, size):
        x, y = trap["position"]
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = px1 - size * 0.20, py0 + size * 0.28
        h = size * 0.13
        trap_type = trap.get("type", "ball")
        if trap_type != "ball":
            self._draw_stationary_trap("trap", trap, trap_type, True, cx, cy, h)
            return
        letter, color, _name = TRAP_STYLES["ball"]
        body = self.canvas.create_oval(cx - h, cy - h, cx + h, cy + h,
                                       fill=color, outline="#af601a")
        items = [body]
        dx, dy = FACING_VECTORS.get(trap.get("facing"), (0, 0))
        if dx or dy:
            tip = (cx + dx * h * 1.9, cy + dy * h * 1.9)
            base = (cx + dx * h * 0.9, cy + dy * h * 0.9)
            perp = (-dy, dx)
            p1 = (base[0] + perp[0] * h * 0.5, base[1] + perp[1] * h * 0.5)
            p2 = (base[0] - perp[0] * h * 0.5, base[1] - perp[1] * h * 0.5)
            items.append(self.canvas.create_polygon(tip, p1, p2, fill=color))
        mark = self.canvas.create_text(cx, cy, text=letter, fill="white",
                                       font=("Helvetica", max(6, int(h * 1.1)), "bold"))
        self._register_hit("trap", trap, *items, mark)

    def _draw_trap_memory(self, entry, rect, size):
        x, y = entry["position"]
        px0, py0, px1, py1 = rect(x, y)
        cx, cy = px1 - size * 0.20, py0 + size * 0.28
        h = size * 0.13
        fired = entry.get("firedTurn", 0)
        active = self.data.get("turnNo", 0) >= fired + TRAP_REACTIVATION_DELAY
        self._draw_stationary_trap("trapMemory", entry, entry.get("type", "unknown"),
                                   active, cx, cy, h)

    def _draw_stationary_trap(self, kind, obj, trap_type, active, cx, cy, h):
        letter, color, _name = TRAP_STYLES.get(trap_type, TRAP_STYLES["unknown"])
        if not active:
            color = TRAP_INACTIVE_COLOR
        items = []
        text_color = "white"
        dy_text = 0.0
        if trap_type == "hatch":
            items.append(self.canvas.create_rectangle(cx - h, cy - h, cx + h, cy + h,
                                                      fill=color, outline="#3e2723"))
            grid = max(1, h * 0.12)
            for offset in (-h / 3, h / 3):
                items.append(self.canvas.create_line(cx + offset, cy - h, cx + offset, cy + h,
                                                     fill="#3e2723", width=grid))
                items.append(self.canvas.create_line(cx - h, cy + offset, cx + h, cy + offset,
                                                     fill="#3e2723", width=grid))
        elif trap_type == "teleport":
            ring = max(1, h * 0.22)
            items.append(self.canvas.create_oval(cx - h, cy - h, cx + h, cy + h,
                                                 outline=color, width=ring))
            items.append(self.canvas.create_oval(cx - h * 0.62, cy - h * 0.62,
                                                 cx + h * 0.62, cy + h * 0.62,
                                                 outline=color, width=ring))
            text_color = color
        else:
            items.append(self.canvas.create_polygon(cx, cy - h, cx - h, cy + h, cx + h, cy + h,
                                                    fill=color, outline="#616161"))
            dy_text = h * 0.25
        mark = self.canvas.create_text(cx, cy + dy_text, text=letter, fill=text_color,
                                       font=("Helvetica", max(6, int(h * 1.1)), "bold"))
        self._register_hit(kind, obj, *items, mark)

    def _draw_trap_event(self, ev, rect, size):
        x, y = ev["position"]
        px0, py0, px1, py1 = rect(x, y)
        inset = size * 0.04
        frame = self.canvas.create_rectangle(px0 + inset, py0 + inset,
                                             px1 - inset, py1 - inset,
                                             outline="#e74c3c", width=2, dash=(6, 3))
        cx, cy = px0 + size * 0.14, (py0 + py1) / 2
        r = size * 0.10
        dot = self.canvas.create_oval(cx - r, cy - r, cx + r, cy + r,
                                      fill="#e74c3c", outline="")
        mark = self.canvas.create_text(cx, cy, text="!", fill="white",
                                       font=("Helvetica", max(6, int(r * 1.2)), "bold"))
        self._register_hit("trapEvent", ev, frame, dot, mark)

    # ---------- взаимодействие ----------

    def reset_view(self):
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0.0
        self.draw()

    def _on_press(self, event):
        self._drag_start = (event.x, event.y, self.pan_x, self.pan_y)
        self._drag_moved = False

    def _on_drag(self, event):
        if self._drag_start is None:
            return
        sx, sy, px, py = self._drag_start
        dx, dy = event.x - sx, event.y - sy
        if not self._drag_moved and max(abs(dx), abs(dy)) < DRAG_THRESHOLD_PX:
            return  # дрожание при клике не должно превращаться в сдвиг
        self._drag_moved = True
        self.pan_x, self.pan_y = px + dx, py + dy
        self.draw()
        self._on_motion(event)

    def _on_release(self, event):
        if self._drag_start is None:
            return
        moved = self._drag_moved
        self._drag_start = None
        if not moved:
            self.on_click(event)  # короткий клик по-прежнему выбирает объект

    def _on_wheel(self, event):
        if event.num in (4, 5):
            steps = 1 if event.num == 4 else -1
        else:
            steps = event.delta / self._wheel_units_per_step
        self._zoom_at(event.x, event.y, steps)

    def _on_touchpad_scroll(self, event):
        _, delta_y = self.tk.call("tk::PreciseScrollDeltas", event.delta)
        self._zoom_at(event.x, event.y, delta_y / TOUCHPAD_UNITS_PER_ZOOM_STEP)

    def _zoom_at(self, x, y, steps):
        if self._view is None:
            return
        zoom = min(ZOOM_MAX, max(ZOOM_MIN, self.zoom * ZOOM_STEP ** steps))
        if zoom == self.zoom:
            return
        _, _, cols, rows, size, ox, oy = self._view
        k = zoom / self.zoom
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        # точка карты под курсором остаётся на месте
        u, v = (x - ox) / size, (y - oy) / size
        self.pan_x = x - u * size * k - (w - size * k * cols) / 2
        self.pan_y = y - v * size * k - (h - size * k * rows) / 2
        self.zoom = zoom
        self.draw()

    def _on_motion(self, event):
        text = CURSOR_IDLE
        if self._view is not None:
            x0, y0, cols, rows, size, ox, oy = self._view
            x = x0 + int((event.x - ox) // size)
            y = y0 + int((event.y - oy) // size)
            if 0 <= x - x0 < cols and 0 <= y - y0 < rows:
                text = f"Курсор: ({x}, {y})"
        self.coords.config(text=text)

    def on_click(self, event):
        for item in reversed(self.canvas.find_overlapping(event.x, event.y,
                                                          event.x, event.y)):
            if item in self._hit_items:
                self.select(*self._hit_items[item])
                return
        self.select(None, None)

    def on_list_select(self, _event):
        sel = self.mouse_list.curselection()
        if sel:
            self.select(*self._list_entries[sel[0]])

    def select(self, kind, obj):
        self.selected = (kind, obj) if obj is not None else None
        self.show_details(self.selected)
        self.draw()

    def show_details(self, selection):
        self.details.config(state="normal")
        self.details.delete("1.0", "end")
        if selection is None:
            self.details.insert("end", "Кликните по объекту на карте,\n"
                                       "чтобы увидеть его параметры.")
        else:
            kind, obj = selection
            self.details.insert("end", self._details_text(kind, obj))
        self.details.config(state="disabled")

    def _details_text(self, kind, obj):
        if kind == "remembered":
            field = obj["field"]
            entity_kind = {"bags": "bag", "traps": "trap"}.get(field, field)
            return (f"Последнее наблюдение на ходу {obj['lastSeenTurn']}\n\n"
                    + self._details_text(entity_kind, obj["entity"]))
        if kind in ("mouse", "enemy"):
            m = obj
            pocket = m.get("pocket") or {}
            equip = m.get("equipment") or {}
            header = "Своя мышь" if kind == "mouse" else "Вражеская мышь"
            role = self._role_of(m["id"]) if kind == "mouse" else None
            if role:
                header += f" · {ROLE_NAMES.get(role, role)}"
            text = (f"{header}\n"
                    f"id: {m['id']}\n"
                    f"позиция: {tuple(m['position'])}\n"
                    f"направление: {m.get('facing')}\n"
                    f"hp: {m.get('hp')}   скорость: {m.get('speed')}\n"
                    f"иммунитет: {m.get('immunityTurns')} ход.\n"
                    f"откат рывка: {m.get('dashCooldown')}\n")
            if kind == "enemy":
                text += (f"команда: {m.get('teamId')}\n"
                         f"видят: {', '.join(m.get('seenBy', [])) or '—'}\n")
            text += (f"\nКарманы:\n  сыр: {pocket.get('cheese', 0)}\n"
                     f"  монеты: {pocket.get('coins', 0)}\n\nЭкипировка:\n"
                     + "".join(f"  {k}: {v}\n" for k, v in equip.items()))
            moves = self._moves_of(m.get("id"))
            if moves:
                text += "\nПеремещения (moves):\n"
                for mv in moves:
                    text += (f"  {mv.get('action')} → {tuple(mv['position'])}, "
                             f"шагов {mv.get('steps')}/{mv.get('requested')}, "
                             f"{'выполнено' if mv.get('completed') else 'не выполнено'}"
                             f"{'' if mv.get('alive', True) else ', погибла'}\n")
                    if mv.get("reason"):
                        text += f"  причина: {mv['reason']}\n"
            return text
        if kind == "bag":
            return ("Сумка с добычей\n"
                    f"позиция: {tuple(obj['position'])}\n"
                    f"сыр: {obj.get('cheese', 0)}\n"
                    f"монеты: {obj.get('coins', 0)}\n"
                    f"доспех: {obj.get('armor', 0)}\n"
                    f"пояс: {obj.get('belt', 0)}\n"
                    f"ботинки: {obj.get('boots', 0)}\n")
        if kind == "trap":
            trap_type = obj.get("type", "ball")
            name = TRAP_STYLES.get(trap_type, TRAP_STYLES["unknown"])[2]
            return (f"Ловушка: {name}\n"
                    f"позиция: {tuple(obj['position'])}\n"
                    f"активна: да\n"
                    f"направление: {obj.get('facing')}\n")
        if kind == "trapMemory":
            trap_type = obj.get("type", "unknown")
            name = TRAP_STYLES.get(trap_type, TRAP_STYLES["unknown"])[2]
            fired = obj.get("firedTurn", 0)
            active = self.data.get("turnNo", 0) >= fired + TRAP_REACTIVATION_DELAY
            return (f"Ловушка из памяти: {name}\n"
                    f"позиция: {tuple(obj['position'])}\n"
                    f"сработала на ходу: {fired}\n"
                    f"активна: {'да' if active else 'нет'}\n")
        if kind == "trapEvent":
            return ("Событие ловушки\n"
                    f"позиция: {tuple(obj['position'])}\n"
                    f"тип: {obj.get('type')}\n"
                    f"мышь: {obj.get('mouseId')}\n")
        if kind == "cheese":
            amount = obj[2] if len(obj) > 2 else 1
            return f"Сыр на полу\nпозиция: {tuple(obj[:2])}\nколичество: {amount}\n"
        if kind == "coins":
            amount = obj[2] if len(obj) > 2 else 1
            return f"Монеты на полу\nпозиция: {tuple(obj[:2])}\nколичество: {amount}\n"
        if kind in EQUIP_KINDS:
            return (f"{EQUIP_KINDS[kind][2].capitalize()} на полу\n"
                    f"позиция: {tuple(obj)}\n")
        return str(obj)


if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_MAP
    MapViewer(path).mainloop()
