"""
register.py - turns a MESSY school file into a clean (city, year, admissions) table.

It handles the kind of file a school office really keeps: title rows above the header,
one row per student, repeated headers, typed "TOTAL" rows, blank rows, duplicate entries,
dates written five different ways, and city names spelled many ways.

No Streamlit in here, so everything can be tested on its own.

Pipeline
--------
read_sheets -> find_header_row -> frame_from_header -> guess_columns
-> prepare_register (remove junk rows) -> city_mapping_table (suggest merges)
-> build_counts (years, cities, duplicates, counting)
"""
from __future__ import annotations

import csv
import datetime as dt
import difflib
import io
import re
import warnings

import numpy as np
import pandas as pd

YEAR_MIN = 1950
EMPTY_TEXT = {"", "-", "--", "na", "n/a", "nan", "none", "null", "nil", "?", "unknown", "nat"}
TOTAL_ROW = re.compile(r"^\s*(grand\s+|sub\s*-?\s*)?total\b", re.I)
YEAR_IN_TEXT = re.compile(r"(?<![0-9])(?:19|20)[0-9]{2}(?![0-9])")
TITLES = r"\b(mr|mrs|ms|miss|shri|smt|sri|dr|late)\b\.?"

# header words for each kind of column, most specific first
_GROUPS = {
    "city": ["city", "town", "district", "location", "place", "village"],
    "date": ["date of admission", "admission date", "date of adm", "adm date", "date of joining",
             "joining date", "doa", "date"],
    "session": ["session", "academic year", "academic session", "batch", "year"],
    "address": ["address", "addr", "residence"],
    "student_id": ["admn no", "adm no", "admission no", "admission number", "admission id", "reg no",
                   "registration no", "enrolment no", "enrollment no", "roll no", "student id", "id"],
    "name": ["student s name", "student name", "name of student", "name of the student", "pupil name",
             "student", "name"],
    "father": ["father", "guardian", "parent"],
    "count": ["admissions", "no of students", "number of students", "students", "strength"],
}
_AVOID = {
    "date": ["birth", "dob"], "session": ["birth", "dob"],
    "name": ["father", "mother", "guardian", "parent", "school"],
}
_ORDER = ["city", "date", "session", "address", "student_id", "name", "father", "count"]

# Old / alternate names of Indian cities that spelling-similarity cannot catch. Only used when BOTH
# names appear in the file; the one used more often in the file is kept. Anything else is left for
# the user to merge in the editable city table.
ALT_CITY_NAMES = {
    "poona": "pune", "lakhnau": "lucknow", "cawnpore": "kanpur", "bombay": "mumbai", "calcutta": "kolkata",
    "madras": "chennai", "bangalore": "bengaluru", "baroda": "vadodara", "benares": "varanasi",
    "banaras": "varanasi", "gurgaon": "gurugram", "allahabad": "prayagraj", "trivandrum": "thiruvananthapuram",
    "cochin": "kochi", "mysore": "mysuru", "mangalore": "mangaluru", "belgaum": "belagavi", "simla": "shimla",
    "pondicherry": "puducherry", "jubbulpore": "jabalpur", "vizag": "visakhapatnam", "ahmadabad": "ahmedabad",
    "nasik": "nashik", "kotah": "kota", "indor": "indore", "jaypur": "jaipur",
}


# ----------------------------------------------------------------------------
# 1. Reading the file
# ----------------------------------------------------------------------------
def norm_header(value) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _has_word(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) is not None


def read_sheets(file_bytes: bytes, filename: str) -> dict:
    """Return {sheet name: raw table with NO header applied}. CSV files give one sheet."""
    if filename.lower().endswith((".xlsx", ".xlsm", ".xls")):
        sheets = pd.read_excel(io.BytesIO(file_bytes), sheet_name=None, header=None, dtype=object)
        out = {str(k): v for k, v in sheets.items() if v.shape[0] >= 2 and v.shape[1] >= 2}
        if not out:
            raise ValueError("The Excel file has no sheet with data in it.")
        return out
    return {"Sheet": _read_csv_rows(file_bytes)}


