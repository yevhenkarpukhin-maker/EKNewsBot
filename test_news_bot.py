"""Autonomous offline regression tests for v4; uses no Telegram/API tokens."""
import datetime as dt
import json
import io
import zipfile
import hashlib
import updater
import urllib.error
import os
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

import news_bot as n
import impact_engine as impact
macro = impact.macro

RSS = b'''<rss version="2.0"><channel><title>Test</title><item><title>Fed issues FOMC statement: rate cut</title><link>https://example.org/first</link><pubDate>Wed, 18 Dec 2024 19:00:00 GMT</pubDate><description>Federal Reserve cuts interest rates</description></item></channel></rss>'''
ATOM = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Trump announces a 90 day tariff pause</title><link rel="alternate" href="https://example.org/story"/><published>2025-04-09T17:18:00Z</published></entry></feed>'''


def main():
    assertions = 0
    # v5.2: readable report uses ONLY persisted observed values.
    with tempfile.TemporaryDirectory() as work:
        db=Path(work)/"readable.sqlite3"
        moment=dt.datetime(2026,12,3,15,30,tzinfo=dt.timezone.utc)
        with sqlite3.connect(db) as conn:
            impact.radar_init_db(conn)
            impact.live_macro_init(conn)
            conn.execute("""CREATE TABLE stories (
                id INTEGER PRIMARY KEY, title TEXT,source TEXT,source_kind TEXT,
                published TEXT,first_seen TEXT,link TEXT)""")
            pub=(moment-dt.timedelta(minutes=12)).isoformat()
            seen=(moment-dt.timedelta(minutes=11)).isoformat()
            conn.execute("INSERT INTO stories VALUES(?,?,?,?,?,?,?)",
                (1,'Federal Reserve discusses rates','Federal Reserve',
                 'primary',pub,seen,'https://www.federalreserve.gov/'))
        impact.radar_store_discussions(db,'Hacker News Bitcoin',[
            {"title":"Bitcoin bearish selloff","published":pub,
             "link":"https://news.ycombinator.com/item?id=12345"}
        ],moment)
        sample=dict(price=52000.0,change5=-.60,change15=.40,
                    volume_ratio=2.45,buy_share=.28,closed=[])
        context=dict(news_score=0,news_sources=0,disc_score=-1,evidence=[])
        impact.radar_snapshot(db,sample,context,moment)
        report=impact.radar_text(db,moment)
        assert "ЦЕНА УЖЕ ПАДАЕТ" in report; assertions+=1
        assert "5 минут: -0.60% | 15 минут: +0.40%" in report; assertions+=1
        assert "Направления 5м и 15м расходятся" in report; assertions+=1
        assert "📰 НОВОСТИ ЗА 90 МИНУТ" in report; assertions+=1
        assert "Federal Reserve" in report and "https://www.federalreserve.gov/" in report; assertions+=1
        assert "💬 ОБСУЖДЕНИЯ" in report and "Проверка исходов" in report; assertions+=1
        assert "не предупреждение ДО падения" in report; assertions+=1
        assert len(report)<3900; assertions+=1
        assert "Данные устарели" not in report; assertions+=1
        old=impact.radar_text(db,moment+dt.timedelta(minutes=8))
        assert "Замер устарел" in old; assertions+=1
        assert n._digest_due(60,moment.isoformat(),moment+dt.timedelta(minutes=59)) is False; assertions+=1
        assert n._digest_due(60,moment.isoformat(),moment+dt.timedelta(minutes=61)) is True; assertions+=1
        assert n._digest_due(60,None,moment) is False; assertions+=1
        assert n._digest_due(13,moment.isoformat(),moment+dt.timedelta(hours=1)) is False; assertions+=1

    # v5.1: self-adjusting, persistent research monitor -- offline fixtures.
    with tempfile.TemporaryDirectory() as tmp:
        db=Path(tmp)/"stable_settings.db"
        clock=dt.datetime(2026,12,3,14,0,10,tzinfo=dt.timezone.utc)
        assert impact.radar_get_mode(db)=="auto"; assertions+=1
        assert impact.radar_set_mode(db,"quiet")=="quiet"; assertions+=1
        assert impact.radar_get_mode(db)=="quiet"; assertions+=1
        try:
            impact.radar_set_mode(db,"aggressive; DELETE FROM radar_alerts")
            raise AssertionError("Unvalidated mode was allowed")
        except ValueError:
            assertions+=1
        assert impact.radar_get_mode(db)=="quiet"; assertions+=1
        impact.radar_set_mode(db,"auto")
        assert "Автоматическая" in impact.radar_settings_text(db); assertions+=1

        # 1m closed bars: quiet BTC, 3 unusually busy minutes,
        # seller-initiated quote volume increases while price stays flat.
        base=int(clock.timestamp())//60
        candles=[]
        for step in range(-90,0):
            ratio=4.5 if step>=-3 else 1.0
            share=.20 if step>=-3 else .50
            candle_volume=100.0*ratio
            candles.append(((base+step)*60000,100.0,candle_volume,
                            candle_volume*share))
        observed=dict(price=100.0,change5=0.0,change15=0.0,
                      volume_ratio=2.0,buy_share=.20,closed=candles)
        empty=dict(news_score=0.,news_sources=0,disc_score=0,evidence=[])
        pressure=impact.radar_pressure_metrics(observed)
        assert pressure is not None and pressure["volume3_ratio"]>=4.4; assertions+=1
        assert pressure["buy3_share"]==.20 and pressure["sustained"]==3; assertions+=1
        assert impact.radar_decide(observed,empty)[0]=="pressure_down"; assertions+=1
        assert impact.radar_decide(observed,empty,"quiet")[0]=="pressure_down"; assertions+=1
        upbars=[(ts,close,vol,vol*(.8 if i>=87 else .5))
                for i,(ts,close,vol,buy) in enumerate(candles)]
        upmarket=dict(observed,closed=upbars,buy_share=.8)
        assert impact.radar_decide(upmarket,empty)[0]=="pressure_up"; assertions+=1
        # Price already moved; cannot claim this as a pre-move observation.
        moved=dict(observed,change5=-.61,change15=-1.1)
        assert impact.radar_decide(moved,empty)[0]=="move_down"; assertions+=1
        # Null/too short candle history must not become an arbitrary direction.
        short=dict(observed,closed=candles[-5:])
        assert impact.radar_pressure_state(short,empty) is None; assertions+=1
        impact.radar_snapshot(db,observed,empty,clock)
        assert impact.radar_should_alert(db,clock) is None; assertions+=1
        second=clock+dt.timedelta(seconds=95)
        impact.radar_snapshot(db,observed,empty,second)
        assert impact.radar_should_alert(db,second)=="pressure_down"; assertions+=1
        assert "давление продавцов" in impact.radar_text(db,second).lower(); assertions+=1
        impact.radar_alert_ack(db,"pressure_down","Исследовательское предупреждение",
                               100.0,second)
        assert impact.radar_should_alert(db,second) is None; assertions+=1
        assert "pressure_down" in impact.radar_health_text(db,second); assertions+=1
        impact.radar_set_mode(db,"sensitive")
        assert impact.radar_get_mode(db)=="sensitive"; assertions+=1
        # Restart simulation: settings survive reopening file-based SQLite.
        with sqlite3.connect(db) as check:
            mode=check.execute("SELECT value FROM radar_settings WHERE key='mode'").fetchone()
        assert mode==("sensitive",); assertions+=1
        impact.radar_set_mode(db,"auto")

    # v5.0.2 Mastodon: RSS can be empty/invalid while public API is usable.
    empty_feed=b'<rss version="2.0"><channel><title>No recent posts</title></channel></rss>'
    tag_payload=[{
        "created_at":"2026-12-03T13:10:00Z",
        "content":"<p>BTC bearish, sellers appear active</p>",
        "url":"https://mastodon.social/@markets/114200",
        "account":{"bot":False},
        "sensitive":False,"reblog":None
    },{
        "created_at":"2026-12-03T13:09:00Z",
        "content":"<p>bitcoin bullish guaranteed profits</p>",
        "url":"https://mastodon.social/@spam/114201",
        "account":{"bot":True},
        "sensitive":False,"reblog":None
    }]
    def mastodon_fallback_fixture(url,timeout=11):
        if url.endswith(".rss"): return empty_feed
        if "/api/v1/timelines/tag/bitcoin" in url:
            return json.dumps(tag_payload).encode("utf-8")
        raise AssertionError("Unexpected URL from Mastodon fallback")
    with patch.object(n,"http_get",side_effect=mastodon_fallback_fixture):
        label,entries,error=n._fetch_discussion_source(
            ("Mastodon #Bitcoin","https://mastodon.social/tags/bitcoin.rss"))
        assert error is None and label=="Mastodon #Bitcoin" and len(entries)==1; assertions+=1
        assert "bearish" in entries[0]["title"] and entries[0]["published"].endswith("+00:00"); assertions+=1
        assert "https://mastodon.social/" in entries[0]["link"]; assertions+=1
    # Legitimate RSS with zero items stays accessible even if API preview disabled.
    def mastodon_empty_fixture(url,timeout=11):
        if url.endswith(".rss"): return empty_feed
        raise urllib.error.HTTPError(url,401,"Unauthorized",{},None)
    with patch.object(n,"http_get",side_effect=mastodon_empty_fixture):
        name,entries,error=n._fetch_discussion_source(
            ("Mastodon #Crypto","https://mastodon.social/tags/crypto.rss"))
        assert not entries and error is None; assertions+=1
    # Two inaccessible channels report safe error categories, no fabricated posts.
    def mastodon_unavailable_fixture(url,timeout=11):
        raise urllib.error.HTTPError(url,403,"Forbidden",{},None)
    with patch.object(n,"http_get",side_effect=mastodon_unavailable_fixture):
        name,entries,error=n._fetch_discussion_source(
            ("Mastodon #Bitcoin","https://mastodon.social/tags/bitcoin.rss"))
        assert not entries and "Mastodon API: HTTP 403" in error; assertions+=1

    # v5.0.1: show concrete provider failure; HN public JSON fallback.
    def fake_social_http(url, timeout=11):
        if "hnrss.org" in url:
            raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, None)
        if "hn.algolia.com" in url:
            return json.dumps({"hits":[{
                "objectID": "12345", "title": "Bitcoin bearish sentiment",
                "created_at": "2026-12-03T12:00:00Z", "url":"https://example.org/story"
            }]}).encode()
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
    with patch.object(n, "http_get", side_effect=fake_social_http):
        label, items, error=n._fetch_discussion_source(
            ("Hacker News Bitcoin","https://hnrss.org/newest?q=bitcoin"))
        assert label=="Hacker News Bitcoin" and len(items)==1 and error is None; assertions+=1
        assert items[0]["link"]=="https://news.ycombinator.com/item?id=12345"; assertions+=1
        label, items, error=n._fetch_discussion_source(
            ("Mastodon #Bitcoin","https://mastodon.social/tags/bitcoin.rss"))
        assert not items and "HTTP 403" in error; assertions+=1
    with tempfile.TemporaryDirectory() as source_folder:
        source_db=Path(source_folder)/"feeds.sqlite3"
        with sqlite3.connect(source_db) as con:
            impact.radar_init_db(con)
            con.execute("CREATE TABLE stories(first_seen TEXT,source TEXT)")
        impact.radar_store_discussions(
            source_db,"Mastodon #Bitcoin",[],dt.datetime.now(dt.timezone.utc),
            error="HTTP 403 (источник ограничил запросы)")
        status=impact.radar_sources_text(source_db)
        assert "HTTP 403" in status; assertions+=1


    # v5 context radar: completely offline, no API account or trade execution.
    with tempfile.TemporaryDirectory() as workdir:
        path=Path(workdir)/'radar.sqlite3'
        now=dt.datetime(2026,12,3,13,0,5,tzinfo=dt.timezone.utc)
        with sqlite3.connect(path) as conn:
            impact.radar_init_db(conn)
            impact.live_macro_init(conn)
            conn.execute("""CREATE TABLE stories (
                title TEXT,source TEXT,source_kind TEXT,first_seen TEXT,
                published TEXT,topic TEXT)""")
            first=(now-dt.timedelta(minutes=11)).isoformat()
            published=(now-dt.timedelta(minutes=12)).isoformat()
            conn.execute("INSERT INTO stories VALUES(?,?,?,?,?,?)",
                ('Trump imposes additional tariffs on imports', 'Official A',
                 'primary',first,published,'Тарифы / торговля'))
            conn.execute("INSERT INTO stories VALUES(?,?,?,?,?,?)",
                ('US imposes new retaliatory tariffs on international trade', 'Official B',
                 'primary',first,published,'Тарифы / торговля'))
        assert impact.radar_social_bias('BTC is bullish')==1; assertions+=1
        assert impact.radar_social_bias('BTC bearish and dumping')==-1; assertions+=1
        assert impact.radar_social_bias('Buy my guaranteed profit airdrop!')==0; assertions+=1
        social=[{'title':'BTC bearish mood', 'published':(now-dt.timedelta(minutes=5)).isoformat(),
                 'link':'https://example.org/community/a'},
                {'title':'BTC bearish old archive', 'published':(now-dt.timedelta(days=1)).isoformat(),
                 'link':'https://example.org/community/b'}]
        assert impact.radar_store_discussions(path,'Mastodon #Bitcoin',social,now)==1; assertions+=1
        assert impact.radar_store_discussions(path,'Mastodon #Bitcoin',social,now)==0; assertions+=1
        context=impact.radar_context(path,now)
        assert context['news_score']<=-1.8 and context['news_sources']>=1; assertions+=1
        assert context['disc_count']==1; assertions+=1
        minute=int(now.timestamp())//60
        raw=[]
        for m in range(minute-100,minute):
            quote=300.0 if m>=minute-5 else 100.0
            close=100.0
            raw.append([m*60000,'100','101','99',str(close),'0',
                        m*60000+59999,str(quote),1,
                        '0',str(quote*.30)])
        def price_fixture(url, limit, timeout):
            assert 'data-api.binance.vision' in url
            return json.dumps(raw).encode()
        market=impact.radar_market(now,fetch=price_fixture)
        assert market['price']==100.0; assertions+=1
        assert market['volume_ratio']>=2.9; assertions+=1
        assert abs(market['buy_share']-.30)<.001; assertions+=1
        state,note=impact.radar_decide(market,context)
        assert state=='early_down'; assertions+=1
        impact.radar_snapshot(path,market,context,now)
        assert impact.radar_should_alert(path,now) is None; assertions+=1
        at2=now+dt.timedelta(seconds=95)
        impact.radar_snapshot(path,market,context,at2)
        assert impact.radar_should_alert(path,at2)=='early_down'; assertions+=1
        text=impact.radar_text(path,at2)
        assert 'Нарастание негативного' in text and 'НЕ' not in text[:50]; assertions+=1
        impact.radar_alert_ack(path,'early_down','Тест',market['price'],at2)
        assert impact.radar_should_alert(path,at2) is None; assertions+=1
        assert 'Предупреждений сохранено: 1' in impact.radar_research_text(path); assertions+=1
        assert 'Mastodon #Bitcoin' in impact.radar_sources_text(path,at2); assertions+=1
        # Once BTC is already moving, classify as observed motion, not "early".
        moved=dict(market,change5=-.70,change15=-1.15)
        assert impact.radar_decide(moved,context)[0]=='move_down'; assertions+=1
        no_news=dict(context,news_score=0.0,news_sources=0)
        assert impact.radar_decide(market,no_news)[0]=='quiet'; assertions+=1
        try:
            impact.radar_market(now+dt.timedelta(minutes=7),fetch=price_fixture)
            raise AssertionError('stale Binance quote counted as live')
        except ValueError:
            assertions+=1


    # v4.4: scheduled BLS warnings + closed-candle measurements, offline only.
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder) / 'live_macro.db'
        event_time = dt.datetime(2026,12,4,13,30,tzinfo=dt.timezone.utc)
        start = event_time - dt.timedelta(minutes=15)
        bls = b'<html><body>Friday, December 4, 2026 08:30 AM Employment Situation for November 2026</body></html>'
        def fake_bls(url,cap,timeout):
            return bls
        result = impact.live_macro_refresh(db,start,fetch=fake_bls)
        eid='BLS-NFP-2026-12-04'
        assert result['verified']==1; assertions+=1
        assert impact.live_macro_due(db,start)==[(eid,'pre')]; assertions+=1
        msg=impact.live_macro_message(db,eid,'pre')
        assert '15 минут' in msg and '15:30' in msg and 'не прогноз long/short' in msg.lower(); assertions+=1
        impact.live_macro_ack(db,eid,'pre')
        assert impact.live_macro_due(db,start)==[]; assertions+=1
        # Spot API fixture includes FUTURE candles, which must be ignored.
        minute=int(event_time.timestamp())//60
        bars=[]
        for m in range(minute-2,minute+62):
            price=100.0
            if m==minute: price=100.2
            if m==minute+4: price=100.4
            if m==minute+14: price=99.7
            if m==minute+29: price=99.8
            if m==minute+59: price=100.5
            bars.append([m*60000,str(price),str(price+.1),str(price-.1),str(price),
                         '10',m*60000+59999,'1000','1','1','1','0'])
        def fake_prices(url,cap,timeout):
            assert 'data-api.binance.vision' in url
            return json.dumps(bars).encode()
        assert impact.live_macro_collect(db,event_time+dt.timedelta(seconds=30),fetch=fake_prices)['new_prices']==0; assertions+=1
        assert impact.live_macro_collect(db,event_time+dt.timedelta(minutes=1,seconds=6),fetch=fake_prices)['new_prices']==1; assertions+=1
        assert impact.live_macro_collect(db,event_time+dt.timedelta(minutes=15,seconds=16),fetch=fake_prices)['new_prices']==2; assertions+=1
        assert impact.live_macro_due(db,event_time+dt.timedelta(minutes=15,seconds=16))==[(eid,'15m')]; assertions+=1
        report15=impact.live_macro_message(db,eid,'15m')
        assert 'Смена направления' in report15 and '15м: -0.30%' in report15; assertions+=1
        impact.live_macro_ack(db,eid,'15m')
        assert impact.live_macro_due(db,event_time+dt.timedelta(minutes=15,seconds=17))==[]; assertions+=1
        assert impact.live_macro_collect(db,event_time+dt.timedelta(minutes=60,seconds=16),fetch=fake_prices)['new_prices']==2; assertions+=1
        report60=impact.live_macro_message(db,eid,'60m')
        assert '60м: +0.50%' in report60 and '30м: -0.20%' in report60; assertions+=1
        assert impact.live_macro_due(db,event_time+dt.timedelta(minutes=60,seconds=16))==[(eid,'60m')]; assertions+=1
        impact.live_macro_ack(db,eid,'60m')
        assert impact.live_macro_due(db,event_time+dt.timedelta(minutes=60,seconds=18))==[]; assertions+=1
        with sqlite3.connect(db) as conn:
            saved=conn.execute('SELECT minutes FROM live_macro_prices ORDER BY minutes').fetchall()
        assert saved==[(1,),(5,),(15,),(30,),(60,)]; assertions+=1
        assert 'NFP' in impact.live_macro_latest(db,event_time+dt.timedelta(minutes=61)); assertions+=1
        assert 'NFP' in impact.live_macro_status(db,start); assertions+=1
        assert impact.live_macro_due(db,event_time-dt.timedelta(minutes=5))==[]; assertions+=1
        # Scheduled event removed from the verified calendar must not alert.
        with sqlite3.connect(db) as conn:
            conn.execute('INSERT INTO live_macro_events '
                '(event_id,kind,scheduled_utc,calendar_url,verified_utc) VALUES(?,?,?,?,?)',
                ('BLS-PPI-2026-12-15','PPI','2026-12-15T13:30:00+00:00',
                 'https://www.bls.gov/schedule/2026/',start.isoformat()))
        impact.live_macro_refresh(db,start,fetch=fake_bls)
        with sqlite3.connect(db) as conn:
            cancelled=conn.execute(
                "SELECT cancelled FROM live_macro_events WHERE event_id='BLS-PPI-2026-12-15'").fetchone()[0]
        assert cancelled==1; assertions+=1
        # Network outage must never invent a calendar event.
        with tempfile.TemporaryDirectory() as failed_folder:
            failed_db=Path(failed_folder)/'failed.db'
            def failed_calendar(url,cap,timeout): raise OSError('offline')
            failed=impact.live_macro_refresh(failed_db,start,fetch=failed_calendar)
            assert failed['verified']==0; assertions+=1
            assert 'Недоступен' in impact.live_macro_status(failed_db,start); assertions+=1

    # Free mode does not use a licensed source or invent direction.
    with tempfile.TemporaryDirectory() as tempdir:
        db=Path(tempdir)/'macro_free.db'
        with sqlite3.connect(db) as conn:
            impact.history_init_db(conn)
            for k,r in enumerate(('CPI','NFP','PPI')):
                d='2026-10-0{}'.format(k+1)
                conn.execute(
                    'INSERT INTO historical_bls_study '
                    '(event_id,kind,scheduled_utc,calendar_url,measured_utc,baseline,'
                    'change_1,change_5,change_15,change_30,change_60,max_up_60,max_down_60,median_abs_1m_before)'
                    ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('BLS-'+r+'-'+d,r,d+'T12:30:00+00:00',
                     'https://www.bls.gov/schedule/2026/',d+'T13:30:00+00:00',
                     100000,.11,.19,.33,.40,.12,.65,-.27,.05))
        report=impact.free_macro_summary(db)
        assert 'CPI — 1 событий' in report and 'NFP — 1 событий' in report; assertions+=1
        assert 'НЕ сигнал LONG/SHORT' in report and '+0.33%' in report; assertions+=1
        assert 'ключ' not in report.lower(); assertions+=1
        schedule=('<html><body>Friday, December 4, 2026 08:30 AM '
                  'Employment Situation for November 2026</body></html>').encode()
        now=dt.datetime(2026,12,2,15,30,tzinfo=dt.timezone.utc)
        def calendar_fixture(url,cap,timeout): return schedule
        nxt=impact.free_next_macro(now,fetch=calendar_fixture)
        assert '04.12.2026 15:30' in nxt and 'NFP' in nxt; assertions+=1
        def inaccessible(url,cap,timeout): raise OSError('offline')
        no_calendar=impact.free_next_macro(now,fetch=inaccessible)
        assert 'не удалось проверить' in no_calendar; assertions+=1

    # Verify live point-in-time snapshots without a real API key.
    with tempfile.TemporaryDirectory() as folder:
        db = Path(folder)/'te_snapshots.db'
        with sqlite3.connect(db) as conn:
            impact.te_init_db(conn)
        now = dt.datetime(2026,12,2,15,30,tzinfo=dt.timezone.utc)
        schedule = ('<html><body>Friday, December 4, 2026 08:30 AM Employment Situation'
                    ' for November 2026</body></html>').encode()
        row = dict(Country='United States',Event='Non Farm Payrolls',
                   Date='2026-12-04T13:30:00',DateSpan='0',
                   Forecast='90K',TEForecast='120K',Actual='',CalendarId='123')
        def fetch_fixture(url, cap, timeout):
            if 'bls.gov' in url: return schedule
            assert 'api.tradingeconomics.com' in url
            return json.dumps([row, dict(row, Event='Core Inflation Rate MoM'),
                dict(row,Event='Inflation Rate MoM',Date='2026-12-10T13:30:00')]).encode()
        result=impact.te_poll(db,'test:key',now,fetch=fetch_fixture)
        assert result['snapshots']==1 and result['provisional']==0; assertions+=1
        with sqlite3.connect(db) as conn:
            original=conn.execute('SELECT consensus FROM te_consensus_snapshots').fetchall()
        assert original==[(90.0,)]; assertions+=1
        assert impact.te_classify_event(dict(row,Event='Core Inflation Rate MoM')) is None; assertions+=1
        assert impact.te_read_value('120K','NFP_K')==120.0; assertions+=1
        assert impact.te_read_value('0.3%','CPI_MOM')==.3; assertions+=1
        # TEForecast is proprietary, not consensus: must not backfill it.
        row['Forecast']=''; row['TEForecast']='150K'
        assert impact.te_poll(db,'test:key',now,fetch=fetch_fixture)['snapshots']==0; assertions+=1
        # Actual from TE remains provisional and never counted as verified BLS.
        row['Actual']='80K'
        late=dt.datetime(2026,12,4,13,45,tzinfo=dt.timezone.utc)
        late_result=impact.te_poll(db,'test:key',late,fetch=fetch_fixture)
        assert late_result['provisional']==1; assertions+=1
        with sqlite3.connect(db) as conn:
            macro.init_db(conn)
            assert conn.execute('SELECT COUNT(*) FROM macro_surprises').fetchone()[0]==0; assertions+=1
            assert conn.execute('SELECT COUNT(*) FROM te_provisional_actuals').fetchone()[0]==1; assertions+=1
        assert impact.te_poll(db,'',now,fetch=fetch_fixture)['enabled'] is False; assertions+=1

    # Regression: the v4.1.0 updater permits only these exact file names.
    legacy_allowed={'VERSION','news_bot.py','impact_engine.py','updater.py',
        'test_news_bot.py','README_RU.md','historical_events.csv',
        'source_catalog.csv','.env.example','install_once.sh','package_release.py'}
    assert updater.ALLOWED.issubset(legacy_allowed); assertions += 1
    assert 'macro_surprise.py' not in updater.ALLOWED; assertions += 1
    assert callable(n.macro.validate) and n.macro is impact.macro; assertions += 1
    # Surprise measurements are never accepted unless consensus predates release.
    with tempfile.TemporaryDirectory() as tmp:
        import csv
        path = Path(tmp)/'study.db'
        event = 'BLS-CPI-2025-08-12'
        when = '2025-08-12T12:30:00+00:00'
        with sqlite3.connect(path) as conn:
            impact.history_init_db(conn)
            macro.init_db(conn)
            conn.execute('INSERT INTO historical_bls_study '
                '(event_id,kind,scheduled_utc,calendar_url,measured_utc,baseline,'
                'change_1,change_5,change_15,change_30,change_60,max_up_60,max_down_60,median_abs_1m_before)'
                ' VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (event,'CPI',when,'https://www.bls.gov/schedule/2025/',when,
                 100000,.1,.2,.3,.3,.4,.6,-.4,.05))
        sample = dict(event_id=event,metric='CPI_MOM',actual='0.4',consensus='0.3',
            unit='pct_mom',consensus_asof_utc='2025-08-12T12:00:00+00:00',
            actual_seen_utc='2025-08-12T12:31:00+00:00',
            consensus_source='https://tradingeconomics.com/calendar',
            actual_source='https://www.bls.gov/news.release/archives/cpi_08122025.htm')
        with sqlite3.connect(path) as conn:
            row=macro.validate(sample,conn,now=dt.datetime(2025,8,13,tzinfo=dt.timezone.utc))
            assert abs(row[4]-.1)<1e-8; assertions+=1
            late=dict(sample,consensus_asof_utc=when)
            try:
                macro.validate(late,conn,now=dt.datetime(2025,8,13,tzinfo=dt.timezone.utc))
                raise AssertionError('Future consensus accepted')
            except macro.SurpriseError:
                assertions+=1
            wrong=dict(sample,unit='thousands')
            try:
                macro.validate(wrong,conn,now=dt.datetime(2025,8,13,tzinfo=dt.timezone.utc))
                raise AssertionError('Invalid CPI unit accepted')
            except macro.SurpriseError:
                assertions+=1
        csvpath=Path(tmp)/'macro_surprises.csv'
        with csvpath.open('w',encoding='utf-8',newline='') as fp:
            writer=csv.DictWriter(fp,fieldnames=macro.FIELDS)
            writer.writeheader()
            writer.writerow(sample)
            writer.writerow(late)
        imported=macro.import_file(path,csvpath,now=dt.datetime(2025,8,13,tzinfo=dt.timezone.utc))
        assert imported['accepted']==1 and imported['rejected']==1; assertions+=1
        assert macro.import_file(path,csvpath,now=dt.datetime(2025,8,13,tzinfo=dt.timezone.utc))['accepted']==0; assertions+=1
        assert 'CPI_MOM' in macro.report(path) and 'НЕДОСТАТОЧНО ДАННЫХ' in macro.report(path); assertions+=1
    with tempfile.TemporaryDirectory() as tmp:
        blank=Path(tmp)/'blank.db'
        with sqlite3.connect(blank) as conn:
            impact.history_init_db(conn)
        assert 'НЕТ' in macro.report(blank); assertions+=1

    assert any(name == "ФРС США — монетарная политика" and kind == "primary" for name,url,kind in n.FEEDS); assertions += 1
    sample = ('<html><body><table><tr><td>Friday, August 1, 2025</td>'
              '<td>08:30 AM</td><td>Employment Situation for July 2025</td>'
              '</tr></table></body></html>')
    events = impact.history_parse_calendar(sample, 2025)
    assert len(events) == 1 and events[0][1] == "NFP"; assertions += 1
    assert events[0][2].isoformat() == "2025-08-01T12:30:00+00:00"; assertions += 1
    assert impact.history_parse_calendar(sample, 2026) == []; assertions += 1
    assert impact._history_stamp_ms(1735689600000000) == 1735689600000; assertions += 1
    minute = int(events[0][2].timestamp()) // 60
    bars = {i:(100., 101., 99., 100.+(i-minute+1)*.1) for i in range(minute-65, minute+65)}
    studied = impact.history_measure(events[0][2], bars)
    assert studied and abs(studied[0] - 100.) < 1e-9; assertions += 1
    assert abs(studied[3] - 1.5) < 1e-9; assertions += 1
    del bars[minute+59]
    assert impact.history_measure(events[0][2], bars) is None; assertions += 1
    r = n.parse_rss(RSS)
    assert len(r) == 1 and r[0]['published'] == '2024-12-18T19:00:00+00:00'; assertions += 1
    assert n.classify(r[0]['title'], r[0]['summary'], 'ФРС США')[1] >= 4; assertions += 1
    a = n.parse_rss(ATOM)
    assert len(a) == 1 and a[0]['link'] == 'https://example.org/story'; assertions += 1
    assert n.classify(a[0]['title'], '', 'Белый дом')[1] >= 4; assertions += 1
    assert n.similarity('Trump announces tariffs China', 'China tariffs announced by Trump') > .50; assertions += 1
    assert n.classify('Easy pie recipe', 'without flour', 'CoinDesk') == (None, 0); assertions += 1
    # Non-breaking legal advice about tariff compliance must not trigger alerts.
    tariff_article = 'Tariff-ied! – Tariff Stacking: Managing Multiple Duties and Mitigating Import Costs - JD Supra'
    assert n.classify(tariff_article, '', 'Google News: геополитика') == ('Тарифы / торговля', 2); assertions += 1
    assert n.classify('How to prepare for the next Fed meeting', '', 'Google News: ставки и инфляция')[1] <= 2; assertions += 1
    # Actual new tariff action must still get high priority.
    assert n.classify('US imposes new 100% tariffs on imports', '', 'Google News: геополитика')[1] >= 4; assertions += 1
    assert n.impact.scenario('Iran warns it may launch missile attack').direction == 'neutral'; assertions += 1

    # Kyiv winter +2 hours / summer +3 hours; also correct across Kyiv DST switch.
    assert n.kyiv_time('2026-12-02T13:00:00+00:00') == '02.12.2026 15:00:00 (Киев)'; assertions += 1
    assert n.kyiv_time('2026-07-02T13:00:00+00:00') == '02.07.2026 16:00:00 (Киев)'; assertions += 1
    assert n.feed_lag('2026-12-02T13:07:48+00:00','2026-12-02T13:26:03+00:00') == '18 мин. 15 сек.'; assertions += 1
    assert 'не определить' in n.feed_lag(None,'2026-12-02T13:26:03+00:00'); assertions += 1

    assert impact.scenario('Trump announces 90 day tariff pause').direction == 'up'; assertions += 1
    assert impact.scenario('US imposes additional 100% tariffs').direction == 'down'; assertions += 1
    assert impact.scenario('Iran warns it may launch missile attack').direction == 'neutral'; assertions += 1
    assert impact.scenario('Consumer price index comes in hotter than expected').direction == 'down'; assertions += 1
    assert impact.scenario('NFP preview: inflation might rise').direction == 'neutral'; assertions += 1
    assert impact.scenario("Trump-linked USD1’s administrator moves $28 million out of Binance hacker’s wallet").direction == 'neutral'; assertions += 1
    assert impact.scenario("Binance hacker's wallet transfers $28m to exchange").tag == 'crypto_wallet_transfer'; assertions += 1
    assert impact.scenario('Binance exchange hacked again with stolen assets').direction == 'down'; assertions += 1
    assert n.classify("Trump-linked USD1’s administrator moves $28 million out of Binance hacker’s wallet", '', 'CoinDesk')[1] <= 3; assertions += 1
    assert impact.evaluate([0.3]*4)['direction'] == 'neutral'; assertions += 1
    assert impact.evaluate([0.3]*25)['direction'] == 'up'; assertions += 1
    assert impact.evaluate([-0.3]*25)['direction'] == 'down'; assertions += 1
    assert impact.wilson_interval(0, 25)[0] == 0; assertions += 1

    with tempfile.TemporaryDirectory() as folder:
        n.DB_PATH = Path(folder) / 'news_test.sqlite3'
        # Create v1 schema to verify migration adds columns without deleting old state.
        with sqlite3.connect(n.DB_PATH) as conn:
            conn.execute('CREATE TABLE feed_state(source TEXT PRIMARY KEY, baseline_done INTEGER NOT NULL DEFAULT 0, last_success TEXT, last_error TEXT)')
            conn.execute("INSERT INTO feed_state(source,baseline_done) VALUES('ФРС США',1)")
        n.init_db()
        with sqlite3.connect(n.DB_PATH) as conn:
            cols = {x[1] for x in conn.execute('PRAGMA table_info(feed_state)')}
            assert {'next_check','retry_streak'}.issubset(cols); assertions += 1
            assert conn.execute("SELECT baseline_done FROM feed_state WHERE source='ФРС США'").fetchone()[0] == 1; assertions += 1

        with patch.object(n, 'http_get', return_value=json.dumps({
                'responseStatus':200, 'responseData':{'translatedText':'ФРС снизила ставку'}
            }).encode('utf8')):
            assert n.translate_headline('Fed cuts rates') == 'ФРС снизила ставку'; assertions += 1
            assert n.translate_headline('Fed cuts rates') == 'ФРС снизила ставку'; assertions += 1
            with sqlite3.connect(n.DB_PATH) as conn:
                assert conn.execute('SELECT COUNT(*) FROM headline_translations').fetchone()[0] == 1; assertions += 1

        with sqlite3.connect(n.DB_PATH) as conn:
            conn.execute('INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES(?,?,?,?,?,?,?,?,?)',
                         ('Ставки / ФРС','Fed cuts rates','ФРС США','primary','2026-12-02T13:26:03+00:00','2026-12-02T13:07:48+00:00','https://example.org',5,1))
            conn.execute('INSERT INTO appearances(uid,story_id,source,headline,published,detected,link) VALUES(?,?,?,?,?,?,?)',
                         ('h',1,'ФРС США','Fed cuts rates','2026-12-02T13:07:48+00:00','2026-12-02T13:26:03+00:00','https://example.org'))
        headline = n.news_message(1)
        assert '15:26:03 (Киев)' in headline and '18 мин. 15 сек.' in headline; assertions += 1
        assert 'ФРС снизила ставку' in headline and 'Fed cuts rates' in headline; assertions += 1
        assert 'ФРС США' in n.trace_text(1); assertions += 1

        # Simulate published Binance 1-minute candles without network, 1m +0.1%.
        def candles():
            origin = int(dt.datetime(2026,12,2,13,26,tzinfo=n.UTC).timestamp() * 1000)
            return [[origin + minute*60000, '100000','100200','99900',str(100000 + 100*minute), '10',
                     origin + (minute+1)*60000-1] for minute in range(65)]
        # Direct candle math; actual polling must not insert future target candles.
        cs = candles()
        assert float(cs[1][4]) / float(cs[0][1]) * 100 - 100 == .1 or abs(float(cs[1][4]) / float(cs[0][1]) * 100 - 100 - .1) < 1e-8
        assertions += 1

        # Forecast is snapshotted before subsequent price movement is known.
        with sqlite3.connect(n.DB_PATH) as conn:
            conn.execute('INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES (?,?,?,?,?,?,?,?,?)',
                ('Тарифы / торговля','Trump announces 90 day tariff pause','Белый дом','primary',
                 '2026-12-02T13:26:03+00:00','2026-12-02T13:25:00+00:00','https://example.org/tariff',5,1))
            target_id=conn.execute('SELECT MAX(id) FROM stories').fetchone()[0]
            for i in range(25):
                t=dt.datetime(2026,10,15,tzinfo=n.UTC)+dt.timedelta(days=i)
                cur=conn.execute('INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES(?,?,?,?,?,?,?,?,?)',
                    ('Тарифы / торговля',f'Trump announces tariff pause case {i}','Белый дом','primary',
                     n.iso(t),n.iso(t),'https://example.org/'+str(i),5,1))
                conn.execute('INSERT INTO btc_reactions(story_id,minutes,baseline,price,change_pct,candle_open) VALUES (?,?,?,?,?,?)',
                             (cur.lastrowid,15,100000,100250,0.25,n.iso(t+dt.timedelta(minutes=15))))
            # Look-ahead event: after current event must NOT affect prior-analog count.
            later=dt.datetime(2026,12,3,tzinfo=n.UTC)
            cur=conn.execute('INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES(?,?,?,?,?,?,?,?,?)',
                    ('Тарифы / торговля','Trump announces tariff pause late','Белый дом','primary',
                     n.iso(later),n.iso(later),'https://example.org/later',5,1))
            conn.execute('INSERT INTO btc_reactions(story_id,minutes,baseline,price,change_pct,candle_open) VALUES(?,?,?,?,?,?)',
                         (cur.lastrowid,15,100000,95000,-5,n.iso(later+dt.timedelta(minutes=15))))
        testf=n.compute_forecast(target_id)
        assert testf['n']==25 and testf['observed']=='up'; assertions += 1
        gate=n.strict_signal(target_id)
        assert gate['allowed'] and gate['side']=='LONG' and gate['n']==25; assertions += 1
        assert 'LONG' in n.strict_signal_message(target_id, gate); assertions += 1
        assert '\n' in n.strict_signal_message(target_id, gate) and r'\n' not in n.strict_signal_message(target_id, gate); assertions += 1
        # Same category, no measured analogs -> abstain rather than guessing.
        assert not n.strict_signal(1)['allowed']; assertions += 1
        assert 'Исторический пример (2025-04-09)' in testf['text']; assertions += 1
        snapshot=n.frozen_forecast(target_id)
        assert snapshot == n.frozen_forecast(target_id); assertions += 1
        with sqlite3.connect(n.DB_PATH) as conn:
            assert conn.execute('SELECT COUNT(*) FROM forecast_snapshots WHERE story_id=?',(target_id,)).fetchone()[0]==1; assertions += 1
        assert 'Статистический уклон: рост' in n.forecast_text(target_id); assertions += 1
        assert 'Проверка сценариев' in n.forecast_stats_text(); assertions += 1
        assert 'ОЦЕНКА' in n.news_message(target_id); assertions += 1
        assert 'Исторические аналоги BTC' in n.compute_forecast(1)['text']; assertions += 1
        conn=sqlite3.connect(n.DB_PATH)
        try:
            conn.execute('INSERT INTO stories(topic,title,source,source_kind,first_seen,published,link,priority,alerted) VALUES(?,?,?,?,?,?,?,?,?)',
               ('Тарифы / торговля','US imposes additional 100% tariffs','Google News: геополитика','aggregator',
                '2026-12-02T13:26:03+00:00','2026-12-02T13:25:00+00:00','https://example.org/another',5,1))
            sid=conn.execute('SELECT MAX(id) FROM stories').fetchone()[0]
            conn.commit()
        finally:
            conn.close()
        result=n.compute_forecast(sid)
        assert result['scenario']=='neutral' and 'Если факт подтвердится' in result['text']; assertions += 1

    # Update component: no untrusted path, secrets, malformed repo, rollback on failures.
    assert updater.version_tuple('4.0.0') > updater.version_tuple('3.9.9'); assertions += 1
    assert updater.release_url('owner/NewsBot', 'manifest.json').startswith('https://github.com/owner/NewsBot/'); assertions += 1
    try:
        updater.repo_parts('http://evil/updates')
        assert False
    except updater.UpdateError:
        assertions += 1
    try:
        updater.validate_manifest({'version':'4.1.0','archive':updater.ARCHIVE_NAME,'sha256':'incorrect'})
        assert False
    except updater.UpdateError:
        assertions += 1
    with tempfile.TemporaryDirectory() as tmp:
        target=Path(tmp)
        release={
          'VERSION':b'4.1.0\n',
          'news_bot.py':b'print("test")\n',
          'impact_engine.py':b'pass\n',
          'updater.py':b'pass\n',
          'test_news_bot.py':b'print("passed")\n',
        }
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w') as z:
            for k,v in release.items(): z.writestr(k,v)
        data=buf.getvalue()
        manifest={'version':'4.1.0','archive':updater.ARCHIVE_NAME,'sha256':hashlib.sha256(data).hexdigest()}
        bad=io.BytesIO()
        with zipfile.ZipFile(bad,'w') as z:
            for k,v in release.items(): z.writestr(k,v)
            z.writestr('../.env',b'BOT_TOKEN=EVIL')
        try:
            updater.extract_release(bad.getvalue(),target,'4.1.0')
            assert False
        except updater.UpdateError:
            assertions += 1
        # fake network: updated code passes offline tests, .env and SQLite untouched
        (target/'VERSION').write_text('4.0.0')
        (target/'.env').write_text('BOT_TOKEN=PRIVATE')
        (target/'market_news.sqlite3').write_bytes(b'my-db-bytes')
        (target/'news_bot.py').write_text('old version')
        def mock_get(url,limit):
            return json.dumps(manifest).encode() if url.endswith('manifest.json') else data
        with patch.object(updater, 'get_bytes', side_effect=mock_get):
            r=updater.install_update('owner/NewsBot',target)
        assert r['updated'] and updater.read_version(target)=='4.1.0'; assertions += 1
        assert (target/'.env').read_text()=='BOT_TOKEN=PRIVATE'; assertions += 1
        assert (target/'market_news.sqlite3').read_bytes()==b'my-db-bytes'; assertions += 1
        assert (target/'news_bot.py').read_text().startswith('print'); assertions += 1

    print(f'✅ Все {assertions} автономных проверок v4 пройдены')

if __name__ == '__main__':
    main()
