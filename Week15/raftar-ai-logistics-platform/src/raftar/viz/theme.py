"""Shared visual theme for report figures and Folium maps.

The same palette and type as the live portal: warm paper background, ink text,
grey for the alternatives and amber for the one thing each chart is about.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib as mpl
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap

# ---------------------------------------------------------------- palette
PAPER = "#F7F4EE"
SURFACE = "#FFFDF9"
BORDER = "#E4DDCF"
BORDER_STRONG = "#C9BFAB"
INK = "#1C1A16"
INK_2 = "#3C3830"
MUTED = "#6B6356"
TRACK = "#EFE9DD"

MARK = "#E08A1E"        # amber: bars, lines, dots
MARK_SOFT = "#FBEAD2"   # amber tint: bands, fills
ACCENT = "#9A520A"      # amber dark: text and outlines on amber

POSITIVE = "#1F6B4F"
WARN = "#8A4A06"
NEGATIVE = "#B3361F"

GREY_LIGHT = "#D6CDBB"
GREY = "#B8AD98"
GREY_MID = "#AEA288"
GREY_DARK = "#5F574B"

# one colour per rider route; warm and muted so it sits with the amber palette
ROUTE_PALETTE = ["#E08A1E", "#1F6B4F", "#3E6A8A", "#B3361F", "#7A3E05", "#6B7F3A", "#7D4E7A", "#2F8C86"]

# light -> dark amber, for "more of something" on maps and colorbars
SEQ_AMBER = ["#FBF3E4", "#F6D9A8", "#EEB060", "#E08A1E", "#B8650C", "#7A3E05"]
# below-target -> above-target, centred on a neutral sand
DIV_GREEN_AMBER = ["#1F6B4F", "#7FA893", "#EDE6D6", "#E9A651", "#B3361F"]

FONT_DIR = Path(__file__).resolve().parent / "fonts"
SANS = "Instrument Sans"
MONO = "IBM Plex Mono"


def seq_cmap() -> LinearSegmentedColormap:
    return LinearSegmentedColormap.from_list("raftar_amber", SEQ_AMBER)


def div_cmap() -> LinearSegmentedColormap:
    return LinearSegmentedColormap.from_list("raftar_div", DIV_GREEN_AMBER)


# ---------------------------------------------------------------- matplotlib
_fonts_loaded = False


def _load_fonts() -> None:
    global _fonts_loaded
    if _fonts_loaded:
        return
    for ttf in FONT_DIR.glob("*.ttf"):
        font_manager.fontManager.addfont(str(ttf))
    _fonts_loaded = True


def apply_mpl_theme() -> None:
    """Set matplotlib defaults to the portal look. Safe to call more than once."""
    _load_fonts()
    mpl.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "figure.dpi": 100,
            "savefig.dpi": 160,
            "savefig.facecolor": SURFACE,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.25,
            "axes.facecolor": SURFACE,
            "axes.edgecolor": BORDER_STRONG,
            "axes.linewidth": 0.8,
            "axes.labelcolor": MUTED,
            "axes.labelsize": 10.5,
            "axes.titlesize": 12,
            "axes.titleweight": "semibold",
            "axes.titlecolor": INK,
            "axes.titlelocation": "left",
            "axes.titlepad": 10,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": False,
            "axes.axisbelow": True,
            "axes.prop_cycle": mpl.cycler(color=[MARK, GREY_DARK, GREY, POSITIVE]),
            "grid.color": TRACK,
            "grid.linewidth": 0.9,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "xtick.labelcolor": INK_2,
            "ytick.labelcolor": INK_2,
            "xtick.labelsize": 9.5,
            "ytick.labelsize": 9.5,
            "xtick.major.size": 0,
            "ytick.major.size": 0,
            "xtick.major.pad": 6,
            "ytick.major.pad": 6,
            "font.family": "sans-serif",
            "font.sans-serif": [SANS, "Segoe UI", "Arial", "DejaVu Sans"],
            "font.size": 10,
            "text.color": INK,
            "legend.frameon": False,
            "legend.fontsize": 9.5,
            "legend.labelcolor": INK_2,
            "legend.handlelength": 1.4,
            "legend.borderaxespad": 0.3,
            "lines.linewidth": 2.0,
            "lines.solid_capstyle": "round",
            "patch.linewidth": 0,
            "hist.bins": 40,
            "image.cmap": "raftar_amber",
        }
    )
    for cmap in (seq_cmap(), div_cmap()):
        if cmap.name not in mpl.colormaps:
            mpl.colormaps.register(cmap)


def ygrid(ax) -> None:
    ax.grid(axis="y", color=TRACK, linewidth=0.9)
    ax.spines["left"].set_visible(False)


def xgrid(ax) -> None:
    ax.grid(axis="x", color=TRACK, linewidth=0.9)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)


def headline(fig, title: str, subtitle: str | None = None) -> None:
    """Figure-level finding, left aligned above all panels, spaced in inches."""
    h = fig.get_figheight()
    fig.text(0.012, 1 - 0.16 / h, title, ha="left", va="top", fontsize=15, fontweight="semibold", color=INK)
    if subtitle:
        fig.text(0.012, 1 - 0.52 / h, subtitle, ha="left", va="top", fontsize=10.5, color=MUTED)
    fig._raftar_top = 1 - (0.95 if subtitle else 0.62) / h


def fit_below_headline(fig, **kw) -> None:
    fig.tight_layout(rect=(0, 0, 1, getattr(fig, "_raftar_top", 0.95)), **kw)


def source_note(fig, text: str) -> None:
    fig.text(0.012, -0.02, text, ha="left", va="top", fontsize=8.5, color=MUTED)


def label_bars(ax, bars, fmt="{:.1f}", horizontal=False, color=INK_2, pad=None, bold_index=None, inside=False):
    """Direct value labels instead of an axis the reader has to trace."""
    for i, b in enumerate(bars):
        weight = "semibold" if bold_index is not None and i == bold_index else "normal"
        if horizontal:
            v = b.get_width()
            p = pad if pad is not None else ax.get_xlim()[1] * 0.012
            ax.text(v + p, b.get_y() + b.get_height() / 2, fmt.format(v), va="center", ha="left",
                    fontsize=9, color=color, fontweight=weight)
        else:
            v = b.get_height()
            p = pad if pad is not None else ax.get_ylim()[1] * 0.012
            ax.text(b.get_x() + b.get_width() / 2, v + p, fmt.format(v), ha="center", va="bottom",
                    fontsize=9, color=color, fontweight=weight)


# ---------------------------------------------------------------- folium
# OpenStreetMap tiles (no API key), quietened with a CSS filter in MAP_CSS so the data,
# not the streets, carries the colour.
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
OLD_TILE_URLS = ("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",)

MAP_CSS = f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  html, body {{ background: {PAPER}; }}
  .leaflet-container {{ background: {PAPER}; font-family: '{SANS}', 'Segoe UI', system-ui, sans-serif; font-size: 13px; color: {INK}; }}
  .leaflet-tooltip, .leaflet-popup-content-wrapper {{
    font-family: '{SANS}', 'Segoe UI', system-ui, sans-serif; font-size: 12.5px; line-height: 1.45;
    color: {INK}; background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    box-shadow: 0 2px 8px rgba(28,26,22,0.10); padding: 7px 10px;
  }}
  .leaflet-tooltip-top:before {{ border-top-color: {BORDER}; }}
  .leaflet-tooltip-bottom:before {{ border-bottom-color: {BORDER}; }}
  .leaflet-tooltip-left:before {{ border-left-color: {BORDER}; }}
  .leaflet-tooltip-right:before {{ border-right-color: {BORDER}; }}
  .leaflet-tooltip b, .leaflet-tooltip th {{ font-weight: 600; color: {INK}; }}
  .leaflet-tooltip table td, .leaflet-tooltip table th {{ padding: 1px 6px 1px 0; text-align: left; }}
  .leaflet-control-layers {{
    font-family: '{SANS}', 'Segoe UI', system-ui, sans-serif; background: {SURFACE};
    border: 1px solid {BORDER} !important; border-radius: 6px !important; box-shadow: none !important;
    color: {INK_2}; padding: 6px 10px 6px 6px;
  }}
  .leaflet-control-layers label {{ margin: 2px 0; }}
  .leaflet-control-layers input {{ accent-color: {MARK}; }}
  .leaflet-bar a {{ color: {INK_2}; background: {SURFACE}; border-color: {BORDER}; }}
  .leaflet-bar {{ border: 1px solid {BORDER} !important; box-shadow: none !important; }}
  .leaflet-control-attribution {{ background: rgba(255,253,249,0.85) !important; color: {MUTED}; font-size: 10.5px; }}
  .leaflet-control-attribution a {{ color: {MUTED}; }}
  .leaflet-tile-pane {{ filter: grayscale(1) sepia(0.18) contrast(0.82) brightness(1.1); opacity: 0.9; }}
  .legend.leaflet-control {{
    background: rgba(255,253,249,0.95); border: 1px solid {BORDER}; border-radius: 6px; padding: 2px 4px 4px;
  }}
  .legend.leaflet-control svg {{ height: 46px; overflow: visible; display: block; }}
  .legend text {{ fill: {INK_2}; font-family: '{SANS}', 'Segoe UI', system-ui, sans-serif; font-size: 11px; }}
  .legend .caption {{ fill: {INK}; font-weight: 600; font-size: 12px; }}
  .legend .domain {{ display: none; }}
  .raftar-key {{
    background: rgba(255,253,249,0.95); border: 1px solid {BORDER}; border-radius: 6px;
    padding: 8px 11px; font-size: 12px; line-height: 1.6; color: {INK_2};
  }}
  .raftar-key b {{ display: block; color: {INK}; font-weight: 600; font-size: 12.5px; margin-bottom: 2px; }}
  .raftar-key i {{ display: inline-block; width: 12px; height: 12px; border-radius: 50%; margin-right: 6px; vertical-align: -1px; }}
  .raftar-key i.line {{ width: 18px; height: 0; border-radius: 0; border-top: 3px solid; vertical-align: 3px; }}
  .raftar-key i.dash {{ width: 18px; height: 0; border-radius: 0; border-top: 2px dashed; vertical-align: 3px; }}
</style>
"""


