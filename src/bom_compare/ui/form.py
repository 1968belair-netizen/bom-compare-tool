"""The tkinter form. Widgets only; the logic lives in controller.py.

Layout, top to bottom:
  1. Macola source: live model search (prefix + Search + pick list) or a saved Macola file
  2. As-of date (default today)
  3. SAP export file
  4. Optional previous report (cross-reference, overrides, unit map)
  5. Order quantity, SAP configurable / configured material (optional) and output folder
  6. Compare / Open output folder, status line, details box
"""

from __future__ import annotations

import datetime as _dt
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from bom_compare import __version__

from bom_compare import batch as batch_mod

from . import backend, controller, style
from .appfiles import log

POLL_MS = 150
BANNER_COLORS = style.BANNER_COLORS
TITLE = "BOM Comparison Tool"
SUBTITLE = "Macola vs SAP bill of materials check, read-only"
PAD = {"padx": 6, "pady": 2}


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
        self.configurable = tk.StringVar(value="")
        self.configured = tk.StringVar(value="")
        self.output = tk.StringVar(value="side")  # Side by side (default, jacob 2026-12-14) / advanced full report
        self.out_folder = tk.StringVar(value=str(controller.default_out_folder()))
        self.status = tk.StringVar(value="Ready.")
        self.only_text = controller.load_only_text()  # pasted list for bulk mode, remembered between runs
        self.only_button = tk.StringVar()
        self._refresh_only_button()

        self.header = style.header_band(master, TITLE, SUBTITLE, __version__)
        self.header.grid(row=0, column=0, sticky="ew")
        tk.Frame(master, bg=style.ACCENT_GREEN, height=3).grid(row=1, column=0, sticky="ew")
        self.banner_ok: bool | None = None
        holder = tk.Frame(master, bg=style.BODY_BG, padx=10, pady=8)
        holder.grid(row=2, column=0, sticky="ew")
        holder.columnconfigure(0, weight=1)
        self.banner = tk.Label(holder, anchor="w", justify="left", wraplength=900, padx=8, pady=4,
                               font=style.font(10), cursor="hand2", bd=1, relief="solid",
                               highlightthickness=0)
        self.banner.grid(row=0, column=0, sticky="ew")
        self.banner.bind("<Button-1>", lambda _e: self.check_connection())
        self._build()
        self._on_source_change()
        self.grid(row=3, column=0, sticky="nsew")
        self.statusbar = self._build_statusbar(master)
        self.statusbar.grid(row=4, column=0, sticky="ew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(3, weight=1)
        master.configure(bg=style.BODY_BG)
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
    def _step(self, row, text, hint=None):
        ttk.Label(self, text=text, style="Step.TLabel").grid(row=row, column=0, columnspan=3, sticky="w",
                                                             pady=(6, 1))
        if hint:
            ttk.Label(self, text=hint, style="Hint.TLabel").grid(row=row + 1, column=0, columnspan=3, sticky="w")
            return row + 2
        return row + 1

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        row = self._step(0, "STEP 1: Choose the Macola model (read-only)")
        self.rb_live = ttk.Radiobutton(self, text="Live Macola: search model", value=controller.SOURCE_LIVE,
                                       variable=self.source, command=self._on_source_change)
        self.rb_live.grid(row=row, column=0, sticky="w", **PAD)
        self.e_prefix = ttk.Entry(self, textvariable=self.prefix, width=30)
        self.e_prefix.grid(row=row, column=1, sticky="w", **PAD)
        self.e_prefix.bind("<Return>", lambda _e: self.on_search())
        self.b_search = ttk.Button(self, text="Search", command=self.on_search)
        self.b_search.grid(row=row, column=2, sticky="w", **PAD)
        row += 1
        lst = ttk.Frame(self)
        lst.grid(row=row, column=0, columnspan=3, sticky="nsew", **PAD)
        lst.columnconfigure(0, weight=1)
        self.tv_models = ttk.Treeview(lst, columns=("model", "description"), show="headings", height=4,
                                      selectmode="browse")
        self.tv_models.heading("model", text="Model", anchor="w")
        self.tv_models.heading("description", text="Description", anchor="w")
        self.tv_models.column("model", width=180, anchor="w")
        self.tv_models.column("description", width=520, anchor="w")
        self.tv_models.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(lst, orient="vertical", command=self.tv_models.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tv_models.configure(yscrollcommand=sb.set)
        self.tv_models.bind("<<TreeviewSelect>>", lambda _e: self._fill_variant())
        row += 1
        if not backend.LIVE_MACOLA_AVAILABLE:
            ttk.Label(self, text="Live search is not in this build yet.", style="Hint.TLabel").grid(
                row=row, column=0, columnspan=3, sticky="w", **PAD)
            row += 1
        self.rb_file = ttk.Radiobutton(self, text="Or a saved Macola file (.csv / .xlsx)",
                                       value=controller.SOURCE_FILE, variable=self.source,
                                       command=self._on_source_change)
        self.rb_file.grid(row=row, column=0, sticky="w", **PAD)
        self.e_macola = ttk.Entry(self, textvariable=self.macola_file)
        self.e_macola.grid(row=row, column=1, sticky="ew", **PAD)
        self.b_macola = ttk.Button(self, text="Browse...", command=lambda: self._pick_file(
            self.macola_file, "Macola query result", [("Macola result", "*.csv *.xlsx *.xlsm")]))
        self.b_macola.grid(row=row, column=2, sticky="w", **PAD)
        row += 1

        row = self._step(row, "STEP 2: Choose the SAP export and options")
        self._labeled(row, "SAP export (.xlsx) or folder", self.sap_file, browse=lambda: self._pick_file(
            self.sap_file, "SAP export", [("Excel", "*.xlsx *.xlsm")]))
        # bulk mode: a folder named <ZMAV>_<Macola model>.xlsx files; compared with live Macola
        ttk.Button(self, text="Folder...", command=self._pick_sap_folder).grid(row=row, column=3, sticky="w",
                                                                              padx=(0, 6), pady=3)
        row += 1
        self._labeled(row, "As-of date (YYYY-MM-DD)", self.as_of, browse=None, width=14)
        # folder mode: limit the run to a pasted list. Beside the date, so the form stays as narrow as before
        ttk.Button(self, textvariable=self.only_button, command=self._edit_only_list).grid(
            row=row, column=2, columnspan=2, sticky="w", **PAD)
        row += 1
        self._labeled(row, "Previous report (optional)", self.previous, browse=lambda: self._pick_file(
            self.previous, "Previous report (cross-reference, overrides, unit map)", [("Excel", "*.xlsx *.xlsm")]))
        row += 1
        self._labeled(row, "SAP order qty (blank = from file)", self.order_qty, browse=None, width=8)
        row += 1
        # one row for both, so the form still fits a 768-pixel-high screen
        ttk.Label(self, text="SAP configurable / configured material (optional)").grid(row=row, column=0,
                                                                                     sticky="w", **PAD)
        pair = ttk.Frame(self)
        pair.grid(row=row, column=1, columnspan=2, sticky="w", **PAD)
        ttk.Entry(pair, textvariable=self.configurable, width=16).grid(row=0, column=0, sticky="w")
        ttk.Label(pair, text=" super BOM    ").grid(row=0, column=1, sticky="w")
        ttk.Entry(pair, textvariable=self.configured, width=16).grid(row=0, column=2, sticky="w")
        ttk.Label(pair, text=" variant").grid(row=0, column=3, sticky="w")
        row += 1
        self._labeled(row, "Output folder", self.out_folder, browse=self._pick_folder)
        row += 1

        self.b_compare = ttk.Button(self, text="Compare  (read-only, nothing is changed)", style="Primary.TButton",
                                    command=self.on_compare)
        self.b_compare.grid(row=row, column=0, columnspan=2, sticky="w", padx=6, pady=(8, 2))
        # on the Compare row, so the form still fits a 768-pixel-high screen
        choice = ttk.Frame(self)
        choice.grid(row=row, column=1, columnspan=2, sticky="e", padx=6, pady=(8, 2))
        ttk.Radiobutton(choice, text="Side by side", value="side", variable=self.output).grid(
            row=0, column=0, sticky="w")
        ttk.Radiobutton(choice, text="Advanced: full report", value="both", variable=self.output).grid(
            row=0, column=1, sticky="w", padx=(8, 0))
        row += 1

        row = self._step(row, "STEP 3: Result  (the Side by side workbook; full report on request)")
        self.details = tk.Text(self, height=3, wrap="word", state="disabled", bd=1, relief="solid",
                               highlightthickness=0)
        self.details.grid(row=row, column=0, columnspan=3, sticky="nsew", **PAD)
        self.rowconfigure(row, weight=1)
        row += 1
        self.b_open = ttk.Button(self, text="Open output folder", command=self.on_open_folder, state="disabled")
        self.b_open.grid(row=row, column=0, sticky="w", padx=6, pady=(4, 0))
        # beside "Open output folder" (no new row or column, so the form size is unchanged); batch only
        self._stop_event = threading.Event()
        self.b_stop = ttk.Button(self, text="Stop after this file", command=self.on_stop, state="disabled")
        self.b_stop.grid(row=row, column=1, sticky="w", padx=6, pady=(4, 0))

    def _build_statusbar(self, master):
        bar = tk.Frame(master, bg=style.BODY_BG, padx=12, pady=6)
        bar.columnconfigure(0, weight=1)
        ttk.Label(bar, textvariable=self.status, style="Status.TLabel", wraplength=520, justify="left").grid(
            row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=420)
        self.progress.grid(row=0, column=1, sticky="e", padx=(12, 0))
        return bar

    def _labeled(self, row, text, var, browse, width=None):
        ttk.Label(self, text=text).grid(row=row, column=0, sticky="w", **PAD)
        e = ttk.Entry(self, textvariable=var, width=width or 60)
        e.grid(row=row, column=1, sticky="w" if width else "ew", **PAD)
        if browse:
            ttk.Button(self, text="Browse...", command=browse).grid(row=row, column=2, sticky="w", **PAD)
        return e

    # ------------------------------------------------------------ helpers
    def _fill_variant(self) -> None:
        """Fill the SAP variant from the model list (local folder, optional) when the user hasn't typed one."""
        model = self.selected_model()
        if not model or (self.configured.get().strip() and self.configured.get() != getattr(self, "_auto", "")):
            return
        try:
            from bom_compare import model_list
            if not hasattr(self, "_model_list"):
                self._model_list = model_list.load()
            entry = self._model_list.find(model) if self._model_list else None
        except Exception as exc:  # noqa: BLE001 - the list is optional
            log.info("Model list not read: %s", exc)
            return
        self._auto = entry.material if entry and entry.material else ""
        self.configured.set(self._auto)
        if entry:
            text = f"{entry.model}: SAP {entry.material or 'none yet (#N/A)'}"
            text += f" ({entry.type_text})" if entry.type_text else ""
            text += f", family {entry.family}" if entry.family else ""
            self.status.set(text + " (from the model list)")

    def _pick_file(self, var, title, types):
        path = filedialog.askopenfilename(title=title, filetypes=types + [("All files", "*.*")])
        if path:
            var.set(path)

    def _pick_sap_folder(self):
        path = filedialog.askdirectory(title="Folder of SAP exports (<ZMAV>_<Macola model>.xlsx)", mustexist=True)
        if path:
            self.sap_file.set(path)
            self.status.set("Folder mode: every export is compared with live Macola. Click Compare.")

    def _refresh_only_button(self):
        n = len(batch_mod.parse_only(self.only_text))
        self.only_button.set(f"Limited: {n} items" if n else "Limit to list...")

    def _edit_only_list(self):
        """Small window: paste a column from Excel, one ZMAV or Macola model per line. Empty = whole folder."""
        win = tk.Toplevel(self.master)
        win.title("Limit to list")
        win.transient(self.master)
        win.columnconfigure(0, weight=1)
        win.rowconfigure(1, weight=1)
        ttk.Label(win, text="Paste ZMAVs or Macola models, one per line (straight from an Excel column).\n"
                            "Only these files are compared. Leave it empty to compare the whole folder.",
                  justify="left").grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(8, 4))
        box = tk.Text(win, width=44, height=14, wrap="none", bd=1, relief="solid", highlightthickness=0)
        box.grid(row=1, column=0, columnspan=3, sticky="nsew", padx=(8, 0), pady=2)
        sb = ttk.Scrollbar(win, orient="vertical", command=box.yview)
        sb.grid(row=1, column=3, sticky="ns", padx=(0, 8), pady=2)
        box.configure(yscrollcommand=sb.set)
        box.insert("1.0", self.only_text)
        count = tk.StringVar()

        def update_count(_e=None):
            count.set(f"{len(batch_mod.parse_only(box.get('1.0', 'end')))} items")

        box.bind("<KeyRelease>", update_count)
        box.bind("<<Paste>>", lambda _e: win.after(50, update_count))
        update_count()
        ttk.Label(win, textvariable=count).grid(row=2, column=0, sticky="w", padx=8)

        def save():
            self.only_text = "\n".join(batch_mod.parse_only(box.get("1.0", "end")))
            controller.save_only_text(self.only_text)
            self._refresh_only_button()
            n = len(batch_mod.parse_only(self.only_text))
            self.status.set(f"Limited to {n} items. Folder mode compares only those." if n else
                            "No list: folder mode compares every export in the folder.")
            win.destroy()

        def clear():
            box.delete("1.0", "end")
            update_count()

        ttk.Button(win, text="OK", command=save, style="Primary.TButton").grid(row=3, column=0, sticky="w",
                                                                                padx=8, pady=8)
        ttk.Button(win, text="Clear", command=clear).grid(row=3, column=1, sticky="w", pady=8)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=3, column=2, sticky="e", pady=8)
        box.focus_set()

    def _pick_folder(self):
        path = filedialog.askdirectory(title="Output folder", mustexist=False)
        if path:
            self.out_folder.set(path)

    def _on_source_change(self):
        live = self.source.get() == controller.SOURCE_LIVE
        for w in (self.e_prefix, self.b_search):
            w.configure(state="normal" if live else "disabled")
        self.tv_models.state(["!disabled"] if live else ["disabled"])
        for w in (self.e_macola, self.b_macola):
            w.configure(state="disabled" if live else "normal")

    def _set_details(self, text: str):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def on_stop(self):
        """Batch only: the file being compared finishes, then the Batch summary is written for what is done."""
        self._stop_event.set()
        self.b_stop.configure(state="disabled")
        self.status.set("Stopping after the current file ... the Batch summary is still written.")

    def _busy(self, on: bool, text: str):
        self.status.set(text)
        if not on:
            self.b_stop.configure(state="disabled")
        state = "disabled" if on else "normal"
        self.b_compare.configure(state=state)
        if self.source.get() == controller.SOURCE_LIVE:
            self.b_search.configure(state=state)
        if on:
            self.progress.start(12)
        else:
            self.progress.stop()

    def selected_model(self) -> str:
        sel = self.tv_models.selection()
        return str(self.tv_models.item(sel[0], "values")[0]) if sel else ""

    def set_models(self, models, select_first: bool = False) -> None:
        self._models = list(models)
        self.tv_models.delete(*self.tv_models.get_children())
        for number, desc in self._models:
            self.tv_models.insert("", "end", values=(number, desc))
        if select_first and self._models:
            first = self.tv_models.get_children()[0]
            self.tv_models.selection_set(first)
            self.tv_models.focus(first)

    def values(self) -> controller.FormValues:
        return controller.FormValues(
            source=self.source.get(), live_model=self.selected_model(), macola_file=self.macola_file.get(),
            sap_file=self.sap_file.get(), as_of=self.as_of.get(), previous_report=self.previous.get(),
            order_qty=self.order_qty.get(), out_folder=self.out_folder.get(),
            configurable_material=self.configurable.get(), configured_material=self.configured.get(),
            output=self.output.get(), only_text=self.only_text,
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
        values = self.values()
        if controller.is_batch(values):
            return self._on_batch(values)
        try:
            opts = controller.build_options(values)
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

    def _on_batch(self, values):
        try:
            opts = controller.build_batch_options(values)
        except controller.InputError as exc:
            self.status.set(str(exc))
            return
        self._job = "compare"
        log.info("Batch: folder=%s out=%s as_of=%s limited_to=%s", opts.folder, opts.out, opts.as_of,
                 len(opts.only or []))
        self._set_details("")
        self._busy(True, "Batch: comparing every export in the folder... this takes a while.")
        opts.progress = self.worker.progress
        self._stop_event.clear()
        opts.should_stop = self._stop_event.is_set
        self.worker.start(backend.run_batch, opts)
        self.b_stop.configure(state="normal")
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
            self.set_models(msg.payload)
            log.info("Search '%s': %d model(s)", self.prefix.get().strip(), len(self._models))
            self._busy(False, f"{len(self._models)} model(s) found. Pick one, then Compare."
                       if self._models else "No models found for that prefix.")
        else:
            batch = getattr(msg.payload, "summary_path", None)
            self._last_output = Path(batch) if batch else Path(msg.payload)
            log.info("Compare done: %s", self._last_output)
            self.b_open.configure(state="normal")
            if batch:
                r = msg.payload
                text = (f"{r.count('Done')} compared, {r.count('Not matched')} not matched, "
                        f"{r.count('Skipped')} skipped, {r.count('Error')} errors"
                        + (f", {r.count('Not run')} not run." if r.count('Not run') else "."))
                self._busy(False, f"Batch done. {text}")
                self._set_details(f"{text}\nBatch summary: {self._last_output}")
            else:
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