def _read_csv_rows(file_bytes: bytes) -> pd.DataFrame:
    text = None
    for encoding in ("utf-8-sig", "latin-1"):         # Excel often saves CSV as latin-1
        try:
            text = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    lines = [ln for ln in text.splitlines()[:40] if ln.strip()]
    delimiter = max([",", ";", "\t", "|"],
                    key=lambda d: np.median([ln.count(d) for ln in lines]) if lines else 0)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    rows = [r for r in rows if r]
    if len(rows) < 2:
        raise ValueError("The file has no data rows.")
    width = max(len(r) for r in rows)                 # title rows are shorter than data rows
    table = pd.DataFrame([r + [""] * (width - len(r)) for r in rows], dtype=object)
    return table.where(table.astype(str).apply(lambda c: c.str.strip()).ne(""), np.nan)


def _cell_groups(cell) -> set:
    text = norm_header(cell)
    found = set()
    for group, words in _GROUPS.items():
        if any(_has_word(text, w) for w in words) and not any(a in text for a in _AVOID.get(group, [])):
            found.add(group)
    return found


def find_header_row(raw: pd.DataFrame, max_scan: int = 30) -> int:
    """The header is the row (within the first 30) whose cells look most like column names."""
    best_row, best_score = 0, 1
    for i in range(min(max_scan, len(raw))):
        cells = [c for c in raw.iloc[i].tolist() if pd.notna(c) and str(c).strip() != ""]
        groups = set()
        year_like = 0
        for c in cells:
            if isinstance(c, str) or not isinstance(c, (int, float, np.integer, np.floating)):
                groups |= _cell_groups(c)
            if re.match(r"^\s*(19|20)\d{2}\b", str(c).strip()):
                year_like += 1
        score = len(groups) + (1 if year_like >= 3 else 0)
        if score > best_score:
            best_row, best_score = i, score
    return best_row


def frame_from_header(raw: pd.DataFrame, header_row: int) -> pd.DataFrame:
    """Use one row as the header, name blank/duplicate headers, drop empty columns."""
    names, seen = [], {}
    for j, h in enumerate(raw.iloc[header_row].tolist()):
        name = str(h).strip() if pd.notna(h) and str(h).strip() else f"Column {j + 1}"
        name = re.sub(r"\s+", " ", name)
        seen[name] = seen.get(name, 0) + 1
        names.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    table = raw.iloc[header_row + 1:].reset_index(drop=True).copy()
    table.columns = names
    empty_cols = [c for c in table.columns if not _filled(table[[c]]).any().any()]
    return table.drop(columns=empty_cols)


# ----------------------------------------------------------------------------
# 2. Finding the useful columns
# ----------------------------------------------------------------------------
def _mostly_numeric(series: pd.Series) -> bool:
    values = series.dropna()
    values = values[values.astype(str).str.strip() != ""]
    if len(values) == 0:
        return False
    numeric = pd.to_numeric(values.astype(str).str.replace(",", "", regex=False), errors="coerce")
    return float(numeric.notna().mean()) >= 0.8


def guess_columns(table: pd.DataFrame) -> dict:
    """Best guess of which column is the city, the admission date, the session, and so on."""
    heads = {c: norm_header(c) for c in table.columns}
    used, found = set(), {}
    for group in _ORDER:
        pick = None
        for word in _GROUPS[group]:
            for col, head in heads.items():
                if col in used or not _has_word(head, word):
                    continue
                if any(a in head for a in _AVOID.get(group, [])):
                    continue
                if group == "count" and not _mostly_numeric(table[col]):
                    continue
                pick = col
                break
            if pick:
                break
        found[group] = pick
        if pick:
            used.add(pick)
    return found


# ----------------------------------------------------------------------------
# 3. Removing junk rows
# ----------------------------------------------------------------------------
def _filled(df: pd.DataFrame) -> pd.DataFrame:
    text = df.astype(object).where(df.notna(), "").astype(str)
    return text.apply(lambda col: col.str.strip()).ne("")


