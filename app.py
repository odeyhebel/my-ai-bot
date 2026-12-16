import hashlib
import os
import re
import time
from datetime import datetime
from io import BytesIO

import pandas as pd
import streamlit as st
from google import genai
from google.genai import types
from PIL import Image

st.set_page_config(page_title="Chart Analyzer Pro", page_icon="📊", layout="centered")
st.title("📊 Chart Analyzer + Log & Risk Control")
st.caption("Falanqayn chart, kaydin natiijo, iyo xadidda khasaaraha.")

LOG_FILE = "trading_signal_log.csv"
COLUMNS = [
    "Date", "Strategy", "Timeframe", "AI_Signal", "My_Signal",
    "Result", "Stake_$", "Profit_$", "Note",
]


# ---------- Log: kaydin & soo celin ----------
def load_log_from_disk():
    if os.path.exists(LOG_FILE):
        try:
            df = pd.read_csv(LOG_FILE)
            if all(c in df.columns for c in COLUMNS):
                return df[COLUMNS].to_dict("records")
        except Exception:
            pass
    return []


def save_log_to_disk():
    try:
        pd.DataFrame(st.session_state.trade_log, columns=COLUMNS).to_csv(LOG_FILE, index=False)
    except Exception:
        pass


if "trade_log" not in st.session_state:
    st.session_state.trade_log = load_log_from_disk()
if "flash" not in st.session_state:
    st.session_state.flash = None

secret_key = ""
try:
    secret_key = st.secrets.get("GEMINI_API_KEY", "")
except Exception:
    secret_key = ""

api_key = (
    secret_key
    or os.getenv("GEMINI_API_KEY")
    or st.text_input("Geli GEMINI_API_KEY", type="password")
)

STRATEGIES = {
    "1. Strict Confluence (Isku-darka Dhammaan - Ugu Adag)": (
        "Kaliya bixi BUY ama SELL haddii Trend/Market Structure, Support/Resistance, iyo Candlestick Price Action "
        "ay dhammaantood isku waafaqsan yihiin. Haddii sawirku aanu chart ahayn, mugdi ku jiro, ama shuruuduhu "
        "aanay is-waafaqsanayn, si cad u dooro WAIT."
    ),
    "2. Trend Continuation (Raacista Jihada)": (
        "Eeg jihada guud (HH/HL ee uptrend ama LH/LL ee downtrend). Raadi pullback yar iyo candle muujinaya "
        "in jihada asalka ah dib u bilaabatay. Haddii aanu setup cad jirin, dooro WAIT."
    ),
    "3. Support & Resistance Reversal (Soo-celinta Heerarka)": (
        "Raadi meelaha qiimuhu hore uga soo noqday (Support ama Resistance). Kaliya bixi signal haddii uu jiro "
        "rejection wick cad ama engulfing candle ka dhacaya heerkaas; haddii kale dooro WAIT."
    ),
    "4. Breakout & Momentum (Dillaaca Xuduudda)": (
        "Eeg in qiimuhu ku jiray meel xiran (range/consolidation) ka dibna uu jabiyay candle xooggan oo leh body weyn. "
        "Ka fogow fakeout-yada leh wicks aad u dhaadheer; haddii aanu caddayn dooro WAIT."
    ),
}

# ---------- Sidebar: khatarta ----------
today_str = datetime.now().strftime("%Y-%m-%d")

with st.sidebar:
    st.header("Maamulka Khatarta")
    balance = st.number_input("Haraaga Akoonka ($)", min_value=1.0, value=50.0, step=5.0)
    risk_pct = st.slider("Khasaaraha ugu badan ee 1 trade (%)", 1, 5, 2)
    daily_loss_limit = st.number_input("Xadka guuldarrooyinka MAANTA", min_value=1, max_value=10, value=3)
    payout_pct = st.number_input("Payout (%)", min_value=50, max_value=100, value=85, step=1)

    max_stake = round(balance * (risk_pct / 100), 2)
    losses_today = sum(
        1 for r in st.session_state.trade_log
        if r["Result"] == "Loss" and str(r["Date"]).startswith(today_str)
    )
    limit_hit = losses_today >= daily_loss_limit
    breakeven = round(100 / (1 + payout_pct / 100) / 100 * 100, 1)  # 100/(1+p)

    st.metric("Max Stake / Trade", f"${max_stake}")
    st.metric("Guuldarrooyinka Maanta", f"{losses_today} / {daily_loss_limit}")
    st.metric("Breakeven Win Rate", f"{breakeven}%")

    if limit_hit:
        st.error("Waxaad gaartay xadka maanta. Jooji ganacsiga, falanqaynta waa la xiray.")

    with st.expander("Soo celi Log-gii hore (CSV)"):
        restore = st.file_uploader("CSV", type=["csv"], key="restore_csv")
        if restore is not None and st.button("Soo celi"):
            try:
                df_r = pd.read_csv(restore)
                if all(c in df_r.columns for c in COLUMNS):
                    st.session_state.trade_log = df_r[COLUMNS].to_dict("records")
                    save_log_to_disk()
                    st.success("Log-gii waa la soo celiyay.")
                    st.rerun()
                else:
                    st.error("CSV-gan ma laha columns-ka saxda ah.")
            except Exception as e:
                st.error(f"Cilad: {e}")

