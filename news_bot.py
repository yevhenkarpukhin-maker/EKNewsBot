#!/usr/bin/env python3
"""EK News Bot v4 — Russian/Kyiv market events, careful historical scenarios, updater.

Python 3.9+, standard library only; never places trades. Public RSS can lag.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email.utils
import hashlib
import html
import json
import logging
import os
import re
import secrets
import sqlite3
import sys
import time
import threading
import urllib.parse
import urllib.request
import urllib.error
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import xml.etree.ElementTree as ET
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import impact_engine as impact
macro = impact.macro
import updater

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "market_news.sqlite3"
UTC = dt.timezone.utc
try:
    KYIV = ZoneInfo("Europe/Kyiv")
except ZoneInfoNotFoundError:
    # Older system timezone databases retain the historical spelling.
    KYIV = ZoneInfo("Europe/Kiev")
USER_AGENT = "MarketNewsRadar/5.2.0 (+personal RSS reader; respects robots and usage terms)"
LOG = logging.getLogger("market-news")


def load_env(file=HERE / ".env"):
    if not file.exists():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key, val)


def now_utc():
    return dt.datetime.now(UTC)


def iso(d):
    return d.astimezone(UTC).isoformat(timespec="seconds")


def kyiv_time(value):
    """Convert a UTC-aware/ISO time to Europe/Kyiv, observing seasonal DST."""
    if not value:
        return "время не указано"
    try:
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return stamp.astimezone(KYIV).strftime("%d.%m.%Y %H:%M:%S") + " (Киев)"
    except (ValueError, TypeError):
        return "время не указано"


def feed_lag(published, detected):
    """RSS-stamped publication → bot detection; NOT real publisher/market latency."""
    if not published:
        return "не определить: в RSS нет даты"
    try:
        span = (dt.datetime.fromisoformat(detected) - dt.datetime.fromisoformat(published)).total_seconds()
        if span < -120:
            return "не определить: время ленты позже обнаружения"
        if span < 0:
            span = 0
        secs = int(span)
        if secs >= 86400:
            return f"{secs // 86400} д. {(secs % 86400) // 3600} ч."
        if secs >= 3600:
            return f"{secs // 3600} ч. {(secs % 3600) // 60} мин."
        return f"{secs // 60} мин. {secs % 60} сек."
    except (ValueError, TypeError):
        return "не удалось определить"


def http_get(url, timeout=12):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(2_000_000)


def http_post(url, payload, timeout=18):
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def gnews(query):
    q = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


# source_type: primary (official publisher), archive (repost), publisher, aggregator.
# Google News is an indexing service, not an original breaking-news source.
FEEDS = [
    ("ФРС США", "https://www.federalreserve.gov/feeds/press_all.xml", "primary"),
    ("ФРС США — монетарная политика", "https://www.federalreserve.gov/feeds/press_monetary.xml", "primary"),
    ("BLS — статистика США", "https://www.bls.gov/feed/bls_latest.rss", "primary"),
    ("ЕЦБ", "https://www.ecb.europa.eu/rss/press.html", "primary"),
    ("SEC", "https://www.sec.gov/news/pressreleases.rss", "primary"),
    ("Белый дом", "https://www.whitehouse.gov/news/feed/", "primary"),
    ("Заявления Трампа — сторонний архив", "https://www.trumpstruth.org/feed", "archive"),
    ("EIA — энергетика", "https://www.eia.gov/rss/todayinenergy.xml", "primary"),
    ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "publisher"),
    ("Cointelegraph", "https://cointelegraph.com/rss", "publisher"),
    ("Google News: ставки и инфляция", gnews('"Federal Reserve" OR FOMC OR CPI OR "jobs report" OR PCE OR inflation when:1d'), "aggregator"),
    ("Google News: геополитика", gnews('tariffs OR "trade war" OR "Iran" OR sanctions OR "Hormuz" OR ceasefire when:1d'), "aggregator"),
    ("Google News: крипторегулирование", gnews('"bitcoin reserve" OR "crypto ETF" OR "SEC crypto" OR "Binance hack" OR "stablecoin law" when:1d'), "aggregator"),
    ("Google News: технориск", gnews('"Nvidia" OR "DeepSeek" OR "AI chip export" when:1d'), "aggregator"),
]

# Required terms: a broad source RSS alone never qualifies as a market event.
TOPICS = [
    ("Ставки / ФРС", ["fomc", "federal reserve issues fomc", "fed rate", "fed cuts rates", "fed raises rates", "interest rate decision", "monetary policy decision", "rate hike", "rate cut", "powell", "ecb cuts", "ecb raises", "central bank rate", "policy rate"]),
    ("Инфляция", ["consumer price index", "producer price index", "cpi", "core pce", "pce inflation", "inflation report", "inflation unexpectedly", "inflation rises", "inflation falls"]),
    ("Занятость / экономика", ["employment situation", "nonfarm payroll", "payrolls", "jobs report", "unemployment rate", "jobless claims", "gdp shrinks", "gdp contraction", "recession", "gdp growth"]),
    ("Тарифы / торговля", ["tariff", "trade war", "export restriction", "export control", "rare earth", "trade truce", "trade deal", "trade sanctions", "import levy"]),
    ("Геополитика", ["iran strikes", "strike iran", "israel attacks", "attack on iran", "iran war", "war with iran", "strait of hormuz", "oil blockade", "ceasefire", "military operation", "missile attack", "invasion", "russia sanctions", "us strikes", "venezuela capture", "captures maduro"]),
    ("Крипторынок / регулирование", ["strategic bitcoin reserve", "crypto reserve", "bitcoin reserve", "digital asset stockpile", "bitcoin etf", "spot bitcoin etf", "ethereum etf", "sec approves", "sec rejects", "stablecoin bill", "stablecoin act", "genius act", "crypto regulation", "exchange hack", "binance hack", "crypto exchange hack", "binance exploit", "bitcoin regulation"]),
    ("Нефть / энергоносители", ["oil supply", "crude oil", "opec", "oil production cut", "oil embargo", "shipping blockade", "oil prices surge", "brent spikes"]),
    ("Системный риск / AI", ["deepseek", "nvidia shares plunge", "ai chip export", "semiconductor ban", "tech shares slump", "banking crisis", "bank collapse"]),
]
STRONG = ("fomc statement", "rate hike", "rate cut", "surprise", "unexpected", "tariff", "strikes", "attack", "war ", "ceasefire", "signed", "approved", "banned", "blocks", "pause", "hacked", "hack", "massive", "reserve", "nonfarm payroll", "employment situation", "consumer price index", "cpi", "policy decision", "recession", "oil embargo", "ruling", "deepseek")
WEAK = ("opinion", "what to watch", "explainer", "analysis:", "could", "may ", "might", "forecast", "preview", "ahead of", "expectations", "investors wait", "how to")
STOPWORDS = set("a an the and of in to for from by on as at with says said after over amid his her its new report update major us u s is are it how why this that".split())


def text_only(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", s or ""))).strip()


def child_text(element, names):
    for c in element:
        if c.tag.rsplit("}", 1)[-1].lower() in names:
            if c.text and c.text.strip():
                return "".join(c.itertext()).strip()
    return ""


def parse_date(value):
    if not value:
        return None
    try:
        d = email.utils.parsedate_to_datetime(value)
        if d:
            return iso(d.replace(tzinfo=UTC) if d.tzinfo is None else d)
    except (TypeError, ValueError):
        pass
    try:
        d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return iso(d.replace(tzinfo=UTC) if d.tzinfo is None else d)
    except ValueError:
        return None


def parse_rss(blob):
    root = ET.fromstring(blob)
    out = []
    for e in root.iter():
        if e.tag.rsplit("}", 1)[-1].lower() not in ("item", "entry"):
            continue
        title = text_only(child_text(e, {"title"}))
        desc = text_only(child_text(e, {"description", "summary", "content", "encoded"}))
        link = child_text(e, {"link", "guid", "id"})
        underlying = child_text(e, {"source"})
        for c in e:
            if c.tag.rsplit("}", 1)[-1].lower() == "link" and c.attrib.get("href"):
                link = c.attrib["href"]
                if c.attrib.get("rel", "alternate") == "alternate":
                    break
        published = parse_date(child_text(e, {"pubdate", "published", "updated", "date"}))
        if title and link.startswith(("https://", "http://")):
            out.append(dict(title=title[:450], summary=desc[:800], link=link, published=published, underlying=underlying[:80]))
    return out


def classify(title, summary, source):
    text = (title + " " + summary[:250]).lower()
    matches = [(name, sum(1 for p in pats if p in text)) for name, pats in TOPICS]
    matches.sort(key=lambda x: x[1], reverse=True)
    topic, hits = matches[0]
    if hits == 0:
        return None, 0
    # Editorial/compliance explainers that mention market-moving keywords are
    # not fresh catalysts. Keep in the database as low-priority research only.
    # Match TITLE (not summary): a breaking announcement can discuss these terms.
    editorial = re.search(
        r"\b(?:tariff stacking|managing multiple duties|mitigating import costs|"
        r"compliance checklist|compliance guide|beginner.s guide|a guide to|"
        r"how to|what to know|explainer|webinar|practical guide)\b",
        title, re.I,
    )
    if editorial:
        return topic, 2
    # SEC emits hundreds of irrelevant releases; allow only digital-asset topics.
    if source == "SEC" and topic != "Крипторынок / регулирование":
        return None, 0
    score = 2 + min(hits, 2)
    if any(k in text for k in STRONG):
        score += 1
    if any(k in text for k in WEAK):
        score -= 1
    if topic in ("Ставки / ФРС", "Инфляция", "Занятость / экономика") and (source.startswith("ФРС США") or source in ("BLS — статистика США", "ЕЦБ")):
        score += 1
    # Discussion of an old stolen-asset wallet movement is not a new hack.
    if impact.scenario(title).tag in ('crypto_wallet_transfer', 'commentary'):
        score = min(score, 3)
    return topic, max(1, min(5, score))


def tokens(title):
    return set(w for w in re.findall(r"[a-z0-9]{2,}", title.lower()) if w not in STOPWORDS)


def similarity(a, b):
    aa, bb = tokens(a), tokens(b)
    if len(aa) < 3 or len(bb) < 3:
        return 0.0
    return len(aa & bb) / max(1, len(aa | bb))


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS feed_state (source TEXT PRIMARY KEY, baseline_done INTEGER NOT NULL DEFAULT 0, last_success TEXT, last_error TEXT);
        CREATE TABLE IF NOT EXISTS stories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL, title TEXT NOT NULL,
            source TEXT NOT NULL, source_kind TEXT NOT NULL,
            first_seen TEXT NOT NULL, published TEXT,
            link TEXT NOT NULL, priority INTEGER NOT NULL,
            alerted INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS appearances (
            uid TEXT PRIMARY KEY, story_id INTEGER NOT NULL, source TEXT NOT NULL,
            headline TEXT NOT NULL, published TEXT, detected TEXT NOT NULL, link TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_stories_date ON stories(first_seen);
        CREATE TABLE IF NOT EXISTS headline_translations (
            original TEXT PRIMARY KEY, translated TEXT NOT NULL, provider TEXT NOT NULL,
            created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS translation_usage (
            kyiv_day TEXT PRIMARY KEY, characters INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS btc_reactions (
            story_id INTEGER NOT NULL, minutes INTEGER NOT NULL,
            baseline REAL NOT NULL, price REAL NOT NULL, change_pct REAL NOT NULL,
            candle_open TEXT NOT NULL, PRIMARY KEY(story_id, minutes)
        );
        CREATE TABLE IF NOT EXISTS forecast_snapshots (
            story_id INTEGER PRIMARY KEY,
            created TEXT NOT NULL, event_tag TEXT NOT NULL,
            scenario_direction TEXT NOT NULL,
            observed_direction TEXT NOT NULL,
            analogs INTEGER NOT NULL DEFAULT 0,
            historical_median REAL,
            historical_share REAL,
            text TEXT NOT NULL,
            model_version TEXT NOT NULL
        );
        """)
        impact.history_init_db(conn)
        macro.init_db(conn)
        impact.te_init_db(conn)
        impact.live_macro_init(conn)
        impact.radar_init_db(conn)
        # A v1 SQLite file is retained; add only missing columns.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(feed_state)")}
        if "next_check" not in columns:
            conn.execute("ALTER TABLE feed_state ADD COLUMN next_check TEXT")
        if "retry_streak" not in columns:
            conn.execute("ALTER TABLE feed_state ADD COLUMN retry_streak INTEGER NOT NULL DEFAULT 0")


