"""
Paper trading bot. Run once per day after the US market closes.
  pip install yfinance pandas
  python paper_bot.py            # normal daily run
  python paper_bot.py --status   # print account summary

Phase 1 (trading days 1-30): collects daily data, scores every ticker on the watchlist (edit WATCHLIST below to add more), logs what it saw. No trades.
Phase 2 (trading days 31-60): paper trades a $20,000 account using the same rules.
Each run also saves Yahoo Finance headlines, tags them, and measures how stocks moved after them.
Everything is saved in ./bot_data. After each run it writes tracker_import.json,
which you can load into the Trading bot lab page (Journal tab > Import bot log).

This is a simple rules-based bot for learning. It is NOT financial advice and a
good paper result does not mean it would make money with real money.
"""
import json, sys, math, re, datetime as dt
from pathlib import Path

ORIGINAL_12 = ["SPY","QQQ","NVDA","AAPL","MSFT","GOOGL","AMZN","META","AVGO","TSLA","ORCL","NFLX"]
# Watchlist grouped by area of the economy. The bot never holds more than MAX_PER_BUCKET positions from one bucket.
UNIVERSE = {
    "Indexes":      ["SPY","QQQ","DIA","IWM"],
    "Technology":   ["NVDA","AAPL","MSFT","GOOGL","AMZN","META","AVGO","TSLA","ORCL","NFLX","AMD","TSM","QCOM","MU","INTC",
                     "CRM","ADBE","PLTR","IBM","CSCO","UBER","XLK","SMH"],
    "Financials":   ["JPM","V","MA","BAC","GS","BRK-B","XLF"],
    "Healthcare":   ["LLY","UNH","JNJ","PFE","MRK","ABBV","TMO","XLV"],
    "Consumer":     ["WMT","COST","HD","MCD","NKE","SBUX","TGT","LOW","TJX","ROST","CMG","XLY"],
    "Beauty & consumer brands": ["ELF","ULTA","EL","LULU","CELH","MNST","ONON","DECK","CROX","ANF"],
    "Staples":      ["KO","PG","PEP","XLP"],
    "Energy":       ["XOM","CVX","COP","XLE"],
    "Industrials":  ["CAT","BA","GE","HON","UPS","XLI"],
    "Utilities & real estate": ["NEE","DUK","XLU","PLD","AMT","XLRE"],
    "Materials":    ["LIN","FCX","NEM"],
    "Communication":["DIS","T","VZ"],
    "Bonds, gold, international": ["TLT","AGG","GLD","EFA","EEM"],
}
_seen = set(ORIGINAL_12)
WATCHLIST = ORIGINAL_12 + [t for ts in UNIVERSE.values() for t in ts if not (t in _seen or _seen.add(t))]
BUCKET_OF = {t: b for b, ts in UNIVERSE.items() for t in ts}

# Extra stocks from watchlist.txt (one per line, optional area after a comma, e.g.  PINS, Technology).
# Edit that file on GitHub to add stocks. No code changes needed. Lines starting with # are ignored.
def load_extra():
    f = Path(__file__).with_name("watchlist.txt")
    if not f.exists(): return
    areas = {k.lower(): k for k in UNIVERSE}
    for line in f.read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line: continue
        parts = [p.strip() for p in line.split(",")]
        t = parts[0].upper().replace(" ", "")
        if not t or t in BUCKET_OF: continue
        area = areas.get(parts[1].lower(), parts[1]) if len(parts) > 1 and parts[1] else "Added by me"
        WATCHLIST.append(t); BUCKET_OF[t] = area
load_extra()
MAX_PER_BUCKET = 2
MARKET_TICKER = "SPY"
START_BALANCE = 20000.0
DATA_DAYS, TRADE_DAYS = 30, 30
RISK_PER_TRADE = 0.01      # risk 1% of account per trade
MAX_POSITION_PCT = 0.25    # no single position above 25% of account
MAX_OPEN = 6
MAX_NEW_PER_DAY = 2        # Risk Manager: at most this many new trades opened per day
DAILY_LOSS_LIMIT = 0.03    # Risk Manager: no new trades if the account is down more than 3% since the last run
MIN_REWARD_RISK = 1.0      # Risk Manager: reject trades whose target is closer than this multiple of the risk
MAX_GAP_UP = 0.03          # Entry Timer: skip a setup if the next open is more than 3% above the signal close (chasing)
EARNINGS_BLOCK_DAYS = 7    # Earnings check: no new trade if the company reports within this many days
ATR_STOP_MULT, REWARD_RISK = 2.0, 1.5
MAX_HOLD_DAYS = 15

