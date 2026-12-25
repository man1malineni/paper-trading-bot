# Paper trading bot

An automated, rules-based bot I'm building to learn how charts and news move stocks. **Paper money only.**

**Live tracker:** https://man1malineni.github.io/paper-trading-bot/

## Plan
- **Trading days 1-30:** collect daily data, score charts, save and label news. No trades.
- **Trading days 31-60 (starts Feb 9, 2027):** paper trade a $20,000 practice account and measure the win rate.

## What it does every weekday after the US market closes
- Downloads daily prices for about 95 stocks and funds across many sectors
- Scores each chart against fixed rules (trend, breakout, volume, RSI, market direction)
- Saves news headlines, labels them, and measures how stocks moved afterward
- In the paper trading phase: opens and closes practice trades with stops, targets, a 1% risk limit and a cap on positions per sector, then writes a review of every win and loss

## Files
- `paper_bot.py`: the bot
- `watchlist.txt`: extra stocks to track (add one per line)
- `bot_data/`: the bot's saved log (prices, news, state)
- `tracker_import.json`: the latest results
- `index.html`: the tracker page
- `.github/workflows/daily-bot.yml`: runs the bot automatically every weekday

## Timeline
- Project started: Dec 20, 2026 (planning and building)
- Bot's first live data log: Dec 24, 2026. The commit history shows every run.

This is a learning project. It is not financial advice, and paper results do not predict real results.
