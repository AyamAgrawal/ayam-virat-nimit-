"""
forecasting.py - the prediction engine (no Streamlit in here, so it can be tested alone).

Data format (long):   city, year, admissions
Data format (wide):   city, 2017, 2018, ..., 2026        (also accepted)
Optional extra column: school  (if the file holds several schools you pick one in the app)

How it works
------------
1. Every city is a small time series (students admitted per year).
2. Several models predict each city for next year. The school total is the SUM of the cities,
   so the numbers always add up.
3. Back-testing: the most recent years are hidden, predicted, and compared with reality.
   That gives a measured accuracy instead of a promise.
4. The model with the best back-test score makes the final forecast, with a likely range.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

MIN_HISTORY = 3        # a city needs 3+ years of history to be modelled
MIN_YEARS_TOTAL = 6    # the file needs 6+ years to back-test honestly
DAMP = 0.75            # share of the recent trend that is carried forward
MIN_TRAIN_ROWS = 30    # below this, the machine-learning models are not trusted
Z80 = 1.2816           # multiplier for an 80% range
TOTAL_RANGE_MULT = 1.25  # the school total is judged on few test years, so its range is widened a little

MODELS = ["Last year", "3-year average", "Damped trend", "Top-down", "Ridge", "Gradient boosting", "Blend"]
LEVELS = ("City level", "School total")

_ALIASES = {
    "city": ["town", "district", "location", "area", "student city", "home city"],
    "year": ["session", "academic year", "academic_year", "admission year", "yr"],
    "admissions": ["admission", "admitted", "students", "enrolment", "enrollment", "count"],
}
_YEAR_COLUMN = re.compile(r"^\s*((?:19|20)\d{2})(?:\D.*)?$")
_TOTAL_NAMES = {"total", "grand total", "all", "all cities", "overall", "sum"}


# ----------------------------------------------------------------------------
# 1. Reading and cleaning the file
# ----------------------------------------------------------------------------
def standardize(raw: pd.DataFrame) -> pd.DataFrame:
    """Rename columns, turn a wide table (one column per year) into a long one."""
    df = raw.copy()
    df.columns = [re.sub(r"\s+", " ", str(c).strip().lower()) for c in df.columns]

    for canonical, alternatives in _ALIASES.items():
        if canonical not in df.columns:
            for alt in alternatives:
                if alt in df.columns:
                    df = df.rename(columns={alt: canonical})
                    break

    if "year" not in df.columns or "admissions" not in df.columns:
        year_cols = [c for c in df.columns if _YEAR_COLUMN.match(c)]
        if "city" in df.columns and len(year_cols) >= 3:
            ids = [c for c in ("city", "school") if c in df.columns]
            df = df.melt(id_vars=ids, value_vars=year_cols, var_name="year", value_name="admissions")

    missing = [c for c in ("city", "year", "admissions") if c not in df.columns]
    if missing:
        raise ValueError(
            f"Missing column(s): {', '.join(missing)}. The file needs the columns city, year and admissions "
            "(or one row per city with one column per year)."
        )
    keep = ["city", "year", "admissions"] + (["school"] if "school" in df.columns else [])
    return df[keep]


def school_options(std: pd.DataFrame) -> list[str]:
    """If the file contains several schools, return their names (otherwise an empty list)."""
    if "school" not in std.columns:
        return []
    names = std["school"].dropna().astype(str).str.strip()
    names = sorted(n for n in names.unique() if n and n.lower() not in ("nan", "none"))
    return names if len(names) > 1 else []


def clean_data(std: pd.DataFrame, school: str | None = None, drop_last_year: bool = False,
               note_zero_gaps: bool = True):
    """
    Returns (clean_dataframe, notes). `notes` lists everything that was fixed or ignored,
    so nothing is changed silently. Raises ValueError with a plain message for blocking problems.
    """
    df = std.copy()
    notes: list[str] = []

    if "school" in df.columns and school is not None:
        df = df[df["school"].astype(str).str.strip() == school]

    # --- city names: trim, collapse spaces, one consistent capitalisation
    df["city"] = df["city"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip().str.title()
    bad_city = df["city"].isna() | df["city"].str.lower().isin(["", "nan", "none"])

    # --- year: accepts 2024, 2024.0, "2024-25", "Session 2024"
    year_text = df["year"].astype(str).str.extract(r"((?:19|20)\d{2})", expand=False)
    df["year"] = pd.to_numeric(year_text, errors="coerce")

    # --- admissions: accepts "1,200"
    adm_text = df["admissions"].astype(str).str.replace(r"[,\s]", "", regex=True)
    df["admissions"] = pd.to_numeric(adm_text, errors="coerce")

    # --- rows called "Total" would double-count every student
    is_total = df["city"].str.lower().isin(_TOTAL_NAMES)
    if is_total.any():
        notes.append(f"{int(is_total.sum())} row(s) named 'Total' were ignored so students are not counted twice.")

    valid = ~bad_city & ~is_total & df["year"].notna() & df["admissions"].notna() & (df["admissions"] >= 0)
    n_bad = int((~valid & ~is_total).sum())
    if n_bad:
        notes.append(f"{n_bad} row(s) with a missing or invalid city, year or admissions value were ignored.")
    df = df[valid].copy()
    if df.empty:
        raise ValueError("No usable rows were found. Check that the file has city, year and admissions values.")
    df["year"] = df["year"].astype(int)

    # --- the same city + year twice -> add together
    before = len(df)
    df = df.groupby(["city", "year"], as_index=False)["admissions"].sum()
    if before - len(df):
        notes.append(f"{before - len(df)} city-year combination(s) appeared more than once and were added together. "
                     "If those rows are accidental copies, remove them from the file.")

    if drop_last_year and df["year"].nunique() > 1:
        last = int(df["year"].max())
        df = df[df["year"] < last].copy()
        notes.append(f"The latest year ({last}) was excluded because it is marked incomplete.")

    # --- blocking checks
    n_years = df["year"].nunique()
    if n_years < MIN_YEARS_TOTAL:
        raise ValueError(
            f"Only {n_years} different year(s) found. At least {MIN_YEARS_TOTAL} are needed "
            "to test accuracy honestly (10 is ideal)."
        )
    ymin, ymax = int(df["year"].min()), int(df["year"].max())
    absent = sorted(set(range(ymin, ymax + 1)) - set(df["year"].unique()))
    if absent:
        raise ValueError(
            f"There is no data at all for year(s) {', '.join(map(str, absent))}. "
            "Add those years, otherwise they would silently count as zero admissions."
        )

    # --- non-blocking warnings
    totals = df.groupby("year")["admissions"].sum()
    if len(totals) >= 4:
        usual = float(totals.iloc[-4:-1].median())
        if usual > 0 and totals.iloc[-1] < 0.6 * usual:
            notes.append(
                f"The latest year ({ymax}) has only {int(totals.iloc[-1]):,} admissions versus about "
                f"{usual:,.0f} in recent years. If it is still in progress, tick 'Latest year is incomplete'."
            )
    grid = df.pivot_table(index="city", columns="year", values="admissions", aggfunc="sum")
    grid = grid.reindex(columns=range(ymin, ymax + 1)).to_numpy(dtype=float)
    gaps = 0
    for row in grid:
        start = int(np.argmax(~np.isnan(row)))
        gaps += int(np.isnan(row[start:]).sum())
    if gaps and note_zero_gaps:
        notes.append(f"{gaps} city-year combination(s) had no row and were counted as 0 admissions. "
                     "If the number is simply missing (not really zero), add it to the file.")

    return df, notes


# ----------------------------------------------------------------------------
# 2. Cities as time series
# ----------------------------------------------------------------------------
@dataclass
class Panel:
    cities: list
    years: np.ndarray
    vals: np.ndarray      # shape (n_cities, n_years)
    first: np.ndarray     # column where each city's data starts


def build_panel(df: pd.DataFrame) -> Panel:
    years = np.arange(df["year"].min(), df["year"].max() + 1)
    wide = df.pivot_table(index="city", columns="year", values="admissions", aggfunc="sum").reindex(columns=years)
    vals = np.array(wide.to_numpy(dtype=float), copy=True)
    first = np.argmax(~np.isnan(vals), axis=1)
    for i, f in enumerate(first):                     # after a city's first year, a gap means 0 students
        vals[i, f:] = np.nan_to_num(vals[i, f:], nan=0.0)
    return Panel(list(wide.index), years, vals, first)


# ----------------------------------------------------------------------------
# 3. Features and models
# ----------------------------------------------------------------------------
def _slope(values: np.ndarray) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x = np.arange(n, dtype=float)
    x -= x.mean()
    return float((x * (values - values.mean())).sum() / (x ** 2).sum())


def _top_down(vals: np.ndarray, rows: np.ndarray, t: int) -> np.ndarray:
    """Forecast the school total first, then split it using each city's recent share."""
    hist = np.nan_to_num(vals[rows, :t])
    total = hist.sum(axis=0)
    total_pred = max(float(total[-3:].mean()) + DAMP * 2 * _slope(total[-5:]), 0.0)
    recent = hist[:, -3:].sum(axis=1)
    return total_pred * recent / max(float(recent.sum()), 1e-9)


