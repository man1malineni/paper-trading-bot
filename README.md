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
- Scans for three setups (breakout, pullback, oversold bounce) and trades only the breakout; the others are logged for research
- Checks upcoming earnings dates and skips trades right before a company reports
- Entry timer: skips a setup that gaps up more than 3% at the open instead of chasing it
- Risk manager: every trade must pass checks (1% risk per trade, position and sector caps, a limit of 2 new trades a day, a 3% daily loss limit) and the result is recorded
- In the paper trading phase: opens and closes practice trades with stops and targets, then writes a review of every win and loss

## Files
- `paper_bot.py`: the bot
- `backtest.py`: replays the bot's rules over 3 years of past prices and simulates 10,000 outcomes (runs automatically every Monday)
- `watchlist.txt`: extra stocks to track (add one per line)
- `bot_data/`: the bot's saved log (prices, news, state)
- `tracker_import.json`: the latest results
- `index.html`: the tracker page
- `.github/workflows/daily-bot.yml`: runs the bot automatically every weekday

## Timeline
- Project started: Dec 20, 2026 (planning and building)
- Bot's first live data log: Dec 24, 2026. The commit history shows every run.

## Credits
The idea of replaying outcomes before risking money comes from the open-source [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) by Jake Schincariol (MIT license). The risk-check, entry-timer and earnings-check ideas are adapted from the same project. The code here is my own rewrite for daily prices.

This is a learning project. It is not financial advice, and paper results do not predict real results.
