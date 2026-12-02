#!/usr/bin/env python3
"""Interpretive scenario and observed-outcome stats for historical market-news research.

Not a price-prediction ML model. No account access and no order/trade actions.
The statistical component only uses *previously observed* BTC reactions of
comparable events, and explicitly abstains on small samples.
"""
import math
import re
from dataclasses import dataclass
from statistics import median
from typing import List, Optional

UNCERTAIN = re.compile(
    r"\b(could|might|may|would|expected|expects|forecast|preview|rumou?r|"
    r"reportedly|consider(s|ing)?|plans?|weighs|warn(s|ed|ing)?|"
    r"threatens?|possible|potential|speculat(?:e|ion)|if|proposal|"
    r"sources say|analyst(?:s)? say)\b", re.I)

# Rules prioritize event specificity and opposing signals. By design, they do
# not assume predictable effects of ordinary central bank/macroeconomic data.
RULES = [
    ("tariff_relief", r"\b(tariff|trade)\b.*\b(pause|paused|suspend|suspension|truce|deal|lift|rollback|reduce|eas(?:e|ing))\b|\b(pause|suspend|lift)\b.*\btariff", "up", "Снижение торговой напряженности иногда поддерживало рисковые активы."),
    ("tariff_escalation", r"\b(tariff|import dut(?:y|ies)|trade war)\b.*\b(impos|increase|hike|rais|additional|new|retaliat|escalat|100%)|\b(impos|increase|hike|retaliat)\w*\b.*\btariff", "down", "Обострение тарифных конфликтов исторически сопровождалось уходом от риска."),
    ("crypto_hack", r"\b(hack|hacked|breach|exploit|stolen|theft|insolvenc|bankrupt)\w*\b.*\b(crypto|bitcoin|exchange|binance|ethereum|btc)|\b(binance|crypto exchange)\b.*\b(hack|breach|exploit|stolen)", "down", "Крупные инциденты на крипторынке повышали риск резких распродаж."),
    ("btc_policy_positive", r"\b(spot bitcoin etf|bitcoin etf|btc etf|strategic bitcoin reserve|crypto reserve|bitcoin reserve)\b.*\b(approv|create|establish|sign|launch|adopt)|\b(approv|establish|sign|create|launch)\w*\b.*\b(bitcoin etf|bitcoin reserve|crypto reserve)", "up", "Позитивные решения по доступу к BTC и резервам способны поддержать спрос, если это сюрприз."),
    ("crypto_policy_restrict", r"\b(crypto|bitcoin|stablecoin|exchange)\b.*\b(ban|restrict|prohibit|crackdown|suspend)\b|\b(ban|restrict|prohibit)\w*\b.*\b(crypto|bitcoin|stablecoin)", "down", "Жесткие ограничения на крипторынок могут усиливать краткосрочную осторожность."),
    ("geopolitical_deescalation", r"\b(ceasefire|peace deal|peace agreement|de.?escalat|truce|peace talks conclude)\b", "up", "Снижение геополитической напряженности иногда улучшает аппетит к риску."),
    ("geopolitical_escalation", r"\b(missile (strike|attack)|airstrike|military strikes?|war begins|invasion|attack on iran|iran attacks|strait of hormuz closed|oil blockade|shipping blockade|military operation)\b", "down", "Военная эскалация может усиливать краткосрочное избегание риска; реакция BTC непостоянна."),
    ("inflation_hot", r"\b(cpi|pce|inflation|consumer price index|producer price index|consumer prices|producer prices)\b.*\b(hotter than expected|above expectations|above forecast|surprises on upside|accelerat|unexpectedly rises|rises more than expected)", "down", "Более высокая, чем ожидалось, инфляция иногда усиливает ожидания жесткой политики."),
    ("inflation_cool", r"\b(cpi|pce|inflation|consumer price index|producer price index|consumer prices|producer prices)\b.*\b(cooler than expected|below expectations|below forecast|unexpectedly eases|slows more than expected|undershoot)", "up", "Инфляция ниже ожиданий иногда снижает ожидания будущих ставок."),
    ("fed_hawkish", r"\b(fed|fomc|federal reserve|powell)\b.*\b(unexpected rate hike|surprise rate hike|hawkish surprise|more hikes|tighten more)", "down", "Неожиданное ужесточение политики может снижать аппетит к риску."),
    ("fed_dovish", r"\b(fed|fomc|federal reserve|powell)\b.*\b(surprise rate cut|unexpected cut|dovish surprise|easier policy than expected)", "up", "Неожиданное смягчение политики может поддерживать рисковые активы."),
]