def get_meta(key, default=None):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_meta(key, value):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, str(value)))


def translate_headline(original):
    """Best-effort RU translation via published MyMemory API; preserves English original.

    Public service: daily quota, speed and quality NOT guaranteed. If unavailable,
    do not suppress the critical original alert. Only alert headlines are sent.
    """
    if not original or not re.search(r"[A-Za-z]", original):
        return original
    if os.getenv("TRANSLATION_MODE", "mymemory").strip().lower() == "off":
        return None
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT translated FROM headline_translations WHERE original=?", (original,)).fetchone()
        if row:
            return row[0]
    if len(original.encode("utf-8")) > 480:
        return None
    today = now_utc().astimezone(KYIV).strftime("%Y-%m-%d")
    with sqlite3.connect(DB_PATH) as conn:
        used = conn.execute("SELECT characters FROM translation_usage WHERE kyiv_day=?", (today,)).fetchone()
        # Keep below the anonymous 5000-char/day MyMemory cap.
        if (used[0] if used else 0) + len(original) > 4000:
            return None
        conn.execute("INSERT INTO translation_usage(kyiv_day,characters) VALUES(?,?) "
                     "ON CONFLICT(kyiv_day) DO UPDATE SET characters=characters+excluded.characters",
                     (today, len(original)))
    url = "https://api.mymemory.translated.net/get?" + urllib.parse.urlencode({
        "q": original,
        "langpair": "en|ru",
        "mt": "1",
    })
    try:
        raw = json.loads(http_get(url, timeout=5).decode("utf-8"))
        translated = text_only(raw.get("responseData", {}).get("translatedText", ""))
        if (int(raw.get("responseStatus", 0)) != 200
                or not translated or translated.lower() == original.lower()
                or "MYMEMORY WARNING" in translated.upper()
                or not re.search(r"[А-Яа-яЁё]", translated)):
            return None
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("INSERT OR REPLACE INTO headline_translations(original,translated,provider,created) VALUES(?,?,?,?)",
                         (original, translated[:400], "MyMemory", iso(now_utc())))
        return translated[:400]
    except Exception as exc:
        LOG.debug("Не удалось перевести заголовок: %s", exc)
        return None


def get_pairing_code():
    f = HERE / ".pairing_code"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    code = str(secrets.randbelow(900_000) + 100_000)
    f.write_text(code, encoding="utf-8")
    try:
        f.chmod(0o600)
    except OSError:
        pass
    return code


def telegram_api(method, data=None, timeout=18):
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN отсутствует в .env")
    return http_post(f"https://api.telegram.org/bot{token}/{method}", data or {}, timeout)


def send_message(chat, txt, html_format=False):
    req = {"chat_id": str(chat), "text": txt[:3900], "disable_web_page_preview": "true"}
    if html_format:
        req["parse_mode"] = "HTML"
    return telegram_api("sendMessage", req)


def paired_chat():
    c = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    return c or get_meta("chat_id")



def _story_for_forecast(story_id):
    with sqlite3.connect(DB_PATH) as conn:
        return conn.execute("SELECT id, topic, title, first_seen, source, source_kind, published "
                            "FROM stories WHERE id=?", (story_id,)).fetchone()


def _prior_analogs(conn, target_story, horizon=15):
    """Only outcomes fully closed *before target detection*; never uses future data.

    Requires same recognized event subtype; different sides of tariff/Fed news
    are NOT mixed. The original bot's RSS lag may affect all observations.
    """
    sid, topic, title, first_seen, source, kind, published = target_story
    target = impact.scenario(title)
    if target.tag == "unclassified" or target.uncertain:
        return []
    try:
        cutoff = dt.datetime.fromisoformat(first_seen) - dt.timedelta(minutes=horizon+1)
        cutoff = iso(cutoff)
    except (ValueError, TypeError):
        return []
    rows = conn.execute(
        "SELECT s.id,s.title,r.change_pct,s.first_seen,s.published FROM btc_reactions r "
        "JOIN stories s ON s.id=r.story_id "
        "WHERE s.topic=? AND s.source_kind='primary' AND s.id<>? AND r.minutes=? AND s.first_seen<? "
        "ORDER BY s.first_seen DESC LIMIT 2000",
        (topic, sid, horizon, cutoff),
    ).fetchall()
    result = []
    seen_days = set()
    for prev_id, prev_title, change, prev_seen, prev_published in rows:
        if not prev_published:
            continue
        try:
            delay = (dt.datetime.fromisoformat(prev_seen) - dt.datetime.fromisoformat(prev_published)).total_seconds()
            if not -120 <= delay <= 600:
                continue
        except (ValueError, TypeError):
            continue
        prev = impact.scenario(prev_title)
        day = prev_seen[:10]
        # Repeated articles / closely spaced news on the same day are highly correlated.
        # At most one observation from each calendar date enters descriptive statistics.
        if prev.tag == target.tag and not prev.uncertain and isinstance(change, (float,int)) and day not in seen_days:
            seen_days.add(day)
            result.append(float(change))
    return result


def _confirmation_status(conn, story_id, kind):
    rows = conn.execute("SELECT source FROM appearances WHERE story_id=?", (story_id,)).fetchall()
    # Same Google News aggregator appearing with multiple publisher labels does
    # NOT count as independent direct verification by the publisher.
    distinct_direct = {r[0].split(' / ', 1)[0] for r in rows
                       if not r[0].startswith('Google News')}
    if kind == 'primary':
        return "официальная публикация (содержание заголовка проверяйте в оригинале)"
    if len(distinct_direct) >= 2:
        return "найдено минимум 2 разных прямых RSS-источника (не независимая факт-проверка)"
    return "только агрегатор или один источник; факт требует проверки"


