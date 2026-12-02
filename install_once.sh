#!/bin/bash
# One-time upgrade from existing market_news_bot_v3. Preserves private files.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OLD="$(dirname "$HERE")/market_news_bot_v3"
if [[ ! -f "$OLD/.env" || ! -f "$OLD/market_news.sqlite3" ]]; then
  echo "Не вижу настроенную версию v3 рядом с EKNewsBot: $OLD"
  echo "Распакуйте EKNewsBot в ту же папку Downloads, где лежит market_news_bot_v3."
  exit 2
fi
if [[ ! -f "$HERE/.env" ]]; then
  cp "$OLD/.env" "$HERE/.env"
  chmod 600 "$HERE/.env"
  echo "✅ Настройки Telegram скопированы."
else
  echo "Существующий .env не заменяю."
fi
if [[ ! -f "$HERE/market_news.sqlite3" ]]; then
  # sqlite backup preserves committed state; no SQL dumps or secrets in logs
  python3 - "$OLD/market_news.sqlite3" "$HERE/market_news.sqlite3" <<'PY'
import sqlite3, sys
source=sqlite3.connect(sys.argv[1]); destination=sqlite3.connect(sys.argv[2]);
try: source.backup(destination)
finally: source.close(); destination.close()
PY
  chmod 600 "$HERE/market_news.sqlite3"
  echo "✅ База, прогнозы и привязка Telegram скопированы."
else
  echo "Существующую базу не перезаписываю."
fi
cd "$HERE"
python3 test_news_bot.py
printf '\n✅ Готово. Для запуска:\ncd "%s"\npython3 news_bot.py\n\n' "$HERE"
