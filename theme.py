"""
theme.py - the "Linen Glow" look, defined once: light, warm, with glow on a few parts.

Both the page (CSS) and the charts read their colours from PALETTE, so changing a colour
here changes it everywhere.

  Page        #FAF5EE  warm linen cream           Cards    #FFFFFF  clean white
  Text        #2C2330  deep plum-charcoal (the dark anchor)    muted #7A6F80
  Primary     #7A52A6 -> #0E7C93  amethyst to teal gradient
  Predicted   #0FA47A  emerald, used ONLY for forecast / predicted values (it glows)
  Warm        amber #D98A24 (warnings)  coral #D9534F (errors)  shadows tinted warm brown

Glow is kept on: predicted KPI numbers, the forecast point on charts, the top tier of the
password-strength bar, input focus rings, primary-button hover and the admin warning pulse.

Motion is gentle (a slowly drifting background, fade-in cards, hover lift, glow) and is switched
off automatically for people who ask their device to "reduce motion".

Keep .streamlit/config.toml next to the app so Streamlit's own widgets (inputs, tables,
sliders) follow the light theme too.
"""
import re

PALETTE = {
    "bg": "#FAF5EE",         # warm linen cream - light, warm page base
    "surface": "#FFFFFF",    # clean card surface
    "surface_hi": "#F4ECDF", # warm raised panel / sidebar tint
    "grid": "#E8DCC9",       # warm soft divider lines (stay visible on cream)
    "text": "#2C2330",       # deep plum-charcoal: the DARK anchor, strong body contrast
    "soft": "#524957",       # warm slate-plum: secondary text
    "muted": "#7A6F80",      # warm taupe-gray: labels / captions (darkened from #8E8390 for AA contrast)
    "violet": "#7A52A6",     # softened amethyst: primary / brand
    "cyan": "#0E7C93",       # deep teal: "actual" data
    "mint": "#0FA47A",       # emerald: "predicted" values, the signature glow colour
    "amber": "#D98A24",      # warm amber: warn accents + amber glow
    "rose": "#D9534F",       # warm coral: down / bad states
    "shadow": "#7A5C3E",     # warm brown: used only as rgba() tint, never as a solid fill
}
GRADIENT = (PALETTE["violet"], PALETTE["cyan"])


def _rgb(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    return ",".join(str(int(h[i:i + 2], 16)) for i in (0, 2, 4))


# every colour is also available as "<name>_rgb" so CSS can use rgba(...)
_TOKENS = dict(PALETTE)
_TOKENS.update({f"{name}_rgb": _rgb(value) for name, value in PALETTE.items()})

_CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

/* ---------- motion ---------- */
@keyframes fadeUp { from { opacity: 0; transform: translateY(16px); } to { opacity: 1; transform: none; } }
@keyframes slideIn { from { opacity: 0; transform: translateX(-16px); } to { opacity: 1; transform: none; } }
@keyframes drift { 0% { transform: translate(-8%, -6%) scale(1); } 100% { transform: translate(8%, 6%) scale(1.18); } }
@keyframes auroraShift {
  0%   { background-position: 0% 0%, 100% 0%, 0 0; }
  50%  { background-position: 22% 16%, 78% 20%, 0 0; }
  100% { background-position: 8% 30%, 92% 8%, 0 0; }
}
@keyframes glowPulse {
  0%, 100% { text-shadow: 0 0 14px rgba(<<mint_rgb>>,.30); }
  50%      { text-shadow: 0 0 30px rgba(<<mint_rgb>>,.65); }
}
@keyframes floaty { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-7px); } }
@keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: .35; } }
@keyframes grow { from { width: 0; } }
@keyframes ringPulse {
  0%   { box-shadow: 0 0 0 0 rgba(<<amber_rgb>>,.45); }
  70%  { box-shadow: 0 0 0 12px rgba(<<amber_rgb>>,0); }
  100% { box-shadow: 0 0 0 0 rgba(<<amber_rgb>>,0); }
}

html, body, [class*="css"], .stApp { font-family: "Inter", "Segoe UI", "Helvetica Neue", Arial, sans-serif; }
.stApp {
  color: <<text>>;
  background:
    radial-gradient(1000px 560px at 10% -10%, rgba(<<violet_rgb>>,.07), rgba(<<violet_rgb>>,0) 60%),
    radial-gradient(900px 520px at 95% -5%, rgba(<<cyan_rgb>>,.07), rgba(<<cyan_rgb>>,0) 58%),
    <<bg>>;
  background-size: 130% 130%, 130% 130%, auto;
  background-repeat: no-repeat;
  animation: auroraShift 28s ease-in-out infinite alternate;
}
header[data-testid="stHeader"] { background: transparent; }
#MainMenu, footer { visibility: hidden; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1240px; }
section[data-testid="stSidebar"] { background: <<surface>>; border-right: 1px solid rgba(<<muted_rgb>>,.22); }
[data-testid="stWidgetLabel"] p, .stApp label { color: <<soft>> !important; }