def compute_forecast(story_id):
    """Text-only info, no individual trading advice; no probabilities invented.

    The model can abstain. Scenario comes from explicit headline phrases;
    historical percentage is shown only when many prior confirmed BTC bars exist.
    """
    row = _story_for_forecast(story_id)
    if not row:
        return None
    sid, topic, title, first_seen, source, kind, published = row
    guess = impact.scenario(title)
    with sqlite3.connect(DB_PATH) as conn:
        analogs = _prior_analogs(conn, row, 15)
        observed = impact.evaluate(analogs, minimum=int(os.getenv('FORECAST_MIN_SAMPLES', '20')))
        confirmation = _confirmation_status(conn, story_id, kind)
    # A headline is not a verified event, especially if coming from an aggregator.
    # The hint is conditional; only an official primary source is labeled as such.
    verified_primary = kind == 'primary'
    usable_direction = guess.direction if verified_primary and not guess.uncertain else 'neutral'
    direction = impact.russian_direction(usable_direction)
    lines = ["🧭 ОЦЕНКА ВОЗМОЖНОЙ РЕАКЦИИ (BTC, 15 мин)",
             "Оценка по подтверждённым данным: " + direction,
             "Основание: " + guess.explanation,
             "Проверка источника: " + confirmation]
    if guess.direction != 'neutral' and not verified_primary:
        lines.append("Если факт подтвердится, возможный сценарий по типу события: " + impact.russian_direction(guess.direction) + ". Это гипотеза, а не прогноз цены.")
    if guess.uncertain:
        lines.append("⚠️ В заголовке предположение/предупреждение; не принимаем его за свершившееся событие.")
    if usable_direction != 'neutral':
        lines.append("S&P 500 / Nasdaq: количественных измерений индексов нет; отдельный прогноз не рассчитывается.")
    precedents = impact.HISTORICAL_EXAMPLES.get(guess.tag, [])
    if precedents:
        try:
            with (HERE / 'historical_events.csv').open(encoding='utf-8-sig', newline='') as fin:
                examples = [x for x in csv.DictReader(fin) if x.get('Дата события') in precedents]
            for historical in examples[:2]:
                lines.append('Исторический пример (' + historical['Дата события'] + '): '
                             + historical['Событие'][:105] + '. ' 
                             + historical['Рыночная реакция (если подтверждена)'][:105])
            lines.append('Исторические примеры — качественный контекст, НЕ рассчитанная вероятность движения BTC.')
        except (OSError, ValueError):
            pass
    if observed['status'] == 'none':
        lines.append("Исторические аналоги BTC: 0 измеренных случаев — статистического прогноза нет.")
        observed_direction, share, med = 'neutral', None, None
    elif observed['status'] == 'insufficient':
        lines.append(f"Исторические аналоги BTC: {observed['n']} случаев; недостаточно для статистического направления (минимум {os.getenv('FORECAST_MIN_SAMPLES','20')}).")
        observed_direction, share, med = 'neutral', None, None
    else:
        observed_direction = observed['direction']
        med = observed['median']
        # share among comparable recorded events, NOT probability next price change
        share = observed['positive_share']
        lines.extend([
            f"История на BTC: {observed['n']} аналогичных событий; доля роста через 15 мин — {share*100:.0f}%.",
            f"Медианное изменение: {med:+.2f}% (от момента обнаружения ботом).",
            "Статистический уклон: " + (impact.russian_direction(observed_direction) if observed_direction != 'neutral' else 'неубедительный / нет направленного преимущества'),
        ])
    try:
        lag_secs = (dt.datetime.fromisoformat(first_seen) - dt.datetime.fromisoformat(published)).total_seconds() if published else None
    except (ValueError, TypeError):
        lag_secs = None
    if lag_secs is None:
        lines.append('⚠️ Нет точной даты публикации в ленте; скорость относительно первой публикации неизвестна.')
    elif lag_secs > 15 * 60:
        lines.append(f'⚠️ В RSS новость датирована на {round(lag_secs/60)} мин раньше обнаружения: импульс мог уже произойти.')
    lines.append('Статистика измеряется от обнаружения, не от первого мирового выхода новости; без контрольного периода нельзя доказать её влияние на BTC.')
    lines.append('Не торговый сигнал и не оценка вероятности будущего движения.')
    return dict(tag=guess.tag, scenario=usable_direction, observed=observed_direction,
                n=observed['n'], median=med, share=share, text='\n'.join(lines))


def frozen_forecast(story_id):
    """Snapshot made at alert time, so subsequent observations do not rewrite history."""
    with sqlite3.connect(DB_PATH) as conn:
        existing = conn.execute('SELECT text FROM forecast_snapshots WHERE story_id=?', (story_id,)).fetchone()
    if existing:
        return existing[0]
    f = compute_forecast(story_id)
    if f is None:
        return 'Новость не найдена.'
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("INSERT OR IGNORE INTO forecast_snapshots "
                     "(story_id,created,event_tag,scenario_direction,observed_direction,analogs,historical_median,historical_share,text,model_version) "
                     "VALUES(?,?,?,?,?,?,?,?,?,?)", (
                     story_id, iso(now_utc()), f['tag'],f['scenario'],f['observed'], f['n'],
                     f['median'], f['share'], f['text'], 'v4.0'))
    return f['text']


def forecast_text(story_id=None):
    with sqlite3.connect(DB_PATH) as conn:
        if story_id is None:
            row = conn.execute('SELECT id FROM stories ORDER BY id DESC LIMIT 1').fetchone()
            if not row:
                return 'Новостей ещё нет.'
            story_id=row[0]
        existing = conn.execute('SELECT title FROM stories WHERE id=?',(story_id,)).fetchone()
    if not existing:
        return 'Новость не найдена.'
    return f'Событие №{story_id}: {existing[0][:160]}\n\n' + frozen_forecast(story_id)


def forecast_stats_text():
    with sqlite3.connect(DB_PATH) as conn:
        count = conn.execute('SELECT COUNT(*) FROM forecast_snapshots').fetchone()[0]
        with_prices = conn.execute('SELECT COUNT(DISTINCT s.id) FROM stories s JOIN btc_reactions r ON r.story_id=s.id AND r.minutes=15').fetchone()[0]
        rows=conn.execute('SELECT scenario_direction,r.change_pct FROM forecast_snapshots f '
                          'JOIN btc_reactions r ON r.story_id=f.story_id AND r.minutes=15 '
                          "WHERE f.scenario_direction IN (\'up\',\'down\')").fetchall()
    hit=sum((direction=='up' and move>=0.1) or (direction=='down' and move<=-0.1)
            for direction,move in rows)
    sample=len(rows)
    return (f'📊 Проверка сценариев v4 (история v3 сохранена)\nСохранённых прогнозных снимков: {count}\n'
            f'Новостей с измерением BTC 15 мин: {with_prices}\n'
            f'Проверяемых направленных сценариев: {sample}\n'
            + (f'Совпадений с движением ≥0,1%: {hit}/{sample} ({hit/sample*100:.0f}%).\n' if sample else '')
            + 'Это ретроспективный счётчик, не винрейт торговой стратегии и не вероятность будущего движения.')


# Strict market alert mode: only facts from official RSS with a measured,
# sufficiently numerous and directionally consistent historical sample.
# Other news remains in the database and is measured, but is not pushed.
def strict_signal(story_id):
    row = _story_for_forecast(story_id)
    if not row:
        return {'allowed': False, 'reason': 'Событие не найдено.'}
    sid, topic, title, first_seen, source, kind, published = row
    with sqlite3.connect(DB_PATH) as conn:
        priority_row = conn.execute('SELECT priority FROM stories WHERE id=?', (sid,)).fetchone()
    if not priority_row or priority_row[0] < 4:
        return {'allowed': False, 'reason': 'Приоритет ниже 4 (нет подтверждённого сильного катализатора).'}
    guess = impact.scenario(title)
    if guess.direction == 'neutral' or guess.uncertain or guess.tag in ('unclassified', 'commentary', 'crypto_wallet_transfer'):
        return {'allowed': False, 'reason': 'Нет однозначного подтверждённого события или направления по типу новости.'}
    if kind != 'primary':
        return {'allowed': False, 'reason': 'Источник не официальный. Ожидается первичная публикация.'}
    if not published:
        return {'allowed': False, 'reason': 'Нет даты публикации в RSS.'}
    try:
        lag = (dt.datetime.fromisoformat(first_seen) - dt.datetime.fromisoformat(published)).total_seconds()
        max_lag = max(1, int(os.getenv('STRICT_MAX_RSS_LAG_MIN', '10'))) * 60
        if lag < -120 or lag > max_lag:
            return {'allowed': False, 'reason': 'Новость опоздала по RSS: импульс мог уже произойти.'}
    except (ValueError, TypeError):
        return {'allowed': False, 'reason': 'Некорректная дата RSS.'}

    with sqlite3.connect(DB_PATH) as conn:
        returns = _prior_analogs(conn, row, 15)
    # 20 observations are a minimum exploratory threshold, not proof of causality.
    minimum = max(20, int(os.getenv('STRICT_MIN_SAMPLES', '20')))
    observed = impact.evaluate(returns, minimum=minimum, material_threshold=0.10)
    if observed['n'] < minimum or observed['direction'] == 'neutral':
        return {'allowed': False, 'reason': 'Недостаточно независимых аналогов с устойчивой реакцией BTC за 15 мин.', 'n': observed['n']}
    if observed['direction'] != guess.direction:
        return {'allowed': False, 'reason': 'Направление прошлых замеров расходится со смыслом новости.', 'n': observed['n']}
    min_median = max(0.1, float(os.getenv('STRICT_MIN_MEDIAN_PCT', '0.20')))
    if abs(observed['median']) < min_median:
        return {'allowed': False, 'reason': 'Медианное движение исторических аналогов слишком мало.', 'n': observed['n']}
    return {
        'allowed': True,
        'side': 'LONG' if observed['direction'] == 'up' else 'SHORT',
        'n': observed['n'],
        'median': observed['median'],
        'share': observed['positive_share'],
        'tag': guess.tag,
        'reason': guess.explanation,
    }