# ---------- Doorashada ----------
col1, col2 = st.columns(2)
with col1:
    selected_strategy = st.selectbox("Dooro Strategy-ga", list(STRATEGIES.keys()))
with col2:
    timeframe_hint = st.selectbox("Timeframe", ["1m", "3m", "5m", "15s / OTC", "Ma cadda"])

uploaded_file = st.file_uploader("Soo geli sawirka chart-ka (PNG, JPG, JPEG)", type=["png", "jpg", "jpeg"])


def parse_signal(text):
    m = re.search(r"SIGNAL:\s*\**\s*(BUY|SELL|WAIT)", text, re.IGNORECASE)
    return m.group(1).upper() if m else "WAIT"


def run_analysis(image, strategy, timeframe):
    client = genai.Client(api_key=api_key)
    buf = BytesIO()
    image.save(buf, format="JPEG", quality=75)
    img_bytes = buf.getvalue()

    prompt = f"""
Waxaad tahay falanqeeye Price Action iyo Market Structure.
Haddii sawirkan aanu ahayn chart suuq maaliyadeed (ama uu mugdi yahay / aan la aqrin karin), dooro WAIT.
Ha bixin boqolleey guul ah oo been abuur ah.

Strategy-ga: {strategy}
Shuruucda: {STRATEGIES[strategy]}
Timeframe: {timeframe}

Khasab: Safka ugu horreeya ee jawaabta waa inuu noqdaa sidan oo kale (hal eray oo keliya):
SIGNAL: BUY
ama SIGNAL: SELL
ama SIGNAL: WAIT

Kadib u qor 3 sadar KELIYA (ha ka badan 3, erayo yar):
**Sababta:** (hal sadar: trend iyo candle-ka ugu dambeeya)
**Qaab-dhismeedka:** (hal sadar: heerarka muhiimka ah, ama sababta WAIT)
**Burinta:** (hal sadar: goorma ayuu signal-kani khaldamayaa?)
"""
    last_err = None
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[
                    types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0),
            )
            return response.text or ""
        except Exception as e:
            last_err = e
            if any(c in str(e) for c in ("503", "UNAVAILABLE", "429")):
                time.sleep(1 * (attempt + 1))
                continue
            raise
    raise last_err


# Falanqayn toos ah marka sawirka la geliyo (sawirka lama soo celiyo)
if uploaded_file is not None:
    raw = uploaded_file.getvalue()
    file_hash = hashlib.md5(raw).hexdigest()

    if limit_hit:
        st.error("Xadka guuldarrooyinka maanta waa la gaaray. Falanqaynta waa la xiray.")
    elif not api_key:
        st.warning("Fadlan geli GEMINI_API_KEY si falanqaynta toos ah u bilaabato.")
    elif st.session_state.get("last_file_hash") != file_hash:
        st.session_state["last_file_hash"] = file_hash
        st.session_state.pop("analysis_error", None)
        st.session_state.pop("last_analysis", None)
        try:
            image = Image.open(BytesIO(raw)).convert("RGB")
            image.thumbnail((896, 896))
            with st.spinner("Waa la falanqaynayaa..."):
                text = run_analysis(image, selected_strategy, timeframe_hint)
            st.session_state["last_analysis"] = text
            st.session_state["last_ai_signal"] = parse_signal(text)
            st.session_state["last_strategy"] = selected_strategy
            st.session_state["last_tf"] = timeframe_hint
        except Exception as e:
            st.session_state["analysis_error"] = str(e)
else:
    st.session_state.pop("last_file_hash", None)

if st.session_state.get("analysis_error"):
    st.error(f"Cilad ayaa dhacday: {st.session_state['analysis_error']}")
    if st.button("Isku day mar kale"):
        st.session_state.pop("last_file_hash", None)
        st.session_state.pop("analysis_error", None)
        st.rerun()

# ---------- Natiijada & kaydinta ----------
if st.session_state.flash:
    st.success(st.session_state.flash)
    st.session_state.flash = None

