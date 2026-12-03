"""The tkinter form. Widgets only; the logic lives in controller.py.

Layout, top to bottom:
  1. Macola source: live model search (prefix + Search + pick list) or a saved Macola file
  2. As-of date (default today)
  3. SAP export file
  4. Optional previous report (cross-reference, overrides, unit map)
  5. Order quantity and output folder
  6. Compare / Open output folder, status line, details box
"""

from __future__ import annotations

import datetime as _dt
import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from bom_compare import __version__

from . import backend, controller, style
from .appfiles import log

POLL_MS = 150
BANNER_COLORS = style.BANNER_COLORS
TITLE = "BOM Comparison Tool"
SUBTITLE = "Macola vs SAP bill of materials check  ·  read-only"
PAD = {"padx": 6, "pady": 3}


class BomCompareForm(ttk.Frame):
    def __init__(self, master: tk.Tk, check_on_start: bool = True):
        super().__init__(master, padding=(12, 8, 12, 10))
        self.master = master
        style.apply(master)
        self.worker = controller.Worker()
        self._job = None            # "search" | "compare"
        self._last_output: Path | None = None
        self._models: list[tuple[str, str]] = []

        self.source = tk.StringVar(value=controller.SOURCE_LIVE if backend.LIVE_MACOLA_AVAILABLE
                                   else controller.SOURCE_FILE)
        self.prefix = tk.StringVar()
        self.macola_file = tk.StringVar()
        self.sap_file = tk.StringVar()
        self.as_of = tk.StringVar(value=_dt.date.today().strftime("%Y-%m-%d"))
        self.previous = tk.StringVar()
        self.order_qty = tk.StringVar(value="")
        self.out_folder = tk.StringVar(value=str(controller.default_out_folder()))
        self.status = tk.StringVar(value="Ready.")

        self.header = style.header_band(master, TITLE, SUBTITLE, __version__)
        self.header.grid(row=0, column=0, sticky="ew")
        self.banner_ok: bool | None = None
        self.banner = tk.Label(master, anchor="w", justify="left", wraplength=720, padx=12, pady=6,
                               font=style.font(10, bold=True), cursor="hand2")
        self.banner.grid(row=1, column=0, sticky="ew")
        self.banner.bind("<Button-1>", lambda _e: self.check_connection())
        self._build()
        self._on_source_change()
        self.grid(row=2, column=0, sticky="nsew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(2, weight=1)
        self.set_banner(None, "Checking the Macola connection...")
        if check_on_start:
            self.after(100, self.check_connection)

    # ------------------------------------------------------------ banner
    def set_banner(self, ok: bool | None, text: str) -> None:
        self.banner_ok = ok
        bg, fg = BANNER_COLORS[ok]
        suffix = "   (click to check again)" if ok is False else ""
        self.banner.configure(text=text + suffix, bg=bg, fg=fg)

    def check_connection(self):
        """Run the startup check on its own thread (a slow server must not freeze the window)."""
        import threading

        from .startup import check_and_log

        self.set_banner(None, "Checking the Macola connection...")

        def work():
            b = check_and_log()
            try:
                self.after(0, lambda: self.set_banner(b.ok, b.text))
            except (RuntimeError, tk.TclError):  # window closed meanwhile
                pass

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ layout
    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        row = 0

        src = ttk.LabelFrame(self, text="1. Macola BOM (read-only)", padding=6)
        src.grid(row=row, column=0, columnspan=3, sticky="nsew", **PAD)
        src.columnconfigure(1, weight=1)
        self.rb_live = ttk.Radiobutton(src, text="Live Macola: search model", value=controller.SOURCE_LIVE,
                                       variable=self.source, command=self._on_source_change)
        self.rb_live.grid(row=0, column=0, sticky="w")
        self.e_prefix = ttk.Entry(src, textvariable=self.prefix)
        self.e_prefix.grid(row=0, column=1, sticky="ew", **PAD)
        self.e_prefix.bind("<Return>", lambda _e: self.on_search())
        self.b_search = ttk.Button(src, text="Search", command=self.on_search)
        self.b_search.grid(row=0, column=2, **PAD)
        lst = ttk.Frame(src)
        lst.grid(row=1, column=1, columnspan=2, sticky="nsew", **PAD)
        lst.columnconfigure(0, weight=1)
        self.lb_models = tk.Listbox(lst, height=6, exportselection=False)
        self.lb_models.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(lst, orient="vertical", command=self.lb_models.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.lb_models.configure(yscrollcommand=sb.set)
        if not backend.LIVE_MACOLA_AVAILABLE:
            ttk.Label(src, text="Live search is not in this build yet.", style="Hint.TLabel").grid(
                row=2, column=1, sticky="w", **PAD)
        self.rb_file = ttk.Radiobutton(src, text="Macola file (.csv / .xlsx)", value=controller.SOURCE_FILE,
                                       variable=self.source, command=self._on_source_change)
        self.rb_file.grid(row=3, column=0, sticky="w")
        self.e_macola = ttk.Entry(src, textvariable=self.macola_file)
        self.e_macola.grid(row=3, column=1, sticky="ew", **PAD)
        self.b_macola = ttk.Button(src, text="Browse...", command=lambda: self._pick_file(
            self.macola_file, "Macola query result", [("Macola result", "*.csv *.xlsx *.xlsm")]))
        self.b_macola.grid(row=3, column=2, **PAD)
        row += 1

        self._labeled(row, "2. As-of date (YYYY-MM-DD)", self.as_of, browse=None, width=14)
        row += 1
        self._labeled(row, "3. SAP export (.xlsx)", self.sap_file, browse=lambda: self._pick_file(
            self.sap_file, "SAP export", [("Excel", "*.xlsx *.xlsm")]))
        row += 1
        self._labeled(row, "4. Previous report (optional)", self.previous, browse=lambda: self._pick_file(
            self.previous, "Previous report (cross-reference, overrides, unit map)", [("Excel", "*.xlsx *.xlsm")]))
        row += 1
        self._labeled(row, "SAP order qty (blank = from file)", self.order_qty, browse=None, width=8)
        row += 1
        self._labeled(row, "Output folder", self.out_folder, browse=self._pick_folder)
        row += 1

        btns = ttk.Frame(self)
        btns.grid(row=row, column=0, columnspan=3, sticky="ew", **PAD)
        self.b_compare = ttk.Button(btns, text="Compare", style="Primary.TButton", command=self.on_compare)
        self.b_compare.pack(side="left")
        self.b_open = ttk.Button(btns, text="Open output folder", command=self.on_open_folder, state="disabled")
        self.b_open.pack(side="left", padx=8)
        self.progress = ttk.Progressbar(btns, mode="indeterminate", length=160)
        self.progress.pack(side="right")
        row += 1

        ttk.Label(self, textvariable=self.status, wraplength=640, justify="left").grid(
            row=row, column=0, columnspan=3, sticky="w", **PAD)
        row += 1
        self.details = tk.Text(self, height=8, wrap="word", state="disabled")
        self.details.grid(row=row, column=0, columnspan=3, sticky="nsew", **PAD)
        self.rowconfigure(row, weight=1)

    def _labeled(self, row, text, var, browse, width=None):
        ttk.Label(self, text=text).grid(row=row, column=0, sticky="w", **PAD)
        e = ttk.Entry(self, textvariable=var, width=width or 60)
        e.grid(row=row, column=1, sticky="w" if width else "ew", **PAD)
        if browse:
            ttk.Button(self, text="Browse...", command=browse).grid(row=row, column=2, **PAD)
        return e

    # ------------------------------------------------------------ helpers
    def _pick_file(self, var, title, types):
        path = filedialog.askopenfilename(title=title, filetypes=types + [("All files", "*.*")])
        if path:
            var.set(path)

    def _pick_folder(self):
        path = filedialog.askdirectory(title="Output folder", mustexist=False)
        if path:
            self.out_folder.set(path)

    def _on_source_change(self):
        live = self.source.get() == controller.SOURCE_LIVE
        for w in (self.e_prefix, self.b_search):
            w.configure(state="normal" if live else "disabled")
        self.lb_models.configure(state="normal" if live else "disabled")
        for w in (self.e_macola, self.b_macola):
            w.configure(state="disabled" if live else "normal")

    def _set_details(self, text: str):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def _busy(self, on: bool, text: str):
        self.status.set(text)
        state = "disabled" if on else "normal"
        self.b_compare.configure(state=state)
        if self.source.get() == controller.SOURCE_LIVE:
            self.b_search.configure(state=state)
        if on:
            self.progress.start(12)
        else:
            self.progress.stop()

    def selected_model(self) -> str:
        sel = self.lb_models.curselection()
        return self._models[sel[0]][0] if sel and self._models else ""

    def values(self) -> controller.FormValues:
        return controller.FormValues(
            source=self.source.get(), live_model=self.selected_model(), macola_file=self.macola_file.get(),
            sap_file=self.sap_file.get(), as_of=self.as_of.get(), previous_report=self.previous.get(),
            order_qty=self.order_qty.get(), out_folder=self.out_folder.get(),
        )

    # ------------------------------------------------------------ actions
    def on_search(self):
        if self.worker.busy:
            return
        prefix = self.prefix.get().strip()
        if not prefix:
            self.status.set("Type the start of a model number, then Search.")
            return
        self._job = "search"
        self._busy(True, f"Searching Macola for '{prefix}'...")
        self.worker.start(backend.search_models, prefix)
        self.after(POLL_MS, self._poll)

    def on_compare(self):
        if self.worker.busy:
            return
        try:
            opts = controller.build_options(self.values())
        except controller.InputError as exc:
            self.status.set(str(exc))
            return
        self._job = "compare"
        log.info("Compare: SAP=%s Macola=%s as_of=%s previous=%s out=%s", Path(opts.sap_file).name,
                 opts.live_model or (Path(opts.macola_file).name if opts.macola_file else ""),
                 opts.as_of, Path(opts.previous_report).name if opts.previous_report else "", opts.out)
        self._set_details("")
        self._busy(True, "Comparing... this can take a minute.")
        controller.attach_progress(opts, self.worker.progress)
        self.worker.start(backend.run, opts)
        self.after(POLL_MS, self._poll)

    def on_open_folder(self):
        folder = self._last_output.parent if self._last_output else Path(self.out_folder.get())
        try:
            controller.open_folder(folder)
        except Exception as exc:  # noqa: BLE001
            self.status.set(controller.friendly_error(exc))

    def _poll(self):
        try:
            msg = self.worker.messages.get_nowait()
        except queue.Empty:
            self.after(POLL_MS, self._poll)
            return
        if msg.kind == "progress":
            log.info("  %s", msg.payload)
            self.status.set(msg.payload)
            self.after(POLL_MS, self._poll)
            return
        job, self._job = self._job, None
        if msg.kind == "error":
            short, tb = msg.payload
            log.error("%s failed: %s\n%s", job, short, tb.rstrip())
            self._busy(False, f"Error: {short}")
            self._set_details(tb)
            return
        if job == "search":
            self._models = list(msg.payload)
            log.info("Search '%s': %d model(s)", self.prefix.get().strip(), len(self._models))
            self.lb_models.delete(0, "end")
            for number, desc in self._models:
                self.lb_models.insert("end", f"{number}   {desc}")
            self._busy(False, f"{len(self._models)} model(s) found. Pick one, then Compare."
                       if self._models else "No models found for that prefix.")
        else:
            self._last_output = Path(msg.payload)
            log.info("Compare done: %s", self._last_output)
            self.b_open.configure(state="normal")
            self._busy(False, f"Done. Report: {self._last_output}")
            self._set_details(f"Wrote {self._last_output}")


def launch() -> None:
    from tkinter import messagebox

    from .appfiles import install_crash_handlers

    root = tk.Tk()
    root.title(f"BOMCompare {__version__}: Macola vs SAP (read-only)")
    root.minsize(760, 640)
    style.set_window_icon(root)

    def show(message):
        messagebox.showerror("BOMCompare", message, parent=root)

    install_crash_handlers(show=lambda m: root.after(0, lambda: show(m)))
    # Errors inside button handlers go through Tk, not sys.excepthook:
    root.report_callback_exception = lambda *exc: sys.excepthook(*exc)
    BomCompareForm(root)
    root.mainloop()