# Days are counted as TRADING days: weekdays that are not US market holidays.
MARKET_HOLIDAYS = {"2026-12-25","2027-01-01","2027-01-18","2027-02-15","2027-03-26"}
def trading_day(start, end):
    d, n = start, 0
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in MARKET_HOLIDAYS: n += 1
        d += dt.timedelta(days=1)
    return n

DIR = Path("bot_data"); DIR.mkdir(exist_ok=True)
STATE_FILE, LOG_FILE, OUT_FILE = DIR/"state.json", DIR/"data_log.csv", Path("tracker_import.json")
NEWS_FILE, STATS_FILE = DIR/"news.json", DIR/"news_stats.json"
EARN_FILE, SCAN_FILE = DIR/"earnings.json", Path("scanner.json")
MIN_N = 10   # a news category needs at least this many measured reactions before the bot lets it influence a decision

CATS = [("earnings", ["earnings","revenue","profit","quarter","guidance","eps","forecast","outlook"]),
        ("analyst", ["upgrade","downgrade","price target","analyst","rating","initiates"]),
        ("legal/regulatory", ["lawsuit","sues","sued","antitrust","probe","investigation","regulator","fine","ban","tariff","sec","doj","ftc","export"]),
        ("deal", ["acquire","acquisition","merger","buyout","stake","deal"]),
        ("product/AI", ["launch","unveil","ai","chip","model","product","partnership","contract","announces"]),
        ("macro/market", ["fed","inflation","rates","gdp","recession","tariffs","treasury","oil prices"])]
POS = {"rise","rises","higher","tops","outperform","outperforms","buy","bullish","soars","rallies","beat","beats","surge","surges","soar","soars","jump","jumps","record","rally","gain","gains","upgrade","raises","strong","wins","growth","boost"}
NEG = {"lower","slumps","sinks","bearish","sell","crash","layoffs","miss","misses","plunge","plunges","fall","falls","drop","drops","slump","cut","cuts","downgrade","lawsuit","probe","fine","ban","weak","warns","warn","decline","fear","tumble","tumbles","slide","slides"}
BLOCK_CATS = {"legal/regulatory", "earnings"}   # negative news in these categories blocks a new entry

# ---------- data ----------
def fetch(ticker):
    """Returns a DataFrame of daily bars: Open High Low Close Volume (index = date)."""
    import yfinance as yf
    df = yf.download(ticker, period="1y", interval="1d", auto_adjust=True, progress=False)
    if hasattr(df.columns, "levels"):          # newer yfinance returns multi-index columns
        df.columns = df.columns.get_level_values(0)
    return df.dropna()

def indicators(df):
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    df = df.copy()
    df["sma20"], df["sma50"] = c.rolling(20).mean(), c.rolling(50).mean()
    d = c.diff(); up = d.clip(lower=0).rolling(14).mean(); dn = (-d.clip(upper=0)).rolling(14).mean()
    df["rsi"] = 100 - 100 / (1 + up / dn)
    tr = (h - l).combine((h - c.shift()).abs(), max).combine((l - c.shift()).abs(), max)
    df["atr"] = tr.rolling(14).mean()
    df["hi20"] = h.shift(1).rolling(20).max()
    df["vol20"] = v.rolling(20).mean()
    return df

# ---------- the rules (what the bot "looks at") ----------
def evaluate(df, market_ok):
    r = df.iloc[-1]
    checks = {
        "Trend direction":        bool(r["Close"] > r["sma50"] and r["sma20"] > r["sma50"]),
        "Breakout":               bool(r["Close"] > r["hi20"]),
        "Volume spike":           bool(r["Volume"] > 1.2 * r["vol20"]),
        "RSI":                    bool(50 <= r["rsi"] <= 75),
        "Market (S&P) direction": bool(market_ok),
    }
    return checks, r

