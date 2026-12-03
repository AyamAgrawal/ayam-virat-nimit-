"""
Admission Forecast - dashboard for ONE school.
Run with:   streamlit run app.py
"""
import hashlib

import pandas as pd
import streamlit as st

import admin_view
import auth
import charts
import login_view
import theme
import ui
from forecasting import clean_data, make_sample_data, run_all, school_options, standardize
from register import (build_counts, city_mapping_table, find_header_row, frame_from_header, guess_columns,
                      prepare_register, read_sheets)
from ui import accuracy_html, change_html, esc, kpi, notice, section, show_fig

st.set_page_config(page_title="Admission Forecast", layout="wide", initial_sidebar_state="expanded")

st.markdown(theme.css(), unsafe_allow_html=True)

# ----------------------------------------------------------------------------
# Sign-in gate: nothing below this block runs until someone is signed in
# ----------------------------------------------------------------------------
auth.init_db()
ui.init_state()
ui.flush_toasts()
if not ui.is_logged_in():
    login_view.render()
    st.stop()
ui.enforce_account_status()
if ui.must_change_password():
    login_view.render_force_change()
    st.stop()
ui.render_sidebar_account()
if ui.current_page() == "admin":
    admin_view.render()
    st.stop()
ui.render_announcement()

TEMPLATE_CSV = "city,year,admissions\n" + "\n".join(
    f"{city},{year},{value}"
    for city, values in {"City A": [120, 124, 131, 127, 135, 140], "City B": [45, 47, 44, 50, 52, 49]}.items()
    for year, value in zip(range(2021, 2027), values)
)


@st.cache_data(show_spinner=False)
def read_workbook(file_bytes: bytes, filename: str) -> dict:
    return read_sheets(file_bytes, filename)


@st.cache_data(show_spinner=False)
def sample_data() -> pd.DataFrame:
    return make_sample_data()


@st.cache_data(show_spinner="Testing models on past years...")
def cached_run(df: pd.DataFrame) -> dict:
    return run_all(df)


# ----------------------------------------------------------------------------
# Sidebar
# ----------------------------------------------------------------------------
with st.sidebar:
    st.markdown('<div class="side-title">Data</div>', unsafe_allow_html=True)
    uploaded = st.file_uploader("Admissions file (CSV or Excel)", type=["csv", "xlsx", "xls"])
    st.caption("Works with a student register (one row per student), a table of city / year / admissions, "
               "or one column per year. Title rows, totals and blank rows are fine.")
    st.download_button("Download file template", TEMPLATE_CSV, "admissions_template.csv", "text/csv")
    use_sample = st.checkbox("Show sample data until a file is uploaded", value=True)
    school_name = st.text_input("School name", value="Your School")
    sheet_slot = st.container()
    school_slot = st.container()
    map_slot = st.container()
    drop_last = st.checkbox("Latest year is incomplete (exclude it)", value=False)

    st.markdown('<div class="side-title">Accuracy goal</div>', unsafe_allow_html=True)
    target = st.slider("Target accuracy (%)", 50, 95, 70)

# These containers reserve their place on the page; they are filled in once the numbers exist.
hero_slot = st.container()
review_slot = st.container()


