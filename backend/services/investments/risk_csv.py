"""A common, declared valuation calendar. No row filling or pairwise covariance."""
import csv
import io
from decimal import Decimal, InvalidOperation, localcontext

from fastapi import HTTPException
from pydantic import AwareDatetime, TypeAdapter

TIME = TypeAdapter(AwareDatetime)
HEADERS = ['period_start', 'period_end', 'instrument_id', 'local_total_return', 'fx_return']


def parse(body):
    reader = csv.DictReader(io.StringIO(body.csv_text.lstrip('\ufeff'), newline=''))
    if reader.fieldnames != HEADERS:
        raise HTTPException(422, 'CSV headers must be exactly: ' + ','.join(HEADERS))
    periods = {(row.start, row.end): index for index, row in enumerate(body.periods)}
    instruments = {row.instrument_id: row.currency for row in body.instruments}
    cells, rows = {}, []
    try:
        with localcontext() as context:
            context.prec = 70
            for row in reader:
                if len(rows) >= 50000 or None in row or any(value is None for value in row.values()):
                    raise ValueError('Wrong CSV width or more than 50,000 observations')
                pair = (TIME.validate_python(row['period_start']), TIME.validate_python(row['period_end']))
                identifier = row['instrument_id'].strip()
                if pair not in periods or identifier not in instruments:
                    raise ValueError('An observation is outside the explicitly declared instrument/calendar scope')
                key = (periods[pair], identifier)
                if key in cells:
                    raise ValueError('Duplicate instrument/period observation')
                cells[key] = None
                values = []
                for field in ('local_total_return', 'fx_return'):
                    raw = row[field].strip()
                    value = Decimal(raw) if raw else None
                    if value is not None and (not value.is_finite() or value < -1 or value > 100 or len(raw) > 50 or value.as_tuple().exponent < -12):
                        raise ValueError('Returns must be finite fractions between -1 and 100 with at most 12 decimal places')
                    values.append(value)
                local, fx = values
                if instruments[identifier] == body.base_currency:
                    if fx not in (None, Decimal(0)):
                        raise ValueError('Base-currency instruments cannot have a separate FX return')
                    fx = Decimal(0)
                base_return = (1 + local) * (1 + fx) - 1 if local is not None and fx is not None else None
                cells[key] = base_return
                rows.append({'period_index': periods[pair], 'instrument_id': identifier,
                    'local_total_return': format(local, 'f') if local is not None else None,
                    'fx_return': format(fx, 'f') if fx is not None else None,
                    'base_total_return': format(base_return, 'f') if base_return is not None else None})
    except (ValueError, InvalidOperation, csv.Error) as exc:
        raise HTTPException(422, f'Invalid return CSV near line {reader.line_num}: {exc}') from exc
    rows.sort(key=lambda row: (row['period_index'], row['instrument_id']))
    complete = sum(all(cells.get((index, identifier)) is not None for identifier in instruments)
        for index in range(len(body.periods)))
    return rows, {'period_count': len(body.periods), 'instrument_count': len(instruments), 'observations': len(rows),
        'expected_cells': len(body.periods) * len(instruments), 'complete_all_instrument_periods': complete,
        'missing_or_unusable_cells': len(body.periods) * len(instruments) - sum(row['base_total_return'] is not None for row in rows),
        'qualification': 'Common periods and adjustment/FX conventions are explicitly attested by the importer; external calendar/provider completeness is not independently certified. Missing observations are not filled.'}