@dataclass(frozen=True)
class Scenario:
    tag: str
    direction: str  # up, down, neutral
    explanation: str
    uncertain: bool = False


def scenario(title: str, summary: str = "") -> Scenario:
    title = (title or "").strip()
    combined = (title + " " + (summary or "")[:190]).lower().replace("’", "\'")
    # Wallet movement linked to an OLD attack is not a fresh security breach.
    # Keep the event for research, but do not invent a market direction.
    if re.search(r"\b(hacker(?:'s|s')? wallet|hacked wallet|stolen funds|previous(?:ly)? hacked|hack aftermath)\b", combined):
        if re.search(r"\b(mov(?:e|es|ed|ing)|transfer(?:s|red|ring)?|recover(?:ed|y)?|seiz(?:e|ed|ure)|return(?:ed)?|trace(?:d)?|investigat(?:e|ion)|linked|administrator|freez(?:e|es|ing)|withdraw(?:n|al)?|wallet)\b", combined):
            return Scenario("crypto_wallet_transfer", "neutral", "Перевод, возврат или расследование старых средств не подтверждает нового взлома и не задаёт направление BTC.")
    if re.search(r"\b(analyst opinion|price prediction|price forecast|weekly recap|what to know|flashback|explainer)\b", combined):
        return Scenario("commentary", "neutral", "Обзор или прогноз аналитика не является новым фактом, изменяющим рынок.")
    # A headline's wording is not evidence that the news is confirmed.
    surprise_report = bool(re.search(r"\b(hotter than expected|cooler than expected|above expectations|below expectations|above forecast|below forecast|surprise rate cut|unexpected rate hike|unexpected cut)\b", title, re.I))
    tentative = bool(UNCERTAIN.search(title)) and not surprise_report
    match = None
    for tag, pattern, direction, why in RULES:
        if re.search(pattern, combined, re.I):
            match = (tag, direction, why)
            break
    if not match:
        return Scenario("unclassified", "neutral", "Нет достаточного сигнала в тексте. Для CPI/NFP/FOMC важнее неожиданность относительно прогноза аналитиков.", tentative)
    tag, direction, why = match
    if tentative:
        return Scenario(tag, "neutral", "Заголовок описывает возможность, предупреждение или прогноз — факт события не подтвержден. " + why, True)
    return Scenario(tag, direction, why)


def wilson_interval(success: int, total: int, z: float = 1.96):
    """95% Wilson interval, descriptive only (not confidence in next prediction)."""
    if total < 1:
        return (0.0, 1.0)
    p = success / total
    denom = 1 + z * z / total
    center = (p + z*z/(2*total)) / denom
    radius = z*math.sqrt((p*(1-p)+z*z/(4*total))/total) / denom
    return max(0.0, center-radius), min(1.0, center+radius)