def strict_signal_message(story_id, signal):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute('SELECT title,source,published,first_seen,link FROM stories WHERE id=?', (story_id,)).fetchone()
    if not row:
        return 'Новость не найдена.'
    title, source, published, detected, link = row
    translated = translate_headline(title)
    esc = lambda value: html.escape(str(value), quote=True)
    relevant_share = signal['share'] if signal['side'] == 'LONG' else 1 - signal['share']
    return (f"📌 РЫНОЧНОЕ СОБЫТИЕ | BTC/USDT\n"
            f"<b>Исторический уклон: {signal['side']}</b> (не команда открывать позицию)\n\n"
            f"<b>{esc(translated or title)}</b>\n"
            + (f"Оригинал: {esc(title)}\n" if translated and translated != title else '')
            + f"Источник: {esc(source)}\n"
            + f"Опубликовано в RSS: {esc(kyiv_time(published))}\n"
            + f"Обнаружено: {esc(kyiv_time(detected))}\n"
            + f"Прошлые аналоги: {signal['n']} разных дней / официальные релизы / BTC 15 минут\n"
            + f"Доля исторических исходов в сторону {signal['side']}: {relevant_share*100:.0f}%\n"
            + f"Медианное изменение BTC: {signal['median']:+.2f}%\n"
            + f"Контекст: {esc(signal['reason'])}\n"
            + f"№{story_id} | <a href=\"{esc(link)}\">Первоисточник</a>\n"
            + "⚠️ Прошлая реакция от обнаружения RSS не гарантирует движения сейчас; причинность и точность прогноза не доказаны.")


def signal_text(story_id=None):
    if story_id is None:
        with sqlite3.connect(DB_PATH) as conn:
            item = conn.execute('SELECT id FROM stories ORDER BY id DESC LIMIT 1').fetchone()
        if not item:
            return 'Событий ещё нет.'
        story_id = item[0]
    verdict = strict_signal(story_id)
    if verdict['allowed']:
        return ('Событие №' + str(story_id) + ': исторический уклон ' + verdict['side'] +
                f". Аналогов: {verdict['n']}; медиана 15 мин: {verdict['median']:+.2f}%." +
                '\nЭто исследовательская оценка, не торговый сигнал.')
    return f"Событие №{story_id}: без сигнала. {verdict['reason']}" + (
        f" Аналогов: {verdict['n']}." if 'n' in verdict else '')


def news_message(story_id):
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute("SELECT topic,title,source,source_kind,first_seen,published,link,priority "
                           "FROM stories WHERE id=?", (story_id,)).fetchone()
        appearance = conn.execute("SELECT source,detected FROM appearances WHERE story_id=? "
                                  "ORDER BY detected ASC, rowid ASC LIMIT 1", (story_id,)).fetchone()
    if not row:
        return "Событие не найдено"
    topic, title, source, kind, first_seen, published, link, priority = row
    severity = "🔴 КРИТИЧЕСКАЯ" if priority >= 5 else "🟠 ВАЖНАЯ" if priority == 4 else "🟡 НОВОСТЬ"
    kind_r = {"primary":"официальный источник","archive":"сторонний архив","publisher":"СМИ","aggregator":"агрегатор"}.get(kind,kind)
    ru_title = translate_headline(title)
    headline = html.escape(ru_title or title, quote=True)
    esc = lambda x: html.escape(str(x), quote=True)
    original = (f"\nОригинал: {esc(title[:300])}\n" if ru_title and ru_title != title else "\n")
    suffix = ""
    if appearance and " / " in appearance[0]:
        suffix = f"\nИздание, указанное в ленте: {esc(appearance[0].split(' / ', 1)[1])}"
    trust = "(официальная публикация)" if kind == "primary" else "(не является первоисточником)"
    return (f"{severity} | {esc(topic)}\n\n<b>{headline}</b>\n"
            + original
            + f"\nИсточник: {esc(source)} — {esc(kind_r)} {trust}{suffix}\n"
            + f"Дата в RSS: {esc(kyiv_time(published))}\n"
            + f"Бот обнаружил: {esc(kyiv_time(first_seen))}\n"
            + f"Разница RSS → бот: {esc(feed_lag(published,first_seen))}\n"
            + f"Событие №{story_id} | <a href=\"{esc(link)}\">Читать оригинал</a>\n\n"
            + "⚠️ Категория и приоритет определены автоматически; проверяй первоисточник.\n\n"
            + esc(frozen_forecast(story_id)))


def trace_text(story_id=None):
    with sqlite3.connect(DB_PATH) as conn:
        if story_id is None:
            row = conn.execute("SELECT id FROM stories ORDER BY id DESC LIMIT 1").fetchone()
            if not row:
                return "История новостей пока пустая."
            story_id = row[0]
        item = conn.execute("SELECT title FROM stories WHERE id=?", (story_id,)).fetchone()
        rows = conn.execute("SELECT source,published,detected,link FROM appearances WHERE story_id=? "
                            "ORDER BY detected, rowid LIMIT 10", (story_id,)).fetchall()
    if not item:
        return "Событие с таким номером не найдено."
    lines = [f"Источники события №{story_id}: {item[0][:130]}", ""]
    for idx, (source, published, detected, link) in enumerate(rows, 1):
        lines.append(f"{idx}. {source}\nВ RSS: {kyiv_time(published)}\nБот заметил: {kyiv_time(detected)}")
    lines.append("\nЭто порядок обнаружения ботом, не доказательство глобального первенства публикации.")
    return "\n".join(lines)


def record(entry, source, kind, min_score, bootstrap=False):
    topic, priority = classify(entry["title"], entry["summary"], source)
    if not topic:
        return 0
    now = iso(now_utc())
    if entry["published"]:
        try:
            published_dt = dt.datetime.fromisoformat(entry["published"])
            if (now_utc() - published_dt).total_seconds() > 72 * 3600:
                return 0
        except ValueError:
            pass
    uid = hashlib.sha256((source + "|" + entry["link"] + "|" + entry["title"]).encode()).hexdigest()
    with sqlite3.connect(DB_PATH) as conn:
        if conn.execute("SELECT 1 FROM appearances WHERE uid=?", (uid,)).fetchone():
            return 0
        cutoff = iso(now_utc() - dt.timedelta(hours=18))
        prior = conn.execute("SELECT id,title FROM stories WHERE topic=? AND first_seen>=? ORDER BY id DESC LIMIT 100", (topic, cutoff)).fetchall()
        cluster = None
        for sid, old_title in prior:
            if similarity(entry["title"], old_title) >= 0.55:
                cluster = sid
                break
        is_new = cluster is None
        if is_new:
            cur = conn.execute("INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES(?,?,?,?,?,?,?,?,?)",
                               (topic, entry["title"], source, kind, now, entry["published"], entry["link"], priority, int(bootstrap)))
            cluster = cur.lastrowid
        conn.execute("INSERT INTO appearances(uid,story_id,source,headline,published,detected,link) VALUES(?,?,?,?,?,?,?)",
                     (uid, cluster, source + (" / " + entry["underlying"] if entry["underlying"] else ""), entry["title"], entry["published"], now, entry["link"]))
    stale_aggregator = False
    if kind == 'aggregator' and entry.get('published'):
        try:
            age = (now_utc() - dt.datetime.fromisoformat(entry['published'])).total_seconds()
            stale_aggregator = age > max(5, int(os.getenv('AGGREGATOR_MAX_AGE_MINUTES', '30'))) * 60
        except (ValueError, TypeError):
            pass
    if is_new and not bootstrap and not stale_aggregator and priority >= min_score and get_meta("paused", "0") != "1" and paired_chat():
        verdict = strict_signal(cluster)
        if not verdict['allowed']:
            LOG.info("Пропуск рыночного уведомления №%s: %s", cluster, verdict['reason'])
            return 0
        try:
            send_message(paired_chat(), strict_signal_message(cluster, verdict), html_format=True)
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute("UPDATE stories SET alerted=1 WHERE id=?", (cluster,))
            return 1
        except Exception as exc:
            LOG.warning("Не удалось отправить уведомление: %s", exc)
    return 0


def fetch_feed(feed):
    source, url, kind = feed
    try:
        entries = parse_rss(http_get(url))
        if not entries:
            raise ValueError("RSS не содержит элементов или структура изменилась")
        return time.monotonic(), feed, entries, None
    except Exception as exc:
        return time.monotonic(), feed, [], str(exc)