def prepare_register(table: pd.DataFrame):
    """
    Remove blank rows, repeated header rows, and TOTAL / note rows.
    Returns (student_rows, counts_of_what_was_removed).
    """
    filled = _filled(table)
    n_filled = filled.sum(axis=1)
    blank = n_filled == 0

    text = table.astype(object).where(table.notna(), "").astype(str)
    same_as_header = pd.DataFrame({c: text[c].map(norm_header).eq(norm_header(c)) & filled[c] for c in table.columns})
    matches = same_as_header.sum(axis=1)
    # a repeated header: 3+ cells equal their column names, or EVERY filled cell does (narrow tables)
    repeated = ((matches >= 3) | ((matches >= 2) & (matches == n_filled))) & ~blank

    total_like = text.apply(lambda col: col.str.match(TOTAL_ROW.pattern, flags=re.I)).any(axis=1)
    # A row with only 1-2 filled cells is a note ("Verified by...") - but only in a WIDE table,
    # where real students have many cells filled. In a narrow table, 2 cells can be a real row.
    typical_fill = float(n_filled[~blank].median()) if (~blank).any() else 0.0
    note_like = (n_filled <= 2) & ~blank & (typical_fill >= 6)
    junk_total = (total_like | note_like) & ~blank & ~repeated

    keep = ~(blank | repeated | junk_total)
    return table[keep].reset_index(drop=True), {
        "rows_in_sheet": int(len(table)),
        "blank_rows": int(blank.sum()),
        "repeated_header_rows": int(repeated.sum()),
        "total_or_note_rows": int(junk_total.sum()),
        "student_rows": int(keep.sum()),
    }


# ----------------------------------------------------------------------------
# 4. City names
# ----------------------------------------------------------------------------
def clean_city_text(value) -> str:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    s = re.sub(r"\s+", " ", str(value)).strip()
    s = re.sub(r"[.,;:]+$", "", s).strip()
    return "" if s.lower() in EMPTY_TEXT else s


def suggest_merges(counts: pd.Series) -> dict:
    """
    Rare spellings that look very like a much more common spelling are merged into it
    ("nagpure" -> "nagpur"). Anything unclear is left alone for the user to decide.
    """
    mapping: dict = {}
    for alias, modern in ALT_CITY_NAMES.items():                     # 1. well-known alternate names
        if alias in counts.index and modern in counts.index:
            keep, drop = (alias, modern) if counts[alias] > counts[modern] else (modern, alias)
            mapping[drop] = keep

    canon = []
    for key in counts.sort_values(ascending=False, kind="stable").index:   # 2. similar spellings
        if key in mapping:
            continue
        best, best_ratio = None, 0.0
        for c in canon:
            if key[:1] != c[:1]:
                continue
            ratio = difflib.SequenceMatcher(None, key, c).ratio()
            if ratio > best_ratio:
                best, best_ratio = c, ratio
        if best is not None and best_ratio >= 0.74 and counts[key] <= 0.35 * counts[best]:
            mapping[key] = best
        else:
            canon.append(key)
            mapping[key] = key

    for key in list(mapping):                                        # follow chains: a -> b -> c
        target, hops = mapping[key], 0
        while mapping.get(target, target) != target and hops < 5:
            target, hops = mapping[target], hops + 1
        mapping[key] = target
    return mapping


def city_mapping_table(students: pd.DataFrame, city_col: str) -> pd.DataFrame:
    """Every spelling found, how often, and what it is treated as (editable by the user)."""
    keys = students[city_col].map(clean_city_text).str.lower()
    keys = keys[keys != ""]
    if keys.empty:
        return pd.DataFrame({"As written": [], "Rows": [], "Treated as": []})
    counts = keys.value_counts()
    merged = suggest_merges(counts)
    t = pd.DataFrame({"key": counts.index, "Rows": counts.to_numpy()})
    t["target"] = t["key"].map(merged)
    t["_group_total"] = t.groupby("target")["Rows"].transform("sum")
    t = t.sort_values(["_group_total", "target", "Rows"], ascending=[False, True, False], kind="stable")
    return pd.DataFrame({
        "As written": t["key"].str.title().to_numpy(),
        "Rows": t["Rows"].to_numpy(),
        "Treated as": t["target"].str.title().to_numpy(),
    }).reset_index(drop=True)


