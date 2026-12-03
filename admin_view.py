"""
admin_view.py - the admin panel (only reachable after entering the admin password).

Tabs:  Overview | Users | Announcements | Security | Activity
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import auth
import charts
import ui

_ACTION_LABELS = {
    "login": "Signed in", "logout": "Signed out", "signup": "Created account", "login_failed": "Wrong password",
    "login_blocked": "Blocked (disabled)", "forecast": "Ran a forecast", "password_changed": "Changed password",
    "admin_login": "Admin signed in", "admin_login_failed": "Wrong admin password",
    "admin_password_changed": "Admin password changed", "admin_password_reset": "Admin password reset",
    "user_disabled": "Disabled an account", "user_enabled": "Enabled an account", "user_deleted": "Deleted an account",
    "user_password_reset": "Reset a user's password", "announcement_published": "Published an announcement",
    "announcement_cleared": "Cleared the announcement", "registration_open": "Opened sign-ups",
    "registration_closed": "Closed sign-ups", "lockouts_cleared": "Cleared lock-outs",
}


# ----------------------------------------------------------------------------
# Button callbacks (they run before the page redraws, so the lists refresh at once)
# ----------------------------------------------------------------------------
def _toggle_user(user_id: int, email: str, make_active: bool) -> None:
    auth.set_user_status(user_id, "active" if make_active else "disabled")
    ui.notify(f"{email} was {'enabled' if make_active else 'disabled'}.", "ok", defer=True)


def _reset_user(user_id: int, email: str) -> None:
    temp = auth.reset_user_password(user_id)
    st.session_state.temp_pw = (email, temp)
    ui.notify(f"Temporary password created for {email}.", "ok", defer=True)


def _delete_user(user_id: int, email: str) -> None:
    auth.delete_user(user_id)
    st.session_state.adm_confirm_del = False
    st.session_state.pop("adm_user", None)
    st.session_state.temp_pw = None
    ui.notify(f"{email} was deleted.", "warn", defer=True)


def _publish_announcement() -> None:
    text = st.session_state.get("adm_ann_text", "")
    kind = "warn" if st.session_state.get("adm_ann_kind", "Notice") == "Important" else "info"
    auth.set_announcement(text, kind)
    ui.notify("Announcement published." if text.strip() else "Announcement cleared.", "ok", defer=True)


def _clear_announcement() -> None:
    auth.set_announcement("", "info")
    st.session_state.adm_ann_text = ""
    ui.notify("Announcement cleared.", "ok", defer=True)


def _toggle_registration() -> None:
    is_open = bool(st.session_state.get("adm_reg_open", True))
    auth.set_registration_open(is_open)
    ui.notify("New sign-ups are open." if is_open else "New sign-ups are closed.", "ok", defer=True)


def _clear_lockouts() -> None:
    auth.clear_lockouts()
    ui.notify("All lock-outs were cleared.", "ok", defer=True)


# ----------------------------------------------------------------------------
# Tabs
# ----------------------------------------------------------------------------
def _fmt(stamp: str | None) -> str:
    return stamp.replace("T", " ").replace("Z", "") if stamp else "never"


def _overview() -> None:
    s = auth.stats()
    cols = st.columns(4, gap="medium")
    cards = [
        ("Accounts", f"{s['users']:,}", f"{s['new_7d']} new this week &middot; {s['disabled']} disabled", False),
        ("Active in 24 h", f"{s['active_24h']:,}", "People who signed in", False),
        ("Forecasts, 7 days", f"{s['forecasts_7d']:,}", "Files analysed", True),
        ("Failed sign-ins, 24 h", f"{s['failed_24h']:,}", "Wrong passwords entered", False),
    ]
    for i, (col, (label, value, sub, predicted)) in enumerate(zip(cols, cards), start=1):
        col.markdown(ui.kpi(label, value, sub, predicted=predicted, delay=i), unsafe_allow_html=True)
    st.markdown("&nbsp;", unsafe_allow_html=True)
    ui.show_fig(charts.activity_chart(auth.daily_activity(14)))
    ui.section("Latest activity")
    events = auth.recent_events(10)
    if events:
        table = pd.DataFrame(events)
        table["When (UTC)"] = table["ts"].map(_fmt)
        table["Event"] = table["action"].map(lambda a: _ACTION_LABELS.get(a, a))
        st.dataframe(table[["When (UTC)", "actor", "Event", "detail"]].rename(columns={"actor": "Who", "detail": "Details"}),
                     hide_index=True)
    else:
        ui.notice("info", "No activity yet.")


def _users() -> None:
    users = auth.list_users()
    if not users:
        ui.notice("info", "No accounts yet. People appear here after they create one on the login screen.")
        return
    ui.section("Accounts", "Everyone who has signed up with a Gmail address.")
    table = pd.DataFrame(users)
    table["created_at"] = table["created_at"].map(_fmt)
    table["last_login"] = table["last_login"].map(_fmt)
    table["must_change"] = table["must_change"].map(lambda v: "yes" if v else "")
    st.dataframe(table[["email", "status", "created_at", "last_login", "logins", "must_change"]].rename(columns={
        "email": "Gmail", "status": "Status", "created_at": "Created (UTC)", "last_login": "Last sign-in (UTC)",
        "logins": "Sign-ins", "must_change": "Must change password"}), hide_index=True)

    ui.section("Manage an account")
    pick = st.selectbox("Account", [u["email"] for u in users], key="adm_user")
    user = next(u for u in users if u["email"] == pick)
    is_active = user["status"] == "active"
    c1, c2 = st.columns(2)
    c1.button("Disable account" if is_active else "Enable account", key="adm_toggle", on_click=_toggle_user,
              args=(user["id"], user["email"], not is_active))
    c2.button("Reset password", key="adm_reset", on_click=_reset_user, args=(user["id"], user["email"]))

    temp = st.session_state.temp_pw
    if temp:
        ui.notice("info", f"Temporary password for {temp[0]}: {temp[1]}   Share it privately. It is shown only now, "
                          "and they must choose a new one when they sign in.")

    st.checkbox("I understand that deleting an account cannot be undone", key="adm_confirm_del")
    st.button("Delete account", key="adm_delete", on_click=_delete_user, args=(user["id"], user["email"]),
              disabled=not st.session_state.get("adm_confirm_del", False))


def _announcements() -> None:
    ui.section("Announcement banner", "Shown at the top of every page and on the login screen, and sent as a pop-up once.")
    current = auth.get_announcement()
    if current["text"]:
        st.markdown(ui.announcement_html(), unsafe_allow_html=True)
    st.text_area("Message", key="adm_ann_text", max_chars=400, height=100,
                 placeholder="For example: Admissions for 2027 close on 30 June.")
    st.radio("Style", ["Notice", "Important"], key="adm_ann_kind", horizontal=True)
    c1, c2 = st.columns(2)
    c1.button("Publish", key="adm_publish", on_click=_publish_announcement)
    c2.button("Clear banner", key="adm_clear_ann", on_click=_clear_announcement)

    ui.section("Sign-ups")
    if "adm_reg_open" not in st.session_state:
        st.session_state.adm_reg_open = auth.registration_open()
    st.checkbox("Allow new people to create an account", key="adm_reg_open", on_change=_toggle_registration)


def _security() -> None:
    ui.section("Admin password", "The secret password that unlocks this panel.")
    if auth.admin_password_is_default():
        st.markdown('<div class="admin-warning">You are still using the default admin password. '
                    'Anyone who knows it can open this panel. Change it now.</div>', unsafe_allow_html=True)
    else:
        ui.notice("ok", "The admin password has been changed from the default.")
    with st.form("admin_pw_form", clear_on_submit=True):
        current = st.text_input("Current admin password", type="password", key="adm_pw_cur")
        new = st.text_input("New admin password", type="password", key="adm_pw_new")
        confirm = st.text_input("Confirm new admin password", type="password", key="adm_pw_new2")
        st.markdown(ui.strength_html(new), unsafe_allow_html=True)
        save = st.form_submit_button("Change admin password")
    if save:
        if new != confirm:
            ui.notice("bad", "The two new passwords do not match.")
            ui.notify("The two new passwords do not match.", "error")
        else:
            result = auth.set_admin_password(current, new)
            if result.ok:
                ui.notify("Admin password changed. Use the new one next time.", "ok", defer=True)
                st.rerun()
            ui.notice("bad", result.message)
            ui.notify(result.message, "error")
    st.caption("Forgot it? Stop the app and run  python auth.py reset-admin  on the server to go back to the default.")

    ui.section("Lock-outs", "After 5 wrong passwords in 10 minutes an account (or the admin login) is paused.")
    st.button("Clear all lock-outs", key="adm_clear_locks", on_click=_clear_lockouts)


def _activity() -> None:
    ui.section("Activity log", "The most recent 200 events. Passwords are never recorded.")
    events = auth.recent_events(200)
    if not events:
        ui.notice("info", "No activity yet.")
        return
    table = pd.DataFrame(events)
    table["When (UTC)"] = table["ts"].map(_fmt)
    table["Event"] = table["action"].map(lambda a: _ACTION_LABELS.get(a, a))
    view = table[["When (UTC)", "actor", "Event", "detail"]].rename(columns={"actor": "Who", "detail": "Details"})
    st.dataframe(view, hide_index=True)
    st.download_button("Download log (CSV)", view.to_csv(index=False).encode("utf-8"), "activity_log.csv", "text/csv")


def render() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Administration</div><div class="title">Admin panel</div>'
                '<div class="subtitle">Accounts, announcements, security and activity for your school.</div></div>',
                unsafe_allow_html=True)
    if auth.admin_password_is_default():
        st.markdown('<div class="admin-warning">The default admin password is still in use. '
                    'Open the Security tab and choose your own.</div>', unsafe_allow_html=True)
    t_over, t_users, t_ann, t_sec, t_log = st.tabs(["Overview", "Users", "Announcements", "Security", "Activity"])
    with t_over:
        _overview()
    with t_users:
        _users()
    with t_ann:
        _announcements()
    with t_sec:
        _security()
    with t_log:
        _activity()