if "last_analysis" in st.session_state:
    ai_signal = st.session_state["last_ai_signal"]
    st.markdown("### Falanqaynta Ugu Dambeysay")
    if ai_signal == "BUY":
        st.success("🟢 Signal-ka AI: BUY")
    elif ai_signal == "SELL":
        st.error("🔴 Signal-ka AI: SELL")
    else:
        st.warning("🟡 Signal-ka AI: WAIT")
    st.markdown(
        re.sub(r"^\s*SIGNAL:.*\n?", "", st.session_state["last_analysis"], count=1, flags=re.IGNORECASE)
    )

    st.markdown("### Kaydi Natiijada")
    c1, c2 = st.columns(2)
    with c1:
        my_signal = st.selectbox(
            "Signal-kii aad gashay", ["BUY", "SELL", "WAIT"],
            index=["BUY", "SELL", "WAIT"].index(ai_signal),
        )
        stake = st.number_input("Lacagta dhabta ah ee la geliyay ($)", min_value=0.0, value=float(max_stake), step=0.5)
    with c2:
        result = st.selectbox("Natiijada", ["Win", "Loss", "Skipped"])
        note = st.text_input("Qoraal gaaban (ikhtiyaari)", placeholder="tusaale: OTC 1m")

    if stake > max_stake:
        st.warning(f"Lacagtani waxay ka badan tahay xadkaaga (${max_stake}).")

    if st.button("Ku dar Log-ga"):
        if result == "Win":
            profit = round(stake * payout_pct / 100, 2)
        elif result == "Loss":
            profit = round(-stake, 2)
        else:
            profit = 0.0
            stake = 0.0
        st.session_state.trade_log.append({
            "Date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "Strategy": st.session_state.get("last_strategy", selected_strategy),
            "Timeframe": st.session_state.get("last_tf", timeframe_hint),
            "AI_Signal": ai_signal,
            "My_Signal": my_signal,
            "Result": result,
            "Stake_$": stake,
            "Profit_$": profit,
            "Note": note,
        })
        save_log_to_disk()
        for k in ("last_analysis", "last_ai_signal", "last_strategy", "last_tf"):
            st.session_state.pop(k, None)
        st.session_state.flash = "Waa la kaydiyay log-ga."
        st.rerun()

# ---------- Log & Tirakoob ----------
if st.session_state.trade_log:
    st.markdown("### Log-ga & Tirakoobka")
    df = pd.DataFrame(st.session_state.trade_log, columns=COLUMNS)
    st.dataframe(df, use_container_width=True)

    wl = df[df["Result"].isin(["Win", "Loss"])]
    wins = int((wl["Result"] == "Win").sum())
    losses = int((wl["Result"] == "Loss").sum())
    total = wins + losses
    win_rate = round(wins / total * 100, 1) if total else 0.0
    total_profit = round(float(df["Profit_$"].sum()), 2)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Wins", wins)
    m2.metric("Losses", losses)
    m3.metric("Win Rate", f"{win_rate}%")
    m4.metric("Faa'iido/Khasaare", f"${total_profit}")

    if total:
        diff = round(win_rate - breakeven, 1)
        if diff >= 0:
            st.info(f"Win rate-kaagu waa {diff}% ka sarreeya breakeven ({breakeven}%).")
        else:
            st.warning(f"Win rate-kaagu waa {abs(diff)}% ka hooseeya breakeven ({breakeven}%). Habkan hadda wuu khasaarayaa.")

    if total < 100:
        st.caption(f"Digniin: {total} trade oo keliya ayaa la qiimeeyay. Ka hor 100+, natiijadu lama hubo (nasiib ayaa saameyn kara).")

    # Marka aad raacday signal-ka AI
    followed = wl[(wl["My_Signal"] == wl["AI_Signal"]) & (wl["AI_Signal"].isin(["BUY", "SELL"]))]
    if len(followed) > 0:
        fw = round((followed["Result"] == "Win").sum() / len(followed) * 100, 1)
        st.caption(f"Marka aad raacday signal-ka AI: {len(followed)} trade, win rate {fw}%.")

    # Strategy-ga ugu fiican
    if total:
        by_strat = (
            wl.groupby("Strategy")["Result"]
            .agg(Trades="count", WinRate=lambda s: round((s == "Win").mean() * 100, 1))
            .reset_index()
        )
        st.markdown("**Strategy kasta:**")
        st.dataframe(by_strat, use_container_width=True)

    csv_data = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Soo degso Log-ga (CSV)",
        data=csv_data,
        file_name="trading_signal_log.csv",
        mime="text/csv",
    )