# ----------------------------------------------------------------------------
# Student-register handling (one row per student)
# ----------------------------------------------------------------------------
def load_register(table: pd.DataFrame, filename: str, sheet: str):
    """Pick the columns, review the city names, then count students per city and year."""
    guess = guess_columns(table)
    sig = hashlib.md5(f"{filename}|{sheet}|{len(table)}|{'|'.join(map(str, table.columns))}".encode()).hexdigest()[:8]
    choices = ["(none)"] + list(table.columns)

    def pick(label, key, help_text=None):
        default = guess.get(key)
        index = choices.index(default) if default in choices else 0
        value = st.selectbox(label, choices, index=index, key=f"{sig}_{key}", help=help_text)
        return None if value == "(none)" else value

    with map_slot:
        with st.expander("Column mapping (detected automatically)"):
            cols = {
                "city": pick("City / town", "city"),
                "date": pick("Date of admission", "date"),
                "session": pick("Session / academic year", "session"),
                "address": pick("Address (fills in blank cities)", "address"),
                "student_id": pick("Admission number", "student_id"),
                "name": pick("Student name", "name"),
                "count": pick("Students per row", "count", "Only if each row already holds a number of students."),
            }
            cols["father"] = guess.get("father")
            basis = "session" if (cols["session"] and not cols["date"]) else "date"
            if cols["date"] and cols["session"]:
                label = st.radio("Count admissions by",
                                 ["Admission date (calendar year)", "Session (2024-25 counts as 2024)"],
                                 key=f"{sig}_basis")
                basis = "session" if label.startswith("Session") else "date"
            dedupe = st.checkbox("Remove duplicate entries of the same student", value=True, key=f"{sig}_dedupe")

    if not cols["city"]:
        raise ValueError("No city column was found. Open 'Column mapping' in the sidebar and choose "
                         "the column that holds each student's city or town.")
    if not (cols["date"] or cols["session"]):
        raise ValueError("No admission date or session column was found. Open 'Column mapping' in the "
                         "sidebar and choose the column that tells when each student was admitted.")

    students, junk = prepare_register(table)
    if students.empty:
        raise ValueError("No student rows were found below the header row.")

    city_table = city_mapping_table(students, cols["city"])
    n_merged = int((city_table["As written"].str.lower() != city_table["Treated as"].str.lower()).sum())
    edited = city_table
    with review_slot:
        with st.expander(f"Review city names ({len(city_table)} spellings found, {n_merged} merged automatically)"):
            st.caption("Change 'Treated as' to merge or correct a name (for example Poona to Pune). "
                       "Type Unknown to keep a spelling out of every city.")
            if len(city_table):
                edited = st.data_editor(
                    city_table, hide_index=True, disabled=["As written", "Rows"], key=f"{sig}_cities_{cols['city']}",
                    column_config={"Rows": st.column_config.NumberColumn("Rows", format="%d")},
                )

    built = build_counts(students, cols, edited, junk, basis=basis, dedupe=dedupe)
    built["basis"] = basis
    if built["counts"].empty:
        raise ValueError("No students could be counted. Check the date / session and city columns in Column mapping.")
    data, clean_notes = clean_data(standardize(built["counts"]), drop_last_year=drop_last, note_zero_gaps=False)
    return data, built["warnings"] + clean_notes, built


# ----------------------------------------------------------------------------
# Load, clean, forecast
# ----------------------------------------------------------------------------
if uploaded is None and not use_sample:
    with hero_slot:
        st.markdown('<div class="hero"><div class="eyebrow">Admission forecast</div>'
                    '<div class="title">Upload your admissions data to begin</div>'
                    '<div class="subtitle">One school, predicted by city, with a measured accuracy.</div></div>',
                    unsafe_allow_html=True)
        notice("info", "Use the sidebar to upload a CSV or Excel file, or tick the sample-data option.")
    st.stop()

is_sample = uploaded is None
chosen_school = None
register_info = None                                           # filled in when the file is a student register
try:
    if is_sample:
        std = standardize(sample_data())
    else:
        sheets = read_workbook(uploaded.getvalue(), uploaded.name)
        names = list(sheets)
        sheet = names[0]
        if len(names) > 1:
            with sheet_slot:
                sheet = st.selectbox("Sheet to use", names, index=names.index(max(names, key=lambda n: len(sheets[n]))))
        raw = sheets[sheet]
        table = frame_from_header(raw, find_header_row(raw))
        try:
            std = standardize(table)                           # a table of city / year / admissions?
        except ValueError:
            std = None                                         # no: treat it as a student register

    if std is not None:
        options = school_options(std)
        if options:
            with school_slot:
                chosen_school = st.selectbox("School in this file", options)
        data, notes = clean_data(std, school=chosen_school, drop_last_year=drop_last)
    else:
        data, notes, register_info = load_register(table, uploaded.name, sheet)
    res = cached_run(data)
except ValueError as err:                                      # our own plain-language messages
    with hero_slot:
        notice("bad", str(err))
    if st.session_state.get("last_error") != str(err):
        st.session_state["last_error"] = str(err)
        ui.notify(str(err), "error")
    st.stop()
