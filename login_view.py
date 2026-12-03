"""
login_view.py - the screen people see before they are signed in.

Three tabs:  Sign in (Gmail + password)  |  Create account  |  Admin (secret admin password)
"""
from __future__ import annotations

import streamlit as st

import auth
import ui


def _finish_user_login(user: dict) -> None:
    st.session_state.user = user
    st.session_state.is_admin = False
    st.session_state.nav = "Dashboard"
    name = user["email"].split("@")[0]
    ui.notify(f"Welcome, {name}. You are signed in.", "ok", defer=True)
    if user.get("must_change"):
        ui.notify("Please choose a new password to continue.", "warn", defer=True)
    st.rerun()


def _sign_in() -> None:
    with st.form("signin_form"):
        email = st.text_input("Gmail address", key="si_email", placeholder="name@gmail.com")
        password = st.text_input("Password", type="password", key="si_pw")
        go = st.form_submit_button("Sign in")
    if go:
        result = auth.authenticate_user(email, password)
        if result.ok:
            _finish_user_login(result.user)
        ui.notice("warn" if result.locked else "bad", result.message)
        ui.notify(result.message, "error")


def _sign_up() -> None:
    if not auth.registration_open():
        ui.notice("warn", "New accounts are closed right now. Please ask the administrator for access.")
        return
    st.caption("Your Gmail address is your username. The address is checked for format only.")
    email = st.text_input("Gmail address", key="su_email", placeholder="name@gmail.com")
    password = st.text_input("Create a password", type="password", key="su_pw")
    st.markdown(ui.strength_html(password), unsafe_allow_html=True)
    confirm = st.text_input("Confirm password", type="password", key="su_pw2")
    if st.button("Create account", key="su_btn"):
        if password != confirm:
            ui.notice("bad", "The two passwords do not match.")
            ui.notify("The two passwords do not match.", "error")
            return
        result = auth.create_user(email, password)
        if result.ok:
            ui.notify("Account created. Welcome aboard.", "ok", defer=True)
            _finish_user_login(result.user)
        ui.notice("bad", result.message)
        ui.notify(result.message, "error")


def _admin() -> None:
    st.caption("For the school administrator. This uses the admin password, not a Gmail account.")
    with st.form("admin_form"):
        password = st.text_input("Admin password", type="password", key="ad_pw")
        go = st.form_submit_button("Unlock admin panel")
    if go:
        result = auth.verify_admin(password)
        if result.ok:
            st.session_state.is_admin = True
            st.session_state.user = None
            st.session_state.nav = "Admin panel"
            ui.notify("Admin panel unlocked.", "ok", defer=True)
            if result.user and result.user.get("default_password"):
                ui.notify("You are still using the default admin password. Change it under Security.", "warn", defer=True)
            st.rerun()
        ui.notice("warn" if result.locked else "bad", result.message)
        ui.notify(result.message, "error")


def render() -> None:
    """Draw the login screen. The caller stops the script afterwards."""
    _, middle, _ = st.columns([1, 1.35, 1])
    with middle:
        st.markdown(f'<div class="auth-head">{ui.logo(60)}<div class="auth-title">Admission Forecast</div>'
                    f'<div class="auth-sub">Predict next year&#8217;s intake, city by city.</div></div>',
                    unsafe_allow_html=True)
        banner = ui.announcement_html()
        if banner:
            st.markdown(banner, unsafe_allow_html=True)
        tab_in, tab_up, tab_admin = st.tabs(["Sign in", "Create account", "Admin"])
        with tab_in:
            _sign_in()
        with tab_up:
            _sign_up()
        with tab_admin:
            _admin()
        st.markdown('<div class="auth-foot">Passwords are stored as salted hashes, never as plain text.</div>',
                    unsafe_allow_html=True)


def render_force_change() -> None:
    """Shown after an admin reset: the person must choose their own password before using the app."""
    _, middle, _ = st.columns([1, 1.35, 1])
    with middle:
        st.markdown(f'<div class="auth-head">{ui.logo(60)}<div class="auth-title">Choose a new password</div>'
                    f'<div class="auth-sub">The administrator gave you a temporary password. Set your own to continue.</div></div>',
                    unsafe_allow_html=True)
        with st.form("force_change_form"):
            new = st.text_input("New password", type="password", key="fc_new")
            confirm = st.text_input("Confirm new password", type="password", key="fc_new2")
            go = st.form_submit_button("Save and continue")
        if go:
            if new != confirm:
                ui.notice("bad", "The two passwords do not match.")
            else:
                result = auth.set_new_password(st.session_state.user["email"], new)
                if result.ok:
                    st.session_state.user = dict(st.session_state.user, must_change=False)
                    ui.notify("Password updated. You are all set.", "ok", defer=True)
                    st.rerun()
                ui.notice("bad", result.message)
        st.button("Sign out", key="fc_signout", on_click=ui.sign_out)
