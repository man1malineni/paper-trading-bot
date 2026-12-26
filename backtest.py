"""
Historical test of the bot's rules, plus a 10,000-run simulation (the idea of the "Time Machine" in the open-source
day-trader-skill by Jake Schincariol, MIT license, adapted here for daily bars).

  python backtest.py            # run it now
  Runs automatically from paper_bot.py on the first run and then every Monday.

What it does
  1. Replays the SAME entry, stop, target and time-limit rules as paper_bot.py over about 3 years of daily prices
     for every ticker on the watchlist. Each signal is tested on its own (no portfolio limits).
  2. Resamples those historical trade results 10,000 times to show a range of possible 30-day outcomes.
Writes backtest.json, which the tracker page shows in its Backtest tab.

Important: this is a HISTORICAL TEST. It is not live results and not a forecast. It ignores fees and slippage,
uses today's stock list (survivorship bias), and assumes daily-bar fills.
"""
import json, sys, datetime as dt
from pathlib import Path
import numpy as np
import paper_bot as pb

OUT = Path("backtest.json")
YEARS = 3
SIMS, SIM_TRADES, SIM_SEED = 10000, 25, 7
WARMUP = 60

def fetch_history(ticker):
    import yfinance as yf
    df = yf.download(ticker, period=f"{YEARS}y", interval="1d", auto_adjust=True, progress=False)
    if hasattr(df.columns, "levels"): df.columns = df.columns.get_level_values(0)
    return df.dropna()

def signals(df, market_ok):
    """Same rules as pb.evaluate / pb.is_signal, computed for every day at once."""
    c = df["Close"]
    trend = (c > df["sma50"]) & (df["sma20"] > df["sma50"])
    breakout = c > df["hi20"]
    volume = df["Volume"] > 1.2 * df["vol20"]
    rsi_ok = (df["rsi"] >= 50) & (df["rsi"] <= 75)
    return (trend & breakout & market_ok & (volume | rsi_ok)).fillna(False).to_numpy()