def evaluate(returns: List[float], minimum: int = 20, material_threshold: float = 0.10):
    """Return historical tendency only when enough observations and a Wilson lower bound > 0.5.

    Values are % returns, not price points. 0.1% filter avoids insignificant drift.
    A sample is not randomized and must never be labeled a win rate or forecast probability.
    """
    r = [x for x in returns if math.isfinite(x)]
    n = len(r)
    ups = sum(x > 0 for x in r)
    downs = sum(x < 0 for x in r)
    significant_up = sum(x >= material_threshold for x in r)
    significant_down = sum(x <= -material_threshold for x in r)
    if n == 0:
        return dict(n=0, status="none", direction="neutral")
    low_up, high_up = wilson_interval(significant_up, n)
    low_down, high_down = wilson_interval(significant_down, n)
    bias = "neutral"
    if n >= minimum:
        if low_up > 0.5 and significant_up > significant_down:
            bias = "up"
        elif low_down > 0.5 and significant_down > significant_up:
            bias = "down"
    return dict(
        n=n, status="measured" if n >= minimum else "insufficient",
        direction=bias,
        up=ups, down=downs,
        meaningful_up=significant_up, meaningful_down=significant_down,
        up_interval=(low_up, high_up), down_interval=(low_down, high_down),
        median=median(r), positive_share=ups / n,
        material_threshold=material_threshold,
    )


def russian_direction(direction: str):
    return {"up":"рост ↑", "down":"снижение ↓", "neutral":"неопределённо ↔"}.get(direction, "неопределённо ↔")

# Dates are examples from the supplied local research catalog, NOT quantitative
# input to the Bitcoin statistical estimator. Events with uncertain BTC outcomes
# are identified as qualitative, not inserted into the model as fabricated ticks.
HISTORICAL_EXAMPLES = {
    'tariff_relief': ['2025-04-09', '2025-05-12'],
    'tariff_escalation': ['2025-04-02', '2025-10-10'],
    'crypto_hack': ['2026-10-29'],
    'btc_policy_positive': ['2025-03-02', '2025-03-06'],
    'geopolitical_escalation': ['2025-06-13', '2026-02-28'],
    'fed_hawkish': ['2024-12-18'],
}


# --- BLS event study (research only, NOT a LONG/SHORT classifier) ---
# Historical events are scheduled official publication times, not first
# observed newswire timestamps. Output is descriptive and never labels
# BTC returns as caused solely by BLS releases.
import datetime as dt
import io
import json
import sqlite3
import statistics
import time
import urllib.parse
import urllib.request
import zipfile
import csv
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

HISTORY_ET = ZoneInfo("America/New_York")
HISTORY_UTC = dt.timezone.utc
HISTORY_TYPES = {"Consumer Price Index": "CPI",
                 "Employment Situation": "NFP",
                 "Producer Price Index": "PPI"}
HISTORY_HORIZONS = (1, 5, 15, 30, 60)
HISTORY_CALENDAR = "https://www.bls.gov/schedule/{year}/"
HISTORY_ARCHIVE_LIMIT = 19_000_000

class _BLSCalendarText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def history_parse_calendar(raw, year):
    parser = _BLSCalendarText()
    parser.feed(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)
    s = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    rx = re.compile(
        r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday),\s*"
        r"(January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+(\d{1,2}),\s+(20\d{2})\s+08:30\s*AM\s+"
        r"(Consumer Price Index|Employment Situation|Producer Price Index)\b", re.I)
    events = {}
    for x in rx.finditer(s):
        month, day, y, label = x.groups()
        if int(y) != int(year):
            continue
        when_et = dt.datetime.strptime(
            "{} {} {} 08:30".format(month.title(), int(day), y), "%B %d %Y %H:%M"
        ).replace(tzinfo=HISTORY_ET)
        kind = next(v for k, v in HISTORY_TYPES.items() if k.lower() == label.lower())
        key = "BLS-{}-{}".format(kind, when_et.date().isoformat())
        events[key] = (key, kind, when_et.astimezone(HISTORY_UTC),
                       HISTORY_CALENDAR.format(year=year))
    return sorted(events.values(), key=lambda e: (e[2], e[1]))

