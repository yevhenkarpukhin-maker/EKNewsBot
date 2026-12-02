#!/usr/bin/env python3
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