except Exception as err:                                       # anything unexpected
    with hero_slot:
        notice("bad", f"This file could not be processed: {err}")
    if st.session_state.get("last_error") != str(err):
        st.session_state["last_error"] = str(err)
        ui.notify("This file could not be processed.", "error")
    st.stop()
st.session_state["last_error"] = None

fy, ly = res["forecast_year"], res["last_year"]
total, cf = res["total"], res["city_forecast"].copy()
name = chosen_school or school_name.strip() or "Your School"
first_year = int(data["year"].min())
unknown_row = (cf["city"] == "Unknown") & (cf["note"] == "")
cf.loc[unknown_row, "note"] = "City is not written anywhere in the file"

if not is_sample:                                              # tell the user (and the admin log) once per file
    students_total = int(data["admissions"].sum())
    run_sig = f"{uploaded.name}|{students_total}|{len(data)}|{drop_last}"
    if run_sig not in st.session_state.logged_runs:
        st.session_state.logged_runs.append(run_sig)
        who = "admin" if st.session_state.is_admin else st.session_state.user["email"]
        auth.log_event(who, "forecast", f"{students_total:,} students, {res['n_cities']} cities, {res['n_years']} years")
        ui.notify(f"Forecast ready: about {total['forecast']:,} admissions expected in {fy}.", "ok")
        if register_info:
            ui.notify(f"Student register read: {students_total:,} students from {res['n_cities']} cities.", "info")
        if min(res["accuracy_city"], res["accuracy_total"]) < target:
            ui.notify(f"Accuracy is below your {target}% target. See the Accuracy tab.", "warn")

# ----------------------------------------------------------------------------
# Header and headline numbers
# ----------------------------------------------------------------------------
with hero_slot:
    eyebrow = "Admission forecast" + (" &middot; Sample data" if is_sample else
                                      " &middot; Student register" if register_info else "")
    if register_info:
        basis_text = "sessions (2027 means 2027-28)" if register_info["basis"] == "session" else "admission years"
        source = (f"based on {int(data['admissions'].sum()):,} student records "
                  f"({first_year}&ndash;{ly}, counted by {basis_text}) from {res['n_cities']} cities")
    else:
        source = (f"based on {res['n_years']} years of admissions "
                  f"({first_year}&ndash;{ly}) from {res['n_cities']} cities")
    st.markdown(
        f'<div class="hero"><div class="hello"><div class="avatar">{esc(ui.display_name()[:1].upper())}</div>'
        f'Welcome back, {esc(ui.display_name())}</div>'
        f'<div class="eyebrow">{eyebrow}</div><div class="title">{esc(name)}</div>'
        f'<div class="subtitle">Expected {fy} intake by city &middot; {source}</div></div>',
        unsafe_allow_html=True,
    )
    if is_sample:
        notice("info", "This is synthetic sample data for demonstration. Upload your own file in the sidebar "
                       "to forecast your school.")
    if register_info:
        notice("info", "Student register detected: each row below the header is counted as one student. "
                       "Check the column mapping in the sidebar and the city names below if anything looks off.")

    c1, c2, c3, c4 = st.columns(4, gap="medium")
    c1.markdown(kpi(f"Expected admissions {fy}", f"{total['forecast']:,}",
                    change_html(total["change_pct"], ly, total["last_actual"]), predicted=True, delay=1), unsafe_allow_html=True)
    c2.markdown(kpi("Likely range", f"{total['low']:,} to {total['high']:,}",
                    "8 in 10 outcomes fall inside", predicted=True, delay=2), unsafe_allow_html=True)
    c3.markdown(kpi("City-level accuracy", f"{res['accuracy_city']:.0f}%",
                    accuracy_html(res["accuracy_city"], target), delay=3), unsafe_allow_html=True)
    c4.markdown(kpi("School-total accuracy", f"{res['accuracy_total']:.0f}%",
                    accuracy_html(res["accuracy_total"], target), delay=4), unsafe_allow_html=True)

    tested = ", ".join(map(str, res["tested_years"]))
    city_ok, total_ok = res["accuracy_city"] >= target, res["accuracy_total"] >= target
    if city_ok and total_ok:
        notice("ok", f"Both accuracy measures meet your {target}% target when tested on {tested}, "
                     "years the model had not seen.")
    elif total_ok:
        notice("warn", f"The school total meets your {target}% target, but individual cities fall short because "
                       "city numbers move more from year to year. Treat city figures as estimates and use their ranges.")
    elif city_ok:
        notice("warn", f"City-level accuracy meets your {target}% target, but the school total does not. "
                       f"The total is judged on only {len(res['tested_years'])} test year(s), so read it with caution.")
    else:
        notice("bad", f"Accuracy is below your {target}% target. This usually means yearly numbers are very irregular "
                      "or there is little history. The Accuracy tab explains what can be done.")
    for note_text in notes:
        notice("warn", note_text)
    if register_info and register_info["notes"]:
        with st.expander(f"What was fixed automatically ({len(register_info['notes'])})"):
            for note_text in register_info["notes"]:
                st.markdown(f"- {note_text}")

