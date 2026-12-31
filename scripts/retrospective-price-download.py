"""Retain public Yahoo daily prices for the declared retrospective simulation.

No signals or returns are computed here. Raw responses and exact request windows
are saved so reviewers can inspect the source and reproduce normalization.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SYMBOLS = ['MSFT', 'GOOGL', 'AMZN', 'META', 'NVDA', 'AMD', 'ORCL', 'IREN', 'SPY']
FIELDS = ['ticker', 'date', 'timestamp_utc', 'open', 'high', 'low', 'close', 'adj_close', 'volume']

def sha(data): return hashlib.sha256(data).hexdigest()
def utc(): return datetime.now(timezone.utc).isoformat()
def write(path, value): path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
def epoch(value): return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())
def clean(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def fetch(symbol, start, end, out):
    query = urllib.parse.urlencode({'period1': epoch(start), 'period2': epoch(end), 'interval': '1d', 'events': 'div,splits', 'includeAdjustedClose': 'true'})
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{query}'
    record = {'ticker': symbol, 'url': url, 'requested_start_inclusive': start, 'requested_end_exclusive': end, 'retrieved_at': utc(), 'provider': 'Yahoo Finance chart API', 'status': 'pending'}
    raw_path = out / 'raw' / (symbol + '.json')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'}), timeout=30) as response:
            raw = response.read()
            record['http_status'] = response.status
        raw_path.write_bytes(raw)
        record['raw_path'] = str(raw_path.relative_to(ROOT))
        record['raw_sha256'] = sha(raw)
        chart = json.loads(raw)['chart']
        if chart.get('error') or not chart.get('result'):
            raise ValueError('Provider returned no chart: ' + str(chart.get('error')))
        series = chart['result'][0]
        meta = series['meta']
        if meta.get('symbol') != symbol: raise ValueError('Provider symbol mismatch')
        tz = ZoneInfo(meta['exchangeTimezoneName'])
        quote = series['indicators']['quote'][0]
        adjusted = series['indicators'].get('adjclose', [{}])[0].get('adjclose', [])
        timestamps = series.get('timestamp', [])
        rows, exclusions = [], []
        for index, stamp in enumerate(timestamps):
            dt = datetime.fromtimestamp(stamp, timezone.utc)
            day = dt.astimezone(tz).date().isoformat()
            if not start <= day < end:
                exclusions.append({'date': day, 'reason': 'outside_declared_window'}); continue
            row = {'ticker': symbol, 'date': day, 'timestamp_utc': dt.isoformat()}
            for field in ['open', 'high', 'low', 'close', 'volume']:
                values = quote.get(field, [])
                row[field] = clean(values[index]) if index < len(values) else None
            row['adj_close'] = clean(adjusted[index]) if index < len(adjusted) else None
            if any(row[k] is None or row[k] <= 0 for k in ['open','high','low','close','adj_close']):
                exclusions.append({'date': day, 'reason': 'missing_or_nonpositive_price'}); continue
            if row['low'] > min(row['open'], row['close']) or row['high'] < max(row['open'],row['close']) or row['low'] > row['high']:
                raise ValueError('Inconsistent OHLC on ' + day)
            rows.append(row)
        rows.sort(key=lambda row: row['date'])
        if len({row['date'] for row in rows}) != len(rows): raise ValueError('Duplicate exchange-session dates')
        normalized_path = out / (symbol + '.json')
        normalized = {'ticker': symbol, 'currency': meta.get('currency'), 'exchange_timezone': meta['exchangeTimezoneName'], 'rows': rows, 'events': series.get('events', {}), 'source_url': url, 'retrieved_at': record['retrieved_at'], 'raw_sha256': record['raw_sha256']}
        write(normalized_path, normalized)
        buffer = io.StringIO(newline='')
        writer = csv.DictWriter(buffer, fieldnames=FIELDS, lineterminator='\n'); writer.writeheader(); writer.writerows(rows)
        csv_path = out / (symbol + '.csv'); csv_path.write_text(buffer.getvalue())
        record.update(status='available' if rows else 'empty', currency=meta.get('currency'), exchange_timezone=meta['exchangeTimezoneName'], exchange_name=meta.get('exchangeName'), instrument_type=meta.get('instrumentType'), count=len(rows), first_session=rows[0]['date'] if rows else None, last_session=rows[-1]['date'] if rows else None, normalized_path=str(normalized_path.relative_to(ROOT)), normalized_sha256=sha(normalized_path.read_bytes()), csv_path=str(csv_path.relative_to(ROOT)), csv_sha256=sha(csv_path.read_bytes()), exclusions=exclusions, dividend_event_count=len(series.get('events',{}).get('dividends',{})), split_event_count=len(series.get('events',{}).get('splits',{})))
    except urllib.error.HTTPError as exc:
        raw = exc.read(); raw_path.write_bytes(raw)
        record.update(status='unavailable', http_status=exc.code, error=str(exc), raw_path=str(raw_path.relative_to(ROOT)), raw_sha256=sha(raw))
    except Exception as exc:
        record.update(status='unavailable', error=f'{type(exc).__name__}: {exc}')
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', default='2026-08-28')
    parser.add_argument('--end-exclusive', default='2026-11-30')
    parser.add_argument('--symbols', nargs='+', default=DEFAULT_SYMBOLS)
    parser.add_argument('--output', type=Path, default=ROOT/'eval/retrospective/prices')
    args = parser.parse_args()
    out = args.output.resolve(); out.relative_to(ROOT)
    if (out/'manifest.json').exists(): raise SystemExit('Refusing to overwrite retained price manifest; use a new output directory')
    (out/'raw').mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        records = list(pool.map(lambda s: fetch(s,args.start,args.end_exclusive,out), args.symbols))
    available = {record['ticker']: record for record in records if record['status']=='available'}
    benchmark_dates = set()
    if 'SPY' in available:
        benchmark_dates = {r['date'] for r in json.loads((ROOT/available['SPY']['normalized_path']).read_text())['rows']}
    for symbol, record in available.items():
        dates = {r['date'] for r in json.loads((ROOT/record['normalized_path']).read_text())['rows']}
        record['missing_relative_to_SPY'] = sorted(benchmark_dates-dates)
        record['extra_relative_to_SPY'] = sorted(dates-benchmark_dates)
    manifest = {'format':'public-retrospective-prices/v1','created_at':utc(),'requested_start_inclusive':args.start,'requested_end_exclusive':args.end_exclusive,'symbols':args.symbols,'benchmark':'SPY','status':'complete' if len(available)==len(args.symbols) else 'partial','records':records,'normalization':'Exchange-local date; provider OHLC, adjusted close and volume retained without imputation. Invalid/missing price rows excluded explicitly. No returns computed. Dividend/split events retained in normalized JSON.','limitations':['Public provider data is retrieved retrospectively and can be revised; this is not a point-in-time price-vintage archive.','Adjusted-close methodology belongs to the provider. Raw close and corporate-action events are retained for inspection.','No independent second-provider price reconciliation is claimed.','This download establishes price coverage only, not forecast validity or investment performance.'],'downloader_sha256':sha(Path(__file__).read_bytes())}
    write(out/'manifest.json',manifest)
    print(json.dumps({'status':manifest['status'],'coverage':[{'ticker':r['ticker'],'status':r['status'],'count':r.get('count',0),'first':r.get('first_session'),'last':r.get('last_session'),'missing_benchmark_sessions':len(r.get('missing_relative_to_SPY',[]))} for r in records]}))

if __name__ == '__main__': main()