/* ---------- sidebar brand, user, notifications ---------- */
.brand { display: flex; align-items: center; gap: 12px; padding: 4px 2px 14px 2px; animation: fadeUp .6s both; }
.brand-name { font-weight: 700; font-size: 1.02rem; color: <<text>>; letter-spacing: -.01em; line-height: 1.2; }
.brand-sub { font-size: .72rem; color: <<muted>>; letter-spacing: .08em; text-transform: uppercase; }
.user-chip {
  display: flex; align-items: center; gap: 10px; padding: 10px 12px; margin-bottom: 12px; border-radius: 12px;
  background: rgba(<<surface_hi_rgb>>,.8); border: 1px solid rgba(<<muted_rgb>>,.22); animation: fadeUp .7s both;
}
.avatar {
  width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  font-weight: 700; color: #fff; background: linear-gradient(135deg, <<violet>>, <<cyan>>); flex: none;
}
.who { min-width: 0; }
.who-name { font-weight: 600; font-size: .92rem; color: <<text>>; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.who-role { font-size: .72rem; color: <<mint>>; letter-spacing: .08em; text-transform: uppercase; font-weight: 600; }
.notif { display: flex; gap: 9px; align-items: flex-start; padding: 7px 0; border-bottom: 1px solid rgba(<<muted_rgb>>,.1); font-size: .84rem; color: <<soft>>; animation: slideIn .4s both; }
.notif:last-child { border-bottom: 0; }
.notif .dot { width: 8px; height: 8px; border-radius: 50%; margin-top: 6px; flex: none; background: <<cyan>>; }
.notif .dot.ok { background: <<mint>>; } .notif .dot.warn { background: <<amber>>; } .notif .dot.error { background: <<rose>>; }
.notif .time { color: <<muted>>; font-size: .72rem; margin-left: auto; padding-left: 8px; white-space: nowrap; }

/* ---------- dashboard hero + cards ---------- */
.hero {
  position: relative; overflow: hidden; border-radius: 18px; padding: 28px 34px; margin-bottom: 22px;
  border: 1px solid rgba(<<muted_rgb>>,.24); background: <<surface>>;
  box-shadow: 0 18px 50px rgba(<<shadow_rgb>>,.16), inset 0 1px 0 rgba(255,255,255,.5);
  animation: fadeUp .7s both;
}
.hero:before {
  content: ""; position: absolute; top: -45%; left: -25%; right: -25%; bottom: -45%;
  background:
    radial-gradient(circle at 22% 32%, rgba(<<violet_rgb>>,.14), rgba(<<violet_rgb>>,0) 42%),
    radial-gradient(circle at 80% 70%, rgba(<<cyan_rgb>>,.12), rgba(<<cyan_rgb>>,0) 42%);
  animation: drift 16s ease-in-out infinite alternate;
}
.hero > * { position: relative; z-index: 1; }
.hero .eyebrow { color: <<mint>>; font-size: .76rem; letter-spacing: .16em; text-transform: uppercase; font-weight: 600; }
.hero .title {
  font-size: 1.95rem; font-weight: 700; letter-spacing: -.01em; margin: 6px 0 4px 0; line-height: 1.25;
  color: <<text>>; background: linear-gradient(90deg, <<text>> 0%, <<cyan>> 100%);
  -webkit-background-clip: text; -webkit-text-fill-color: transparent;
}
.hero .subtitle { color: <<soft>>; font-size: .96rem; }
.hello {
  position: absolute; top: 18px; right: 22px; z-index: 2; display: flex; align-items: center; gap: 9px;
  padding: 5px 12px 5px 6px; border-radius: 999px; font-size: .82rem; color: <<soft>>;
  background: rgba(<<bg_rgb>>,.45); border: 1px solid rgba(<<muted_rgb>>,.22);
}
.hello .avatar { width: 24px; height: 24px; font-size: .75rem; }

.kpi {
  position: relative; overflow: hidden; min-height: 132px; padding: 18px 20px; border-radius: 14px;
  background: rgba(<<surface_rgb>>,.72); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px);
  border: 1px solid rgba(<<muted_rgb>>,.22); box-shadow: 0 10px 30px rgba(<<shadow_rgb>>,.12);
  animation: fadeUp .7s both; transition: transform .25s ease, box-shadow .25s ease, border-color .25s ease;
}
.kpi.d1 { animation-delay: .08s; } .kpi.d2 { animation-delay: .16s; } .kpi.d3 { animation-delay: .24s; } .kpi.d4 { animation-delay: .32s; }
.kpi:hover { transform: translateY(-4px); border-color: rgba(<<cyan_rgb>>,.42); box-shadow: 0 18px 40px rgba(<<shadow_rgb>>,.18), 0 0 0 1px rgba(<<cyan_rgb>>,.12); }
.kpi:before { content: ""; position: absolute; left: 0; right: 0; top: 0; height: 2px; background: linear-gradient(90deg, <<violet>>, <<cyan>>); }
.kpi-label { font-size: .72rem; font-weight: 600; letter-spacing: .09em; text-transform: uppercase; color: <<muted>>; }
.kpi-value { font-size: 1.95rem; font-weight: 700; color: <<text>>; line-height: 1.25; margin-top: 6px; }
.kpi.predicted .kpi-value { color: <<mint>>; animation: glowPulse 3.6s ease-in-out infinite; }
.kpi-sub { font-size: .86rem; color: <<soft>>; margin-top: 4px; }
.up { color: <<mint>>; font-weight: 600; }
.down { color: <<rose>>; font-weight: 600; }
.flat { color: <<muted>>; font-weight: 600; }