def feed_interval_seconds(source):
    if source.startswith("Google News"):
        return max(300, int(os.getenv("GOOGLE_POLL_SECONDS", "600")))
    return max(30, int(os.getenv("POLL_SECONDS", "60")))


def poll_feeds(min_score=4):
    """Track per-source due times, with exponential backoff on 429 errors.

    Feed polling is not a breaking-news terminal: RSS publication delays remain.
    """
    sent = 0
    with sqlite3.connect(DB_PATH) as conn:
        state = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT source,next_check,retry_streak FROM feed_state")}
    current = now_utc()
    due_feeds = [f for f in FEEDS if f[0] not in state or not state[f[0]][0]
                 or state[f[0]][0] <= iso(current)]
    if not due_feeds:
        return 0
    with ThreadPoolExecutor(max_workers=min(8, len(due_feeds))) as pool:
        downloads = [future.result() for future in as_completed(
            pool.submit(fetch_feed, feed) for feed in due_feeds)]
    for _, (source, url, kind), entries, error in sorted(downloads, key=lambda x: x[0]):
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute("SELECT baseline_done,retry_streak FROM feed_state WHERE source=?", (source,)).fetchone()
        baseline = not (row and row[0] == 1)
        if error:
            previous_streak = row[1] if row else 0
            streak = min(previous_streak + 1, 10)
            is_limit = "429" in error or "Too Many Requests" in error
            seconds = min(3600, (900 if is_limit else 120) * (2 ** min(3, streak - 1)))
            retry_at = iso(now_utc() + dt.timedelta(seconds=seconds))
            with sqlite3.connect(DB_PATH) as conn:
                conn.execute("INSERT INTO feed_state(source,baseline_done,last_success,last_error,next_check,retry_streak) "
                             "VALUES(?,0,NULL,?,?,?) ON CONFLICT(source) DO UPDATE SET "
                             "last_error=excluded.last_error,next_check=excluded.next_check,retry_streak=excluded.retry_streak",
                             (source, error[:200], retry_at, streak))
            LOG.warning("RSS %s: %s; повторная проверка через %d сек", source, error, seconds)
            continue
        for item in entries[:60]:
            sent += record(item, source, kind, min_score, baseline)
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("INSERT INTO feed_state(source,baseline_done,last_success,last_error,next_check,retry_streak) "
                         "VALUES(?,1,?,NULL,?,0) ON CONFLICT(source) DO UPDATE SET "
                         "baseline_done=1,last_success=excluded.last_success,last_error=NULL," 
                         "next_check=excluded.next_check,retry_streak=0",
                         (source, iso(now_utc()), iso(now_utc() + dt.timedelta(seconds=feed_interval_seconds(source)))))
        LOG.info("RSS %s: %s элементов %s", source, len(entries), "(начальная загрузка)" if baseline else "")
    set_meta("last_feed_poll", iso(now_utc()))
    return sent


def get_btc_candles():
    """Binance public market-data-only host, 1m SPOT candles, no keys/orders."""
    query = urllib.parse.urlencode({"symbol": "BTCUSDT", "interval": "1m", "limit": "150"})
    urls = ["https://data-api.binance.vision/api/v3/klines?" + query,
            "https://api.binance.com/api/v3/klines?" + query]
    for url in urls:
        try:
            obj = json.loads(http_get(url, timeout=7))
            if isinstance(obj, list) and obj and isinstance(obj[0], list):
                return obj
        except Exception as exc:
            LOG.debug("Нет данных BTC из %s: %s", url.split('/')[2], exc)
    raise RuntimeError("Binance public market-data API недоступен")