def is_signal(checks):
    # must have: uptrend, a breakout, and a healthy market. Plus at least one of: volume spike, RSI in range.
    core = checks["Trend direction"] and checks["Breakout"] and checks["Market (S&P) direction"]
    return core and (checks["Volume spike"] or checks["RSI"])

# ---------- news: collect, tag, measure ----------
def tag(headline):
    """Crude keyword tagger. Transparent on purpose: you can read exactly why a headline got its label."""
    words = set(re.findall(r"[a-z&/']+", headline.lower()))
    cat = next((c for c, keys in CATS if any(k in words or (" " in k and k in headline.lower()) for k in keys)), "other")
    pos, neg = len(words & POS), len(words & NEG)
    low_text = headline.lower()
    pos += len(re.findall(r"\b(?:up|gains?|jumps?|climbs?)\s+\d", low_text)) + len(re.findall(r"\b(?:up|rises?)\s+(?:\d|in a|for|over|7|\w+ days)", low_text))
    neg += len(re.findall(r"\b(?:down|falls?|drops?|slides?)\s+\d", low_text))
    tone = "positive" if pos > neg else "negative" if neg > pos else "neutral"
    return cat, tone

def fetch_news(ticker):
    """Latest headlines from Yahoo Finance via yfinance. Returns [{headline, source, published(YYYY-MM-DD)}].
    Note: Yahoo only returns the most recent handful, so history builds up only from the days the bot runs."""
    import yfinance as yf
    out = []
    for it in (yf.Ticker(ticker).news or []):
        c = it.get("content", it)
        title = c.get("title"); 
        src = (c.get("provider") or {}).get("displayName") or c.get("publisher") or ""
        pub = c.get("pubDate") or it.get("providerPublishTime")
        if isinstance(pub, (int, float)): pub = dt.datetime.utcfromtimestamp(pub).strftime("%Y-%m-%d")
        url = ((c.get("canonicalUrl") or {}).get("url") or (c.get("clickThroughUrl") or {}).get("url") or it.get("link") or "")
        if title and pub: out.append({"headline": title, "source": src, "published": str(pub)[:10], "url": url})
    return out

def load_news(): return json.loads(NEWS_FILE.read_text()) if NEWS_FILE.exists() else []

def collect_news(news, tickers, today):
    index = {(n["ticker"], n["headline"]): n for n in news}; added = 0
    for t in tickers:
        try: items = fetch_news(t)
        except Exception as e: print(f"news skip {t}: {e}"); continue
        for it in items:
            old = index.get((t, it["headline"]))
            if old is not None:
                if not old.get("url") and it.get("url"): old["url"] = it["url"]   # add the article link to headlines saved earlier
                continue
            cat, tone = tag(it["headline"])
            n = {"ticker": t, **it, "category": cat, "tone": tone, "seen_on": today}
            news.append(n); index[(t, it["headline"])] = n; added += 1
    NEWS_FILE.write_text(json.dumps(news, indent=1)); return added

def compute_impact(frames, news):
    """Event study: for each headline, how did the stock move versus SPY over the 2 trading days starting
    on the first trading day on/after publication? Averages by category and tone. Correlation, not proof of cause."""
    import pandas as pd
    spy = frames[MARKET_TICKER]["Close"]; rows = []
    for n in news:
        f = frames.get(n["ticker"])
        if f is None or n["ticker"] == MARKET_TICKER: continue
        i = f.index.searchsorted(pd.Timestamp(n["published"]))
        if i < 1 or i + 1 >= len(f): continue                      # not enough bars after the news yet
        d0, d1 = f.index[i-1], f.index[i+1]
        if d0 not in spy.index or d1 not in spy.index: continue
        r = float(f["Close"].iloc[i+1] / f["Close"].iloc[i-1] - 1) - float(spy[d1] / spy[d0] - 1)
        rows.append((n["category"], n["tone"], r))
    def agg(key):
        out = {}
        for k in {r[key] for r in rows}:
            v = [r[2] for r in rows if r[key] == k]
            out[k] = {"n": len(v), "avg_abnormal_pct": round(100 * sum(v) / len(v), 2),
                      "pct_up": round(100 * sum(x > 0 for x in v) / len(v)), "enough_data": len(v) >= MIN_N}
        return out
    stats = {"headlines": len(news), "measured": len(rows), "min_n": MIN_N, "by_category": agg(0), "by_tone": agg(1)}
    STATS_FILE.write_text(json.dumps(stats, indent=1)); return stats