tab_fc, tab_city, tab_acc, tab_data = st.tabs(["Forecast", "Cities", "Accuracy", "Data"])

# ----------------------------------------------------------------------------
# Tab: Forecast
# ----------------------------------------------------------------------------
with tab_fc:
    left, right = st.columns([3, 2], gap="large")
    with left:
        section("School total", "Teal line: actual admissions. Green point: forecast, with its likely range.")
        history = data.groupby("year")["admissions"].sum().reindex(range(first_year, ly + 1), fill_value=0)
        show_fig(charts.history_forecast(history, fy, total["forecast"], total["low"], total["high"]))
    with right:
        section("By city", "Bars: forecast. Dark tick: last year's actual.")
        show_fig(charts.city_bars(cf, ly, fy))
    shown = min(res["n_cities"], 12)
    extra = f" The city chart shows the {shown} largest cities; the Cities tab lists all." if res["n_cities"] > 12 else ""
    st.caption(f"The school total ({total['forecast']:,}) is the sum of all city forecasts, so the numbers always add up." + extra)

# ----------------------------------------------------------------------------
# Tab: Cities
# ----------------------------------------------------------------------------
with tab_city:
    section(f"City forecast for {fy}", "Low and High mark the likely range (about 8 in 10 outcomes fall inside it).")
    table = pd.DataFrame({
        "City": cf["city"],
        f"{ly} actual": cf["last_actual"],
        f"{fy} forecast": cf["forecast"],
        "Change (%)": cf["change_pct"],
        "Low": cf["low"],
        "High": cf["high"],
        "Share of intake (%)": cf["share_pct"],
    })
    if (cf["note"] != "").any():
        table["Note"] = cf["note"]
    int_cols = [f"{ly} actual", f"{fy} forecast", "Low", "High"]
    config = {c: st.column_config.NumberColumn(c, format="%d") for c in int_cols}
    config.update({c: st.column_config.NumberColumn(c, format="%.1f") for c in ("Change (%)", "Share of intake (%)")})
    st.dataframe(table, hide_index=True, column_config=config)

    export = cf.rename(columns={"last_actual": f"actual_{ly}", "forecast": f"forecast_{fy}"})
    export = pd.concat([export, pd.DataFrame([{
        "city": "TOTAL", f"actual_{ly}": total["last_actual"], f"forecast_{fy}": total["forecast"],
        "low": total["low"], "high": total["high"], "change_pct": total["change_pct"], "share_pct": 100.0,
    }])], ignore_index=True)
    st.download_button("Download forecast (CSV)", export.to_csv(index=False).encode("utf-8"),
                       f"city_forecast_{fy}.csv", "text/csv")

    st.markdown("&nbsp;", unsafe_allow_html=True)
    section("Single city", "History and forecast for one city.")
    pick = st.selectbox("City", list(cf["city"]), label_visibility="collapsed")
    row = cf[cf["city"] == pick].iloc[0]
    city_hist = (data[data["city"] == pick].groupby("year")["admissions"].sum()
                 .reindex(range(first_year, ly + 1), fill_value=0))
    show_fig(charts.history_forecast(city_hist, fy, row["forecast"], row["low"], row["high"], title=pick))