def make_features(panel: Panel, t: int):
    """Features for predicting column t using ONLY columns before t (no peeking at the future)."""
    rows = np.where(panel.first <= t - MIN_HISTORY)[0]
    if len(rows) == 0:
        return rows, None, None, None

    hist = panel.vals[rows, :t]
    win = hist[:, -5:]
    n = win.shape[1]
    mask = ~np.isnan(win)
    cnt = mask.sum(axis=1)
    x = np.arange(n, dtype=float)
    w0 = np.nan_to_num(win)
    xm = (mask * x).sum(axis=1) / cnt
    ym = w0.sum(axis=1) / cnt
    dx = (x - xm[:, None]) * mask
    dy = (w0 - ym[:, None]) * mask
    slope = (dx * dy).sum(axis=1) / np.maximum((dx ** 2).sum(axis=1), 1e-9)
    std = np.sqrt((dy ** 2).sum(axis=1) / cnt)

    lag1, lag2, lag3 = hist[:, -1], hist[:, -2], hist[:, -3]
    mean3 = hist[:, -3:].mean(axis=1)
    base = mean3 + 1

    school_total = np.nan_to_num(panel.vals[:, :t]).sum(axis=0)
    school_mom = (school_total[-1] + 1) / (school_total[-3:].mean() + 1)

    X = np.column_stack([
        (lag1 + 1) / base, (lag2 + 1) / base, (lag3 + 1) / base,
        (ym + 1) / base, slope / base, std / base,
        np.log(base), np.full(len(rows), school_mom),
    ])
    simple = {
        "Last year": lag1,
        "3-year average": mean3,
        "Damped trend": np.clip(mean3 + DAMP * 2 * slope, 0, None),
        "Top-down": _top_down(panel.vals, rows, t),
    }
    return rows, X, base, simple