def recent_news(news, ticker, bar_date, days=2):
    cutoff = (dt.date.fromisoformat(bar_date) - dt.timedelta(days=days)).isoformat()
    return [n for n in news if n["ticker"] == ticker and n["published"] >= cutoff]

def news_gate(news, stats, ticker, bar_date):
    """Returns (blocked, reason, context). Two rules:
    1) Hard rule: negative legal/regulatory or earnings news in the last 2 days blocks a new entry.
    2) Learned rule: if a category has >= MIN_N measured reactions and averages worse than -1% vs SPY, negative news in it blocks too.
    Until there is enough data, only rule 1 applies."""
    recent = recent_news(news, ticker, bar_date)
    ctx = [f"[{n['category']}/{n['tone']}] {n['headline']} ({n['source']}, {n['published']})" for n in recent[:3]]
    for n in recent:
        if n["tone"] != "negative": continue
        if n["category"] in BLOCK_CATS: return True, f"negative {n['category']} news: {n['headline']}", ctx
        st = stats.get("by_category", {}).get(n["category"])
        if st and st["enough_data"] and st["avg_abnormal_pct"] < -1.0:
            return True, f"learned rule: {n['category']} news has averaged {st['avg_abnormal_pct']}% vs SPY (n={st['n']})", ctx
    return False, "", ctx

def news_during(news, ticker, start, end):
    return [n for n in news if n["ticker"] == ticker and start <= n["published"] <= end]

# ---------- earnings awareness (Earnings Analyst, simplified) ----------
def next_earnings(ticker, today):
    """Next earnings date (YYYY-MM-DD) from Yahoo Finance, cached for 3 days. None if unknown or a fund."""
    cache = json.loads(EARN_FILE.read_text()) if EARN_FILE.exists() else {}
    rec = cache.get(ticker)
    cutoff = (dt.date.fromisoformat(today) - dt.timedelta(days=3)).isoformat()
    if rec and rec["checked"] >= cutoff: return rec["next"]
    nxt = None
    try:
        import yfinance as yf
        cal = yf.Ticker(ticker).calendar
        dates = (cal.get("Earnings Date") or []) if isinstance(cal, dict) else list(cal.loc["Earnings Date"])
        future = sorted(str(d)[:10] for d in dates if str(d)[:10] >= today)
        nxt = future[0] if future else None
    except Exception: nxt = None
    cache[ticker] = {"next": nxt, "checked": today}; EARN_FILE.write_text(json.dumps(cache, indent=1))
    return nxt

def earnings_soon(ticker, today):
    n = next_earnings(ticker, today)
    if n and 0 <= (dt.date.fromisoformat(n) - dt.date.fromisoformat(today)).days <= EARNINGS_BLOCK_DAYS: return n
    return None