def update_btc_reactions():
    """Approximate BTC spot price moves from first BOT detection; not news release.

    Baseline: opening price of 1m candle containing first detection.
    Targets: closing price of 1m candle 1/5/15/30/60 minutes later.
    No orders. No future outcomes reported before candles close.
    """
    if os.getenv("BTC_TRACKING", "1").strip() != "1":
        return
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT id,first_seen FROM stories WHERE priority>=4 "
                            "AND first_seen>=? ORDER BY id DESC LIMIT 100",
                            (iso(now_utc() - dt.timedelta(hours=2, minutes=10)),)).fetchall()
    if not rows:
        return
    try:
        candles = get_btc_candles()
    except Exception as exc:
        set_meta("btc_error", str(exc)[:170])
        LOG.warning("BTC: %s", exc)
        return
    byminute = {int(c[0]) // 60000: c for c in candles if isinstance(c, list) and len(c) > 6}
    current_ms = int(now_utc().timestamp() * 1000)
    updated = 0
    with sqlite3.connect(DB_PATH) as conn:
        for sid, when in rows:
            first_min = int(dt.datetime.fromisoformat(when).timestamp()) // 60
            baseline_bar = byminute.get(first_min)
            if not baseline_bar:
                continue
            baseline = float(baseline_bar[1])
            if baseline <= 0:
                continue
            for minutes in (1, 5, 15, 30, 60):
                target_min = first_min + minutes
                candle = byminute.get(target_min)
                if not candle or int(candle[6]) >= current_ms:
                    continue
                price = float(candle[4])
                change_pct = (price / baseline - 1) * 100
                conn.execute("INSERT OR IGNORE INTO btc_reactions(story_id,minutes,baseline,price,change_pct,candle_open) "
                             "VALUES(?,?,?,?,?,?)",
                             (sid, minutes, baseline, price, change_pct,
                              iso(dt.datetime.fromtimestamp(target_min * 60, UTC))))
                updated += 1
    set_meta("btc_error", "")
    set_meta("last_btc_poll", iso(now_utc()))
    LOG.info("BTC: обработано %d ценовых отметок (данные 1m spot)", updated)


def btc_text(story_id=None):
    with sqlite3.connect(DB_PATH) as conn:
        if story_id is None:
            r = conn.execute("SELECT story_id FROM btc_reactions ORDER BY story_id DESC LIMIT 1").fetchone()
            if not r:
                return "Изменения BTC пока не рассчитаны. Требуются новые новости и доступ к Binance API."
            story_id = r[0]
        info = conn.execute("SELECT title,first_seen FROM stories WHERE id=?", (story_id,)).fetchone()
        rows = conn.execute("SELECT minutes,baseline,price,change_pct FROM btc_reactions "
                            "WHERE story_id=? ORDER BY minutes", (story_id,)).fetchall()
    if not info:
        return "Событие не найдено."
    out = [f"BTC/USDT — событие №{story_id}", info[0][:160],
           f"Время обнаружения: {kyiv_time(info[1])}",
           "Ориентир: цена открытия 1m свечи Binance Spot, содержащей время обнаружения."]
    if not rows:
        out.append("Цены пока не доступны: нужные свечи ещё не закрылись либо Binance недоступен.")
    else:
        for minutes, baseline, price, change_pct in rows:
            out.append(f"Через {minutes} мин: {change_pct:+.2f}% ({baseline:,.2f} → {price:,.2f} USDT)")
    out.append("Приближённое изменение цены, НЕ реакция строго с секунды новости и не торговый сигнал.")
    return "\n".join(out)


def recent_text():
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute("SELECT id,topic,title,source,first_seen FROM stories ORDER BY id DESC LIMIT 5").fetchall()
    if not rows:
        return "История пока пуста: выполняется первичное чтение лент."
    lines = ["Последние обнаруженные события (время Киева):", ""]
    for i, (sid, topic, title, source, found) in enumerate(rows, 1):
        rus = translate_headline(title)
        lines.append(f"{i}. №{sid} | {topic}\n{(rus or title)[:160]}\n{source} | {kyiv_time(found)}")
    return "\n\n".join(lines)


def status_text():
    with sqlite3.connect(DB_PATH) as conn:
        total = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
        fresh = conn.execute("SELECT COUNT(*) FROM feed_state WHERE last_success IS NOT NULL AND "
                             "(last_error IS NULL OR last_error='')").fetchone()[0]
        errors = conn.execute("SELECT source FROM feed_state WHERE last_error IS NOT NULL ORDER BY source LIMIT 4").fetchall()
    btc_last = get_meta("last_btc_poll")
    btc_health = ("доступен, проверен " + kyiv_time(btc_last)) if btc_last else                  ("временно недоступен: " + get_meta("btc_error")) if get_meta("btc_error") else "нет замеров"
    update_repo = get_meta('update_repo', os.getenv('UPDATE_REPO', ''))
    return ("EK News Bot v" + updater.read_version() + "\n"
            "Рассылка: ранние признаки, фактическое движение BTC, макрособытия и выбранные важные новости. Прогноз направления не гарантирован.\n"
            f"Подключённых лент: {len(FEEDS)} | без текущей ошибки: {fresh}\n"
            f"Найденных групп новостей: {total}\n"
            f"Мониторинг: {'ПАУЗА' if get_meta('paused') == '1' else 'ВКЛ'}\n"
            f"Последнее сканирование: {kyiv_time(get_meta('last_feed_poll'))}\n"
            f"Часовой пояс: Киев (Europe/Kyiv)\n"
            f"Обновления: {update_repo if update_repo else 'источник GitHub пока не подключён'}\n"
            f"Перевод: {os.getenv('TRANSLATION_MODE', 'mymemory')} (только заголовки)\n"
            f"BTC: {btc_health}\n"
            f"Бесплатная статистика: /macrofree; календарь: /nextmacro\n"
            f"Живые макрособытия: /macroevents; последний отчёт: /macroresult\n"
            f"Ранние признаки и фон: /radar; обсуждения: /radarsources\n"
            f"Автонастройка: /radarmode; диагностика: /radarhealth; обзор: /digest\n"
            f"Радар последний замер: {kyiv_time(get_meta('radar_last_check'))}\n"
            + ("Ленты с ошибками: " + ", ".join(x[0] for x in errors) if errors else ""))



_HISTORY_THREAD = None
_HISTORY_LOCK = threading.Lock()

def start_research_backfill(force=False):
    """Run local research without blocking Telegram long polling."""
    global _HISTORY_THREAD
    with _HISTORY_LOCK:
        if _HISTORY_THREAD and _HISTORY_THREAD.is_alive():
            return False, "Исследование уже выполняется."
        today = now_utc().astimezone(KYIV).date().isoformat()
        if not force and get_meta("history_attempt_day") == today:
            return False, "Сегодня исследование уже запускалось."
        set_meta("history_attempt_day", today)
        set_meta("history_state", "Выполняется исследование исторических релизов BLS.")
        def job():
            try:
                result = impact.history_backfill(DB_PATH)
                errs = result.get("errors", [])
                report = ("Событий в календаре: {}; добавлено замеров: {}; всего: {}; "
                          "ошибок (первые 12): {}").format(
                              result["calendar_events"], result["inserted"],
                              result["total"], len(errs))
                if errs:
                    report += "\n" + "\n".join(errs[:3])
                set_meta("history_state", report)
                LOG.info("Исторический анализ: %s", report)
            except Exception as exc:
                set_meta("history_state", "Ошибка исследования: " + str(exc)[:250])
                LOG.warning("Историческое исследование: %s", exc)
        _HISTORY_THREAD = threading.Thread(target=job, name="bls-btc-history", daemon=True)
        _HISTORY_THREAD.start()
    return True, "Исследование BLS и минутных свечей BTC запущено. Результаты: /history."


def history_text():
    return (impact.history_summary(DB_PATH) + "\n"
            + "Статус загрузки: " + get_meta("history_state", "ещё не запускалась."))



_TE_THREAD = None
_TE_LOCK = threading.Lock()

def start_te_poll():
    """Licensed economic calendar lookup in background. Never log credentials."""
    global _TE_THREAD
    key = os.getenv("TRADING_ECONOMICS_KEY", "").strip()
    if not key:
        return False, "Ключ Trading Economics не настроен. /macrolive"
    with _TE_LOCK:
        if _TE_THREAD is not None and _TE_THREAD.is_alive():
            return False, "Сверка Trading Economics уже выполняется."
        def work():
            try:
                result = impact.te_poll(DB_PATH, key)
                note = ("Снято новых прогнозов: {}; предварительных фактов: {}. {}"
                        ).format(result.get('snapshots', 0), result.get('provisional', 0),
                                 result.get('status',''))
                set_meta("te_status", note)
                LOG.info("Макроэкономический календарь TE: %s", note)
            except Exception:
                # URL exceptions may include credentials: do NOT log raw exceptions.
                set_meta("te_status", "Сбой получения TE. Проверь подписку и /macrolive.")
                LOG.warning("TE запрос завершился ошибкой (детали скрыты для защиты API-ключа)")
        _TE_THREAD = threading.Thread(target=work,name="te-cal-snapshots",daemon=True)
        _TE_THREAD.start()
    return True, "Проверяю календарь Trading Economics. Результат: /macrolive."


def macrolive_text():
    return (impact.te_summary(DB_PATH,configured=bool(
                os.getenv("TRADING_ECONOMICS_KEY", "").strip())) +
            "\nПоследняя проверка: " + get_meta("te_status","ещё не запускалась."))






_LIVE_MACRO_THREAD = None
_LIVE_MACRO_LOCK = threading.Lock()

def start_live_macro_cycle(refresh=False):
    """Schedule checks, price collection and delivery without blocking polling."""
    global _LIVE_MACRO_THREAD
    with _LIVE_MACRO_LOCK:
        if _LIVE_MACRO_THREAD and _LIVE_MACRO_THREAD.is_alive():
            return False
        def run():
            try:
                if refresh:
                    result = impact.live_macro_refresh(DB_PATH)
                    if result["errors"]:
                        LOG.warning("BLS: не удалось получить календарь за годы %s",
                                    ", ".join(result["errors"]))
                # Send calendar reminders before possibly slow Binance requests.
                _send_live_macro_due(("pre",))
                impact.live_macro_collect(DB_PATH)
                _send_live_macro_due(("15m","60m"))
                set_meta("last_live_macro_check", iso(now_utc()))
                set_meta("live_macro_check_error", "")
            except Exception:
                # Raw Telegram HTTP errors can contain the BOT_TOKEN in URLs.
                set_meta("live_macro_check_error", "Сбой макроцикла. Проверить /macroevents")
                LOG.warning("Временная ошибка макрокалендаря BLS/Binance")
        _LIVE_MACRO_THREAD = threading.Thread(
            target=run, name="live-bls-btc", daemon=True)
        _LIVE_MACRO_THREAD.start()
    return True


def _send_live_macro_due(stages):
    if get_meta("paused","0") == "1":
        return
    chat=paired_chat()
    if not chat:
        return
    for event_id,stage in impact.live_macro_due(DB_PATH):
        if stage not in stages:
            continue
        try:
            content=impact.live_macro_message(DB_PATH,event_id,stage)
            response=send_message(chat,content)
            if response.get("ok") is True:
                impact.live_macro_ack(DB_PATH,event_id,stage)
        except Exception:
            # No acknowledgment on failure; retry within scheduled window.
            LOG.warning("Отправка макроотчёта не выполнена (детали скрыты)")




_RADAR_THREAD = None
_RADAR_LOCK = threading.Lock()

def _hn_algolia_fallback():
    """Public HN Search API. Only published stories, no account or credential."""
    url = ("https://hn.algolia.com/api/v1/search_by_date?"
           + urllib.parse.urlencode({
               "query": "bitcoin", "tags": "story", "hitsPerPage": 40
           }))
    payload = json.loads(http_get(url, timeout=12).decode("utf-8"))
    rows = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Неподходящий JSON публичного архива HN")
    items = []
    for hit in rows:
        if not isinstance(hit, dict):
            continue
        title = text_only(str(hit.get("title") or hit.get("story_title") or ""))
        item_id = str(hit.get("objectID") or "")
        published = parse_date(str(hit.get("created_at") or ""))
        if not title or not item_id.isdigit() or not published:
            continue
        items.append({
            "title": title[:450], "published": published,
            "link": "https://news.ycombinator.com/item?id=" + item_id
        })
    if not items:
        raise ValueError("Публичный архив HN не вернул датированных обсуждений")
    return items


def _feed_failure_reason(exc):
    """Give diagnostics, but never leak URLs, response bodies or credentials."""
    if isinstance(exc, urllib.error.HTTPError):
        return "HTTP " + str(exc.code) + (
            " (источник ограничил запросы)" if exc.code in (403, 429) else "")
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "Тайм-аут/сбой соединения"
    if isinstance(exc, urllib.error.URLError):
        return "DNS/сетевой сбой или тайм-аут"
    if isinstance(exc, ET.ParseError):
        return "Ответ не является корректным RSS/XML"
    if isinstance(exc, json.JSONDecodeError):
        return "Ответ не является корректным JSON"
    if isinstance(exc, ValueError):
        return "Лента не содержит пригодных публикаций"
    return "Ошибка ответа внешнего источника"


def _mastodon_public_fallback(name):
    """Official public Mastodon tag API, only if the instance allows anonymous access."""
    tags={"Mastodon #Bitcoin":"bitcoin","Mastodon #Crypto":"crypto"}
    tag=tags.get(name)
    if tag is None:
        raise ValueError("Неизвестный тег Mastodon")
    url="https://mastodon.social/api/v1/timelines/tag/"+tag+"?limit=40"
    result=json.loads(http_get(url,timeout=12).decode("utf-8"))
    if not isinstance(result,list):
        raise ValueError("Mastodon API: неожиданный формат")
    entries=[]
    for status in result:
        if not isinstance(status,dict) or status.get("reblog") or status.get("sensitive"):
            continue
        if (status.get("account") or {}).get("bot") is True:
            continue
        body=text_only(str(status.get("content") or ""))
        posted=parse_date(str(status.get("created_at") or ""))
        link=status.get("url") or ""
        if not body or not posted or not isinstance(link,str) or not link.startswith("https://"):
            continue
        # The tag qualifies the post as relevant; include it explicitly in
        # the title so the shared relevance check sees text extracted from HTML.
        entries.append({"title":tag.capitalize()+": "+body[:350],
                        "link":link,"published":posted})
    return entries


def _fetch_discussion_source(item):
    """Fetch RSS first; Mastodon tag API or HN public API is a fallback."""
    name,url=item
    rss_empty=False
    try:
        raw=http_get(url,timeout=11)
        root=ET.fromstring(raw)
        root_name=root.tag.rsplit("}",1)[-1].lower()
        if root_name not in ("rss","rdf","feed"):
            raise ValueError("Не RSS/Atom XML")
        entries=parse_rss(raw)
        if entries:
            return name,entries,None
        rss_empty=True
    except Exception as exc:
        primary_reason=_feed_failure_reason(exc)
    else:
        primary_reason="RSS без публикаций"
    if name.startswith("Mastodon #"):
        try:
            items=_mastodon_public_fallback(name)
            return name,items,None  # zero real public posts ≠ provider outage
        except Exception as fallback_exc:
            if rss_empty:
                return name,[],None  # legitimate empty RSS is still reachable
            return name,[],f"RSS: {primary_reason}; Mastodon API: "+_feed_failure_reason(fallback_exc)
    if name=="Hacker News Bitcoin":
        try:
            return name,_hn_algolia_fallback(),None
        except Exception as fallback_exc:
            return name,[],"RSS: {}; HN API: {}".format(
                primary_reason,_feed_failure_reason(fallback_exc))
    return name,[],None if rss_empty else primary_reason


def _radar_social_refresh(now):
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(_fetch_discussion_source,item)
                 for item in impact.RADAR_DISCUSSION_FEEDS]
        for job in as_completed(futures):
            name, entries, error=job.result()
            impact.radar_store_discussions(DB_PATH,name,entries,now,error)