def _lookup(table: pd.DataFrame) -> dict:
    """spelling -> city. If a city is itself redirected, spellings merged into it follow along."""
    out = {}
    for written, treated in zip(table["As written"], table["Treated as"]):
        t = str(treated).strip() if pd.notna(treated) else ""
        out[str(written).strip().lower()] = t.title() if t else "Unknown"
    for key in list(out):
        target, hops = out[key], 0
        while target.lower() in out and out[target.lower()] != target and hops < 5:
            target, hops = out[target.lower()], hops + 1
        out[key] = target
    return out


def _cities_from_address(addresses: pd.Series, lookup: dict) -> pd.Series:
    """Blank city? Look for a known city name inside the address (the last one mentioned wins)."""
    names = sorted((k for k in lookup if k), key=len, reverse=True)
    if not names:
        return pd.Series(np.nan, index=addresses.index, dtype=object)
    pattern = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(n) for n in names) + r")(?![a-z0-9])")

    def find(addr):
        if addr is None or (isinstance(addr, float) and np.isnan(addr)):
            return np.nan
        hits = pattern.findall(str(addr).lower())
        return lookup[hits[-1]] if hits else np.nan

    return addresses.map(find)


# ----------------------------------------------------------------------------
# 5. Years and duplicates
# ----------------------------------------------------------------------------
def year_from_value(v) -> float:
    """2024, 2024.0, datetime, Excel date number, '12/06/2019', '12-Jun-2019', '2019-20', 'June 2019' -> year."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return np.nan
    if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
        return float(v.year)
    if isinstance(v, (int, float, np.integer, np.floating)):
        x = float(v)
        if 20000 <= x <= 60000:                                   # Excel stores dates as day numbers
            return float((pd.Timestamp("1899-12-30") + pd.to_timedelta(x, unit="D")).year)
        return x if YEAR_MIN <= x <= 2100 else np.nan
    m = YEAR_IN_TEXT.search(str(v))
    return float(m.group(0)) if m else np.nan


def _parse_date(v):
    """A real date (needed only when the month matters). Day-first, as written in India/UK."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return pd.NaT
    if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
        return pd.Timestamp(v)
    if isinstance(v, (int, float, np.integer, np.floating)):
        x = float(v)
        return pd.Timestamp("1899-12-30") + pd.to_timedelta(x, unit="D") if 20000 <= x <= 60000 else pd.NaT
    s = str(v).strip()
    if not s or re.fullmatch(r"(19|20)\d{2}", s):                 # a bare year has no month
        return pd.NaT
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if re.match(r"^\d{4}[/.-]\d{1,2}[/.-]\d{1,2}", s):        # year first: 2019/06/12
            return pd.to_datetime(re.sub(r"[/.]", "-", s[:10]), format="%Y-%m-%d", errors="coerce")
        return pd.to_datetime(s, dayfirst=True, errors="coerce")


def derive_years(students: pd.DataFrame, cols: dict, basis: str = "date", start_month: int = 4):
    """
    basis 'date'   -> calendar year of the admission date (falls back to the session)
    basis 'session'-> start year of the session, e.g. 2024-25 -> 2024 (falls back to the date)
    Returns (year Series, number of rows that needed the fallback).
    """
    empty = pd.Series(np.nan, index=students.index, dtype=float)
    from_date = students[cols["date"]].map(year_from_value) if cols.get("date") else empty
    from_sess = students[cols["session"]].map(year_from_value) if cols.get("session") else empty

    if basis == "session":
        year = from_sess.copy()
        need = year.isna()
        if cols.get("date") and need.any():
            parsed = students.loc[need, cols["date"]].map(_parse_date)
            start = parsed.map(lambda t: np.nan if pd.isna(t) else (t.year if t.month >= start_month else t.year - 1))
            year.loc[need] = start.astype(float)
            year.loc[need & year.isna()] = from_date[need & year.isna()]      # year-only dates
    else:
        year = from_date.copy()
        need = year.isna()
        year.loc[need] = from_sess[need]
    fallback = int((need & year.notna()).sum())
    return year, fallback