.pill { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem; font-weight: 600; border: 1px solid; }
.pill.ok { background: rgba(<<mint_rgb>>,.12); color: <<mint>>; border-color: rgba(<<mint_rgb>>,.35); }
.pill.ok:before { content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 7px; border-radius: 50%; background: <<mint>>; animation: blink 2.2s ease-in-out infinite; vertical-align: middle; }
.pill.warn { background: rgba(<<amber_rgb>>,.12); color: <<amber>>; border-color: rgba(<<amber_rgb>>,.35); }
.pill.bad { background: rgba(<<rose_rgb>>,.12); color: <<rose>>; border-color: rgba(<<rose_rgb>>,.35); }

.notice {
  border-radius: 12px; padding: 12px 16px; margin: 14px 0 8px 0; font-size: .93rem; line-height: 1.5; color: <<soft>>;
  background: rgba(<<surface_rgb>>,.72); border: 1px solid rgba(<<muted_rgb>>,.22); border-left-width: 3px;
  animation: slideIn .5s both;
}
.notice.ok { border-left-color: <<mint>>; }
.notice.warn { border-left-color: <<amber>>; }
.notice.bad { border-left-color: <<rose>>; }
.notice.info { border-left-color: <<cyan>>; }

.announce {
  display: flex; gap: 12px; align-items: center; border-radius: 12px; padding: 11px 16px; margin: 0 0 16px 0; font-size: .92rem;
  color: <<text>>; border: 1px solid rgba(<<cyan_rgb>>,.35); animation: slideIn .6s both;
  background: linear-gradient(90deg, rgba(<<violet_rgb>>,.22), rgba(<<cyan_rgb>>,.14));
}
.announce.warn { border-color: rgba(<<amber_rgb>>,.45); background: linear-gradient(90deg, rgba(<<amber_rgb>>,.18), rgba(<<rose_rgb>>,.10)); }
.announce .tag { margin-right: 12px; font-size: .68rem; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; color: <<mint>>; flex: none; }
.announce.warn .tag { color: <<amber>>; }
.admin-warning {
  border-radius: 12px; padding: 12px 16px; margin: 0 0 14px 0; font-size: .92rem; color: <<text>>;
  border: 1px solid rgba(<<amber_rgb>>,.45); background: rgba(<<amber_rgb>>,.08); animation: ringPulse 2.4s ease-out infinite;
}

.section-title { font-size: 1.05rem; font-weight: 700; color: <<text>>; margin: 8px 0 2px 0; display: flex; align-items: center; gap: 9px; }
.section-title:before { content: ""; width: 4px; height: 16px; border-radius: 3px; background: linear-gradient(180deg, <<violet>>, <<cyan>>); }
.section-sub { color: <<muted>>; font-size: .88rem; margin-bottom: 10px; }
.side-title { font-size: .72rem; font-weight: 700; letter-spacing: .1em; text-transform: uppercase; color: <<muted>>; margin: 10px 0 6px 0; }