def predict_column(panel: Panel, t: int):
    """Predict year-column t for every city that has enough history."""
    rows, X, base, simple = make_features(panel, t)
    if len(rows) == 0:
        return rows, {}
    preds = dict(simple)

    xs, ys = [], []
    for s in range(MIN_HISTORY, t):                    # learn from every earlier year
        r, Xs, base_s, _ = make_features(panel, s)
        if len(r) == 0:
            continue
        xs.append(Xs)
        ys.append(np.clip((panel.vals[r, s] + 1) / base_s, 0, 4))   # target = growth ratio

    if xs and sum(len(y) for y in ys) >= MIN_TRAIN_ROWS:
        Xtr, ytr = np.vstack(xs), np.concatenate(ys)
        models = {
            "Ridge": make_pipeline(StandardScaler(), Ridge(alpha=5.0)),
            "Gradient boosting": GradientBoostingRegressor(
                n_estimators=120, learning_rate=0.05, max_depth=2, subsample=0.8,
                min_samples_leaf=8, loss="huber", random_state=0,
            ),
        }
        for name, model in models.items():
            model.fit(Xtr, ytr)
            preds[name] = np.clip(model.predict(X) * base - 1, 0, None)
        preds["Blend"] = (preds["Damped trend"] + preds["Top-down"] + preds["Ridge"] + preds["Gradient boosting"]) / 4
    else:                                              # too little data for ML: use the trend instead
        for name in ("Ridge", "Gradient boosting"):
            preds[name] = preds["Damped trend"].copy()
        preds["Blend"] = (preds["Damped trend"] + preds["Top-down"]) / 2
    return rows, preds


