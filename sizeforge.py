"""SizeForge - увеличение размера копии EXE на точное число байт.

Запуск:  python sizeforge.py
Сборка:  build.bat  (PyInstaller)
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

import core

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except Exception:          # без tkinterdnd2 всё работает, кроме перетаскивания
    HAS_DND = False

APP_NAME = "SizeForge"
APP_VERSION = "1.0.0"
HISTORY_LIMIT = 15

# --------------------------------------------------------------- темы

THEMES = {
    "Dark":   dict(bg="#0E0B16", surface="#181326", surface2="#221B35", border="#352B4D",
                   text="#F5F1FF", muted="#9C93B5", input="#120E1D"),
    "Amoled": dict(bg="#000000", surface="#0C0A12", surface2="#17131F", border="#2A2238",
                   text="#F5F1FF", muted="#9A91B3", input="#08070C"),
    "Light":  dict(bg="#F4F1FA", surface="#FFFFFF", surface2="#EFEAF8", border="#DCD3EE",
                   text="#1B1530", muted="#6B6385", input="#FAF8FF"),
}
THEME_TITLES = {"Dark": "Тёмная", "Amoled": "AMOLED", "Light": "Светлая"}
PURPLE, PINK, ORANGE = "#7B3FE4", "#E1306C", "#FCAF45"
SUCCESS, DANGER = "#3DDC97", "#FF5C7A"
STOPS = [(0.0, (0x7B, 0x3F, 0xE4)), (0.55, (0xE1, 0x30, 0x6C)), (1.0, (0xFC, 0xAF, 0x45))]


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(c1, c2, a):
    """a=0 -> c1, a=1 -> c2 (hex-строки)."""
    r1, r2 = hex_to_rgb(c1), hex_to_rgb(c2)
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * a) for x, y in zip(r1, r2))


def grad(t):
    t = max(0.0, min(1.0, t))
    for (p0, c0), (p1, c1) in zip(STOPS, STOPS[1:]):
        if t <= p1:
            k = (t - p0) / (p1 - p0)
            return "#%02X%02X%02X" % tuple(round(a + (b - a) * k) for a, b in zip(c0, c1))
    return "#%02X%02X%02X" % STOPS[-1][1]


def resource_path(rel):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def data_dir():
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SizeForge")
    os.makedirs(d, exist_ok=True)
    return d


def load_json(name, default):
    try:
        with open(os.path.join(data_dir(), name), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(name, obj):
    try:
        with open(os.path.join(data_dir(), name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# --------------------------------------------------------------- свои виджеты

class GradientButton(tk.Canvas):
    """Кнопка с градиентом фиолетовый -> розовый -> оранжевый."""

    def __init__(self, parent, text, command, bg, height=50, font=None):
        super().__init__(parent, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._bg, self._text, self._cmd = bg, text, command
        self._font = font or ("Segoe UI", 13, "bold")
        self._enabled, self._hover = True, False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)

    def _set_hover(self, v):
        self._hover = v
        self._draw()

    def _click(self, e):
        if self._enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._cmd()

    def set_enabled(self, v):
        self._enabled = v
        self.configure(cursor="hand2" if v else "arrow")
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            return
        steps = min(w, 90)
        for i in range(steps):
            c = grad(i / max(1, steps - 1))
            if self._hover and self._enabled:
                c = mix(c, "#FFFFFF", 0.12)
            if not self._enabled:
                c = mix(c, self._bg, 0.65)
            self.create_rectangle(w * i // steps, 0, w * (i + 1) // steps + 1, h, fill=c, outline=c)
        self.create_text(w / 2, h / 2, text=self._text, fill="white" if self._enabled else mix("#FFFFFF", self._bg, 0.4),
                         font=self._font)


class GhostButton(tk.Label):
    """Вторичная кнопка (плоская, с рамкой)."""

    def __init__(self, parent, text, command, theme, small=False):
        self.t = theme
        super().__init__(parent, text=text, bg=theme["surface2"], fg=theme["text"],
                         font=("Segoe UI", 9 if small else 10, "bold"), cursor="hand2",
                         padx=12 if small else 18, pady=5 if small else 9,
                         highlightthickness=1, highlightbackground=theme["border"], highlightcolor=theme["border"])
        self._cmd, self._enabled = command, True
        self.bind("<Enter>", lambda e: self._enabled and self.configure(highlightbackground=PINK))
        self.bind("<Leave>", lambda e: self.configure(highlightbackground=self.t["border"]))
        self.bind("<ButtonRelease-1>", self._click)

    def _click(self, e):
        if self._enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self._cmd()

    def set_enabled(self, v):
        self._enabled = v
        self.configure(fg=self.t["text"] if v else self.t["muted"], cursor="hand2" if v else "arrow")


class GradientProgress(tk.Canvas):
    def __init__(self, parent, theme, height=10):
        super().__init__(parent, height=height, bg=theme["surface"], highlightthickness=0, bd=0)
        self.t, self.value = theme, 0.0
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, v):
        self.value = max(0.0, min(1.0, v))
        self.draw()

    def draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            return
        self.create_rectangle(0, 0, w, h, fill=self.t["surface2"], outline=self.t["surface2"])
        fw = int(w * self.value)
        if fw > 0:
            steps = min(fw, 80)
            for i in range(steps):
                c = grad(i / max(1, steps - 1))
                self.create_rectangle(fw * i // steps, 0, fw * (i + 1) // steps + 1, h, fill=c, outline=c)


def ellipsize(text, font, max_px):
    """Обрезает длинный путь посередине."""
    if max_px <= 20 or font.measure(text) <= max_px:
        return text
    keep = len(text)
    while keep > 6:
        keep -= 2
        a = text[: keep // 2]
        b = text[-(keep - keep // 2):]
        s = a + "…" + b
        if font.measure(s) <= max_px:
            return s
    return text[:5] + "…"


# --------------------------------------------------------------- приложение

class App:
    def __init__(self):
        self.root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self._dpi_scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)

        self.settings = load_json("settings.json", {"theme": "Dark"})
        if self.settings.get("theme") not in THEMES:
            self.settings["theme"] = "Dark"
        self.history = load_json("history.json", [])
        if not isinstance(self.history, list):
            self.history = []

        # состояние (живёт между перестройками интерфейса при смене темы)
        self.src_path = None
        self.src_size = 0
        self.pe = core.PeInfo(False, False, False)
        self.add_bytes = 0
        self.out_path = None
        self.custom_out = False
        self.busy = False
        self.progress = 0.0
        self.status = ("Выберите EXE-файл и задайте размер.", "muted")
        self.result = None
        self.last_result = None
        self.amount_var = tk.StringVar(value="100")
        self.unit_var = tk.StringVar(value="MB")
        self.amount_var.trace_add("write", lambda *a: self.refresh())
        self.unit_var.trace_add("write", lambda *a: self.refresh())
        self.cancel_evt = None
        self.q = queue.Queue()
        self.toast_job = None
        self.settings_win = None
        self.logo_big = self.logo_small = None

        try:
            self.root.iconbitmap(resource_path(os.path.join("assets", "SizeForge.ico")))
        except Exception:
            pass
        try:
            logo = tk.PhotoImage(file=resource_path(os.path.join("assets", "logo.png")))
            self.logo_big = logo.subsample(8, 8)       # 64 px
            self.logo_small = logo.subsample(16, 16)   # 32 px
        except Exception:
            pass

        w, h = self.S(800), self.S(900)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        h = min(h, sh - self.S(80))
        self.root.geometry(f"{w}x{h}+{(sw - w) // 2}+{max(0, (sh - h) // 2 - 20)}")
        self.root.minsize(self.S(700), self.S(560))
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        if HAS_DND:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self.on_drop)
            self.root.dnd_bind("<<DropEnter>>", lambda e: self.set_drop_highlight(True))
            self.root.dnd_bind("<<DropLeave>>", lambda e: self.set_drop_highlight(False))

        self.build_ui()
        self.root.bind_all("<MouseWheel>", self.on_wheel)

    def S(self, v):
        return int(v * self._dpi_scale)

    @property
    def t(self):
        return THEMES[self.settings["theme"]]

    # ---------------------------------------------------------- построение UI

    def build_ui(self):
        for w in self.root.winfo_children():
            if w is not self.settings_win:
                w.destroy()
        t = self.t
        self.root.configure(bg=t["bg"])
        self._dark_titlebar()
        self.fonts = dict(
            path=tkfont.Font(family="Segoe UI", size=9),
        )

        # верхняя градиентная полоса
        strip = tk.Canvas(self.root, height=4, bg=t["bg"], highlightthickness=0)
        strip.pack(fill="x")
        strip.bind("<Configure>", lambda e: self._draw_strip(strip))

        # шапка
        head = tk.Frame(self.root, bg=t["bg"])
        head.pack(fill="x", padx=self.S(28), pady=(self.S(14), self.S(4)))
        if self.logo_small:
            tk.Label(head, image=self.logo_small, bg=t["bg"]).pack(side="left")
        title = tk.Canvas(head, width=self.S(130), height=self.S(34), bg=t["bg"], highlightthickness=0)
        title.pack(side="left", padx=(self.S(10), 0))
        self._draw_gradient_text(title, APP_NAME)
        tk.Label(head, text="v" + APP_VERSION, bg=t["bg"], fg=t["muted"], font=("Segoe UI", 9)).pack(side="left", pady=(6, 0))
        self.settings_btn = GhostButton(head, "⚙  Настройки", self.open_settings, t, small=True)
        self.settings_btn.pack(side="right")

        # прокручиваемая область
        body = tk.Frame(self.root, bg=t["bg"])
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=t["bg"], highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=t["bg"])
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.inner_id, width=e.width))
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        pad = self.S(28)

        # --- карточка: файл
        c = self.card(pad)
        self.drop = tk.Canvas(c, height=self.S(150), bg=t["surface"], highlightthickness=0, cursor="hand2")
        self.drop.pack(fill="x", padx=self.S(16), pady=(self.S(16), self.S(8)))
        self.drop.bind("<Configure>", lambda e: self.draw_drop())
        self.drop.bind("<ButtonRelease-1>", lambda e: self.browse())
        if HAS_DND:
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self.on_drop)
            self.drop.dnd_bind("<<DropEnter>>", lambda e: self.set_drop_highlight(True))
            self.drop.dnd_bind("<<DropLeave>>", lambda e: self.set_drop_highlight(False))
        row = tk.Frame(c, bg=t["surface"])
        row.pack(fill="x", padx=self.S(16), pady=(0, self.S(16)))
        self.browse_btn = GradientButton(row, "Выбрать EXE…", self.browse, t["surface"], height=self.S(40),
                                         font=("Segoe UI", 11, "bold"))
        self.browse_btn.pack(fill="x")

        # --- карточка: размер
        c = self.card(pad)
        self.label(c, "СКОЛЬКО ДОБАВИТЬ").pack(anchor="w", padx=self.S(20), pady=(self.S(16), self.S(8)))
        r = tk.Frame(c, bg=t["surface"])
        r.pack(fill="x", padx=self.S(20))
        self.entry = tk.Entry(r, textvariable=self.amount_var, font=("Segoe UI", 20, "bold"), bg=t["input"], fg=t["text"],
                              insertbackground=t["text"], relief="flat", highlightthickness=1,
                              highlightbackground=t["border"], highlightcolor=PINK)
        self.entry.pack(side="left", fill="x", expand=True, ipady=self.S(8))
        seg = tk.Frame(r, bg=t["input"], highlightthickness=1, highlightbackground=t["border"])
        seg.pack(side="left", padx=(self.S(12), 0))
        self.unit_labels = {}
        for u in ("Bytes", "KB", "MB"):
            lb = tk.Label(seg, text=u, font=("Segoe UI", 11, "bold"), padx=self.S(16), pady=self.S(9), cursor="hand2")
            lb.pack(side="left", padx=2, pady=2)
            lb.bind("<ButtonRelease-1>", lambda e, u=u: self.unit_var.set(u))
            self.unit_labels[u] = lb
        self.amount_info = tk.Label(c, bg=t["surface"], font=("Segoe UI", 10), anchor="w")
        self.amount_info.pack(fill="x", padx=self.S(22), pady=(self.S(8), 0))
        chips = tk.Frame(c, bg=t["surface"])
        chips.pack(fill="x", padx=self.S(20), pady=(self.S(10), 0))
        self.chip_btns = []
        for text, (val, unit) in (("100 KB", ("100", "KB")), ("1 MB", ("1", "MB")), ("5 MB", ("5", "MB")),
                                  ("25 MB", ("25", "MB")), ("100 MB", ("100", "MB"))):
            b = GhostButton(chips, text, lambda v=val, u=unit: self.preset(v, u), t, small=True)
            b.pack(side="left", padx=(0, 8))
            self.chip_btns.append(b)
        tk.Label(c, text="1 KB = 1024 bytes, 1 MB = 1 048 576 bytes. Дробные значения поддерживаются (например 1,5).",
                 bg=t["surface"], fg=t["muted"], font=("Segoe UI", 9), anchor="w", justify="left",
                 wraplength=self.S(660)).pack(fill="x", padx=self.S(22), pady=(self.S(10), self.S(16)))

        # --- карточка: куда сохранить
        c = self.card(pad)
        self.label(c, "ФАЙЛ РЕЗУЛЬТАТА (ОРИГИНАЛ НЕ ИЗМЕНЯЕТСЯ)").pack(anchor="w", padx=self.S(20), pady=(self.S(16), self.S(8)))
        r = tk.Frame(c, bg=t["surface"])
        r.pack(fill="x", padx=self.S(20), pady=(0, self.S(16)))
        self.out_label = tk.Label(r, bg=t["surface"], fg=t["text"], font=("Segoe UI", 10), anchor="w")
        self.out_label.pack(side="left", fill="x", expand=True)
        self.out_btn = GhostButton(r, "Изменить…", self.change_out, t)
        self.out_btn.pack(side="right", padx=(self.S(12), 0))
        self.out_label.bind("<Configure>", lambda e: self.refresh_out_label())

        # --- карточка: прогресс и размеры
        c = self.card(pad)
        self.bar = GradientProgress(c, t)
        self.bar.pack(fill="x", padx=self.S(20), pady=(self.S(20), 0))
        self.status_label = tk.Label(c, bg=t["surface"], font=("Segoe UI", 10), anchor="w", justify="left",
                                     wraplength=self.S(680))
        self.status_label.pack(fill="x", padx=self.S(20), pady=(self.S(10), self.S(12)))
        stats = tk.Frame(c, bg=t["surface"])
        stats.pack(fill="x", padx=self.S(20), pady=(0, self.S(18)))
        self.stat = {}
        for i, (key, title, color) in enumerate((("orig", "ИСХОДНЫЙ", t["text"]), ("added", "ДОБАВЛЕНО", PINK),
                                                 ("final", "ИТОГОВЫЙ", ORANGE))):
            col = tk.Frame(stats, bg=t["surface"])
            col.grid(row=0, column=i, sticky="w", padx=(0, self.S(30)))
            self.label(col, title).pack(anchor="w")
            big = tk.Label(col, text="—", bg=t["surface"], fg=color, font=("Segoe UI", 17, "bold"))
            big.pack(anchor="w")
            small = tk.Label(col, text="", bg=t["surface"], fg=t["muted"], font=("Segoe UI", 9))
            small.pack(anchor="w")
            self.stat[key] = (big, small)

        # --- кнопки действий
        act = tk.Frame(self.inner, bg=t["bg"])
        act.pack(fill="x", padx=pad, pady=(0, self.S(14)))
        self.open_btn = GhostButton(act, "Показать в папке", self.open_result_folder, t)
        self.cancel_btn = GhostButton(act, "Отмена", self.cancel, t)
        self.add_btn = GradientButton(act, "Add Size", self.start, t["bg"], height=self.S(54), font=("Segoe UI", 14, "bold"))
        self.open_btn.pack(side="right", padx=(self.S(12), 0), ipady=self.S(5))
        self.cancel_btn.pack(side="right", padx=(self.S(12), 0), ipady=self.S(5))
        self.add_btn.pack(side="left", fill="x", expand=True)

        # --- предупреждение
        warn_bg = mix(t["bg"], ORANGE, 0.12)
        wf = tk.Frame(self.inner, bg=warn_bg, highlightthickness=1, highlightbackground=mix(t["bg"], ORANGE, 0.4))
        wf.pack(fill="x", padx=pad, pady=(0, self.S(18)))
        tk.Label(wf, bg=warn_bg, fg=ORANGE, font=("Segoe UI", 9), justify="left", anchor="w", wraplength=self.S(690),
                 text="⚠ Любое изменение EXE-файла нарушает его цифровую подпись (Authenticode). Данные дописываются "
                      "в конец копии как нулевой overlay; исполняемый код, PE-структура и ресурсы не затрагиваются, "
                      "но подписанный файл перестанет считаться подписанным.").pack(fill="x", padx=14, pady=12)

        # --- история
        hh = tk.Frame(self.inner, bg=t["bg"])
        hh.pack(fill="x", padx=pad, pady=(0, self.S(8)))
        lb = self.label(hh, "НЕДАВНИЕ ФАЙЛЫ", bg=t["bg"])
        lb.pack(side="left")
        self.clear_btn = GhostButton(hh, "Очистить историю", self.clear_history, t, small=True)
        self.clear_btn.pack(side="right")
        self.history_box = tk.Frame(self.inner, bg=t["bg"])
        self.history_box.pack(fill="x", padx=pad, pady=(0, self.S(24)))

        self.render_history()
        self.refresh()
        self.draw_drop()

    def card(self, pad):
        f = tk.Frame(self.inner, bg=self.t["surface"], highlightthickness=1, highlightbackground=self.t["border"])
        f.pack(fill="x", padx=pad, pady=(0, self.S(14)))
        return f

    def label(self, parent, text, bg=None):
        return tk.Label(parent, text=text, bg=bg or self.t["surface"], fg=self.t["muted"], font=("Segoe UI", 9, "bold"))

    def _draw_strip(self, cv):
        cv.delete("all")
        w = cv.winfo_width()
        steps = min(max(w, 1), 120)
        for i in range(steps):
            c = grad(i / max(1, steps - 1))
            cv.create_rectangle(w * i // steps, 0, w * (i + 1) // steps + 1, 4, fill=c, outline=c)

    def _draw_gradient_text(self, cv, text):
        # текст с градиентом: рисуем побуквенно в цвет градиента
        f = tkfont.Font(family="Segoe UI", size=17, weight="bold")
        x, n = 0, len(text)
        for i, ch in enumerate(text):
            cv.create_text(x, self.S(17), text=ch, anchor="w", font=f, fill=grad(i / max(1, n - 1)))
            x += f.measure(ch)

    def _dark_titlebar(self):
        try:
            import ctypes
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            val = ctypes.c_int(0 if self.settings["theme"] == "Light" else 1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), 4)
        except Exception:
            pass

    # ---------------------------------------------------------- выбор файла

    def browse(self):
        if self.busy:
            return
        p = filedialog.askopenfilename(title="Выберите EXE-файл",
                                       filetypes=[("Программы (*.exe)", "*.exe"), ("Все файлы", "*.*")])
        if p:
            self.load_file(p)

    def on_drop(self, event):
        self.set_drop_highlight(False)
        if self.busy:
            return
        try:
            files = self.root.tk.splitlist(event.data)
        except tk.TclError:
            files = [event.data]
        if files:
            self.load_file(files[0])

    def set_drop_highlight(self, on):
        self._drop_hl = on
        try:
            self.draw_drop()
        except tk.TclError:
            pass

    def load_file(self, path):
        path = os.path.abspath(path)
        if os.path.isdir(path):
            return self.toast("Не подходит", "Это папка, а не файл.", True)
        if not os.path.isfile(path):
            return self.toast("Файл не найден", path, True)
        if not path.lower().endswith(".exe"):
            return self.toast("Не подходит", "Поддерживаются только файлы .exe.", True)
        try:
            size = os.path.getsize(path)
        except OSError as e:
            return self.toast("Не удалось прочитать файл", str(e), True)
        if size == 0:
            return self.toast("Пустой файл", "Размер файла равен нулю.", True)
        pe = core.inspect_pe(path)
        if not pe.is_mz:
            return self.toast("Это не Windows EXE", "В файле нет корректного заголовка MZ.", True)

        self.src_path, self.src_size, self.pe = path, size, pe
        self.custom_out, self.out_path = False, None
        self.result = self.last_result = None
        self.progress = 0.0
        self.bar.set(0)
        self.status = ("Файл выбран. Задайте размер и нажмите Add Size.", "muted")
        self.refresh()
        self.draw_drop()

    def draw_drop(self):
        cv = self.drop
        t = self.t
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 20:
            return
        hl = getattr(self, "_drop_hl", False)
        cv.create_rectangle(2, 2, w - 2, h - 2, outline=PINK if hl else t["border"], width=2, dash=(5, 4))
        if not self.src_path:
            if self.logo_big:
                cv.create_image(w // 2, int(h * 0.30), image=self.logo_big)
            cv.create_text(w // 2, int(h * 0.62), text="Перетащите EXE-файл в окно" if HAS_DND else "Выберите EXE-файл",
                           fill=t["text"], font=("Segoe UI", 14, "bold"))
            cv.create_text(w // 2, int(h * 0.82), text="или нажмите здесь", fill=t["muted"], font=("Segoe UI", 10))
            return
        x = self.S(20)
        if self.logo_big:
            cv.create_image(x + 32, h // 2, image=self.logo_big)
        x += self.S(84)
        maxw = w - x - self.S(20)
        f_name = tkfont.Font(family="Segoe UI", size=13, weight="bold")
        f_small = tkfont.Font(family="Segoe UI", size=9)
        cv.create_text(x, int(h * 0.22), anchor="w", fill=t["text"], font=f_name,
                       text=ellipsize(os.path.basename(self.src_path), f_name, maxw))
        cv.create_text(x, int(h * 0.40), anchor="w", fill=t["muted"], font=f_small,
                       text=ellipsize(os.path.dirname(self.src_path), f_small, maxw))
        cv.create_text(x, int(h * 0.58), anchor="w", fill=t["text"], font=("Segoe UI", 10),
                       text=f"Размер: {core.fmt_size(self.src_size)}  ({core.fmt_exact(self.src_size)})")
        if self.pe.is_signed:
            cv.create_text(x, int(h * 0.78), anchor="w", fill=ORANGE, font=f_small, width=maxw,
                           text="Файл имеет цифровую подпись — после изменения она станет недействительной.")
        else:
            cv.create_text(x, int(h * 0.78), anchor="w", fill=t["muted"], font=f_small,
                           text="Нажмите, чтобы выбрать другой файл")

    # ---------------------------------------------------------- размер / обновление

    def preset(self, val, unit):
        if self.busy:
            return
        self.amount_var.set(val)
        self.unit_var.set(unit)

    def refresh_out_label(self):
        if not hasattr(self, "out_label"):
            return
        try:
            f = tkfont.Font(font=self.out_label.cget("font"))
            w = self.out_label.winfo_width()
            self.out_label.configure(text=ellipsize(self.out_path, f, w - 6) if self.out_path else "—")
        except tk.TclError:
            pass

    def refresh(self):
        """Единая точка обновления всех виджетов из состояния."""
        if not hasattr(self, "add_btn"):
            return
        t = self.t
        unit = self.unit_var.get()
        for u, lb in self.unit_labels.items():
            on = u == unit
            lb.configure(bg=PINK if on else t["input"], fg="white" if on else t["muted"])

        add, err = core.parse_size(self.amount_var.get(), unit)
        ok = add is not None
        self.add_bytes = add or 0
        if ok:
            self.amount_info.configure(text="= " + core.fmt_exact(add), fg=t["muted"])
        else:
            self.amount_info.configure(text=err, fg=DANGER)

        if self.src_path and ok and not self.custom_out and not self.busy:
            self.out_path = core.build_output_path(self.src_path, add)
        self.refresh_out_label()

        # размеры
        if self.result:
            o, a, f = self.result.original_size, self.result.added_bytes, self.result.final_size
        elif self.src_path:
            o, a, f = self.src_size, (add if ok else None), (self.src_size + add if ok else None)
        else:
            o = a = f = None
        vals = {"orig": o, "added": a, "final": f}
        for key, (big, small) in self.stat.items():
            v = vals[key]
            if v is None:
                big.configure(text="—")
                small.configure(text="")
            else:
                big.configure(text=("+" if key == "added" else "") + core.fmt_size(v))
                small.configure(text=("+" if key == "added" else "") + core.fmt_exact(v))

        text, kind = self.status
        color = {"muted": t["muted"], "ok": SUCCESS, "err": DANGER, "warn": ORANGE}[kind]
        self.status_label.configure(text=text, fg=color)
        self.bar.set(self.progress)

        self.add_btn.set_enabled(not self.busy and ok and bool(self.src_path) and bool(self.out_path))
        for b in [self.browse_btn, self.out_btn, *self.chip_btns]:
            b.set_enabled(not self.busy)
        self.entry.configure(state="disabled" if self.busy else "normal")
        self.settings_btn.set_enabled(not self.busy)

        for b in (self.cancel_btn, self.open_btn):
            b.pack_forget()
        if self.busy:
            self.cancel_btn.pack(side="right", padx=(self.S(12), 0), ipady=self.S(5))
        elif self.last_result:
            self.open_btn.pack(side="right", padx=(self.S(12), 0), ipady=self.S(5))

    def change_out(self):
        if self.busy:
            return
        if not self.src_path:
            return self.toast("Сначала выберите файл", "Путь результата зависит от исходного EXE.", True)
        base = self.out_path or self.src_path
        p = filedialog.asksaveasfilename(title="Сохранить результат как", defaultextension=".exe",
                                         initialdir=os.path.dirname(base), initialfile=os.path.basename(base),
                                         filetypes=[("Программы (*.exe)", "*.exe")])
        if not p:
            return
        p = os.path.abspath(p)
        if os.path.normcase(p) == os.path.normcase(self.src_path):
            return self.toast("Нельзя перезаписать оригинал", "Выберите другое имя или папку.", True)
        self.out_path, self.custom_out = p, True
        self.refresh()

    # ---------------------------------------------------------- обработка

    def start(self):
        if self.busy or not self.src_path or not self.out_path or self.add_bytes <= 0:
            return
        if not os.path.isfile(self.src_path):
            return self.toast("Файл не найден", "Исходный файл был удалён или перемещён.", True)
        if os.path.normcase(os.path.abspath(self.src_path)) == os.path.normcase(os.path.abspath(self.out_path)):
            return self.toast("Нельзя перезаписать оригинал", "Выберите другой путь результата.", True)

        cur = os.path.getsize(self.src_path)
        if cur != self.src_size:
            self.src_size = cur
            self.draw_drop()

        if self.pe.is_signed and not messagebox.askyesno(
                "Цифровая подпись",
                "Файл подписан цифровой подписью. После добавления данных подпись станет недействительной.\n\nПродолжить?",
                icon="warning"):
            return
        if self.add_bytes >= 1 << 30 and not messagebox.askyesno(
                "Большой файл", f"Будет создан файл размером {core.fmt_size(self.src_size + self.add_bytes)}. Продолжить?"):
            return
        if os.path.exists(self.out_path) and not messagebox.askyesno(
                "Файл существует", f"Файл уже существует:\n{self.out_path}\n\nЗаменить его?", icon="warning"):
            return

        self.busy, self.result, self.last_result = True, None, None
        self.progress = 0.0
        self.status = ("Обработка… 0%", "muted")
        self.refresh()

        self.cancel_evt = threading.Event()
        src, dst, add, ev = self.src_path, self.out_path, self.add_bytes, self.cancel_evt

        def work():
            try:
                r = core.pad_file(src, dst, add, progress=lambda p: self.q.put(("p", p)), cancel=ev)
                self.q.put(("ok", r))
            except core.Cancelled:
                self.q.put(("cancel", None))
            except core.PaddingError as e:
                self.q.put(("err", str(e)))
            except Exception as e:     # noqa
                self.q.put(("err", "Непредвиденная ошибка: " + str(e)))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(40, self.poll)

    def poll(self):
        last_p, final = None, None
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "p":
                    last_p = val
                else:
                    final = (kind, val)
                    break
        except queue.Empty:
            pass

        if last_p is not None and final is None:
            self.progress = last_p
            self.status = (f"Обработка… {last_p * 100:.0f}%", "muted")
            self.bar.set(self.progress)
            self.status_label.configure(text=self.status[0])

        if final is None:
            self.root.after(40, self.poll)
            return

        kind, val = final
        self.busy = False
        self.custom_out = False
        if kind == "ok":
            r = val
            self.result, self.last_result, self.progress = r, r.output_path, 1.0
            self.status = (f"Готово и проверено: добавлено ровно {core.fmt_exact(r.added_bytes)}.", "ok")
            self.history.insert(0, dict(source=self.src_path, output=r.output_path, original=r.original_size,
                                        added=r.added_bytes, final=r.final_size,
                                        date=time.strftime("%d.%m.%Y %H:%M")))
            del self.history[HISTORY_LIMIT:]
            save_json("history.json", self.history)
            self.render_history()
            self.refresh()
            self.toast("Готово!", f"{os.path.basename(r.output_path)} — {core.fmt_size(r.final_size)} "
                                  f"(+{core.fmt_size(r.added_bytes)})")
        elif kind == "cancel":
            self.progress = 0.0
            self.status = ("Операция отменена. Временный файл удалён.", "warn")
            self.refresh()
        else:
            self.progress = 0.0
            self.status = (val, "err")
            self.refresh()
            self.toast("Не удалось", val, True)

    def cancel(self):
        if self.cancel_evt:
            self.cancel_evt.set()
            self.cancel_btn.set_enabled(False)

    def open_result_folder(self):
        if self.last_result:
            self.reveal(self.last_result)

    def reveal(self, path):
        if not os.path.isfile(path):
            return self.toast("Файл не найден", "Он был удалён или перемещён.", True)
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path)])
        except OSError as e:
            self.toast("Не удалось открыть папку", str(e), True)

    # ---------------------------------------------------------- история

    def render_history(self):
        t = self.t
        for w in self.history_box.winfo_children():
            w.destroy()
        self.clear_btn.set_enabled(bool(self.history))
        if not self.history:
            tk.Label(self.history_box, text="История пуста", bg=t["bg"], fg=t["muted"],
                     font=("Segoe UI", 10)).pack(anchor="w")
            return
        for item in self.history:
            row = tk.Frame(self.history_box, bg=t["surface"], highlightthickness=1, highlightbackground=t["border"])
            row.pack(fill="x", pady=(0, 8))
            left = tk.Frame(row, bg=t["surface"])
            left.pack(side="left", fill="x", expand=True, padx=14, pady=10)
            tk.Label(left, text=os.path.basename(item.get("output", "")), bg=t["surface"], fg=t["text"],
                     font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x")
            sub = (f"{core.fmt_size(item.get('original', 0))} → {core.fmt_size(item.get('final', 0))}   "
                   f"(+{core.fmt_exact(item.get('added', 0))})   ·   {item.get('date', '')}")
            tk.Label(left, text=sub, bg=t["surface"], fg=t["muted"], font=("Segoe UI", 9), anchor="w").pack(fill="x")
            GhostButton(row, "Показать", lambda p=item.get("output", ""): self.reveal(p), t, small=True
                        ).pack(side="right", padx=12)

    def clear_history(self):
        self.history.clear()
        try:
            os.remove(os.path.join(data_dir(), "history.json"))
        except OSError:
            pass
        self.render_history()
        self.toast("История очищена", "Сами файлы не удалялись.")

    # ---------------------------------------------------------- уведомления

    def toast(self, title, message, error=False):
        t = self.t
        if getattr(self, "toast_frame", None):
            try:
                self.toast_frame.destroy()
            except tk.TclError:
                pass
        if self.toast_job:
            self.root.after_cancel(self.toast_job)
        f = tk.Frame(self.root, bg=t["surface2"], highlightthickness=1, highlightbackground=t["border"], cursor="hand2")
        tk.Frame(f, bg=DANGER if error else PINK, width=5).pack(side="left", fill="y")
        tk.Label(f, text="✕" if error else "✓", bg=t["surface2"], fg=DANGER if error else SUCCESS,
                 font=("Segoe UI", 18, "bold")).pack(side="left", padx=(16, 10), pady=12)
        col = tk.Frame(f, bg=t["surface2"])
        col.pack(side="left", padx=(0, 20), pady=10)
        tk.Label(col, text=title, bg=t["surface2"], fg=t["text"], font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
        tk.Label(col, text=message, bg=t["surface2"], fg=t["muted"], font=("Segoe UI", 9), anchor="w",
                 justify="left", wraplength=self.S(460)).pack(fill="x")
        f.place(relx=0.5, rely=1.0, y=-self.S(24), anchor="s")
        f.lift()
        for w in [f, *f.winfo_children(), *col.winfo_children()]:
            w.bind("<ButtonRelease-1>", lambda e: self.hide_toast())
        self.toast_frame = f
        self.toast_job = self.root.after(5000, self.hide_toast)

    def hide_toast(self):
        if getattr(self, "toast_frame", None):
            try:
                self.toast_frame.destroy()
            except tk.TclError:
                pass
            self.toast_frame = None

    # ---------------------------------------------------------- настройки

    def open_settings(self):
        if self.busy:
            return
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.lift()
            return
        t = self.t
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title("Настройки")
        win.configure(bg=t["bg"])
        win.resizable(False, False)
        win.transient(self.root)
        try:
            win.iconbitmap(resource_path(os.path.join("assets", "SizeForge.ico")))
        except Exception:
            pass
        x = self.root.winfo_rootx() + (self.root.winfo_width() - self.S(460)) // 2
        y = self.root.winfo_rooty() + self.S(120)
        win.geometry(f"{self.S(460)}x{self.S(430)}+{max(0, x)}+{max(0, y)}")

        tk.Frame(win, bg=PINK, height=3).pack(fill="x")
        tk.Label(win, text="Настройки", bg=t["bg"], fg=t["text"], font=("Segoe UI", 16, "bold")).pack(
            anchor="w", padx=24, pady=(18, 4))
        self.label(win, "ТЕМА ИНТЕРФЕЙСА", bg=t["bg"]).pack(anchor="w", padx=24, pady=(10, 8))

        seg = tk.Frame(win, bg=t["input"], highlightthickness=1, highlightbackground=t["border"])
        seg.pack(anchor="w", padx=24)
        for key, title in THEME_TITLES.items():
            on = key == self.settings["theme"]
            lb = tk.Label(seg, text=title, font=("Segoe UI", 10, "bold"), padx=16, pady=8, cursor="hand2",
                          bg=PINK if on else t["input"], fg="white" if on else t["muted"])
            lb.pack(side="left", padx=2, pady=2)
            lb.bind("<ButtonRelease-1>", lambda e, k=key: self.set_theme(k))

        self.label(win, "О ПРОГРАММЕ", bg=t["bg"]).pack(anchor="w", padx=24, pady=(24, 8))
        card = tk.Frame(win, bg=t["surface"], highlightthickness=1, highlightbackground=t["border"])
        card.pack(fill="x", padx=24)
        top = tk.Frame(card, bg=t["surface"])
        top.pack(fill="x", padx=16, pady=(14, 6))
        if self.logo_small:
            tk.Label(top, image=self.logo_small, bg=t["surface"]).pack(side="left")
        col = tk.Frame(top, bg=t["surface"])
        col.pack(side="left", padx=12)
        tk.Label(col, text=APP_NAME, bg=t["surface"], fg=PINK, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(col, text=f"Версия {APP_VERSION}  ·  Windows 10 / 11", bg=t["surface"], fg=t["muted"],
                 font=("Segoe UI", 9)).pack(anchor="w")
        tk.Label(card, bg=t["surface"], fg=t["muted"], font=("Segoe UI", 9), justify="left", anchor="w", wraplength=self.S(380),
                 text="Создаёт копию EXE-файла, увеличенную на точное число байт: инертные нулевые данные добавляются "
                      "в конец файла. Оригинал не изменяется, результат проверяется после записи."
                 ).pack(fill="x", padx=16, pady=(4, 6))
        tk.Label(card, bg=t["surface"], fg=t["muted"], font=("Segoe UI", 8), justify="left", anchor="w", wraplength=self.S(380),
                 text="Данные: " + data_dir()).pack(fill="x", padx=16, pady=(0, 12))
        GradientButton(win, "Готово", win.destroy, t["bg"], height=self.S(40), font=("Segoe UI", 11, "bold")
                       ).pack(fill="x", padx=24, pady=22)

    def set_theme(self, key):
        if key == self.settings["theme"]:
            return
        self.settings["theme"] = key
        save_json("settings.json", self.settings)
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.destroy()
        self.settings_win = None
        self.build_ui()
        self.root.after(30, self.open_settings)

    # ---------------------------------------------------------- прочее

    def on_wheel(self, e):
        try:
            if self.inner.winfo_reqheight() > self.canvas.winfo_height():
                self.canvas.yview_scroll(-1 * (e.delta // 120), "units")
        except tk.TclError:
            pass

    def on_close(self):
        if self.busy:
            if not messagebox.askyesno("SizeForge", "Идёт обработка. Отменить и выйти?"):
                return
            if self.cancel_evt:
                self.cancel_evt.set()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().run()


if __name__ == "__main__":
    main()
