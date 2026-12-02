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


# -------------------------------------------------------------------------
# Compatibility packaging: the verified macro surprise module is bundled
# into impact_engine.py because legacy v4.1.0 only trusts its original
# release file allowlist. No updater security checks are bypassed.
# -------------------------------------------------------------------------
"""Auditable US macro surprise event study (no order execution).
Historical consensus must be timestamped BEFORE release; no post-release forecast leakage.
Private local macro_surprises.csv may be imported; no credentials or CSV are published.
"""
import csv
import datetime as dt
import math
import re
import sqlite3
import statistics
import urllib.parse
from pathlib import Path

UTC = dt.timezone.utc
FIELDS = ('event_id', 'metric', 'actual', 'consensus', 'unit',
          'consensus_asof_utc', 'actual_seen_utc', 'consensus_source', 'actual_source')
METRICS = {
    'CPI_MOM': ('CPI', 'pct_mom', -5.0, 10.0),
    'PPI_MOM': ('PPI', 'pct_mom', -8.0, 15.0),
    'NFP_K': ('NFP', 'thousands', -2500.0, 3500.0),
}
HORIZONS = (1, 5, 15, 30, 60)

class SurpriseError(ValueError):
    pass

def utc_value(value):
    if not value:
        raise SurpriseError('Нужна дата UTC с часовым поясом.')
    try:
        stamp = dt.datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        raise SurpriseError('Неверная дата ISO 8601.')
    if stamp.tzinfo is None:
        raise SurpriseError('Часовой пояс обязателен (UTC +00:00).')
    return stamp.astimezone(UTC)

def _url(value):
    p = urllib.parse.urlsplit(value or '')
    return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password

