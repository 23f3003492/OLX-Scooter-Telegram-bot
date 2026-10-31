# OLX Scooter → Telegram monitor (2-hour interval)

This is a **direct HTML page monitor**, not an official OLX integration. OLX India terms restrict automated scraping; **obtain OLX permission before running against their service**. Code makes a single page request, honors 401/403/429 stops, and does not attempt to bypass CAPTCHA, rate limits, authentication or access controls. It may fail if OLX changes page markup or blocks GitHub-hosted IPs. No guaranteed alerts.

## What it does
- URL: Gafoor Nagar scooters, sorts by newest first (`sorting=desc-date`), not cheapest-first.
- Scans once every **two hours** (GitHub Actions schedules can be delayed).
- Sends Telegram alerts for **newly observed listing IDs** priced at **₹30,000 or less**, all models.
- First successful run establishes baseline, avoiding a flood of old listings.
- State is stored in `seen.json` and committed by Actions for future runs.
- Does not scrape other pages, follow pagination or guarantee all matching ads. One page / 2h reduces load but could miss listings.

## Set up Telegram
1. In Telegram, open **@BotFather** and send `/newbot`.
2. Copy the bot token. Send `/start` to your newly created bot.
3. Visit `https://api.telegram.org/botYOUR_TOKEN/getUpdates` in your browser and copy `message.chat.id`.
4. Never commit tokens to Git.

## Deploy with GitHub Actions
1. Create a **private GitHub repository** and upload this project's files, including `.github/workflows/monitor.yml`.
2. Repository → **Settings → Secrets and variables → Actions** → add repository secrets:
   - `TELEGRAM_BOT_TOKEN`: bot token
   - `TELEGRAM_CHAT_ID`: your private chat ID
3. Settings → Actions → General → **Workflow permissions** → enable **Read and write permissions** for `GITHUB_TOKEN` (if available under repository policy).
4. Actions → **Monitor scooters** → **Run workflow**. First run stores baseline, no old alerts. Scheduled runs follow at 00:17, 02:17, 04:17 UTC, etc.; schedule reliability is best-effort.
5. Check each Action run's log. If it says `No listing cards` or `403/429`, monitor is not working. Do not attempt to bypass OLX restrictions.

## Local test
```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
DRY_RUN=true python bot.py
```
`DRY_RUN=true` prints messages and does **not** write state. For first real scan, set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.

## Known limitations
- Page HTML/card layout unverified from a live Python session. OLX may deliver dynamic or blocked pages; parser will need adjustment to authorized markup if it changes.
- A URL returning HTTP 200 may still render a challenge, in which case the parser detects zero valid listing cards and exits without overwriting state.
- OLX might use a different value for date sorting; confirm in a normal browser.
- GitHub-hosted runners are not guaranteed fixed IP addresses or precise cron execution.
- Some cards may not display a price; such cards are skipped, not guessed.
- GitHub Actions has usage quotas, and scheduled workflows may be disabled in inactive public repositories.
- The first successful scan is a baseline; only later newly seen listings notify.