def start_radar_cycle(fetch_communities=False):
    """Runs in a dedicated worker; Binance + RSS failures never stop Telegram."""
    global _RADAR_THREAD
    with _RADAR_LOCK:
        if _RADAR_THREAD is not None and _RADAR_THREAD.is_alive():
            return False
        def worker():
            now=now_utc()
            try:
                if fetch_communities:
                    _radar_social_refresh(now)
                try:
                    market=impact.radar_market(
                        now_utc(),
                        fetch=lambda url, max_bytes, timeout: http_get(url,timeout=timeout))
                    set_meta("radar_market_error","")
                except Exception:
                    market=None
                    set_meta("radar_market_error","Binance не предоставил свежие закрытые свечи.")
                moment=now_utc()
                context=impact.radar_context(DB_PATH,moment)
                state,note=impact.radar_snapshot(DB_PATH,market,context,moment)
                impact.radar_resolve(DB_PATH,market,moment)
                set_meta("radar_last_check",iso(moment))
                alerted=False
                if state in ("early_down","early_up","pressure_down","pressure_up","move_down","move_up") and (
                        get_meta("paused","0")!="1" and paired_chat()):
                    due=impact.radar_should_alert(DB_PATH,moment)
                    if due:
                        msg=impact.radar_text(DB_PATH,moment,translate=translate_headline)
                        try:
                            result=send_message(paired_chat(),msg)
                            if result.get("ok") is True:
                                impact.radar_alert_ack(
                                    DB_PATH,due,msg,market["price"],moment)
                                alerted=True
                        except Exception:
                            LOG.warning("Сбой отправки уведомления радара (детали скрыты)")
                maybe_send_digest(moment,already_alerted=alerted)
                set_meta("radar_worker_error","")
            except Exception:
                set_meta("radar_worker_error","Ошибка обработки радара. /radarsources")
                LOG.warning("Ошибка цикла новостного радара")
        _RADAR_THREAD=threading.Thread(
            target=worker,daemon=True,name="ek-market-radar")
        _RADAR_THREAD.start()
        return True


def radar_text():
    return impact.radar_text(DB_PATH,translate=translate_headline)


def digest_settings_text(arg=""):
    choice=(arg or "").strip().lower()
    valid={"off":"выключен","30":"каждые 30 минут",
           "60":"каждые 60 минут","120":"каждые 120 минут"}
    if choice and choice not in valid:
        return "Период обзора: /digest off | 30 | 60 | 120"
    if choice:
        set_meta("radar_digest_interval",choice)
        # Reset the timer when changing cadence; avoid an immediate old report.
        set_meta("radar_digest_last",iso(now_utc()))
    selected=get_meta("radar_digest_interval","60")
    return ("📰 Автоматический обзор BTC: "+valid.get(selected,valid["60"])+
            "\nФормат: цена, объёмы, причины предупреждений, "
            "конкретные новости и обсуждения, ближайший макрорелиз.\n"
            "Установить: /digest off | 30 | 60 | 120\n"
            "Настройка сохраняется после обновлений.")


def _digest_due(minutes, last_stamp, now):
    """Pure check: do not send overlapping digests after restart."""
    if minutes not in (30,60,120):
        return False
    if not last_stamp:
        return False
    try:
        past=dt.datetime.fromisoformat(last_stamp.replace("Z","+00:00"))
        if past.tzinfo is None:
            return False
    except (TypeError,ValueError):
        return False
    return (now-past).total_seconds() >= minutes*60


def maybe_send_digest(moment, already_alerted=False):
    setting=get_meta("radar_digest_interval","60")
    if setting=="off":
        return
    try:
        minutes=int(setting)
    except ValueError:
        minutes=60
    if minutes not in (30,60,120):
        minutes=60
    last=get_meta("radar_digest_last")
    if not last:
        # New installation: schedule first report after a full interval.
        set_meta("radar_digest_last",iso(moment))
        return
    if get_meta("paused","0")=="1" or not paired_chat():
        return
    if already_alerted:
        set_meta("radar_digest_last",iso(moment))
        return
    if not _digest_due(minutes,last,moment):
        return
    try:
        msg="📰 ПЛАНОВЫЙ ОБЗОР BTC\n\n"+impact.radar_text(DB_PATH,moment,translate=translate_headline)
        response=send_message(paired_chat(),msg)
        if response.get("ok") is True:
            set_meta("radar_digest_last",iso(moment))
    except Exception:
        LOG.warning("Не удалось отправить плановый обзор BTC")





def radarsources_text():
    return impact.radar_sources_text(DB_PATH)


def radarhistory_text():
    return impact.radar_research_text(DB_PATH)


def radarmode_text(arg=""):
    choice=(arg or "").strip().lower()
    if not choice:
        return impact.radar_settings_text(DB_PATH)
    if choice not in impact.RADAR_MODES:
        return "Укажи режим: /radarmode auto, /radarmode quiet или /radarmode sensitive."
    impact.radar_set_mode(DB_PATH,choice)
    return "✅ Настройки сохранены.\n"+impact.radar_settings_text(DB_PATH)


def radarhealth_text():
    return impact.radar_health_text(DB_PATH)



def macroevents_text():
    return impact.live_macro_status(DB_PATH)


def macroresult_text():
    return impact.live_macro_latest(DB_PATH)


def macrofree_text():
    return impact.free_macro_summary(DB_PATH)


def nextmacro_text():
    return impact.free_next_macro()


def macro_text():
    return macro.report(DB_PATH)

def importmacro_text():
    # Only a fixed local CSV, never arbitrary user-supplied paths.
    result = macro.import_file(DB_PATH, HERE / 'macro_surprises.csv')
    output = ['Добавлено макронаблюдений: {}; отклонено: {}.'.format(result['accepted'], result['rejected'])]
    output.extend(result['errors'][:5])
    output.append('Статистика: /macro')
    return '\n'.join(output)

def feederrors_text():
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT source,last_error FROM feed_state WHERE last_error IS NOT NULL "
            "ORDER BY source LIMIT 13").fetchall()
    if not rows:
        return "RSS: зарегистрированных ошибок сейчас нет."
    return "Ошибки RSS:\n" + "\n".join(
        "{}: {}".format(name, (error or "")[:160]) for name,error in rows)


