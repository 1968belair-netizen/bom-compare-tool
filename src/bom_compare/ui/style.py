"""RMA Tools look for the form: dark header band with the BITZER logo, Tahoma, clear sections.

Colours: the band uses the logo's own dark background so the logo sits on it
seamlessly. Status colours stay strong (green / red) for readability.
Tk shows PNG natively, so the logo needs no Pillow at run time.
"""

from __future__ import annotations

from pathlib import Path

FONT = "Tahoma"            # installed on every Windows PC; Arial if not (see pick_font)
FALLBACK_FONT = "Arial"
SIZE = 10
BAND_BG = "#14231E"        # the logo's background
BAND_FG = "#FFFFFF"
BAND_SUB_FG = "#B9C8C1"
SECTION_FG = "#1B1B1B"
ACCENT_GREEN = "#3DAA35"   # thin line under the header band and the "//" in the title
ACTION_GREEN = "#0B5A20"   # main action button (RMA Tools "Look Up" button)
BODY_BG = "#ECECEC"        # light grey window body
TABLE_HEAD_BG = "#3A3A3A"  # dark grey table headers
BANNER_OK_BG = "#E4F2DC"   # light green status banner, dark text
BANNER_BAD_BG = "#F9DEDC"  # light red when Macola is not connected
BANNER_WAIT_BG = "#F2F2F2"
OK_GREEN = "#1E7B34"
ERROR_RED = "#B3261E"
NEUTRAL_GREY = "#6B6B6B"
BANNER_COLORS = {True: (BANNER_OK_BG, "#111111"), False: (BANNER_BAD_BG, "#8A1C14"), None: (BANNER_WAIT_BG, "#333333")}

ASSETS = Path(__file__).resolve().parent / "assets"
LOGO = ASSETS / "bitzer_logo.png"
LOGO_SUBSAMPLE = 4          # 460x175 -> 115x44 in the header band


def pick_font(root) -> str:
    """Tahoma if this PC has it, else Arial. Installed fonts only; nothing is loaded or registered."""
    global FONT
    from tkinter import font as tkfont

    try:
        families = {f.lower() for f in tkfont.families(root)}
    except Exception:  # noqa: BLE001
        families = set()
    FONT = "Tahoma" if "tahoma" in families else FALLBACK_FONT
    return FONT


def font(size: int = SIZE, bold: bool = False):
    return (FONT, size, "bold") if bold else (FONT, size)


def apply(root) -> None:
    """RMA Tools look on the 'clam' theme (the native theme ignores button and heading colours)."""
    from tkinter import ttk

    pick_font(root)
    root.option_add("*Font", font())
    st = ttk.Style(root)
    if "clam" in st.theme_names():
        st.theme_use("clam")
    st.configure(".", font=font(), background=BODY_BG)
    for name in ("TFrame", "TLabel", "TRadiobutton", "TCheckbutton"):
        st.configure(name, background=BODY_BG)
    st.configure("TButton", font=font(), padding=(10, 3), background="#FFFFFF")
    st.configure("Step.TLabel", font=font(SIZE + 1, bold=True), foreground="#111111", background=BODY_BG)
    st.configure("Hint.TLabel", foreground="#555555", background=BODY_BG)
    st.configure("Status.TLabel", background=BODY_BG)
    st.configure("Primary.TButton", font=font(SIZE + 1, bold=True), padding=(14, 5),
                 background=ACTION_GREEN, foreground="#FFFFFF", bordercolor=ACTION_GREEN)
    st.map("Primary.TButton", background=[("disabled", "#8FB79A"), ("active", "#0E7028")],
           foreground=[("disabled", "#EEEEEE")])
    st.configure("Treeview.Heading", font=font(SIZE, bold=True), background=TABLE_HEAD_BG,
                 foreground="#FFFFFF", relief="flat")
    st.map("Treeview.Heading", background=[("active", "#555555")])
    st.configure("Treeview", font=font(), rowheight=22, background="#FFFFFF", fieldbackground="#FFFFFF")
    st.configure("TProgressbar", background=OK_GREEN)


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
    """Dark band across the top: logo, TOOL NAME // SUBTITLE, version on the right (RMA Tools layout)."""
    import tkinter as tk

    band = tk.Frame(master, bg=BAND_BG, padx=12, pady=6)
    band.columnconfigure(4, weight=1)
    logo = load_logo(master)
    if logo is not None:
        lbl = tk.Label(band, image=logo, bg=BAND_BG, bd=0)
        lbl.image = logo  # keep a reference, or Tk drops the picture
        lbl.grid(row=0, column=0, sticky="w", padx=(0, 16))
    tk.Label(band, text=title.upper(), bg=BAND_BG, fg=BAND_FG, font=font(16, bold=True)).grid(
        row=0, column=1, sticky="w")
    tk.Label(band, text="//", bg=BAND_BG, fg=ACCENT_GREEN, font=font(16, bold=True)).grid(
        row=0, column=2, sticky="w", padx=8)
    tk.Label(band, text=subtitle.upper(), bg=BAND_BG, fg=BAND_FG, font=font(11)).grid(
        row=0, column=3, sticky="w")
    tk.Label(band, text=f"version {version}", bg=BAND_BG, fg=BAND_SUB_FG, font=font(10)).grid(
        row=0, column=4, sticky="e")
    return band


def set_window_icon(root) -> None:
    logo = load_logo(root, subsample=2)
    if logo is not None:
        root.iconphoto(True, logo)
        root._bom_icon = logo  # keep a reference