def _history_fetch(url, cap=1_500_000, timeout=16):
    req = urllib.request.Request(url, headers={"User-Agent": "EKNewsBot-EventResearch/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        data = response.read(cap + 1)
    if len(data) > cap:
        raise ValueError("Превышен ограничитель размера исторического файла")
    return data

def _history_stamp_ms(value):
    value = int(value)
    return value // 1000 if value >= 10**15 else value

def _history_candles(rows):
    candles = {}
    for r in rows:
        if len(r) < 5:
            continue
        try:
            minute = _history_stamp_ms(r[0]) // 60000
            o, h, l, c = map(float, r[1:5])
        except (ValueError, TypeError):
            continue
        if min(o, h, l, c) <= 0 or l > h:
            continue
        candles[minute] = (o, h, l, c)
    return candles

def history_api_candles(event_time, fetch=_history_fetch):
    m = int(event_time.timestamp()) // 60
    query = urllib.parse.urlencode({
        "symbol": "BTCUSDT", "interval": "1m",
        "startTime": (m - 62) * 60000,
        "endTime": (m + 65) * 60000,
        "limit": 150
    })
    last_error = None
    for host in ("https://data-api.binance.vision/api/v3/klines",
                 "https://api.binance.com/api/v3/klines"):
        try:
            rows = json.loads(fetch(host + "?" + query).decode("utf-8"))
            if not isinstance(rows, list):
                raise ValueError("Binance вернул неожиданный ответ")
            candles = _history_candles(rows)
            if len(candles) < 70:
                raise ValueError("Недостаточно свечей из Binance API")
            return candles
        except (ValueError, OSError, TypeError) as exc:
            last_error = exc
    raise RuntimeError("История Binance Spot API недоступна: " + str(last_error))

def history_archive_candles(event_time, month_cache, fetch=_history_fetch):
    """Fallback: Binance Vision monthly ZIP (2025+ timestamps in microseconds)."""
    month = event_time.strftime("%Y-%m")
    if month not in month_cache:
        url = ("https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/"
               "BTCUSDT-1m-{}.zip".format(month))
        raw = fetch(url, HISTORY_ARCHIVE_LIMIT, 45)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            members = [x for x in z.infolist() if x.filename.endswith(".csv")]
            if len(members) != 1 or members[0].file_size > 27_000_000:
                raise ValueError("Неверная структура архива Binance")
            with z.open(members[0]) as source:
                rows = csv.reader(io.TextIOWrapper(source, encoding="utf-8-sig"))
                candles = _history_candles(rows)
        if len(month_cache) >= 2:
            month_cache.pop(next(iter(month_cache)))
        month_cache[month] = candles
    return month_cache[month]

def history_measure(event_time, candles):
    """Last COMPLETED 1m close before 08:30 ET vs later 1m closes."""
    m = int(event_time.timestamp()) // 60
    if any(x not in candles for x in [m-1] + [m+h-1 for h in HISTORY_HORIZONS]):
        return None
    base = candles[m-1][3]
    if base <= 0:
        return None
    change = [(candles[m+h-1][3] / base - 1) * 100 for h in HISTORY_HORIZONS]
    after = [candles.get(i) for i in range(m, m + 60)]
    if any(x is None for x in after):
        return None
    max_up = (max(x[1] for x in after) / base - 1) * 100
    max_down = (min(x[2] for x in after) / base - 1) * 100
    before = [candles.get(i) for i in range(m - 61, m)]
    typical = None
    if all(x is not None for x in before):
        typical = statistics.median(
            abs((before[i][3] / before[i-1][3] - 1) * 100)
            for i in range(1, len(before)))
    return (base, *change, max_up, max_down, typical)

def history_init_db(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS historical_bls_study (
        event_id TEXT PRIMARY KEY, kind TEXT NOT NULL, scheduled_utc TEXT NOT NULL,
        calendar_url TEXT NOT NULL, measured_utc TEXT NOT NULL,
        baseline REAL NOT NULL, change_1 REAL NOT NULL, change_5 REAL NOT NULL,
        change_15 REAL NOT NULL, change_30 REAL NOT NULL, change_60 REAL NOT NULL,
        max_up_60 REAL NOT NULL, max_down_60 REAL NOT NULL,
        median_abs_1m_before REAL)""")

def history_backfill(db_path, fetch=_history_fetch, now=None):
    """Download only ±~1h windows, not millions of unused minute bars."""
    now = now or dt.datetime.now(HISTORY_UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    start = now - dt.timedelta(days=730)
    events, errors = {}, []
    for year in range(start.year, now.year + 1):
        sources = (HISTORY_CALENDAR.format(year=year),
                   "https://blsmon1.bls.gov/schedule/{}/home.htm".format(year))
        year_events, last_error = [], None
        for url in sources:
            try:
                year_events = history_parse_calendar(fetch(url), year)
                if year_events:
                    break
                raise ValueError("Нет распознанных календарных событий BLS")
            except Exception as exc:
                last_error = exc
        if not year_events:
            errors.append("BLS {}: {}".format(year, str(last_error)[:105]))
        for ev in year_events:
            if start <= ev[2] <= now:
                events[ev[0]] = ev
    inserted, attempted = 0, 0
    cache = {}
    with sqlite3.connect(db_path, timeout=30) as conn:
        history_init_db(conn)
        existing = {x[0] for x in conn.execute("SELECT event_id FROM historical_bls_study")}
        for event_id, kind, when, origin in sorted(events.values(), key=lambda e:e[2]):
            if event_id in existing:
                continue
            attempted += 1
            try:
                try:
                    candles = history_api_candles(when, fetch=fetch)
                except Exception:
                    candles = history_archive_candles(when, cache, fetch=fetch)
                values = history_measure(when, candles)
                if values is None:
                    raise ValueError("Пропущены 1m свечи в окне релиза")
                conn.execute("""INSERT INTO historical_bls_study (
                    event_id,kind,scheduled_utc,calendar_url,measured_utc,
                    baseline,change_1,change_5,change_15,change_30,change_60,
                    max_up_60,max_down_60,median_abs_1m_before)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (event_id,kind,when.isoformat(),origin,now.isoformat(),*values))
                conn.commit()
                inserted += 1
            except Exception as exc:
                errors.append("{}: {}".format(event_id, str(exc)[:100]))
            time.sleep(0.3)
        total = conn.execute("SELECT COUNT(*) FROM historical_bls_study").fetchone()[0]
    return {"calendar_events": len(events), "attempted":attempted,
            "inserted":inserted, "total":total, "errors":errors[:12]}

def history_summary(db_path):
    with sqlite3.connect(db_path, timeout=20) as conn:
        history_init_db(conn)
        rows = conn.execute("""SELECT kind,change_1,change_5,change_15,change_30,
            change_60,max_up_60,max_down_60,median_abs_1m_before
            FROM historical_bls_study""").fetchall()
    if not rows:
        return ("Проверенных исторических замеров BLS пока нет. "
                "Запусти /backfill, ошибки доступны в /history.")
    text = ["📊 BTCUSDT Spot — плановые релизы BLS за 2 года",
            "Цена до новости: последняя закрытая минутная свеча. "
            "Время — официальное 08:30 Нью-Йорка (по календарю)."]
    for kind in ("CPI", "NFP", "PPI"):
        seq = [r for r in rows if r[0] == kind]
        if not seq:
            continue
        moves = [r[3] for r in seq]
        text.append("{}: {} релизов; BTC за 15 мин: медиана {:+.2f}%, рост {}/{}; "
                    "максимум/минимум за 60 мин (медианы): {:+.2f}% / {:+.2f}%.".format(
                        kind,len(seq),statistics.median(moves),
                        sum(x>0 for x in moves),len(seq),
                        statistics.median(r[6] for r in seq),
                        statistics.median(r[7] for r in seq)))
    text.append("Всего {} событий. Движение не доказано как следствие релиза. "
                "Без показателей факт/консенсус статистика НЕ даёт прогноза LONG/SHORT.".format(len(rows)))
    return "\n".join(text)