# ----------------------------------------------------------------------------
# 4. Back-testing (measured accuracy)
# ----------------------------------------------------------------------------
def backtest(panel: Panel) -> pd.DataFrame:
    n = len(panel.years)
    n_folds = max(1, min(4, n - 5))
    frames = []
    for t in range(n - n_folds, n):
        rows, preds = predict_column(panel, t)
        if len(rows) == 0:
            continue
        d = pd.DataFrame({
            "city": [panel.cities[i] for i in rows],
            "year": int(panel.years[t]),
            "actual": panel.vals[rows, t],
        })
        for name, p in preds.items():
            d[name] = p
        frames.append(d)
    if not frames:
        raise ValueError("Not enough history per city to test accuracy. Add more years of data.")
    return pd.concat(frames, ignore_index=True)


def _accuracy(actual: np.ndarray, predicted: np.ndarray) -> float:
    """100 x (1 - total absolute error / total real admissions)."""
    wape = np.abs(predicted - actual).sum() / max(float(actual.sum()), 1.0)
    return round(max(0.0, 100 * (1 - wape)), 1)


def score_models(bt: pd.DataFrame) -> pd.DataFrame:
    records = []
    for model in MODELS:
        a, p = bt["actual"].to_numpy(), bt[model].to_numpy()
        tot = bt.groupby("year")[["actual", model]].sum()
        tolerance = np.maximum(0.10 * a, 3)                       # within 10% (or 3 students)
        records.append({
            "Model": model,
            "City accuracy %": _accuracy(a, p),
            "School total accuracy %": _accuracy(tot["actual"].to_numpy(), tot[model].to_numpy()),
            "Within 10% of actual %": round(100 * float((np.abs(p - a) <= tolerance).mean()), 1),
            "Avg error per city (students)": round(float(np.abs(p - a).mean()), 1),
        })
    table = pd.DataFrame(records)
    table["Overall %"] = table[["City accuracy %", "School total accuracy %"]].mean(axis=1).round(1)
    return table.sort_values("Overall %", ascending=False, kind="stable").reset_index(drop=True)


def error_spread(bt: pd.DataFrame, model: str):
    """How far off the model typically was in the back-test (used for the likely range)."""
    r = np.log((bt["actual"] + 1) / (bt[model] + 1))
    sigma_city = max(float(np.sqrt(np.mean(r ** 2))), 0.05)
    tot = bt.groupby("year")[["actual", model]].sum()
    rel = (tot["actual"] - tot[model]) / np.maximum(tot[model], 1)
    return sigma_city, float(np.sqrt(np.mean(rel ** 2)))


# ----------------------------------------------------------------------------
# 5. The forecast
# ----------------------------------------------------------------------------
def build_forecast(panel: Panel, model: str, bt: pd.DataFrame):
    t = len(panel.years)
    rows, preds = predict_column(panel, t)

    last = panel.vals[:, -1].copy()
    fc = last.copy()                                   # new cities (<3 years): repeat last year
    note = np.full(len(last), "Under 3 years of history: last year's number used", dtype=object)
    if len(rows):
        fc[rows] = preds[model]
        note[rows] = ""
    fc = np.round(fc)

    sigma_city, sigma_total = error_spread(bt, model)
    low = np.clip((fc + 1) * np.exp(-Z80 * sigma_city) - 1, 0, None)
    high = (fc + 1) * np.exp(Z80 * sigma_city) - 1

    out = pd.DataFrame({"city": panel.cities, "last_actual": last, "forecast": fc, "note": note})
    out["low"] = np.minimum(np.round(low), fc)
    out["high"] = np.maximum(np.round(high), fc)
    out["change_pct"] = np.where(last > 0, (fc / np.where(last > 0, last, 1) - 1) * 100, np.nan).round(1)

    total = float(fc.sum())                            # school total = sum of the cities
    sd = TOTAL_RANGE_MULT * max(float(np.sqrt((((fc + 1) * sigma_city) ** 2).sum())), sigma_total * total)
    out["share_pct"] = (fc / total * 100).round(1) if total > 0 else 0.0
    for col in ("last_actual", "forecast", "low", "high"):
        out[col] = out[col].round().astype(int)
    out = out.sort_values("forecast", ascending=False, kind="stable").reset_index(drop=True)

    last_total = int(round(last.sum()))
    summary = {
        "forecast": int(round(total)),
        "low": int(round(max(total - Z80 * sd, 0))),
        "high": int(round(total + Z80 * sd)),
        "last_actual": last_total,
        "change_pct": round((total / last_total - 1) * 100, 1) if last_total > 0 else float("nan"),
    }
    summary["low"] = min(summary["low"], summary["forecast"])
    summary["high"] = max(summary["high"], summary["forecast"])
    return out, summary