def handle_message(message):
    chat = str(message.get("chat", {}).get("id", ""))
    body = (message.get("text") or "").strip()
    if not chat or not body.startswith("/"):
        return
    command, *args = body.split(maxsplit=1)
    command = command.split("@")[0].lower()
    owner = paired_chat()
    if not owner:
        if command == "/start" and args and secrets.compare_digest(args[0].strip(), get_pairing_code()):
            set_meta("chat_id", chat)
            send_message(chat, "✅ Чат привязан. Новости начнут приходить после появления новых событий. Команды: /help /status /recent /sources /test /pause /resume")
        elif command == "/start":
            send_message(chat, "Для безопасной привязки отправьте /start КОД, где КОД выведен в Terminal на вашем Mac.")
        return
    if chat != str(owner):
        return
    if command in ("/start", "/help"):
        txt = ("Команды: /status — состояние; /recent — последние события; "
               "/trace НОМЕР — источники; /btc НОМЕР — изменение BTC; "
               "/forecast НОМЕР — сценарий и исторические аналоги; /signal НОМЕР — строгий фильтр LONG/SHORT; /stats — проверка сценариев; "
               "/sources — ленты; /feederrors — ошибки лент; /history — исследование BTC; /macrofree — бесплатная статистика BTC; /nextmacro — будущие CPI/NFP/PPI; /macroevents — живой календарь; /macroresult — отчёт свечей; /radar — рыночный фон; /radarsources — источники обсуждений; /checksocial — повторная проверка лент; /radarhistory — проверка предупреждений; /radarmode — чувствительность; /radarhealth — диагностика; /digest — периодический обзор; /brief — подробная сводка; /macro — факт против консенсуса; /importmacro — импорт локальных данных; /backfill — дозагрузить историю; /test — тест; /pause — пауза; /resume — возобновить; "
               "/setrepo ВЛАДЕЛЕЦ/РЕПО — задать источник обновлений; /checkupdate — проверить; "
               "/update — установить проверенный выпуск и перезапустить. "
               "Все даты и время — Киев. Это мониторинг, не торговые сигналы.")
    elif command == "/status":
        txt = status_text()
    elif command == "/recent":
        txt = recent_text()
    elif command == "/trace":
        try:
            story_id = int(args[0].strip()) if args else None
        except ValueError:
            story_id = None
        txt = trace_text(story_id)
    elif command == "/btc":
        try:
            story_id = int(args[0].strip()) if args else None
        except ValueError:
            story_id = None
        txt = btc_text(story_id)
    elif command in ("/forecast", "/predict"):
        try:
            story_id = int(args[0].strip()) if args else None
        except ValueError:
            story_id = None
        txt = forecast_text(story_id)
    elif command == "/stats":
        txt = forecast_stats_text()
    elif command == "/signal":
        try:
            story_id = int(args[0].strip()) if args else None
        except ValueError:
            story_id = None
        txt = signal_text(story_id)
    elif command == "/sources":
        txt = "Источники:\n" + "\n".join(f"• {name} [{kind}]" for name,_,kind in FEEDS)
    elif command == "/feederrors":
        txt = feederrors_text()
    elif command == "/history":
        txt = history_text()
    elif command == "/macro":
        txt = macro_text()
    elif command == "/macrofree":
        txt = macrofree_text()
    elif command == "/nextmacro":
        txt = nextmacro_text()
    elif command == "/macroevents":
        txt = macroevents_text()
    elif command == "/macroresult":
        txt = macroresult_text()
    elif command in ("/radar","/pulse","/brief"):
        txt = radar_text()
    elif command == "/radarsources":
        txt = radarsources_text()
    elif command == "/checksocial":
        last = get_meta("last_social_manual")
        now = now_utc()
        try:
            elapsed = (now - dt.datetime.fromisoformat(last)).total_seconds() if last else 9999
        except ValueError:
            elapsed = 9999
        if elapsed < 180:
            txt = "Проверка недавно запускалась. Посмотрите /radarsources."
        elif start_radar_cycle(fetch_communities=True):
            set_meta("last_social_manual", iso(now))
            txt = "Начата проверка публичных обсуждений. После завершения откройте /radarsources."
        else:
            txt = "Радар уже выполняет проверку. Затем откройте /radarsources."
    elif command == "/radarhistory":
        txt = radarhistory_text()
    elif command == "/radarmode":
        txt = radarmode_text(args[0] if args else "")
    elif command == "/radarhealth":
        txt = radarhealth_text()
    elif command == "/digest":
        txt = digest_settings_text(args[0] if args else "")
    elif command == "/macrolive":
        txt = macrolive_text()
    elif command == "/tesync":
        txt = start_te_poll()[1]
    elif command == "/importmacro":
        txt = importmacro_text()
    elif command == "/backfill":
        txt = start_research_backfill(force=True)[1]
    elif command == "/pause":
        set_meta("paused", "1")
        txt = "⏸ Уведомления остановлены (сбор новостей продолжается)."
    elif command == "/resume":
        set_meta("paused", "0")
        txt = "▶️ Уведомления возобновлены. Старые новости не будут рассылаться повторно."
    elif command == "/test":
        txt = "✅ Тест доставлен. Это НЕ реальная рыночная новость."
    elif command == '/setrepo':
        if not args:
            txt = 'Укажите публичный GitHub-репозиторий: /setrepo ВЛАДЕЛЕЦ/НАЗВАНИЕ. Не принимайте чужие непроверенные репозитории.'
        else:
            try:
                repo = args[0].strip()
                updater.repo_parts(repo)
                set_meta('update_repo', repo)
                os.environ['UPDATE_REPO'] = repo
                txt = 'Источник обновлений сохранён: ' + repo + '\nУбедитесь, что вы доверяете владельцу этого репозитория. Проверить: /checkupdate'
            except updater.UpdateError as exc:
                txt = 'Ошибка: ' + str(exc)
    elif command in ('/checkupdate', '/update'):
        repo = get_meta('update_repo', os.getenv('UPDATE_REPO', ''))
        if not repo:
            txt = ('Источника обновлений нет. Один раз настройте ваш GitHub-репозиторий с Releases через /setrepo ВЛАДЕЛЕЦ/НАЗВАНИЕ. '
                   'Без размещённого релиза загрузить обновление автоматически нельзя.')
        else:
            try:
                if command == '/checkupdate':
                    info = updater.check_update(repo)
                    txt = ('Версия на Mac: ' + info['current'] + '; последний выпуск: ' + info['latest'] + '. ' +
                           ('Есть обновление. Для установки: /update' if info['available'] else 'Нового выпуска нет.'))
                else:
                    result = updater.install_update(repo)
                    if result['updated']:
                        send_message(chat, '✅ Код обновлён до v' + result['version'] + '. Перезапуск мониторинга. Данные Telegram и история сохранены.')
                        os.execv(sys.executable, [sys.executable, str(HERE / 'news_bot.py')])
                    txt = 'Установлена актуальная версия: ' + result['version']
            except Exception as exc:
                txt = 'Обновление не установлено: ' + str(exc)[:350]
    else:
        return
    send_message(chat, txt)


def poll_telegram(offset):
    reply = telegram_api("getUpdates", {"offset": str(offset), "timeout": "12", "allowed_updates": '["message"]'}, timeout=19)
    for u in reply.get("result", []):
        offset = max(offset, int(u["update_id"]) + 1)
        set_meta("tg_offset", offset)
        if u.get("message"):
            handle_message(u["message"])
    return offset


def demo():
    examples = [
        ("Fed issues FOMC statement: interest rate held steady", "ФРС США"),
        ("Trump announces 90 day tariff pause", "Белый дом"),
        ("Oil rises as conflict escalates in Strait of Hormuz", "Google News"),
        ("Bitcoin price technical analysis for tomorrow", "CoinDesk"),
        ("DeepSeek breakthrough weighs on Nvidia stocks", "CoinDesk"),
    ]
    for title, source in examples:
        print(f"{title}\n   => {classify(title, '', source)}")


def main():
    parser = argparse.ArgumentParser(description="Monitor public market news and send localized Telegram alerts")
    parser.add_argument("--demo", action="store_true", help="Offline classification examples (no network/token)")
    parser.add_argument("--scan", action="store_true", help="Scan sources once without Telegram long polling")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_env()
    if args.demo:
        demo()
        return
    init_db()
    if get_meta('update_repo') and not os.getenv('UPDATE_REPO'):
        os.environ['UPDATE_REPO'] = get_meta('update_repo')
    period = max(30, int(os.getenv("POLL_SECONDS", "60")))
    min_score = max(3, min(5, int(os.getenv("MIN_SCORE", "4"))))
    if args.scan:
        print(f"Отправлено новых уведомлений: {poll_feeds(min_score)}")
        print(status_text())
        return
    if not os.getenv("BOT_TOKEN", "").strip():
        print("Ошибка: BOT_TOKEN отсутствует. Создайте файл .env по README_RU.md.")
        sys.exit(2)
    if not paired_chat():
        print("\nПРИВЯЗКА TELEGRAM: откройте своего бота и отправьте /start " + get_pairing_code() + "\nНе передавайте этот код другим.\n")
    print("Bot monitoring started. Для остановки нажмите Ctrl+C.\n")
    start_research_backfill()
    next_live_check = 0
    next_live_refresh = 0
    next_te_poll = 0
    next_radar_check = 0
    next_social_check = 0
    offset = int(get_meta("tg_offset", "0"))
    next_poll = 0
    next_btc_poll = time.monotonic() + 20
    try:
        while True:
            if time.monotonic() >= next_radar_check:
                refresh_social = time.monotonic() >= next_social_check
                if start_radar_cycle(fetch_communities=refresh_social):
                    next_radar_check = time.monotonic() + 95
                    if refresh_social:
                        next_social_check = time.monotonic() + 600
                else:
                    next_radar_check = time.monotonic() + 8
            if time.monotonic() >= next_live_check:
                refresh = time.monotonic() >= next_live_refresh
                if start_live_macro_cycle(refresh=refresh):
                    next_live_check = time.monotonic() + 25
                    if refresh:
                        next_live_refresh = time.monotonic() + 4*3600
                else:
                    next_live_check = time.monotonic() + 5
            if time.monotonic() >= next_te_poll:
                start_te_poll()
                next_te_poll = time.monotonic() + 1800  # 30min
            if time.monotonic() >= next_poll:
                poll_feeds(min_score)
                next_poll = time.monotonic() + 15  # per-feed schedule and throttling in poll_feeds
            if time.monotonic() >= next_btc_poll:
                update_btc_reactions()
                next_btc_poll = time.monotonic() + 60
            try:
                offset = poll_telegram(offset)
            except Exception as exc:
                LOG.warning("Telegram polling: %s", exc)
                time.sleep(5)
    except KeyboardInterrupt:
        print("\nМониторинг остановлен.")


if __name__ == "__main__":
    main()
