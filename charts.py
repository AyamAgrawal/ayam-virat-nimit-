"""
charts.py - all charts in one place, in the Linen Glow style (colours come from theme.py).
Every function returns a matplotlib Figure (the app shows it and closes it).

Colour meaning:  teal = what really happened   emerald (glowing) = predicted   amethyst->teal = bars
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator

from theme import GRADIENT, PALETTE

SURFACE, GRID = PALETTE["surface"], PALETTE["grid"]
TEXT, SOFT, MUTED = PALETTE["text"], PALETTE["soft"], PALETTE["muted"]
VIOLET, CYAN, MINT = PALETTE["violet"], PALETTE["cyan"], PALETTE["mint"]
_BLEND = LinearSegmentedColormap.from_list("aurora", list(GRADIENT))
_MID = matplotlib.colors.to_hex(_BLEND(0.5))

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Inter", "Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"],
    "font.size": 10,
    "text.color": SOFT,
    "axes.edgecolor": GRID,
    "axes.labelcolor": SOFT,
    "axes.titlesize": 11,
    "axes.titleweight": "bold",
    "axes.titlecolor": TEXT,
    "axes.titlelocation": "left",
    "axes.titlepad": 14,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "figure.facecolor": SURFACE,
    "axes.facecolor": SURFACE,
    "savefig.facecolor": SURFACE,
})


def _clean_axes(ax, grid_axis: str = "y"):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)


def _thousands(ax, axis: str = "y"):
    fmt = FuncFormatter(lambda v, _: f"{v:,.0f}")
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(fmt)


def _glow(ax, x, y, color, sizes=(1100, 520, 220), alphas=(0.12, 0.20, 0.30)):
    """Soft halo behind a point: stacked translucent circles."""
    for s, a in zip(sizes, alphas):
        ax.scatter([x], [y], s=s, color=color, alpha=a, linewidths=0, zorder=3)


def history_forecast(history: pd.Series, forecast_year: int, forecast: float, low: float, high: float,
                     title: str = "") -> plt.Figure:
    """Past admissions as a cyan line, next year's forecast as a glowing mint point with its range."""
    years = history.index.to_numpy(dtype=int)
    vals = history.to_numpy(dtype=float)

    fig, ax = plt.subplots(figsize=(8.4, 3.7))
    bottom = max(0.0, min(vals.min(), low) * 0.82)
    ax.fill_between(years, vals, bottom, color=CYAN, alpha=0.14, linewidth=0, zorder=1)
    ax.plot(years, vals, color=CYAN, lw=2.4, marker="o", ms=5.5, markerfacecolor=SURFACE,
            markeredgewidth=1.8, zorder=4, label="Actual")
    ax.plot([years[-1], forecast_year], [vals[-1], forecast], color=MINT, lw=2, ls=(0, (4, 3)), alpha=0.9, zorder=3)
    _glow(ax, forecast_year, forecast, MINT)
    ax.errorbar([forecast_year], [forecast], yerr=[[max(forecast - low, 0)], [max(high - forecast, 0)]],
                fmt="o", color=MINT, ms=9, capsize=6, lw=2.4, zorder=5, label=f"{forecast_year} forecast (likely range)")
    ax.annotate(f"{forecast:,.0f}", (forecast_year, high), textcoords="offset points", xytext=(0, 10),
                ha="center", fontsize=10.5, fontweight="bold", color=MINT)

    ax.set_ylim(bottom, max(max(vals.max(), high) * 1.14, 1))
    ax.set_xlim(years[0] - 0.5, forecast_year + 0.7)
    ax.set_xticks(list(years) + [forecast_year])
    ax.set_xticklabels([str(y) for y in list(years) + [forecast_year]], fontsize=9)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
    _thousands(ax)
    _clean_axes(ax)
    if title:
        ax.set_title(title)
    ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=SOFT)
    fig.tight_layout()
    return fig