def run_all(df: pd.DataFrame) -> dict:
    """Everything the app needs, in one call."""
    panel = build_panel(df)
    bt = backtest(panel)
    scores = score_models(bt)
    best = str(scores.loc[0, "Model"])
    city_fc, total = build_forecast(panel, best, bt)

    tot_bt = bt.groupby("year", as_index=False)[["actual", best]].sum().rename(columns={best: "predicted"})
    tot_bt["error"] = tot_bt["predicted"] - tot_bt["actual"]
    tot_bt["error_pct"] = (tot_bt["error"] / tot_bt["actual"].replace(0, np.nan) * 100).round(1)
    for c in ("actual", "predicted", "error"):
        tot_bt[c] = tot_bt[c].round().astype(int)

    bt["abs_err"] = (bt[best] - bt["actual"]).abs()
    city_bt = bt.groupby("city").agg(avg_actual=("actual", "mean"), avg_error=("abs_err", "mean"),
                                     total_actual=("actual", "sum"), total_err=("abs_err", "sum")).reset_index()
    city_bt["accuracy"] = (100 * (1 - city_bt["total_err"] / city_bt["total_actual"].clip(lower=1))).clip(lower=0).round(1)
    city_bt = city_bt[["city", "avg_actual", "avg_error", "accuracy"]].round(1)
    city_bt = city_bt.sort_values("avg_actual", ascending=False).reset_index(drop=True)

    best_row = scores.iloc[0]
    return {
        "best_model": best,
        "scores": scores,
        "forecast_year": int(panel.years[-1]) + 1,
        "last_year": int(panel.years[-1]),
        "tested_years": sorted(int(y) for y in bt["year"].unique()),
        "city_forecast": city_fc,
        "total": total,
        "total_backtest": tot_bt,
        "city_backtest": city_bt,
        "accuracy_city": float(best_row["City accuracy %"]),
        "accuracy_total": float(best_row["School total accuracy %"]),
        "n_cities": len(panel.cities),
        "n_years": len(panel.years),
    }


# ----------------------------------------------------------------------------
# 6. Sample data (made up) so the app can be tried before real data is ready
# ----------------------------------------------------------------------------
def make_sample_data(seed: int = 7, start: int = 2017, end: int = 2026,
                     n_cities: int = 10, yearly_total: float = 650.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    years = np.arange(start, end + 1)
    weights = rng.dirichlet(np.ones(n_cities) * 2.0)
    city_trend = rng.normal(0.015, 0.035, n_cities)
    shock = rng.normal(0, 0.04, len(years))            # things that affect every city in a year
    rows = []
    for ci in range(n_cities):
        for ti, year in enumerate(years):
            mean = yearly_total * weights[ci] * np.exp(city_trend[ci] * ti) * np.exp(shock[ti])
            mean *= np.exp(rng.normal(0, 0.08))
            rows.append((f"City {chr(65 + ci)}", int(year), int(rng.poisson(mean))))
    return pd.DataFrame(rows, columns=["city", "year", "admissions"])


if __name__ == "__main__":
    data, notes = clean_data(standardize(make_sample_data()))
    result = run_all(data)
    print("Best model:", result["best_model"], "| tested on", result["tested_years"])
    print(result["scores"].to_string(index=False))
    print("\nTotal:", result["total"])
    print(result["city_forecast"].to_string(index=False))