/* ---------- login screen ---------- */
.auth-head { text-align: center; margin: 3vh 0 18px 0; animation: fadeUp .7s both; }
.auth-head svg { animation: floaty 5s ease-in-out infinite; filter: drop-shadow(0 10px 24px rgba(<<violet_rgb>>,.5)); }
.auth-title {
  font-size: 1.9rem; font-weight: 700; letter-spacing: -.02em; margin-top: 12px; line-height: 1.2;
  background: linear-gradient(90deg, <<text>>, <<cyan>> 55%, <<mint>>); -webkit-background-clip: text; -webkit-text-fill-color: transparent;
}
.auth-sub { color: <<muted>>; font-size: .95rem; margin-top: 6px; }
.auth-foot { text-align: center; color: <<muted>>; font-size: .78rem; margin-top: 16px; animation: fadeUp 1s both; }
.meter { height: 6px; border-radius: 99px; background: rgba(<<muted_rgb>>,.18); overflow: hidden; margin: 2px 0 4px 0; }
.meter span { display: block; height: 100%; border-radius: 99px; transition: width .4s ease; animation: grow .5s ease; }
.meter .s0 { background: rgba(<<muted_rgb>>,.4); } .meter .s1 { background: <<rose>>; } .meter .s2 { background: <<amber>>; }
.meter .s3 { background: <<cyan>>; } .meter .s4 { background: <<mint>>; box-shadow: 0 0 12px rgba(<<mint_rgb>>,.7); }
.meter-label { font-size: .78rem; color: <<muted>>; margin-bottom: 6px; }

/* ---------- Streamlit widgets ---------- */
[data-testid="stForm"] {
  background: rgba(<<surface_rgb>>,.72); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px);
  border: 1px solid rgba(<<muted_rgb>>,.22); border-radius: 16px; padding: 20px 22px 14px 22px;
  box-shadow: 0 14px 40px rgba(<<shadow_rgb>>,.14); animation: fadeUp .6s both;
}
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within { box-shadow: 0 0 0 2px rgba(<<violet_rgb>>,.6); border-radius: 8px; }
[data-baseweb="input"], [data-baseweb="textarea"] { transition: box-shadow .2s ease; }

.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {
  border-radius: 10px; font-weight: 600; transition: transform .15s ease, box-shadow .25s ease, border-color .25s ease, filter .2s ease;
}
.stButton > button:hover { transform: translateY(-1px); border-color: rgba(<<cyan_rgb>>,.6); box-shadow: 0 8px 22px rgba(<<cyan_rgb>>,.18); }
.stButton > button:active { transform: translateY(0); }
button[kind="primary"], [data-testid="stBaseButton-primary"],
[data-testid="stFormSubmitButton"] > button, .stDownloadButton > button, [data-testid="stDownloadButton"] button {
  background: linear-gradient(90deg, <<violet>>, <<cyan>>); background-size: 160% 100%; color: #FFFFFF; border: 0;
}
[data-testid="stFormSubmitButton"] > button { width: 100%; padding: .55rem 1rem; }
[data-testid="stFormSubmitButton"] > button:hover, .stDownloadButton > button:hover, [data-testid="stDownloadButton"] button:hover {
  filter: brightness(1.12); background-position: 100% 0; color: #FFFFFF; transform: translateY(-1px);
  box-shadow: 0 10px 26px rgba(<<violet_rgb>>,.4);
}

.stTabs [data-baseweb="tab-list"] { gap: 6px; border-bottom: 1px solid rgba(<<muted_rgb>>,.22); }
.stTabs [data-baseweb="tab"] { font-weight: 600; padding: 10px 16px; color: <<muted>>; transition: color .2s ease; }
.stTabs [data-baseweb="tab"]:hover { color: <<text>>; }
.stTabs [aria-selected="true"] { color: <<text>>; }
.stTabs [data-baseweb="tab-highlight"] { background: linear-gradient(90deg, <<violet>>, <<cyan>>); height: 3px; }

[data-testid="stExpander"] { background: rgba(<<surface_rgb>>,.6); border: 1px solid rgba(<<muted_rgb>>,.22) !important; border-radius: 12px; }
[data-testid="stImage"] img { border-radius: 14px; border: 1px solid rgba(<<muted_rgb>>,.22); animation: fadeUp .8s both; }
[data-testid="stDataFrame"] { border: 1px solid rgba(<<muted_rgb>>,.22); border-radius: 12px; overflow: hidden; animation: fadeUp .7s both; }
[data-testid="stToast"], div[data-testid="stToastContainer"] > div {
  background: rgba(<<surface_rgb>>,.94) !important; border: 1px solid rgba(<<cyan_rgb>>,.35) !important; border-radius: 12px !important;
  box-shadow: 0 14px 40px rgba(<<shadow_rgb>>,.18) !important; color: <<text>> !important;
}

@media (max-width: 760px) { .hello { display: none; } .hero { padding: 22px 20px; } }

@media (prefers-reduced-motion: reduce) {
  *, *:before, *:after { animation: none !important; transition: none !important; }
}
</style>"""


def css() -> str:
    """The page's CSS, with the palette filled in."""
    return re.sub(r"<<(\w+)>>", lambda m: _TOKENS[m.group(1)], _CSS)
