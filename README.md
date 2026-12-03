# Admission Forecast

Predict next year's admissions for one school, city by city, from a messy student register or a simple table.

## Run it
1. `pip install -r requirements.txt`
2. `streamlit run app.py`
3. Keep every file in this folder, and keep `config.toml` inside the `.streamlit` folder (it sets the light theme).

## Signing in
- **Members:** open the *Create account* tab and use a Gmail address and a password (8+ characters, with a letter and a number).
  The address is checked for format only; the app cannot confirm that you own the mailbox.
- **Admin:** open the *Admin* tab. The starting admin password is `admin123`.
  **Change it straight away** under Admin panel > Security. The panel shows a warning until you do.
- **Forgot the admin password?** Stop the app and run `python auth.py reset-admin` on the server. It goes back to `admin123`.

## Good to know
- Accounts and the activity log live in `data/app.db` (created automatically). Back this file up. On hosts whose disk is
  wiped on every restart, the accounts are wiped too.
- Passwords are never stored, only salted hashes. 5 wrong passwords in 10 minutes pause that account for a while.
- Uploaded files are not saved. The log records only counts (for example "1,352 students, 9 cities"), never file names or names of students.
- Streamlit forgets who is signed in when the browser page is refreshed, so people sign in again after a refresh.
- If the app is put on the internet, serve it over HTTPS.

## Files
| File | Purpose |
|---|---|
| `app.py` | **Run this.** Connects everything. |
| `auth.py` | Accounts, admin password, lock-outs, activity log (SQLite) |
| `login_view.py` | Login / create account / admin screen |
| `admin_view.py` | Admin panel |
| `ui.py` | Shared pieces, notifications, sidebar account block |
| `theme.py` | Colours, animations and page styling (Linen Glow) |
| `register.py` | Reads messy student registers |
| `forecasting.py` | Prediction engine and accuracy tests |
| `charts.py` | Charts |
| `samples/` | A sample table and a deliberately messy student register to try |