# ---------- risk manager: every new trade must PASS ----------
def risk_check(s, p, entry, stop, qty, eq, new_today):
    bucket = BUCKET_OF.get(p["ticker"], "Other")
    if s["cash"] < entry: return False, "not enough cash left"
    if qty < 1: return False, "position would be under 1 share with the 1% risk rule"
    if len(s["open"]) >= MAX_OPEN: return False, f"already holding {MAX_OPEN} positions"
    if sum(BUCKET_OF.get(o["ticker"], "Other") == bucket for o in s["open"]) >= MAX_PER_BUCKET:
        return False, f"already holding {MAX_PER_BUCKET} positions in {bucket}"
    if new_today >= MAX_NEW_PER_DAY: return False, f"already opened {MAX_NEW_PER_DAY} trades today"
    last = s.get("last_equity")
    if last and eq / last - 1 < -DAILY_LOSS_LIMIT:
        return False, f"account is down {abs(eq / last - 1) * 100:.1f}% since the last run (limit {DAILY_LOSS_LIMIT * 100:.0f}%)"
    risk = qty * (entry - stop); risk_pct = risk / eq * 100
    if risk_pct > RISK_PER_TRADE * 100 * 1.05: return False, f"risk of {risk_pct:.2f}% is over the {RISK_PER_TRADE * 100:.0f}% limit"
    if REWARD_RISK < MIN_REWARD_RISK: return False, "reward to risk is too low"
    return True, (f"PASS: risks {risk_pct:.2f}% (${risk:,.0f}), reward-to-risk {REWARD_RISK}:1, position {qty * entry / eq * 100:.0f}% "
                  f"of account, slot {len(s['open']) + 1} of {MAX_OPEN}, new trade {new_today + 1} of {MAX_NEW_PER_DAY} today")

# ---------- chart scanner: extra setups (logged for research, not traded) ----------
def extra_setups(f):
    r, r0 = f.iloc[-1], f.iloc[-2]
    out = []
    if r["Close"] > r["sma50"] and r["sma20"] > r["sma50"] and 40 <= r["rsi"] <= 50 and r["Close"] < r["sma20"]: out.append("pullback")
    if r0["rsi"] < 35 and r["Close"] > r0["Close"]: out.append("oversold_bounce")
    return out

# ---------- state ----------
def load_state():
    if STATE_FILE.exists(): return json.loads(STATE_FILE.read_text())
    return {"start": str(dt.date.today()), "cash": START_BALANCE, "pending": [], "open": [],
            "closed": [], "notes": [], "last_bar": None, "next_id": 1}

def save_state(s): STATE_FILE.write_text(json.dumps(s, indent=1))

def equity(s, prices):
    return s["cash"] + sum(p["qty"] * prices.get(p["ticker"], p["entry"]) for p in s["open"])

# ---------- journal text (rule-based, uses only the trade's own facts) ----------
def review(t, news_text=""):
    days = t["days_held"]; why = t["exit_reason"]
    if t["pnl"] > 0:
        steps = [f"1. Setup: {', '.join(t['signals'])} agreed on {t['signal_date']}.",
                 f"2. Entry: bought {t['qty']} shares at ${t['entry']:.2f} the next open, with a stop at ${t['stop']:.2f} before entering.",
                 f"3. Risk: size was set so a stop-out would cost about {RISK_PER_TRADE*100:.0f}% of the account.",
                 f"4. Exit: {why} after {days} day(s) at ${t['exit']:.2f} for {t['pnl']:+.2f}.",
                 f"5. News during the trade: {news_text}",
                 "6. Next: check whether this setup keeps working across more trades before trusting it."]
        return {"status": "done", "steps": "\n".join(steps)}
    happened = f"{t['ticker']} was filled at ${t['entry']:.2f} on {t['fill_date']} and closed by {why} at ${t['exit']:.2f} on {t['date']} after {days} day(s), a loss of {abs(t['pnl']):.2f}. News during the trade: {news_text}"
    errors = ["1. A breakout can fail right after entry; the bot only checked the daily close, not intraday strength.",
              "2. The market filter only uses SPY above its 50-day average, which can be late to turn.",
              "3. The stop is volatility based, so a normal swing can still hit it."]
    if why == "time limit": errors[0] = "1. The move did not follow through, so the bot held a stalled trade until the time limit."
    avoid = ["1. Log whether the loss was a normal stop-out or a rule that needs fixing; do not change rules after one loss.",
             "2. After 20+ trades, compare win rate of trades with and without a volume spike before tightening the rules.",
             "3. Consider skipping entries when the stock is already far above its 20-day average.",
             "4. If the news above looks related, check whether it was out before the entry. A headline near the move may be coincidence, so confirm over many trades."]
    return {"status": "done", "happened": happened, "errors": "\n".join(errors), "avoid": "\n".join(avoid)}