# ----------------------------------------------------------------------------
# Tab: Accuracy
# ----------------------------------------------------------------------------
with tab_acc:
    section("How accuracy is measured",
            f"The most recent years ({tested}) were hidden, predicted using only older data, and compared with "
            "what really happened.")
    st.markdown(
        "**Accuracy = 100 x (1 - total error / total real admissions).** "
        "If real admissions were 1,000 and the predictions were off by 150 in total, accuracy is 85%."
    )
    left, right = st.columns([3, 2], gap="large")
    with left:
        show_fig(charts.backtest_total(res["total_backtest"]))
    with right:
        section("School total by test year", "Error = predicted minus actual.")
        bt = res["total_backtest"].rename(columns={"year": "Year", "actual": "Actual", "predicted": "Predicted",
                                                   "error": "Error", "error_pct": "Error (%)"})
        st.dataframe(bt, hide_index=True, column_config={
            "Error (%)": st.column_config.NumberColumn("Error (%)", format="%.1f"),
            "Year": st.column_config.NumberColumn("Year", format="%d"),
        })

    section("Model comparison", f"The top row ({res['best_model']}) is the model used for the forecast.")
    score_config = {c: st.column_config.NumberColumn(c, format="%.1f") for c in res["scores"].columns if c != "Model"}
    st.dataframe(res["scores"], hide_index=True, column_config=score_config)

    section("Accuracy by city", "Small cities are naturally harder to predict than large ones.")
    cb = res["city_backtest"].rename(columns={"city": "City", "avg_actual": "Avg admissions per year",
                                              "avg_error": "Avg error (students)", "accuracy": "Accuracy (%)"})
    st.dataframe(cb, hide_index=True,
                 column_config={c: st.column_config.NumberColumn(c, format="%.1f") for c in cb.columns if c != "City"})

    with st.expander("How far to trust these numbers"):
        st.markdown(
            """
- The best model is chosen using the same test years it is scored on, so the accuracy shown can be a few points more optimistic than what next year will deliver.
- The school total is judged on only a handful of test years. The city table has more data points and is the steadier measure.
- Past numbers cannot predict one-off events such as a new campus, a fee change, a nearby school opening or closing, or an unusual year.
- The likely range is estimated from how far off the model was in the tests. It is a guide, not a guarantee.
"""
        )
    with st.expander("If accuracy is below the target"):
        st.markdown(
            """
- **Check the file.** Fix gaps and typos. A missing row counts as zero students, and an incomplete latest year hurts accuracy badly (use the sidebar option to exclude it).
- **Add history.** More years help the models more than anything else.
- **Look at the total.** The school total is always steadier than any single city, because random ups and downs cancel out.
- **Expect noise.** If admissions swing widely year to year, no model can be highly accurate. The dashboard reports that honestly.
"""
        )

# ----------------------------------------------------------------------------
# Tab: Data
# ----------------------------------------------------------------------------
with tab_data:
    if register_info:
        section("What was done to your file", "Every step in plain numbers. Nothing is changed silently.")
        st.dataframe(register_info["report"], hide_index=True,
                     column_config={"Rows": st.column_config.NumberColumn("Rows", format="%d")})
        st.markdown("&nbsp;", unsafe_allow_html=True)
    section("Admissions by city and year", "The cleaned data the forecast is based on.")
    grid = data.pivot_table(index="city", columns="year", values="admissions", aggfunc="sum", fill_value=0)
    grid["Total"] = grid.sum(axis=1)
    grid = grid.sort_values("Total", ascending=False)
    grid.loc["All cities"] = grid.sum()
    grid.columns = [str(c) for c in grid.columns]
    grid.index.name = "City"
    st.dataframe(grid.reset_index(), hide_index=True)
    st.caption(
        f"{len(data):,} city-year rows, {first_year}-{ly}. Cities are matched ignoring capital letters and extra "
        "spaces. A missing city-year is counted as zero admissions."
    )