def init_db(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS macro_surprises (
      event_id TEXT NOT NULL, metric TEXT NOT NULL,
      actual REAL NOT NULL, consensus REAL NOT NULL, surprise REAL NOT NULL,
      unit TEXT NOT NULL, scheduled_utc TEXT NOT NULL,
      consensus_asof_utc TEXT NOT NULL, actual_seen_utc TEXT NOT NULL,
      consensus_source TEXT NOT NULL, actual_source TEXT NOT NULL,
      ingested_utc TEXT NOT NULL,
      PRIMARY KEY (event_id,metric)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS macro_consensus_cache (
      event_id TEXT NOT NULL, metric TEXT NOT NULL,
      consensus REAL NOT NULL, unit TEXT NOT NULL,
      asof_utc TEXT NOT NULL, source TEXT NOT NULL,
      PRIMARY KEY (event_id,metric)
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS macro_import_audit (
      audit_id INTEGER PRIMARY KEY AUTOINCREMENT, imported_utc TEXT NOT NULL,
      path_name TEXT NOT NULL, accepted INTEGER NOT NULL, rejected INTEGER NOT NULL,
      details TEXT NOT NULL
    )""")

def validate(row, db, now=None):
    """Validate unit, event type, official schedule and pre-event consensus snapshot."""
    event_id = (row.get('event_id') or '').strip()
    metric = (row.get('metric') or '').strip().upper()
    if metric not in METRICS:
        raise SurpriseError('Неподдерживаемый показатель: ' + metric[:30])
    match = re.fullmatch(r'BLS-(CPI|NFP|PPI)-(\d{4}-\d{2}-\d{2})', event_id)
    if not match or match.group(1) != METRICS[metric][0]:
        raise SurpriseError('Идентификатор не соответствует типу релиза.')
    unit = (row.get('unit') or '').strip()
    if unit != METRICS[metric][1]:
        raise SurpriseError('Неверная единица измерения для ' + metric)
    try:
        actual, consensus = float(row['actual']), float(row['consensus'])
    except (ValueError, TypeError, KeyError):
        raise SurpriseError('Actual / consensus должны быть числами.')
    low, high = METRICS[metric][2:]
    if not (math.isfinite(actual) and math.isfinite(consensus)
            and low <= actual <= high and low <= consensus <= high):
        raise SurpriseError('Значения вне допустимых границ.')
    result = db.execute(
        'SELECT kind,scheduled_utc FROM historical_bls_study WHERE event_id=?',
        (event_id,)).fetchone()
    if not result:
        raise SurpriseError('Релиз отсутствует в локальном официальном календаре BLS.')
    kind, stamp = result
    scheduled = utc_value(stamp)
    if kind != match.group(1) or scheduled.date() == dt.date(1970,1,1):
        raise SurpriseError('Несовпадение времени BLS.')
    if scheduled.astimezone(dt.timezone(dt.timedelta(hours=-5))).year < 2000:
        raise SurpriseError('Недействительная дата релиза.')
    asof = utc_value(row.get('consensus_asof_utc'))
    seen = utc_value(row.get('actual_seen_utc'))
    if asof >= scheduled - dt.timedelta(minutes=5):
        raise SurpriseError('Консенсус записан слишком поздно (нужно >=5 минут до релиза).')
    if asof < scheduled - dt.timedelta(days=21):
        raise SurpriseError('Слишком старый консенсус (>21 дня).')
    if seen < scheduled or seen > scheduled + dt.timedelta(hours=24):
        raise SurpriseError('Actual должен быть впервые получен в пределах 24ч после релиза.')
    now = now or dt.datetime.now(UTC)
    if asof > now or seen > now:
        raise SurpriseError('Нельзя импортировать значения из будущего.')
    cs = (row.get('consensus_source') or '').strip()
    ac = (row.get('actual_source') or '').strip()
    if not _url(cs) or not _url(ac):
        raise SurpriseError('Требуются ссылки HTTPS на два источника.')
    if not urllib.parse.urlsplit(ac).hostname.endswith('.bls.gov') and urllib.parse.urlsplit(ac).hostname != 'bls.gov':
        raise SurpriseError('Фактическое значение должно ссылаться на BLS.')
    return (event_id, metric, actual, consensus, actual-consensus, unit,
            scheduled.isoformat(), asof.isoformat(), seen.isoformat(), cs, ac,
            now.isoformat())

def import_file(db_path, file_path, now=None):
    path = Path(file_path)
    if not path.is_file():
        return {'accepted': 0, 'rejected': 0,
                'errors': ['Нет локального macro_surprises.csv. Консенсус автоматически не выдумывается.']}
    if path.stat().st_size > 350_000:
        raise SurpriseError('Слишком большой CSV.')
    now = now or dt.datetime.now(UTC)
    accepted, rejected, errors = 0, 0, []
    with sqlite3.connect(db_path, timeout=30) as conn:
        init_db(conn)
        with path.open('r', encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None or set(FIELDS) - set(reader.fieldnames):
                raise SurpriseError('CSV должен содержать заголовки: ' + ','.join(FIELDS))
            for num, row in enumerate(reader, 2):
                if num > 500:
                    raise SurpriseError('Не более 499 событий за импорт.')
                try:
                    parsed = validate(row, conn, now=now)
                    cur = conn.execute(
                        'INSERT OR IGNORE INTO macro_surprises '
                        '(event_id,metric,actual,consensus,surprise,unit,scheduled_utc,'
                        'consensus_asof_utc,actual_seen_utc,consensus_source,actual_source,ingested_utc) '
                        'VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', parsed)
                    accepted += int(cur.rowcount == 1)
                except (SurpriseError, sqlite3.Error) as exc:
                    rejected += 1
                    if len(errors) < 8:
                        errors.append('Строка {}: {}'.format(num, str(exc)))
        conn.execute('INSERT INTO macro_import_audit '
                     '(imported_utc,path_name,accepted,rejected,details) VALUES(?,?,?,?,?)',
                     (now.isoformat(), path.name, accepted, rejected, ' | '.join(errors)))
    return {'accepted': accepted, 'rejected': rejected, 'errors': errors}

def _analysis(rows, metric, bucket):
    """Oldest 70% exploratory / newest 30% untouched holdout."""
    ordered = sorted(rows, key=lambda r: r[0])
    train_count = max(1, int(len(ordered) * .7))
    train, test = ordered[:train_count], ordered[train_count:]
    def group_stats(seq):
        if not seq:
            return None
        values = [float(x[1]) for x in seq]
        reversals = sum(
            (x[2] >= .10 and x[1] <= -.10) or (x[2] <= -.10 and x[1] >= .10)
            for x in seq
        )
        return {'n': len(seq), 'median': statistics.median(values),
                'positive': sum(x > 0 for x in values)/len(values),
                'reversal': reversals/len(seq)}
    x, y = group_stats(train), group_stats(test)
    verdict = 'НЕДОСТАТОЧНО ДАННЫХ'
    # These are deliberately strict research screens, not calibrated odds.
    if x and y and x['n'] >= 10 and y['n'] >= 5:
        side = 'LONG' if x['positive'] >= .70 and x['median'] >= .15 else (
            'SHORT' if x['positive'] <= .30 and x['median'] <= -.15 else None)
        if side:
            supports = (y['positive'] >= .65 and y['median'] >= .10) if side == 'LONG' else (
                y['positive'] <= .35 and y['median'] <= -.10)
            verdict = ('ИСТОРИЧЕСКИ УСТОЙЧИВЫЙ ' + side) if supports else 'НА КОНТРОЛЕ НЕ ПОДТВЕРЖДЕНО'
        else:
            verdict = 'НА ОБУЧЕНИИ НЕТ НАПРАВЛЕНИЯ'
    return {'metric':metric, 'bucket':bucket, 'total':len(ordered),
            'train':x,'test':y,'verdict':verdict}

def groups(db_path):
    with sqlite3.connect(db_path, timeout=30) as conn:
        init_db(conn)
        rows = conn.execute("""SELECT m.metric,m.surprise,h.scheduled_utc,
                  h.change_15,h.change_1,h.change_5,h.change_60,h.max_up_60,h.max_down_60
                  FROM macro_surprises m
                  JOIN historical_bls_study h ON h.event_id=m.event_id
                  ORDER BY h.scheduled_utc""").fetchall()
        counts = dict(conn.execute(
            'SELECT kind,COUNT(*) FROM historical_bls_study GROUP BY kind').fetchall())
        imported = conn.execute('SELECT COUNT(*) FROM macro_surprises').fetchone()[0]
    output = {}
    for metric, diff, stamp, ch15, ch1, ch5, ch60, mx, mn in rows:
        bucket = 'выше ожиданий' if diff > 1e-8 else (
                 'ниже ожиданий' if diff < -1e-8 else 'совпало')
        output.setdefault((metric,bucket),[]).append(
            (stamp,float(ch15),float(ch1),float(ch5),float(ch60),float(mx),float(mn)))
    return counts, imported, [_analysis(v,k[0],k[1]) for k,v in sorted(output.items())]

def report(db_path):
    counts, imported, results = groups(db_path)
    total = sum(counts.values())
    lines = ['📊 BTC/USDT — факт против консенсуса (исследование)',
             f'Данные BTC: {total} релизов; достоверных пар факт/консенсус: {imported}.']
    if not results:
        lines.extend([
            'История цен есть, но проверенных исторических ожиданий пока НЕТ.',
            'Для анализа требуется источник с первоначальными значениями и консенсусом,'
            ' зафиксированным до публикации. Позднейший пересмотр не подходит.',
            'Импорт: макро-снимки с источниками в локальный macro_surprises.csv,'
            ' затем /importmacro. Шаблон: macro_surprises_template.csv.',
            'Никаких автоматических LONG/SHORT без проверяемой выборки.'
        ])
        return '\n'.join(lines)
    for g in results:
        tr, holdout = g['train'],g['test']
        lines.append('{} | {}: {} случаев | результат: {}'.format(
            g['metric'], g['bucket'],g['total'],g['verdict']))
        if tr:
            lines.append('  Обучение: n={} медиана {:+.2f}%, рост {:.0f}%, разворот 1→15м {:.0f}%'.format(
                tr['n'],tr['median'],100*tr['positive'],100*tr['reversal']))
        if holdout:
            lines.append('  Контроль: n={} медиана {:+.2f}%, рост {:.0f}%'.format(
                holdout['n'],holdout['median'],100*holdout['positive']))
    lines.append('Это не доказательство причинности/вероятность; расходы, проскальзывание и альтернативные новости не учтены.')
    return '\n'.join(lines)[:3750]

import types as _macro_types
macro = _macro_types.SimpleNamespace(
    FIELDS=FIELDS, METRICS=METRICS, SurpriseError=SurpriseError,
    utc_value=utc_value, init_db=init_db, validate=validate,
    import_file=import_file, groups=groups, report=report,
)


# --- Trading Economics point-in-time forward snapshot collector ---
# Requires the user's own licensed API access, kept ONLY in local .env.
# A provider's "Forecast" is survey consensus; never substitute "TEForecast".
# This collector does not backfill historical forecast values post hoc.
import urllib.error as _te_urlerror

TE_CALENDAR_URL = "https://api.tradingeconomics.com/calendar/country/united%20states/{}/{}"
TE_METRIC_EVENT_NAMES = {
    "inflation rate mom": ("CPI_MOM", "CPI", "pct_mom"),
    "ppi mom": ("PPI_MOM", "PPI", "pct_mom"),
    "producer prices mom": ("PPI_MOM", "PPI", "pct_mom"),
    "non farm payrolls": ("NFP_K", "NFP", "thousands"),
}
TE_INDICATOR_URLS = {
    "CPI_MOM": "https://tradingeconomics.com/united-states/inflation-rate-mom",
    "PPI_MOM": "https://tradingeconomics.com/united-states/producer-prices-change",
    "NFP_K": "https://tradingeconomics.com/united-states/non-farm-payrolls",
}

def te_init_db(conn):
    conn.executescript("""CREATE TABLE IF NOT EXISTS te_bls_schedule (
       event_id TEXT PRIMARY KEY,kind TEXT NOT NULL, scheduled_utc TEXT NOT NULL,
       fetched_utc TEXT NOT NULL, source_url TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS te_consensus_snapshots (
       id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL,metric TEXT NOT NULL,
       consensus REAL NOT NULL,unit TEXT NOT NULL, observed_utc TEXT NOT NULL,
       scheduled_utc TEXT NOT NULL,provider_event_id TEXT,source_url TEXT NOT NULL,
       UNIQUE(event_id,metric,observed_utc));
    CREATE INDEX IF NOT EXISTS idx_te_snapshots ON te_consensus_snapshots(event_id,metric);
    CREATE TABLE IF NOT EXISTS te_provisional_actuals (
       event_id TEXT NOT NULL, metric TEXT NOT NULL, actual REAL NOT NULL,
       observed_utc TEXT NOT NULL, source_url TEXT NOT NULL,
       PRIMARY KEY(event_id,metric));
    """)

def te_classify_event(entry):
    if str(entry.get("Country", "")).lower().strip() not in ("united states", "usa"):
        return None
    if str(entry.get("DateSpan", "0")) != "0":
        return None
    name = re.sub(r"\s+", " ", re.sub(r"[^a-zA-Z ]+", " ",
        str(entry.get("Event") or entry.get("Category") or "").lower())).strip()
    # Explicit indicators prevent matching CPI index, Core CPI, YoY, or ADP.
    return TE_METRIC_EVENT_NAMES.get(name)

def te_read_value(value, metric):
    if value is None or isinstance(value, bool):
        return None
    s = str(value).replace(",", "").replace(" ", "").strip()
    if not s or s in ("-", "--", "N/A", "null"):
        return None
    if metric in ("CPI_MOM", "PPI_MOM"):
        if not s.endswith("%"):
            return None
        s = s[:-1]
    elif metric == "NFP_K":
        if s.upper().endswith("K"):
            s = s[:-1]
        elif any(x in s.upper() for x in ("M", "%", "B")):
            return None
    try:
        x = float(s)
    except ValueError:
        return None
    lo, hi = METRICS[metric][2:]
    return x if math.isfinite(x) and lo <= x <= hi else None

def te_response_date(value):
    # TE's Date field is documented as UTC although its ISO string lacks a Z.
    if not isinstance(value, str):
        return None
    try:
        result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.replace(tzinfo=UTC) if result.tzinfo is None else result.astimezone(UTC)
    except ValueError:
        return None

def te_fetch_json(key, now, fetch=_history_fetch):
    start = (now - dt.timedelta(days=2)).date().isoformat()
    end = (now + dt.timedelta(days=8)).date().isoformat()
    url = TE_CALENDAR_URL.format(start, end) + "?c=" + urllib.parse.quote(key, safe="") + "&f=json"
    # Never put URL, request errors or token values in logs or Telegram.
    try:
        raw = fetch(url, 2_000_000, 18)
        entries = json.loads(raw.decode("utf-8"))
        if not isinstance(entries, list):
            raise ValueError("unexpected response")
        return entries
    except _te_urlerror.HTTPError as exc:
        raise RuntimeError("Trading Economics: HTTP {}".format(exc.code))
    except (_te_urlerror.URLError, ValueError, UnicodeError, OSError):
        raise RuntimeError("Trading Economics: запрос не выполнен или некорректный JSON")

def te_calendar_events(conn, now, fetch=_history_fetch):
    te_init_db(conn)
    today = now.date()
    cached = conn.execute(
        "SELECT event_id,kind,scheduled_utc FROM te_bls_schedule "
        "WHERE fetched_utc>=? AND scheduled_utc>=? AND scheduled_utc<=?",
        ((now - dt.timedelta(hours=12)).isoformat(),
         (now - dt.timedelta(days=3)).isoformat(),
         (now + dt.timedelta(days=9)).isoformat())
    ).fetchall()
    if cached:
        return {r[0]: (r[1], dt.datetime.fromisoformat(r[2])) for r in cached}
    events = {}
    for year in (today.year, today.year + 1):
        if year > (now + dt.timedelta(days=9)).year:
            continue
        try:
            data = fetch(HISTORY_CALENDAR.format(year=year), 1_500_000, 16)
            for event_id, kind, scheduled, source in history_parse_calendar(data, year):
                if now - dt.timedelta(days=3) <= scheduled <= now + dt.timedelta(days=9):
                    events[event_id] = (kind, scheduled)
                    conn.execute(
                        "INSERT OR REPLACE INTO te_bls_schedule "
                        "(event_id,kind,scheduled_utc,fetched_utc,source_url) VALUES(?,?,?,?,?)",
                        (event_id,kind,scheduled.isoformat(),now.isoformat(),source))
        except Exception:
            # Never pair a TE event with unverifiable BLS schedule data.
            continue
    conn.commit()
    return events

def te_poll(db_path, api_key, now=None, fetch=_history_fetch):
    """Collect only real pre-release observations. Never fabricate historical PIT."""
    now = now or dt.datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must have UTC offset")
    now = now.astimezone(UTC)
    if not api_key or len(api_key.strip()) < 4:
        return {"enabled": False, "snapshots":0, "provisional":0,
                "status": "Нет ключа Trading Economics в локальном .env."}
    with sqlite3.connect(db_path, timeout=30) as conn:
        te_init_db(conn)
        schedule = te_calendar_events(conn, now, fetch)
        if not schedule:
            return {"enabled": True, "snapshots":0, "provisional":0,
                    "status": "Не получен официальный календарь BLS: импорт отключён."}
        items = te_fetch_json(api_key.strip(), now, fetch)
        snap, provisional, rejected = 0, 0, 0
        for item in items:
            if not isinstance(item, dict):
                continue
            mapped = te_classify_event(item)
            if not mapped:
                continue
            metric, kind, unit = mapped
            scheduled_te = te_response_date(item.get("Date"))
            if not scheduled_te:
                rejected += 1
                continue
            events = [(eid, sched) for eid,(k,sched) in schedule.items()
                      if k == kind and abs((scheduled_te - sched).total_seconds()) <= 120]
            if len(events) != 1:
                rejected += 1
                continue
            event_id, official = events[0]
            if now <= official - dt.timedelta(minutes=5) and now >= official - dt.timedelta(days=7):
                if item.get("Actual") not in (None, "", "-"):
                    rejected += 1
                    continue
                estimate = te_read_value(item.get("Forecast"),metric)
                if estimate is None:
                    continue
                # Capture on first sight and whenever forecast changes; local time
                # is the observable receipt time (not provider's revision timestamp).
                latest = conn.execute(
                    "SELECT consensus FROM te_consensus_snapshots WHERE event_id=? "
                    "AND metric=? ORDER BY id DESC LIMIT 1", (event_id,metric)).fetchone()
                if not latest or abs(latest[0]-estimate) > 1e-9:
                    conn.execute(
                        "INSERT INTO te_consensus_snapshots "
                        "(event_id,metric,consensus,unit,observed_utc,scheduled_utc,provider_event_id,source_url) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (event_id,metric,estimate,unit,now.isoformat(),official.isoformat(),
                         str(item.get("CalendarId","")),TE_INDICATOR_URLS[metric]))
                    snap += 1
            elif official <= now <= official + dt.timedelta(days=2):
                # TE actual is provisional; do NOT put it in the verified
                # macro_surprises table until independently verified with BLS.
                preceding = conn.execute(
                    "SELECT id FROM te_consensus_snapshots WHERE event_id=? AND metric=? "
                    "AND observed_utc<=? LIMIT 1",
                    (event_id,metric,(official-dt.timedelta(minutes=5)).isoformat())).fetchone()
                if not preceding:
                    continue
                actual = te_read_value(item.get("Actual"),metric)
                if actual is None:
                    continue
                cur = conn.execute(
                    "INSERT OR IGNORE INTO te_provisional_actuals "
                    "(event_id,metric,actual,observed_utc,source_url) VALUES(?,?,?,?,?)",
                    (event_id,metric,actual,now.isoformat(),TE_INDICATOR_URLS[metric]))
                provisional += int(cur.rowcount == 1)
        conn.commit()
    return {"enabled": True,"snapshots":snap,"provisional":provisional,
            "rejected":rejected,"status":"Снимки сохраняются; факты TE предварительные, не подтверждены по первоисточнику BLS."}

def te_summary(db_path, configured=False):
    with sqlite3.connect(db_path,timeout=15) as conn:
        te_init_db(conn)
        count = conn.execute("SELECT COUNT(*) FROM te_consensus_snapshots").fetchone()[0]
        paired = conn.execute("SELECT COUNT(*) FROM te_provisional_actuals").fetchone()[0]
        upcoming = conn.execute(
            "SELECT event_id,metric,consensus,observed_utc,scheduled_utc "
            "FROM te_consensus_snapshots ORDER BY id DESC LIMIT 5").fetchall()
    rows = ["📅 Trading Economics → макроожидания BTC",
            "API-ключ: {}. Снимков консенсуса: {}. Предварительных фактов: {}.".format(
                "настроен" if configured else "НЕ настроен",count,paired)]
    for event_id,metric,consensus,stamp,event in upcoming:
        rows.append("{} / {}: консенсус {}, записан {} UTC, релиз {} UTC.".format(
            event_id,metric,consensus,stamp[11:16],event[:16].replace("T"," ")))
    rows.extend([
        "Это архив реально увиденных значений Forecast. TEForecast не используется.",
        "Без API-доступа новые снимки не поступают. Данные до установки ключа не восстанавливаются.",
        "Прогноз LONG/SHORT НЕ вычисляется без независимой проверки факта BLS и отдельного теста на истории."
    ])
    return "\n".join(rows)[:3750]


# --- FREE macro research: BLS and Binance only; no consensus is invented ---
def free_macro_summary(db_path):
    """Descriptive event-window moves. No causal or directional trading claim."""
    with sqlite3.connect(db_path, timeout=20) as conn:
        history_init_db(conn)
        rows = conn.execute(
            "SELECT kind,change_1,change_5,change_15,change_30,change_60,"
            "max_up_60,max_down_60 FROM historical_bls_study ORDER BY scheduled_utc"
        ).fetchall()
    if not rows:
        return "Бесплатная статистика BTC пока не загружена. Используй /backfill."
    lines = [
        "📊 Бесплатное исследование BTC/USDT Spot (BLS + Binance)",
        "Без подписок. BTC от последней закрытой свечи до релиза BLS.",
        "Разбивка по CPI, NFP и PPI за доступный период:",
    ]
    for kind in ("CPI", "NFP", "PPI"):
        seq = [r for r in rows if r[0] == kind]
        if not seq:
            continue
        value = lambda index: [float(r[index]) for r in seq]
        steps = " / ".join(
            "{}м {:+.2f}%".format(minutes,statistics.median(value(index)))
            for minutes,index in ((1,1),(5,2),(15,3),(30,4),(60,5))
        )
        n=len(seq)
        significant=sum(abs(r[3]) >= .30 for r in seq)
        turning=sum((r[1] >= .10 and r[3] <= -.10) or
                    (r[1] <= -.10 and r[3] >= .10) for r in seq)
        lines.extend([
            "{} — {} событий".format(kind,n),
            " Медиана BTC: " + steps,
            " За 15м: рост {}/{}; |движение| >=0.30%: {}/{}; "
            "обратное движение 1→15м (от ±0.1%): {}/{}.".format(
                sum(r[3]>0 for r in seq),n,significant,n,turning,n),
            " Экстремумы за 60м (медиана): вверх {:+.2f}%, вниз {:+.2f}%.".format(
                statistics.median(value(6)),statistics.median(value(7))),
        ])
    lines.append(
        "Важно: это описание реакций без учёта консенсуса и фоновых событий; "
        "это НЕ вероятность дальнейшего роста или падения и НЕ сигнал LONG/SHORT."
    )
    lines.append(
        "Бесплатный модельный ориентир по CPI (не консенсус аналитиков): "
        "https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting"
    )
    return "\n".join(lines)[:3900]


def free_next_macro(now=None, fetch=_history_fetch):
    """Only official BLS schedule. Never infer a release if calendar is unavailable."""
    now = now or dt.datetime.now(HISTORY_UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(HISTORY_UTC)
    horizon = now + dt.timedelta(days=65)
    events, errors = {}, []
    for year in range(now.year, horizon.year + 1):
        try:
            raw = fetch(HISTORY_CALENDAR.format(year=year), 1_500_000, 12)
            for row in history_parse_calendar(raw,year):
                if now < row[2] <= horizon:
                    events[row[0]]=row
        except Exception:
            errors.append(str(year))
    if not events:
        return (
            "Официальный календарь BLS на ближайшие 65 дней не удалось проверить. "
            "Проверь https://www.bls.gov/schedule/ — даты не угадываются."
        )
    lines=[
        "📅 Ближайшие CPI / NFP / PPI — официальный календарь BLS",
        "Время Киев (автоматический переход лето/зима).",
    ]
    kyiv=ZoneInfo("Europe/Kyiv")
    for event_id,kind,when,source in sorted(events.values(),key=lambda r:r[2])[:12]:
        lines.append("{} — {} ({})".format(
            when.astimezone(kyiv).strftime("%d.%m.%Y %H:%M"),
            kind, event_id
        ))
    lines.append(
        "Даты официальные; рыночный консенсус бесплатно не предоставлен. "
        "Это план релизов, а не прогноз цены BTC."
    )
    if errors:
        lines.append("Не удалось проверить календарь за годы: "+", ".join(errors))
    lines.append("Первоисточник: https://www.bls.gov/schedule/")
    return "\n".join(lines)



# --- v4.4 Free live macro event journal: BLS schedule + closed Binance candles ---
# No order placement. All timestamps timezone-aware UTC, display Europe/Kyiv.
LIVE_HORIZONS = (1, 5, 15, 30, 60)
LIVE_STAGE_COLUMNS = {"pre": "prealert_sent", "15m": "report_15_sent",
                      "60m": "report_60_sent"}


def live_macro_init(conn):
    conn.executescript("""CREATE TABLE IF NOT EXISTS live_macro_events (
        event_id TEXT PRIMARY KEY, kind TEXT NOT NULL, scheduled_utc TEXT NOT NULL,
        calendar_url TEXT NOT NULL, verified_utc TEXT NOT NULL,
        cancelled INTEGER NOT NULL DEFAULT 0,
        prealert_sent INTEGER NOT NULL DEFAULT 0,
        report_15_sent INTEGER NOT NULL DEFAULT 0,
        report_60_sent INTEGER NOT NULL DEFAULT 0,
        last_price_attempt TEXT,
        last_price_error TEXT
    );
    CREATE TABLE IF NOT EXISTS live_macro_prices (
        event_id TEXT NOT NULL, minutes INTEGER NOT NULL,
        baseline REAL NOT NULL, close REAL NOT NULL, change_pct REAL NOT NULL,
        candle_open_utc TEXT NOT NULL, recorded_utc TEXT NOT NULL,
        PRIMARY KEY(event_id,minutes)
    );
    CREATE TABLE IF NOT EXISTS live_macro_meta (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_live_macro_schedule
      ON live_macro_events(scheduled_utc);
    """)


def _live_now(now):
    now = now or dt.datetime.now(HISTORY_UTC)
    if not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("Live clock must include its UTC offset")
    return now.astimezone(HISTORY_UTC)


def _live_set(conn, key, value):
    conn.execute(
        "INSERT INTO live_macro_meta(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def live_macro_refresh(db_path, now=None, fetch=_history_fetch):
    """Read official schedules. Never infer events from news aggregators."""
    now = _live_now(now)
    limit = now + dt.timedelta(days=65)
    years = range(now.year, limit.year + 1)
    fetched_years = {}
    errors = []
    for year in years:
        try:
            data = fetch(HISTORY_CALENDAR.format(year=year), 1_500_000, 14)
            events = history_parse_calendar(data, year)
            if not events:
                raise ValueError("no recognized 08:30 BLS releases")
            fetched_years[year] = events
        except Exception:
            errors.append(str(year))
    with sqlite3.connect(db_path, timeout=30) as conn:
        live_macro_init(conn)
        if not fetched_years:
            _live_set(conn, "calendar_error", "Недоступен официальный календарь BLS")
            return {"verified": 0, "errors": errors}
        known = 0
        for year, events in fetched_years.items():
            current_ids = {e[0] for e in events}
            # Do not deliver a prealert for a release removed or rescheduled
            # in a successfully downloaded official calendar year.
            existing = conn.execute(
                "SELECT event_id FROM live_macro_events WHERE scheduled_utc>? "
                "AND substr(scheduled_utc,1,4)=?",
                (now.isoformat(), str(year))).fetchall()
            for (eid,) in existing:
                if eid not in current_ids:
                    conn.execute("UPDATE live_macro_events SET cancelled=1 WHERE event_id=?", (eid,))
            for eid, kind, when, url in events:
                if not now - dt.timedelta(hours=6) <= when <= limit:
                    continue
                conn.execute(
                    "INSERT INTO live_macro_events "
                    "(event_id,kind,scheduled_utc,calendar_url,verified_utc,cancelled) "
                    "VALUES(?,?,?,?,?,0) ON CONFLICT(event_id) DO UPDATE SET "
                    "kind=excluded.kind,scheduled_utc=excluded.scheduled_utc,"
                    "calendar_url=excluded.calendar_url,verified_utc=excluded.verified_utc,"
                    "cancelled=0",
                    (eid, kind, when.isoformat(), url, now.isoformat()))
                known += 1
        _live_set(conn, "last_calendar_sync", now.isoformat())
        _live_set(conn, "calendar_error", (
            "Неполный календарь BLS: "+", ".join(errors) if errors else ""))
    return {"verified": known, "errors": errors}


def live_macro_klines(event_time, now=None, fetch=_history_fetch):
    """Only *closed* Binance Spot 1m candles in the event's 62-minute window."""
    now = _live_now(now)
    event_time = _live_now(event_time)
    m = int(event_time.timestamp()) // 60
    query = urllib.parse.urlencode({
        "symbol":"BTCUSDT", "interval":"1m", "startTime":str((m-2)*60000),
        "endTime":str((m+61)*60000), "limit":"80"})
    error = None
    for host in ("https://data-api.binance.vision/api/v3/klines",
                 "https://api.binance.com/api/v3/klines"):
        try:
            raw = fetch(host+"?"+query, 140_000, 13)
            records = json.loads(raw.decode("utf-8"))
            if not isinstance(records, list):
                raise ValueError("invalid Binance response")
            candles = _history_candles(records)
            # Leave a five-second delay after a candle ends before trusting it.
            closed_before_minute = int((now - dt.timedelta(seconds=5)).timestamp()) // 60
            candles = {minute:bar for minute,bar in candles.items()
                       if minute < closed_before_minute and m-2 <= minute <= m+60}
            if m-1 not in candles:
                raise ValueError("baseline minute missing")
            return candles
        except (OSError, ValueError, TypeError, UnicodeError) as exc:
            error = exc
    raise RuntimeError("Закрытые свечи Binance недоступны: "+str(error)[:90])


def live_macro_collect(db_path, now=None, fetch=_history_fetch):
    """Incremental 1/5/15/30/60m measurement, without in-progress candles."""
    now = _live_now(now)
    recorded = 0
    attempts = 0
    with sqlite3.connect(db_path, timeout=30) as conn:
        live_macro_init(conn)
        events = conn.execute(
            "SELECT event_id,scheduled_utc,last_price_attempt "
            "FROM live_macro_events WHERE cancelled=0 "
            "AND scheduled_utc<=? AND scheduled_utc>=?",
            ((now-dt.timedelta(minutes=1,seconds=5)).isoformat(),
             (now-dt.timedelta(days=1)).isoformat())).fetchall()
    for eid, stamp, last in events:
        event_time = dt.datetime.fromisoformat(stamp)
        due = [h for h in LIVE_HORIZONS
               if now >= event_time + dt.timedelta(minutes=h,seconds=5)]
        if not due:
            continue
        with sqlite3.connect(db_path, timeout=30) as conn:
            present = {row[0] for row in conn.execute(
                "SELECT minutes FROM live_macro_prices WHERE event_id=?", (eid,))}
        missing = [h for h in due if h not in present]
        if not missing:
            continue
        # Prevent repeated API calls during transient network problems.
        if last and (now-dt.datetime.fromisoformat(last)).total_seconds() < 65:
            continue
        attempts += 1
        try:
            candles = live_macro_klines(event_time,now,fetch)
            m = int(event_time.timestamp()) // 60
            baseline = candles[m-1][3]
            with sqlite3.connect(db_path,timeout=30) as conn:
                for h in missing:
                    candle = candles.get(m+h-1)
                    if not candle:
                        continue
                    close = candle[3]
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO live_macro_prices "
                        "(event_id,minutes,baseline,close,change_pct,candle_open_utc,recorded_utc) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (eid,h,baseline,close,(close/baseline-1)*100,
                         dt.datetime.fromtimestamp((m+h-1)*60,HISTORY_UTC).isoformat(),
                         now.isoformat()))
                    recorded += int(cur.rowcount==1)
                conn.execute(
                    "UPDATE live_macro_events SET last_price_attempt=?,last_price_error=NULL "
                    "WHERE event_id=?", (now.isoformat(),eid))
        except Exception:
            with sqlite3.connect(db_path,timeout=30) as conn:
                conn.execute(
                    "UPDATE live_macro_events SET last_price_attempt=?,"
                    "last_price_error='Нет закрытых свечей Binance или временный сбой' "
                    "WHERE event_id=?", (now.isoformat(),eid))
    return {"new_prices":recorded,"api_calls":attempts}


def live_macro_character(one, fifteen, threshold=.10):
    """Price pattern labels only; NO causality and NO trade recommendation."""
    if one is None or fifteen is None:
        return "Недостаточно данных о закрытых свечах"
    if abs(one) < threshold:
        return "Нет выраженного первоначального импульса (1м)"
    if abs(fifteen) < threshold:
        return "Первоначальный импульс ослаб к 15-й минуте"
    if one*fifteen < 0:
        return "Смена направления между 1-й и 15-й минутами"
    return "Направление на 15-й минуте совпало с первой минутой"


def live_macro_historical(db_path, kind, before):
    """Use only *earlier* calendar events (exclude current and future samples)."""
    with sqlite3.connect(db_path,timeout=30) as conn:
        history_init_db(conn)
        rows = conn.execute(
            "SELECT change_15,max_up_60,max_down_60 FROM historical_bls_study "
            "WHERE kind=? AND scheduled_utc<? ORDER BY scheduled_utc",
            (kind,before)).fetchall()
    if not rows:
        return "Сопоставимой истории ещё нет."
    return ("История {} ({} прошлых релизов): медиана BTC за 15м {:+.2f}%; "
            "|движение| ≥0,30%: {}/{}.").format(
                kind,len(rows),statistics.median(r[0] for r in rows),
                sum(abs(r[0])>=.30 for r in rows),len(rows))


def live_macro_message(db_path, eid, stage):
    """Formatted Russian updates, Kyiv timezone, prior-only historical context."""
    if stage not in LIVE_STAGE_COLUMNS:
        raise ValueError("invalid macro stage")
    with sqlite3.connect(db_path,timeout=30) as conn:
        live_macro_init(conn)
        ev = conn.execute(
            "SELECT kind,scheduled_utc,calendar_url,verified_utc FROM "
            "live_macro_events WHERE event_id=? AND cancelled=0",(eid,)).fetchone()
        price = dict(conn.execute(
            "SELECT minutes,change_pct FROM live_macro_prices WHERE event_id=?",
            (eid,)).fetchall())
    if not ev:
        raise ValueError("event not found or removed from official calendar")
    kind, scheduled, url, verified = ev
    when = dt.datetime.fromisoformat(scheduled)
    local = when.astimezone(ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M")
    historical = live_macro_historical(db_path, kind, scheduled)
    if stage == "pre":
        return (f"⏰ Через ~15 минут: {kind} США, {local} (Киев)\n"
                f"Первоисточник: {url}\n"
                f"{historical}\n"
                "Это напоминание о плановом релизе, НЕ прогноз LONG/SHORT. "
                "Повышенная волатильность возможна, но не гарантирована.")
    metrics = [1,5,15] if stage == "15m" else [1,5,15,30,60]
    readings = " | ".join(f"{h}м: {price[h]:+.2f}%" for h in metrics)
    pattern = live_macro_character(price.get(1),price.get(15))
    heading = "первые 15 минут" if stage=="15m" else "итог первого часа"
    return (f"📊 BTC/USDT Spot — {kind}, {heading}\n"
            f"Релиз: {local} (Киев)\n"
            f"Изменение от последней закрытой свечи до релиза:\n{readings}\n"
            f"Структура: {pattern}.\n"
            f"{historical}\n"
            "Источник котировок: Binance Spot 1m (закрытые свечи). "
            "Связь с новостью и направление следующего движения не доказаны.")


def live_macro_due(db_path, now=None):
    """Messages considered only in a narrow window, never delayed next-day spam."""
    now = _live_now(now)
    due=[]
    with sqlite3.connect(db_path,timeout=30) as conn:
        live_macro_init(conn)
        rows=conn.execute(
            "SELECT event_id,scheduled_utc,verified_utc,prealert_sent,"
            "report_15_sent,report_60_sent FROM live_macro_events "
            "WHERE cancelled=0 AND scheduled_utc BETWEEN ? AND ? ORDER BY scheduled_utc",
            ((now-dt.timedelta(hours=2)).isoformat(),
             (now+dt.timedelta(minutes=16)).isoformat())).fetchall()
        for eid,sched,verified,p,done15,done60 in rows:
            rel=dt.datetime.fromisoformat(sched)
            lag=(now-rel).total_seconds()
            verified_at=dt.datetime.fromisoformat(verified)
            # Prealert must be recent official calendar, must not be late.
            if not p and -900<=lag<=-600 and (now-verified_at).total_seconds()<=86400:
                due.append((eid,"pre"))
            if not done15 and 915<=lag<=3600:
                count=conn.execute(
                    "SELECT COUNT(*) FROM live_macro_prices WHERE event_id=? "
                    "AND minutes IN (1,5,15)",(eid,)).fetchone()[0]
                if count==3:
                    due.append((eid,"15m"))
            if not done60 and 3615<=lag<=7200:
                count=conn.execute(
                    "SELECT COUNT(*) FROM live_macro_prices WHERE event_id=? "
                    "AND minutes IN (1,5,15,30,60)",(eid,)).fetchone()[0]
                if count==5:
                    due.append((eid,"60m"))
    return due


def live_macro_ack(db_path, eid, stage):
    col=LIVE_STAGE_COLUMNS.get(stage)
    if col is None:
        raise ValueError("invalid stage")
    with sqlite3.connect(db_path,timeout=30) as conn:
        conn.execute(f"UPDATE live_macro_events SET {col}=1 WHERE event_id=?",(eid,))


def live_macro_status(db_path, now=None):
    now=_live_now(now)
    with sqlite3.connect(db_path,timeout=30) as conn:
        live_macro_init(conn)
        statuses=dict(conn.execute("SELECT key,value FROM live_macro_meta").fetchall())
        future=conn.execute(
            "SELECT event_id,kind,scheduled_utc,prealert_sent FROM live_macro_events "
            "WHERE cancelled=0 AND scheduled_utc>=? "
            "ORDER BY scheduled_utc LIMIT 6",(now.isoformat(),)).fetchall()
        last=conn.execute(
            "SELECT event_id,kind,scheduled_utc,prealert_sent,report_15_sent,report_60_sent,"
            "last_price_error FROM live_macro_events WHERE cancelled=0 "
            "AND scheduled_utc<? ORDER BY scheduled_utc DESC LIMIT 2",
            (now.isoformat(),)).fetchall()
    lines=["📅 Живой макрокалендарь BTC: BLS + Binance (бесплатно)"]
    sync=statuses.get("last_calendar_sync")
    if sync:
        lines.append("Последняя проверка BLS: "+dt.datetime.fromisoformat(sync)
            .astimezone(ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M"))
    else:
        lines.append("Официальное расписание ещё не загружено.")
    if statuses.get("calendar_error"):
        lines.append("BLS: "+statuses["calendar_error"])
    for eid,kind,scheduled,pre in future:
        local=dt.datetime.fromisoformat(scheduled).astimezone(
            ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M")
        lines.append(f"{local} — {kind}; предупреждение: {'отправлено' if pre else 'ожидается'}")
    for eid,kind,scheduled,pre,a,b,error in last:
        lines.append(f"Прошедший {kind}: 15м {'✓' if a else '—'}, "
                     f"60м {'✓' if b else '—'}" +
                     ("; ошибка цен: "+error if error else ""))
    if not future and not last:
        lines.append("Нет событий в сохранённом календаре. Проверка BLS при работающем боте.")
    lines.append("Отчёт по последнему релизу: /macroresult")
    return "\n".join(lines)[:3800]


def live_macro_latest(db_path, now=None):
    now=_live_now(now)
    with sqlite3.connect(db_path,timeout=30) as conn:
        live_macro_init(conn)
        ev=conn.execute(
            "SELECT event_id,kind,scheduled_utc FROM live_macro_events "
            "WHERE cancelled=0 AND scheduled_utc<=? "
            "ORDER BY scheduled_utc DESC LIMIT 1",(now.isoformat(),)).fetchone()
        if not ev:
            return "Релизов в локальном живом журнале ещё нет."
        eid,kind,sched=ev
        prices=dict(conn.execute(
            "SELECT minutes,change_pct FROM live_macro_prices WHERE event_id=?",
            (eid,)).fetchall())
    local=dt.datetime.fromisoformat(sched).astimezone(
        ZoneInfo("Europe/Kyiv")).strftime("%d.%m.%Y %H:%M")
    values=" | ".join(f"{h}м: {prices[h]:+.2f}%" if h in prices else f"{h}м: ещё нет"
                    for h in LIVE_HORIZONS)
    pattern=live_macro_character(prices.get(1),prices.get(15))
    return (f"📈 {kind} — {local} (Киев)\nBTCUSDT Spot: {values}\n"
            f"Первый импульс и 15м: {pattern}.\n"
            "Данные Binance 1m, наблюдение — не торговый сигнал.")