def add_tickers(s, frames, new, bar_date):
    """Watchlist grew after today's run: log today's data and news for the new tickers only. No trades are touched."""
    m = frames[MARKET_TICKER].iloc[-1]; market_ok = bool(m["Close"] > m["sma50"])
    with LOG_FILE.open("a") as lf:
        for t in new:
            f = frames[t].dropna()
            if f.empty: continue
            checks, r = evaluate(f, market_ok)
            lf.write(f"{bar_date},{t},{r['Close']:.2f},{r['sma20']:.2f},{r['sma50']:.2f},{r['rsi']:.1f},{r['atr']:.2f},"
                     + ",".join(str(int(v)) for v in checks.values()) + f",{int(is_signal(checks))}\n")
    news = load_news(); added = collect_news(news, new, bar_date)
    s["tickers"] = list(frames)
    s["notes"].append({"date": bar_date, "text": f"Added {len(new)} tickers to the watchlist ({', '.join(new)}); logged today's data and {added} headlines for them. They are tracked from today, not earlier."})
    save_state(s); export(s, {})
    print(f"{bar_date} | added {len(new)} new tickers to today's log")

# ---------- daily run ----------
def run():
    s = load_state()

    frames = {}
    for t in WATCHLIST:
        try: frames[t] = indicators(fetch(t))
        except Exception as e: print(f"skip {t}: {e}")
    if MARKET_TICKER not in frames: sys.exit("Could not load market data. Check your internet connection.")

    bar_date = str(frames[MARKET_TICKER].index[-1].date())
    start = dt.date.fromisoformat(s["start"]); day = trading_day(start, dt.date.fromisoformat(bar_date))
    phase = "collect" if day <= DATA_DAYS else "trade" if day <= DATA_DAYS + TRADE_DAYS else "done"
    if s["last_bar"] == bar_date:
        known = s.get("tickers", ORIGINAL_12)
        new = [t for t in frames if t not in known]
        if not new: print(f"Already processed {bar_date}."); return export(s, {})
        return add_tickers(s, frames, new, bar_date)
    prices = {t: float(f["Close"].iloc[-1]) for t, f in frames.items()}
    m = frames[MARKET_TICKER].iloc[-1]; market_ok = bool(m["Close"] > m["sma50"])
    news = load_news(); added = collect_news(news, frames.keys(), bar_date)
    for n in news: n["category"], n["tone"] = tag(n["headline"])   # re-apply the current tagging rules to saved headlines
    NEWS_FILE.write_text(json.dumps(news, indent=1))
    stats = compute_impact(frames, news)

    # 1) fill pending entries at today's open (trade phase only). Entry Timer and Risk Manager must both pass.
    still = []; new_today = 0; blocks = []
    for p in s["pending"]:
        f = frames.get(p["ticker"])
        if f is None: continue
        if bar_date <= p["signal_date"]: still.append(p); continue   # not filled yet
        if phase != "trade": continue
        entry = float(f["Open"].iloc[-1]); stop = entry - ATR_STOP_MULT * p["atr"]
        gap = entry / p["close"] - 1 if p.get("close") else 0.0
        if gap > MAX_GAP_UP:                                          # Entry Timer: setup expired
            s["notes"].append({"date": bar_date, "text": f"Entry Timer: EXPIRED {p['ticker']}. It opened {gap * 100:.1f}% above the signal close (limit {MAX_GAP_UP * 100:.0f}%), so the bot did not chase it."}); continue
        risk_ps = entry - stop
        if risk_ps <= 0: continue
        eq = equity(s, prices)
        qty = math.floor(min(RISK_PER_TRADE * eq / risk_ps, MAX_POSITION_PCT * eq / entry, s["cash"] / entry))
        ok, text = risk_check(s, p, entry, stop, qty, eq, new_today)
        if not ok:
            blocks.append(f"{p['ticker']} ({text})"); continue
        new_today += 1; s["cash"] -= qty * entry
        s["open"].append({**p, "entry": entry, "stop": stop, "target": entry + REWARD_RISK * (entry - stop), "qty": qty,
                          "open_date": bar_date, "days": 0, "risk_check": text,
                          "entry_status": f"TRIGGERED at the open (${entry:.2f}, {gap * 100:+.1f}% vs signal close)"})
    s["pending"] = still
    if blocks:
        s["notes"].append({"date": bar_date, "text": f"Risk Manager blocked {len(blocks)} entr{'y' if len(blocks) == 1 else 'ies'}: " + "; ".join(blocks[:6]) + ("..." if len(blocks) > 6 else "") + "."})

    # 2) manage open positions with today's bar (stop checked first = conservative)
    keep = []
    for p in s["open"]:
        f = frames[p["ticker"]]; hi, lo, cl = float(f["High"].iloc[-1]), float(f["Low"].iloc[-1]), float(f["Close"].iloc[-1])
        if p["open_date"] != bar_date: p["days"] += 1
        exit_px = reason = None
        if lo <= p["stop"]: exit_px, reason = p["stop"], "stop hit"
        elif hi >= p["target"]: exit_px, reason = p["target"], "target hit"
        elif p["days"] >= MAX_HOLD_DAYS: exit_px, reason = cl, "time limit"
        if exit_px is None: keep.append(p); continue
        s["cash"] += p["qty"] * exit_px
        nw = news_during(news, p["ticker"], p["open_date"], bar_date)
        spy_ret = frames[MARKET_TICKER]["Close"]; 
        news_text = ("; ".join(f"[{n['category']}/{n['tone']}] {n['headline']} ({n['published']})" for n in nw[:3])
                     if nw else "no headlines were recorded for this stock while the trade was open.") + \
                    " Possible influence only; this does not prove the news caused the move."
        t = {"id": s["next_id"], "ticker": p["ticker"], "signal_date": p["signal_date"], "fill_date": p["open_date"], "risk_check": p.get("risk_check", ""), "entry_status": p.get("entry_status", ""), "news_context": p.get("news", []), "news_during": [f"{n['headline']} ({n['published']})" for n in nw[:5]], "date": bar_date, "qty": p["qty"],
             "entry": p["entry"], "exit": exit_px, "stop": p["stop"], "target": p["target"], "signals": p["signals"],
             "exit_reason": reason, "days_held": p["days"], "pnl": (exit_px - p["entry"]) * p["qty"]}
        s["next_id"] += 1; t["review"] = review(t, news_text); s["closed"].append(t)
    s["open"] = keep

    # 3) score every ticker; log what the bot saw; queue entries during trade phase
    new_log = not LOG_FILE.exists(); hits = []; setups = {"breakout": [], "pullback": [], "oversold_bounce": []}
    with LOG_FILE.open("a") as lf:
        if new_log: lf.write("date,ticker,close,sma20,sma50,rsi,atr,trend,breakout,volume_spike,rsi_ok,market_ok,signal\n")
        for t, f in frames.items():
            f = f.dropna()
            if f.empty: continue
            checks, r = evaluate(f, market_ok); sig = is_signal(checks)
            lf.write(f"{bar_date},{t},{r['Close']:.2f},{r['sma20']:.2f},{r['sma50']:.2f},{r['rsi']:.1f},{r['atr']:.2f},"
                     + ",".join(str(int(v)) for v in checks.values()) + f",{int(sig)}\n")
            if len(f) > 2 and t != MARKET_TICKER:
                for name in extra_setups(f): setups[name].append(t)
            if sig:
                hits.append(t)
                if t != MARKET_TICKER: setups["breakout"].append(t)
                held = {p["ticker"] for p in s["open"]} | {p["ticker"] for p in s["pending"]}
                if phase == "trade" and t not in held and t != MARKET_TICKER:
                    blocked, reason, ctx = news_gate(news, stats, t, bar_date)
                    if blocked:
                        s["notes"].append({"date": bar_date, "text": f"Skipped {t}: entry rules met but {reason}."}); continue
                    soon = earnings_soon(t, bar_date)
                    if soon:
                        s["notes"].append({"date": bar_date, "text": f"Skipped {t}: entry rules met but it reports earnings on {soon} (within {EARNINGS_BLOCK_DAYS} days)."}); continue
                    sigs = [k for k, v in checks.items() if v]
                    if any(n["tone"] == "positive" for n in recent_news(news, t, bar_date)): sigs.append("News catalyst")
                    s["pending"].append({"ticker": t, "signal_date": bar_date, "atr": float(r["atr"]), "signals": sigs, "news": ctx, "close": float(r["Close"])})
    SCAN_FILE.write_text(json.dumps({"date": bar_date, "setups": setups, "about": {
        "breakout": "Met every entry rule today (the only setup the bot trades).",
        "pullback": "Uptrend that dipped toward its 20-day average with a cooling RSI. Logged for research, not traded.",
        "oversold_bounce": "RSI was below 35 yesterday and the stock closed higher today. Logged for research, not traded."}}, indent=1))
    earn_txt = "; ".join(f"{t} reports {next_earnings(t, bar_date) or 'date not found'}" for t in hits[:8] if t != MARKET_TICKER)
    s["notes"].append({"date": bar_date, "text": f"Day {day} ({phase} phase): scored {len(frames)} tickers; "
                       f"{len(hits)} met entry rules ({', '.join(hits) or 'none'}). Market filter: {'on' if market_ok else 'off'}. "
                       f"News: {added} new headlines saved, {stats['measured']} of {stats['headlines']} measured against price moves."
                       + (f" Earnings check on today's signals: {earn_txt}." if earn_txt else "")})
    s["last_equity"] = equity(s, prices)
    s["last_bar"] = bar_date; s["tickers"] = list(frames); save_state(s); export(s, prices)
    print(f"{bar_date} | day {day} | phase: {phase} | equity ${equity(s, prices):,.2f} | open {len(s['open'])} | closed {len(s['closed'])}")

