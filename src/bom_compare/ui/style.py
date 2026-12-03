"""RMA Tools look for the form: dark header band with the BITZER logo, Tahoma, clear sections.

Colours: the band uses the logo's own dark background so the logo sits on it
seamlessly. Status colours stay strong (green / red) for readability.
Tk shows PNG natively, so the logo needs no Pillow at run time.
"""

from __future__ import annotations

from pathlib import Path

FONT = "Tahoma"
SIZE = 10
BAND_BG = "#14231E"        # the logo's background
BAND_FG = "#FFFFFF"
BAND_SUB_FG = "#B9C8C1"
SECTION_FG = "#1B1B1B"
OK_GREEN = "#1E7B34"
ERROR_RED = "#B3261E"
NEUTRAL_GREY = "#6B6B6B"
BANNER_COLORS = {True: (OK_GREEN, "white"), False: (ERROR_RED, "white"), None: (NEUTRAL_GREY, "white")}

ASSETS = Path(__file__).resolve().parent / "assets"
LOGO = ASSETS / "bitzer_logo.png"
LOGO_SUBSAMPLE = 4          # 460x175 -> 115x44 in the header band


def font(size: int = SIZE, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


def apply(root) -> None:
    """Tahoma everywhere, bold section titles, a bold primary button. Safe to call twice."""
    from tkinter import ttk

    root.option_add("*Font", font())
    style = ttk.Style(root)
    for name in ("TLabel", "TButton", "TEntry", "TRadiobutton", "TCheckbutton", "TLabelframe"):
        style.configure(name, font=font())
    style.configure("TLabelframe.Label", font=font(SIZE + 1, bold=True), foreground=SECTION_FG)
    style.configure("Primary.TButton", font=font(SIZE + 1, bold=True), padding=(14, 4))
    style.configure("Hint.TLabel", foreground=NEUTRAL_GREY)


def load_logo(root, subsample: int = LOGO_SUBSAMPLE):
    """The logo as a Tk image, or None if the file is missing (the band then shows text only)."""
    import tkinter as tk

    if not LOGO.is_file():
        return None
    try:
        return tk.PhotoImage(master=root, file=str(LOGO)).subsample(subsample, subsample)
    except tk.TclError:
        return None


def header_band(master, title: str, subtitle: str, version: str):
    """Dark band across the top: logo, tool name, subtitle, version on the right."""
    import tkinter as tk

    band = tk.Frame(master, bg=BAND_BG, padx=12, pady=8)
    band.columnconfigure(1, weight=1)
    logo = load_logo(master)
    if logo is not None:
        lbl = tk.Label(band, image=logo, bg=BAND_BG, bd=0)
        lbl.image = logo  # keep a reference, or Tk drops the picture
        lbl.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 14))
    tk.Label(band, text=title, bg=BAND_BG, fg=BAND_FG, font=font(16, bold=True), anchor="w").grid(
        row=0, column=1, sticky="w")
    tk.Label(band, text=subtitle, bg=BAND_BG, fg=BAND_SUB_FG, font=font(SIZE), anchor="w").grid(
        row=1, column=1, sticky="w")
    tk.Label(band, text=f"v{version}", bg=BAND_BG, fg=BAND_SUB_FG, font=font(9), anchor="e").grid(
        row=0, column=2, sticky="ne")
    return band


def set_window_icon(root) -> None:
    logo = load_logo(root, subsample=2)
    if logo is not None:
        root.iconphoto(True, logo)
        root._bom_icon = logo  # keep a reference
