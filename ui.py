"""
ui.py - pieces of the interface shared by every screen:
  * small HTML helpers (notice, section, kpi ...)
  * notifications: a pop-up "toast" AND a list in the sidebar's Notifications box
  * the sidebar account block (brand, who is signed in, admin switch, sign out)
"""
from __future__ import annotations

import html
from datetime import datetime

import matplotlib.pyplot as plt
import streamlit as st

import auth
from theme import PALETTE

_TOAST_ICONS = {
    "ok": ":material/check_circle:",
    "warn": ":material/warning:",
    "error": ":material/error:",
    "info": ":material/notifications:",
}


# ----------------------------------------------------------------------------
# Small HTML helpers
# ----------------------------------------------------------------------------
def esc(text) -> str:
    return html.escape(str(text))


def notice(kind: str, text: str) -> None:
    st.markdown(f'<div class="notice {kind}">{esc(text)}</div>', unsafe_allow_html=True)


def section(title: str, subtitle: str = "") -> None:
    sub = f'<div class="section-sub">{esc(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="section-title">{esc(title)}</div>{sub}', unsafe_allow_html=True)


def show_fig(fig) -> None:
    st.pyplot(fig)
    plt.close(fig)


def kpi(label: str, value: str, sub_html: str = "", predicted: bool = False, delay: int = 0) -> str:
    cls = "kpi" + (" predicted" if predicted else "") + (f" d{delay}" if delay else "")
    return (f'<div class="{cls}"><div class="kpi-label">{esc(label)}</div>'
            f'<div class="kpi-value">{esc(value)}</div><div class="kpi-sub">{sub_html}</div></div>')


def change_html(pct: float, ly: int, last_total: int) -> str:
    if pct != pct:                                           # NaN
        return f"No admissions recorded in {ly}"
    cls, arrow = ("up", "&#9650;") if pct > 0.05 else ("down", "&#9660;") if pct < -0.05 else ("flat", "&#9644;")
    return f'<span class="{cls}">{arrow} {abs(pct):.1f}%</span> vs {ly} ({last_total:,})'


def accuracy_html(value: float, target: int) -> str:
    if value >= target:
        return f'<span class="pill ok">Meets {target}% target</span>'
    if value >= target - 10:
        return f'<span class="pill warn">Close to {target}% target</span>'
    return f'<span class="pill bad">Below {target}% target</span>'


def logo(size: int = 40) -> str:
    """The app's mark: a gradient tile with a rising line and a mint 'predicted' dot."""
    v, c, m = PALETTE["violet"], PALETTE["cyan"], PALETTE["mint"]
    return (f'<svg viewBox="0 0 48 48" width="{size}" height="{size}" xmlns="http://www.w3.org/2000/svg">'
            f'<defs><linearGradient id="agrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{v}"/>'
            f'<stop offset="1" stop-color="{c}"/></linearGradient></defs>'
            f'<rect width="48" height="48" rx="13" fill="url(#agrad)"/>'
            f'<path d="M9 33 L18 24 L25 29 L38 14" fill="none" stroke="#fff" stroke-width="3.2" '
            f'stroke-linecap="round" stroke-linejoin="round"/><circle cx="38" cy="14" r="4.2" fill="{m}"/></svg>')


def strength_html(password: str) -> str:
    """Live password-strength bar (updates when the field loses focus or Enter is pressed)."""
    score, label = auth.password_strength(password)
    return (f'<div class="meter"><span class="s{score}" style="width:{score * 25}%"></span></div>'
            f'<div class="meter-label">{esc(label)} &middot; 8+ characters with a letter and a number</div>')


# ----------------------------------------------------------------------------
# Session state and notifications
# ----------------------------------------------------------------------------
def init_state() -> None:
    defaults = {"user": None, "is_admin": False, "nav": "Dashboard", "notifs": [], "pending_toasts": [],
                "seen_announcement": None, "logged_runs": [], "temp_pw": None}
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _show_toast(text: str, kind: str) -> None:
    try:
        st.toast(text, icon=_TOAST_ICONS.get(kind, _TOAST_ICONS["info"]))
    except Exception:                                        # older Streamlit without Material icons
        st.toast(text)


def notify(text: str, kind: str = "info", defer: bool = False) -> None:
    """
    Tell the user something: a pop-up toast plus an entry in the Notifications box.
    defer=True when the script is about to rerun (a toast shown right before a rerun would vanish):
    it is then shown at the start of the next run.
    """
    st.session_state.notifs.insert(0, {"t": datetime.now().strftime("%H:%M"), "text": text, "kind": kind})
    del st.session_state.notifs[30:]
    if defer:
        st.session_state.pending_toasts.append((text, kind))
    else:
        _show_toast(text, kind)