ID_YEAR = re.compile(r"(?<![0-9])((?:19|20)[0-9]{2})(?=[/_-])")


def infer_missing_years(students: pd.DataFrame, cols: dict, year: pd.Series):
    """
    For rows with neither a usable date nor session:
      1. read the year from an admission number such as ADM/2026/020
      2. if the register is in chronological order, use the year of the rows around it
         (only when the row before and the row after agree)
    Returns (new year Series, rows filled from the admission number, rows filled from neighbours).
    """
    year = year.copy()
    this_year = dt.date.today().year
    from_id = from_neighbours = 0

    missing = year.isna()
    if missing.any() and cols.get("student_id"):
        def read_year(v):
            m = ID_YEAR.search(str(v)) if pd.notna(v) else None
            y = int(m.group(1)) if m else np.nan
            return y if YEAR_MIN <= y <= this_year + 1 else np.nan
        found = students.loc[missing, cols["student_id"]].map(read_year).astype(float)
        year.loc[missing] = found
        from_id = int(found.notna().sum())

    missing = year.isna()
    known = year.dropna()
    if missing.any() and len(known) > 20 and (known.diff().dropna() >= 0).mean() >= 0.95:
        before, after = year.ffill(), year.bfill()
        fill = missing & before.notna() & (before == after)
        year.loc[fill] = before[fill]
        from_neighbours = int(fill.sum())
    return year, from_id, from_neighbours


