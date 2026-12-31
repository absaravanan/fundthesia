"""Versioned manual provider adapter; no weights × returns are fabricated here."""
import csv
import io
from datetime import date
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter, ValidationError

from db.kg_models import Node
from db.types import now
from services.investments.contracts import FinancialDecimal
from services.investments.performance_contracts import PerformancePeriod

COLUMNS = {'row_type', 'period_start', 'period_end', 'return_fraction', 'instrument_id', 'return_scope',
    'covered_weight_fraction', 'priced_weight_fraction', 'contribution_scope', 'residual_fraction'}
REQUIRED = {'row_type', 'period_start', 'period_end', 'return_fraction'}
DECIMAL = TypeAdapter(FinancialDecimal)
TOLERANCE = Decimal('0.0000000001')


def decimal(value):
    return DECIMAL.validate_python(value) if value and value.strip() else None


def parse(db, body):
    errors, warnings, periods, seen = [], [], {}, set()
    try:
        reader = csv.DictReader(io.StringIO(body.csv_text.lstrip('\ufeff'), newline=''))
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)) or not REQUIRED <= set(fields) or set(fields) - COLUMNS:
            raise ValueError('Use the performance_csv/v1 column names, distinct headers and explicit fraction units')
        for index, source in enumerate(reader, 2):
            if index > 5001:
                raise ValueError('Performance files support at most 5000 data rows')
            if len(errors) >= 100:
                break
            try:
                if None in source or any(value is None for value in source.values()):
                    raise ValueError('CSV row has a different number of columns from its header')
                row = {key: value.strip() for key, value in source.items()}
                start, end = date.fromisoformat(row['period_start']), date.fromisoformat(row['period_end'])
                if end <= start:
                    raise ValueError('Period end valuation date must be after its start valuation date')
                kind = row['row_type']
                if kind not in ('fund', 'benchmark', 'contribution'):
                    raise ValueError('row_type must be fund, benchmark or contribution')
                identity = (start, end, kind, row.get('instrument_id') if kind == 'contribution' else '')
                if identity in seen:
                    raise ValueError('Duplicate fund/benchmark row or instrument contribution for a period')
                seen.add(identity)
                value = decimal(row['return_fraction'])
                period = periods.setdefault((start, end), {'start': start, 'end': end, 'contributions': []})
                if kind == 'fund':
                    if row.get('return_scope') not in ('whole_fund', 'known_sleeve'):
                        raise ValueError('Every fund row requires an explicit whole_fund or known_sleeve return_scope')
                    period.update(fund_return=value, return_scope=row['return_scope'],
                        covered_weight_fraction=decimal(row.get('covered_weight_fraction')), priced_weight_fraction=decimal(row.get('priced_weight_fraction')),
                        contribution_scope=row.get('contribution_scope') or 'unavailable', residual_fraction=decimal(row.get('residual_fraction')))
                elif kind == 'benchmark':
                    if not body.benchmark_code:
                        raise ValueError('A benchmark row requires an explicitly configured and selected benchmark code')
                    period.update(benchmark_return=value, benchmark_covered_fraction=decimal(row.get('covered_weight_fraction')),
                        benchmark_priced_fraction=decimal(row.get('priced_weight_fraction')))
                else:
                    instrument = db.get(Node, row.get('instrument_id')) if row.get('instrument_id') else None
                    if instrument is None or instrument.kind != 'instrument' or instrument.redirect_to or value is None:
                        raise ValueError('A contribution requires a mapped instrument identity and an explicit fraction value')
                    period['contributions'].append({'instrument_id': instrument.id, 'instrument_name': instrument.name,
                        'contribution_fraction': value, 'method': 'provider_reported_arithmetic_period'})
            except (ValueError, ValidationError, ArithmeticError) as exc:
                errors.append({'row': index, 'message': str(exc)[:600]})
    except (csv.Error, ValueError) as exc:
        errors.append({'row': None, 'message': str(exc)[:600]})
    normalized = []
    previous_end = None
    for _, values in sorted(periods.items()):
        try:
            period = PerformancePeriod.model_validate(values)
            if period.end > now().astimezone(ZoneInfo(body.conventions.valuation_timezone)).date():
                raise ValueError('Official performance cannot contain a future end valuation date')
            if previous_end and period.start < previous_end:
                raise ValueError('Performance periods overlap')
            if previous_end and period.start > previous_end:
                warnings.append('The supplied series has a gap; a linked return spanning it is unavailable')
            previous_end = period.end
            if period.contribution_scope == 'unavailable' and period.contributions:
                raise ValueError('A fund row declares contributions unavailable but contribution rows were supplied')
            if period.contributions and body.contribution_method != 'provider_reported_arithmetic_period':
                raise ValueError('Contribution rows require their explicit provider arithmetic-period method')
            if period.contribution_scope == 'complete':
                if period.covered_weight_fraction != 1 or period.priced_weight_fraction != 1 or period.residual_fraction is None:
                    raise ValueError('Complete contribution coverage requires full known/priced weights and an explicit residual, including zero')
                with localcontext() as context:
                    context.prec = 70
                    contributions = sum((row.contribution_fraction for row in period.contributions), Decimal(0))
                    if period.fund_return is None or abs(period.fund_return - contributions - period.residual_fraction) > TOLERANCE:
                        raise ValueError('Complete provider contributions plus the explicit residual do not reconcile to the fund return within 1e-10')
            if period.fund_return is None:
                warnings.append('At least one provider fund return is missing; no full-window fund return is inferred')
            if period.return_scope != 'whole_fund' or period.covered_weight_fraction != 1 or period.priced_weight_fraction != 1:
                warnings.append('At least one fund period has partial or unknown holdings/price coverage; its full-fund linked return is unavailable')
            if period.benchmark_return is None or period.benchmark_covered_fraction != 1 or period.benchmark_priced_fraction != 1:
                warnings.append('At least one benchmark period is absent or incomplete; an active comparison over it is unavailable')
            normalized.append(period.model_dump(mode='json'))
        except (ValueError, ValidationError, ArithmeticError) as exc:
            errors.append({'row': None, 'message': str(exc)[:600]})
    if not normalized:
        errors.append({'row': None, 'message': 'Include at least one valid fund performance period'})
    if len(normalized) > 1000:
        errors.append({'row': None, 'message': 'A file supports at most 1000 fund periods'})
    return {'valid': not errors, 'errors': errors, 'warnings': list(dict.fromkeys(warnings)), 'periods': normalized,
        'adapter': 'performance_csv/v1', 'period_boundary': 'Returns run from the start valuation date to the end valuation date; adjacent periods share a boundary. No partial-period interpolation.',
        'contribution_reconciliation_tolerance': str(TOLERANCE)}