def new_map(location, zoom_start: int = 12, **kwargs):
    """A Folium map on the light basemap with portal fonts and control styling."""
    import folium

    m = folium.Map(location=location, zoom_start=zoom_start, tiles=None, control_scale=True, **kwargs)
    folium.TileLayer(tiles=TILE_URL, attr=TILE_ATTR, name="Base map", max_zoom=19, control=False).add_to(m)
    m.get_root().header.add_child(folium.Element(MAP_CSS))
    return m


def linear_colormap(vmin: float, vmax: float, caption: str, colors=None):
    import branca.colormap as cm

    from matplotlib.ticker import MaxNLocator

    ticks = [float(t) for t in MaxNLocator(nbins=5).tick_values(vmin, vmax) if vmin <= t <= vmax]
    return cm.LinearColormap(colors or SEQ_AMBER, vmin=vmin, vmax=vmax, caption=caption,
                             tick_labels=ticks or None, text_color=INK_2)


def add_key(m, title: str, rows: list[tuple[str, str, str]], position: str = "bottomleft") -> None:
    """Small HTML key. rows: (kind, colour, label), kind in {'dot','line','dash'}."""
    import json

    from branca.element import MacroElement, Template

    items = "".join(
        f'<div><i class="{"" if kind == "dot" else kind}" style="'
        + (f"background:{col};" if kind == "dot" else f"border-top-color:{col};")
        + f'"></i>{label}</div>'
        for kind, col, label in rows
    )
    html = f'<div class="raftar-key"><b>{title}</b>{items}</div>'
    tmpl = Template(
        """
        {% macro script(this, kwargs) %}
        (function(){
          var ctl = L.control({position: '""" + position + """'});
          ctl.onAdd = function(){ var d = L.DomUtil.create('div', 'leaflet-control'); d.innerHTML = """ + json.dumps(html) + """; return d; };
          ctl.addTo({{ this._parent.get_name() }});
        })();
        {% endmacro %}
        """
    )
    el = MacroElement()
    el._template = tmpl
    m.add_child(el)


def restyle_saved_map(html: str, color_map: dict[str, str] | None = None) -> str:
    """Bring an already-saved Folium map onto the light basemap and portal styling.

    Used for maps whose inputs cannot be rebuilt bit-for-bit (time-limited solver runs):
    only presentation changes, never the geometry or the numbers in it.
    """
    import json
    import re

    for old in OLD_TILE_URLS:
        html = html.replace(json.dumps(old), json.dumps(TILE_URL))
    html = re.sub(r'"attribution": "[^"]*OpenStreetMap[^"]*"', '"attribution": ' + json.dumps(TILE_ATTR), html, count=1)
    # the basemap is not a choice the reader needs in the layer list
    html = re.sub(r'base_layers : \{[^}]*\}', 'base_layers : {}', html)
    for old, new in (color_map or {}).items():
        html = html.replace(f'"{old}"', f'"{new}"')
    # drop any theme block injected by an earlier run, then add the current one
    start = '<link rel="preconnect" href="https://fonts.googleapis.com">'
    while start in html:
        i = html.index(start)
        j = html.index("</style>", i) + len("</style>")
        html = html[:i] + html[j:]
    html = html.replace("</head>", MAP_CSS + "\n</head>", 1)
    return html