def _norm_person(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return ""
    s = re.sub(TITLES, " ", str(v).lower())
    return re.sub(r"[^a-z ]+", " ", re.sub(r"\s+", " ", s)).strip()


def _id_number(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    digits = re.findall(r"[0-9]+", str(v))
    return int(digits[-1]) if digits else None


def find_duplicates(students: pd.DataFrame, cols: dict, year: pd.Series) -> pd.Series:
    """
    The same child entered twice. Matched by (year + admission number + same name) when an
    admission number exists, otherwise by (year + name + father's name). First entry is kept.
    """
    name = students[cols["name"]].map(_norm_person) if cols.get("name") else None
    father = students[cols["father"]].map(_norm_person) if cols.get("father") else None
    ident = students[cols["student_id"]].map(_id_number) if cols.get("student_id") else None
    if name is None and ident is None:
        return pd.Series(False, index=students.index)

    keys = []
    for pos, idx in enumerate(students.index):
        y = year.loc[idx]
        n = name.loc[idx] if name is not None else ""
        number = ident.loc[idx] if ident is not None else None
        if number is not None and not pd.isna(number):
            keys.append(("id", y, number, n))
        elif n:
            keys.append(("name", y, n, father.loc[idx] if father is not None else ""))
        else:
            keys.append(("row", pos))                                   # cannot be matched
    return pd.Series(keys, index=students.index).duplicated(keep="first")


# ----------------------------------------------------------------------------
# 6. Putting it together
# ----------------------------------------------------------------------------
def build_counts(students: pd.DataFrame, cols: dict, city_table: pd.DataFrame, junk: dict,
                 basis: str = "date", dedupe: bool = True, start_month: int = 4) -> dict:
    """Students -> (city, year, admissions), plus a plain-language report of every step."""
    notes: list[str] = []          # routine fixes (shown in a collapsed section)
    warnings_: list[str] = []      # things worth a human look
    n_in = len(students)
    lookup = _lookup(city_table)

    # --- city per student
    keys = students[cols["city"]].map(clean_city_text).str.lower()
    city = keys.map(lambda k: lookup.get(k, k.title()) if k else "")
    blank = city == ""
    recovered = 0
    if cols.get("address") and blank.any():
        found = _cities_from_address(students.loc[blank, cols["address"]], lookup)
        recovered = int(found.notna().sum())
        city.loc[blank] = found.fillna("")
    unknown = int((city == "").sum())
    city = city.replace("", "Unknown")

    # --- year per student
    year, fallback = derive_years(students, cols, basis, start_month)
    year, from_id, from_neighbours = infer_missing_years(students, cols, year)
    this_year = dt.date.today().year
    usable = year.between(YEAR_MIN, this_year + 1)
    no_year = int((~usable).sum())

    # --- duplicates (only among rows that have a year)
    dup = pd.Series(False, index=students.index)
    if cols.get("count"):
        dedupe = False                                    # rows already hold numbers of students
    elif dedupe:
        dup = find_duplicates(students, cols, year) & usable
    n_dups = int(dup.sum())

    keep = usable & ~dup
    frame = pd.DataFrame({"city": city[keep], "year": year[keep].astype(int)})
    if cols.get("count"):
        frame["admissions"] = pd.to_numeric(
            students.loc[keep, cols["count"]].astype(str).str.replace(",", "", regex=False), errors="coerce").fillna(0)
        counts = frame.groupby(["city", "year"], as_index=False)["admissions"].sum()
    else:
        counts = frame.groupby(["city", "year"]).size().reset_index(name="admissions")

    merged_variants = int((city_table["As written"].str.lower() != city_table["Treated as"].str.lower()).sum()) \
        if len(city_table) else 0
    counted = int(keep.sum())

    # --- plain-language notes
    if merged_variants:
        notes.append(f"{merged_variants} city spelling(s) were merged into a more common spelling. "
                     "Review them under 'Review city names'.")
    if int(blank.sum()):
        notes.append(f"{int(blank.sum())} student(s) had no city written. {recovered} were recovered from the "
                     f"address and {unknown} are counted under 'Unknown'.")
    if n_dups:
        notes.append(f"{n_dups} duplicate entr{'y' if n_dups == 1 else 'ies'} of the same student were removed.")
    if not cols.get("count") and dedupe and not cols.get("student_id") and not cols.get("name"):
        notes.append("There is no admission number or student name column, so duplicate entries could not be checked.")
    if basis == "session":
        notes.append("Counting by session: admissions in January-March belong to the previous session, so the first "
                     "and last session can look smaller if the register does not cover them fully.")
    if fallback:
        other = "session" if basis == "date" else "admission date"
        notes.append(f"{fallback} student(s) had no usable {'date' if basis == 'date' else 'session'}, "
                     f"so the {other} was used for their year.")
    if from_id or from_neighbours:
        parts = []
        if from_id:
            parts.append(f"{from_id} from the admission number")
        if from_neighbours:
            parts.append(f"{from_neighbours} from the rows around them (the register is in date order)")
        notes.append("Some students had no date or session, so their year was inferred: " + " and ".join(parts) + ".")
    if no_year:
        warnings_.append(f"{no_year} student row(s) had no usable year and could not be counted.")
    if counted and unknown / counted >= 0.05:
        warnings_.append(f"{unknown} students ({100 * unknown / counted:.0f}%) have no city anywhere in the file, "
                         "so they appear as 'Unknown'. Fill in the city column if you can.")
    if not cols.get("count") and len(counts) and (counts["admissions"] == 1).mean() > 0.8:
        warnings_.append("Most city-year combinations have a single row. If each row already holds a number of "
                         "students, choose that column under 'Students per row' in Column mapping.")

    report = pd.DataFrame([
        ("Rows in the sheet (below the header)", junk["rows_in_sheet"]),
        ("Blank rows ignored", -junk["blank_rows"]),
        ("Repeated header rows ignored", -junk["repeated_header_rows"]),
        ("Total / note rows ignored", -junk["total_or_note_rows"]),
        ("Duplicate student entries removed", -n_dups),
        ("Rows with no usable year (not counted)", -no_year),
        ("Students counted", counted),
    ], columns=["Step", "Rows"])

    return {"counts": counts, "notes": notes, "warnings": warnings_, "report": report, "students_counted": counted,
            "unknown_city": unknown, "recovered_city": recovered, "duplicates": n_dups,
            "merged_variants": merged_variants, "input_rows": n_in}