def flush_toasts() -> None:
    pending, st.session_state.pending_toasts = st.session_state.pending_toasts, []
    for text, kind in pending:
        _show_toast(text, kind)


def is_logged_in() -> bool:
    return bool(st.session_state.user) or bool(st.session_state.is_admin)


def must_change_password() -> bool:
    user = st.session_state.user
    return bool(user) and bool(user.get("must_change")) and not st.session_state.is_admin


def current_page() -> str:
    return "admin" if (st.session_state.is_admin and st.session_state.nav == "Admin panel") else "dashboard"


def display_name() -> str:
    if st.session_state.is_admin:
        return "Administrator"
    user = st.session_state.user
    return user["email"].split("@")[0] if user else ""


def sign_out() -> None:
    """Button callback (runs before the next rerun, so it may change any session value)."""
    who = "admin" if st.session_state.is_admin else (st.session_state.user or {}).get("email", "")
    if who:
        auth.log_event(who, "logout")
    st.session_state.user = None
    st.session_state.is_admin = False
    st.session_state.nav = "Dashboard"
    st.session_state.notifs = []
    st.session_state.temp_pw = None
    st.session_state.logged_runs = []
    st.session_state.pending_toasts = [("You have been signed out.", "info")]


def enforce_account_status() -> None:
    """If the admin disabled or deleted this account while it was signed in, sign it out now."""
    user = st.session_state.user
    if user and not st.session_state.is_admin:
        fresh = auth.get_user(user["email"])
        if fresh is None or fresh["status"] != "active":
            sign_out()
            st.session_state.pending_toasts = [("Your account is no longer active. Please contact the administrator.", "warn")]
            st.rerun()


def _clear_notifications() -> None:
    st.session_state.notifs = []


# ----------------------------------------------------------------------------
# Announcement banner (set by the admin)
# ----------------------------------------------------------------------------
def announcement_html() -> str:
    ann = auth.get_announcement()
    if not ann["text"]:
        return ""
    kind = "warn" if ann["kind"] == "warn" else ""
    tag = "Important" if kind else "Notice"
    return f'<div class="announce {kind}"><span class="tag">{tag}</span><span>{esc(ann["text"])}</span></div>'


def render_announcement() -> None:
    banner = announcement_html()
    if banner:
        st.markdown(banner, unsafe_allow_html=True)
        ann = auth.get_announcement()
        if st.session_state.seen_announcement != ann["id"]:
            st.session_state.seen_announcement = ann["id"]
            notify(ann["text"], "warn" if ann["kind"] == "warn" else "info")


# ----------------------------------------------------------------------------
# Sidebar: brand, account, notifications
# ----------------------------------------------------------------------------
def render_sidebar_account() -> None:
    admin = st.session_state.is_admin
    name = display_name()
    role = "Admin" if admin else "Member"
    with st.sidebar:
        st.markdown(f'<div class="brand">{logo(36)}<div><div class="brand-name">Admission Forecast</div>'
                    f'<div class="brand-sub">Intake intelligence</div></div></div>', unsafe_allow_html=True)
        st.markdown(f'<div class="user-chip"><div class="avatar">{esc(name[:1].upper() or "?")}</div>'
                    f'<div class="who"><div class="who-name">{esc(name)}</div><div class="who-role">{role}</div></div></div>',
                    unsafe_allow_html=True)
        if admin:
            st.radio("View", ["Dashboard", "Admin panel"], key="nav", label_visibility="collapsed")
        else:
            st.session_state.nav = "Dashboard"

        count = len(st.session_state.notifs)
        with st.expander(f"Notifications ({count})" if count else "Notifications"):
            if not count:
                st.caption("Nothing new. Updates about your forecasts and the school will appear here.")
            for item in st.session_state.notifs[:8]:
                st.markdown(f'<div class="notif"><span class="dot {esc(item["kind"])}"></span><span>{esc(item["text"])}</span>'
                            f'<span class="time">{esc(item["t"])}</span></div>', unsafe_allow_html=True)
            if count:
                st.button("Clear all", key="clear_notifs", on_click=_clear_notifications)

        if st.session_state.user and not admin:
            with st.expander("Account"):
                with st.form("account_password_form", clear_on_submit=True):
                    current = st.text_input("Current password", type="password", key="acc_cur")
                    new = st.text_input("New password", type="password", key="acc_new")
                    save = st.form_submit_button("Change password")
                if save:
                    res = auth.change_password(st.session_state.user["email"], current, new)
                    if res.ok:
                        notify("Your password was changed.", "ok")
                    else:
                        notify(res.message, "error")

        st.button("Sign out", key="signout", on_click=sign_out)
