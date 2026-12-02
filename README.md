# EK News Bot

Telegram news monitor with Russian-language headlines, Kyiv time and cautious BTC event analysis.

This public repository contains only the application source code. **Never upload** `.env`, Telegram tokens, `market_news.sqlite3`, logs, or personal records.

## One-time source upload

From the already installed `~/Downloads/EKNewsBot` folder, upload ONLY these files to the repository root using **Add file > Upload files**:

- `VERSION`
- `news_bot.py`
- `impact_engine.py`
- `updater.py`
- `test_news_bot.py`
- `package_release.py`
- `install_once.sh`
- `README_RU.md`
- `.env.example` (optional; it contains placeholders, not your actual token)
- `historical_events.csv`
- `source_catalog.csv`

Avoid uploading your whole folder: it has local/private state. After the source files land in `main`, the **Publish EK News Bot release** GitHub Action runs tests and publishes a versioned GitHub Release with `manifest.json` and `ek_news_bot_update.zip` for the bot updater.

In the paired Telegram bot send:

```text
/setrepo yevhenkarpukhin-maker/EKNewsBot
/checkupdate
```

`/update` installs only when a strictly newer release is available; the currently installed version `4.0.0` should report no update once release `v4.0.0` is published. Future source changes require increasing `VERSION` to a higher `X.Y.Z` version.

The updater checks the archive SHA-256 from the same repository and runs offline tests. This is an integrity check, **not an independent authenticity guarantee**. Only trusted maintainers should have write access. The app runs locally on your Mac and must stay running (or be configured as a service).