def city_bars(city_df: pd.DataFrame, last_year: int, forecast_year: int, top_n: int = 12) -> plt.Figure:
    """Horizontal gradient bars of next year's forecast by city; last year's actual as a white tick."""
    d = city_df.head(top_n).iloc[::-1].reset_index(drop=True)
    pos = np.arange(len(d))
    xmax = max(float(d["forecast"].max()), float(d["last_actual"].max()), 1.0)

    fig, ax = plt.subplots(figsize=(6.2, max(2.6, 0.42 * len(d) + 1.3)))
    for y, value in zip(pos, d["forecast"]):
        if value > 0:                          # colour depends on the value, so bigger bars reach cyan
            grad = np.linspace(0, value / xmax, 160).reshape(1, -1)
            ax.imshow(grad, extent=[0, value, y - 0.29, y + 0.29], aspect="auto", cmap=_BLEND,
                      vmin=0, vmax=1, origin="lower", zorder=2)
    ax.scatter(d["last_actual"], pos, marker="|", s=250, color=TEXT, alpha=0.85, linewidths=1.8, zorder=4)
    for y, v, last in zip(pos, d["forecast"], d["last_actual"]):          # label sits past bar AND tick
        ax.text(max(v, last) + xmax * 0.03, y, f"{v:,.0f}", va="center", ha="left",
                fontsize=9, color=MINT, fontweight="bold")
    ax.set_xlim(0, xmax * 1.2)
    ax.set_ylim(-0.7, len(d) - 0.3)
    ax.set_yticks(pos)
    ax.set_yticklabels(d["city"], fontsize=9.5, color=SOFT)
    _clean_axes(ax, grid_axis="x")
    _thousands(ax, "x")
    ax.set_title(f"Expected admissions by city, {forecast_year}")
    ax.legend(handles=[Patch(facecolor=_MID, label=f"{forecast_year} forecast"),
                       Line2D([0], [0], marker="|", color="none", markeredgecolor=TEXT, markersize=11,
                              markeredgewidth=1.8, label=f"{last_year} actual")],
              loc="lower right", frameon=False, fontsize=8.5, labelcolor=SOFT)
    fig.tight_layout()
    return fig


def backtest_total(bt_total: pd.DataFrame) -> plt.Figure:
    """For each test year: what really happened (cyan) vs what the model predicted unseen (mint)."""
    years = bt_total["year"].to_numpy(dtype=int)
    x = np.arange(len(years))
    w = 0.36

    fig, ax = plt.subplots(figsize=(6.2, 3.5))
    ax.bar(x - w / 2, bt_total["actual"], width=w, color=CYAN, alpha=0.92, label="Actual", zorder=2)
    ax.bar(x + w / 2, bt_total["predicted"], width=w, color=MINT, alpha=0.95, label="Predicted", zorder=2)
    ymax = max(bt_total["actual"].max(), bt_total["predicted"].max(), 1)
    for xi, pred, err in zip(x, bt_total["predicted"], bt_total["error_pct"]):
        if pd.notna(err):
            ax.text(xi + w / 2, pred + ymax * 0.02, f"{err:+.1f}%", ha="center", fontsize=8.5, color=SOFT)
    ax.set_xticks(x)
    ax.set_xticklabels([str(y) for y in years])
    ax.set_ylim(0, ymax * 1.28)                           # headroom for the legend
    _clean_axes(ax)
    _thousands(ax)
    ax.set_title("School total: predicted vs actual")
    ax.legend(loc="upper left", ncol=2, frameon=False, fontsize=9, labelcolor=SOFT)
    fig.tight_layout()
    return fig


def activity_chart(rows: list) -> plt.Figure:
    """Admin overview: sign-ins (cyan), sign-ups (violet) and forecasts run (mint) over the last days."""
    df = pd.DataFrame(rows)
    x = np.arange(len(df))
    fig, ax = plt.subplots(figsize=(8.4, 3.3))
    for column, color, label in (("logins", CYAN, "Sign-ins"), ("signups", VIOLET, "Sign-ups"), ("forecasts", MINT, "Forecasts run")):
        ax.plot(x, df[column], color=color, lw=2.2, marker="o", ms=4.5, markerfacecolor=SURFACE, markeredgewidth=1.6,
                label=label, zorder=3)
        ax.fill_between(x, df[column], 0, color=color, alpha=0.06, linewidth=0)
    labels = pd.to_datetime(df["date"]).dt.strftime("%d %b")
    step = 2 if len(df) > 8 else 1
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], fontsize=8.5)
    top = max(int(df[["logins", "signups", "forecasts"]].to_numpy().max()), 1)
    ax.set_ylim(0, top * 1.25 + 0.5)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True, nbins=5))
    _clean_axes(ax)
    ax.set_title("Activity, last 14 days")
    ax.legend(loc="upper left", ncol=3, frameon=False, fontsize=9, labelcolor=SOFT)
    fig.tight_layout()
    return fig