# ---------- export for the tracker page ----------
def export(s, prices):
    trades = []
    for t in s["closed"]:
        trades.append({"id": t["id"], "date": t["date"], "ticker": t["ticker"], "side": "Long", "qty": t["qty"],
            "in": round(t["entry"], 2), "out": round(t["exit"], 2), "stop": round(t["stop"], 2), "target": round(t["target"], 2),
            "conf": "Medium", "signals": t["signals"], "signalDate": t["signal_date"], "fillDate": t["fill_date"],
            "newsContext": t.get("news_context", []), "newsDuring": t.get("news_during", []),
            "riskCheck": t.get("risk_check", ""), "entryStatus": t.get("entry_status", ""),
            "why": f"Rules agreed on {t['signal_date']}: {', '.join(t['signals'])}. Filled {t['fill_date']}, closed {t['date']} ({t['exit_reason']}).", "review": t["review"]})
    stats = json.loads(STATS_FILE.read_text()) if STATS_FILE.exists() else None
    open_pos = [{"ticker": p["ticker"], "qty": p["qty"], "entry": round(p["entry"], 2), "stop": round(p["stop"], 2),
                 "target": round(p["target"], 2), "fillDate": p["open_date"], "signalDate": p["signal_date"],
                 "signals": p["signals"], "news": p.get("news", []), "riskCheck": p.get("risk_check", ""), "entryStatus": p.get("entry_status", ""),
                 "last": round(prices.get(p["ticker"], p["entry"]), 2)} for p in s["open"]]
    pending = [{"ticker": p["ticker"], "signalDate": p["signal_date"], "signals": p["signals"]} for p in s["pending"]]
    OUT_FILE.write_text(json.dumps({"start": s["start"], "trades": trades, "notes": s["notes"][::-1],
                                    "news": load_news()[-300:], "newsStats": stats,
                                    "open": open_pos, "pending": pending, "cash": round(s["cash"], 2)}, indent=1))

if __name__ == "__main__":
    if "--status" in sys.argv:
        s = load_state(); print(f"Start {s['start']} | cash ${s['cash']:,.2f} | open {len(s['open'])} | closed {len(s['closed'])}")
    else:
        run()
        try:                                   # historical test: first day, then every Monday (see backtest.py)
            import backtest; backtest.maybe_run()
        except Exception as e: print(f"backtest skipped: {e}")