def simulate_ticker(ticker, df, market_ok):
    o, h, l, c = (df[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
    atr = df["atr"].to_numpy(float); dates = [str(d.date()) for d in df.index]
    sig = signals(df, market_ok); trades = []; i = WARMUP
    n = len(df)
    while i < n - 1:
        if not sig[i] or np.isnan(atr[i]): i += 1; continue
        e = i + 1; entry = o[e]
        if entry > c[i] * (1 + pb.MAX_GAP_UP): i += 1; continue                                  # Entry Timer: setup expired
        stop = entry - pb.ATR_STOP_MULT * atr[i]
        if not (stop < entry): i += 1; continue
        target = entry + pb.REWARD_RISK * (entry - stop)
        exit_px = reason = None; j = e
        while j < n and j <= e + pb.MAX_HOLD_DAYS:
            if l[j] <= stop:
                exit_px, reason = (min(stop, o[j]) if j > e else stop), "stop"; break      # a gap below the stop fills at the open
            if h[j] >= target: exit_px, reason = target, "target"; break
            if j == e + pb.MAX_HOLD_DAYS: exit_px, reason = c[j], "time"; break
            j += 1
        if exit_px is None: break                                                              # trade still open at the end of the data
        r = (exit_px - entry) / (entry - stop)
        trades.append({"ticker": ticker, "signal": dates[i], "entry_date": dates[e], "exit_date": dates[j],
                       "entry": round(float(entry), 2), "exit": round(float(exit_px), 2), "r": round(float(r), 3), "reason": reason})
        i = j + 1                                                                              # one trade per ticker at a time
    return trades

def summarize(rs):
    rs = np.array(rs, float)
    if len(rs) == 0: return {"n": 0}
    wins, losses = rs[rs > 0], rs[rs <= 0]
    pf = (wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else None
    streak = best = 0
    for x in rs:
        streak = streak + 1 if x <= 0 else 0; best = max(best, streak)
    return {"n": int(len(rs)), "win_rate": round(100 * len(wins) / len(rs), 1),
            "avg_r": round(float(rs.mean()), 3), "avg_win_r": round(float(wins.mean()), 2) if len(wins) else 0,
            "avg_loss_r": round(float(losses.mean()), 2) if len(losses) else 0,
            "profit_factor": round(float(pf), 2) if pf else None, "longest_losing_streak": int(best)}

def monte_carlo(rs):
    rs = np.array(rs, float)
    if len(rs) < 10: return None
    rng = np.random.default_rng(SIM_SEED)
    draws = rng.choice(rs, size=(SIMS, SIM_TRADES), replace=True)
    equity = np.cumprod(1 + pb.RISK_PER_TRADE * draws, axis=1)
    final = (equity[:, -1] - 1) * 100
    peak = np.maximum.accumulate(np.concatenate([np.ones((SIMS, 1)), equity], axis=1), axis=1)
    dd = ((np.concatenate([np.ones((SIMS, 1)), equity], axis=1) / peak - 1) * 100).min(axis=1)
    counts, edges = np.histogram(final, bins=24)
    pct = {f"p{p}": round(float(np.percentile(final, p)), 2) for p in (5, 25, 50, 75, 95)}
    return {"sims": SIMS, "trades_per_sim": SIM_TRADES, "risk_per_trade_pct": pb.RISK_PER_TRADE * 100, "seed": SIM_SEED,
            "percentiles_return_pct": pct, "prob_profit_pct": round(float((final > 0).mean() * 100), 1),
            "prob_drawdown_over_10pct": round(float((dd < -10).mean() * 100), 1),
            "histogram": {"edges": [round(float(x), 2) for x in edges], "counts": [int(x) for x in counts]}}

def run():
    frames = {}
    for t in pb.WATCHLIST:
        try:
            f = pb.indicators(fetch_history(t))
            if len(f) > WARMUP + 20: frames[t] = f
        except Exception as e: print(f"backtest skip {t}: {e}")
    if pb.MARKET_TICKER not in frames: sys.exit("Backtest: could not load market data.")
    spy = frames[pb.MARKET_TICKER]; spy_ok = (spy["Close"] > spy["sma50"])
    trades = []
    for t, f in frames.items():
        if t == pb.MARKET_TICKER: continue
        ok = spy_ok.reindex(f.index).fillna(False).to_numpy(bool)
        trades += simulate_ticker(t, f, ok)
    trades.sort(key=lambda x: x["entry_date"])
    rs = [x["r"] for x in trades]
    half = len(trades) // 2
    buckets = {}
    for x in trades: buckets.setdefault(pb.BUCKET_OF.get(x["ticker"], "Other"), []).append(x["r"])
    result = {"generated": str(dt.date.today()), "years": YEARS, "tickers_tested": len(frames) - 1,
              "first_trade": trades[0]["entry_date"] if trades else None, "last_trade": trades[-1]["exit_date"] if trades else None,
              "overall": summarize(rs), "older_half": summarize(rs[:half]), "newer_half": summarize(rs[half:]),
              "by_bucket": {k: summarize(v) for k, v in sorted(buckets.items(), key=lambda kv: -len(kv[1]))},
              "monte_carlo": monte_carlo(rs), "recent_trades": trades[-15:][::-1],
              "assumptions": [
                  "Same entry, stop, target, 15-day time limit and gap-up skip rule as the live bot, tested on daily prices.",
                  "Each signal is tested on its own. Portfolio limits, the daily loss limit and the earnings check are not part of this test.",
                  "Stop checked before target on the same day. A gap below the stop fills at the open.",
                  "No fees or slippage. Uses today's stock list, so failed companies are missing (survivorship bias).",
                  "The simulation resamples past trade results at random. It is not a forecast."]}
    OUT.write_text(json.dumps(result, indent=1))
    o = result["overall"]
    print(f"Backtest: {o.get('n', 0)} trades, win rate {o.get('win_rate')}%, average {o.get('avg_r')}R. Saved {OUT}.")
    return result

def maybe_run():
    """Called after each daily bot run: run on the first day, then every Monday."""
    if not OUT.exists() or dt.datetime.utcnow().weekday() == 0 or "--force" in sys.argv: run()

if __name__ == "__main__":
    run()
