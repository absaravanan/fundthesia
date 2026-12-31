"""Bounded, dimension-checked arithmetic trees used by versioned valuation templates.

Expressions are template-owned JSON, never Python or user-supplied executable code.
The exact expression pack is captured in each new run's immutable input bundle.
"""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Annotated, Literal

from pydantic import Field

from services.investments.contracts import Contract, FinancialDecimal

Unit = Literal['fraction', 'currency', 'shares', 'currency_per_share']


class Input(Contract):
    op: Literal['input']
    name: str = Field(pattern=r'^[a-z][a-z0-9_]{0,63}$')


class Constant(Contract):
    op: Literal['constant']
    value: FinancialDecimal


class Binary(Contract):
    op: Literal['add', 'subtract', 'multiply', 'divide']
    left: 'Expression'
    right: 'Expression'


Expression = Annotated[Input | Constant | Binary, Field(discriminator='op')]
Binary.model_rebuild()


class ExpressionTree(Contract):
    root: Expression


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: Unit


def evaluate(tree, inputs, expected_unit):
    root = ExpressionTree.model_validate({'root': tree}).root
    budget = {'nodes': 0}

    def visit(node, depth=0):
        budget['nodes'] += 1
        if depth > 8 or budget['nodes'] > 50:
            raise ValueError('Valuation arithmetic exceeds its depth or node budget')
        if isinstance(node, Input):
            if node.name not in inputs:
                raise ValueError('Valuation arithmetic references an undeclared input')
            result = inputs[node.name]
        elif isinstance(node, Constant):
            result = Quantity(node.value, 'fraction')
        else:
            left, right = visit(node.left, depth + 1), visit(node.right, depth + 1)
            if node.op in ('add', 'subtract'):
                if left.unit != right.unit:
                    raise ValueError('Addition and subtraction require compatible financial units')
                value = left.value + right.value if node.op == 'add' else left.value - right.value
                result = Quantity(value, left.unit)
            elif node.op == 'multiply':
                if left.unit != 'fraction' and right.unit != 'fraction':
                    raise ValueError('This arithmetic template multiplies a financial quantity only by a dimensionless value')
                result = Quantity(left.value * right.value, right.unit if left.unit == 'fraction' else left.unit)
            else:
                if right.value == 0:
                    raise ValueError('Division by zero in valuation arithmetic')
                if right.unit == 'fraction':
                    unit = left.unit
                elif left.unit == right.unit:
                    unit = 'fraction'
                elif (left.unit, right.unit) == ('currency', 'shares'):
                    unit = 'currency_per_share'
                else:
                    raise ValueError('Unsupported financial division dimensions')
                result = Quantity(left.value / right.value, unit)
        if not result.value.is_finite() or abs(result.value) >= Decimal('1e60'):
            raise ValueError('Valuation arithmetic exceeds its supported finite range')
        return result

    with localcontext() as context:
        context.prec = 70
        result = visit(root)
        if result.unit != expected_unit:
            raise ValueError('Valuation expression output has incompatible financial units')
        return result.value


def input_(name):
    return {'op': 'input', 'name': name}


def binary(op, left, right):
    return {'op': op, 'left': left, 'right': right}


def schema(template):
    if template == 'equity_multiple/v1':
        expressions = {'eps': binary('divide', input_('earnings'), input_('diluted_shares')),
            'exit_price': binary('multiply', input_('eps'), input_('exit_multiple')),
            'terminal_wealth': binary('add', input_('exit_price'), input_('distributions'))}
    elif template == 'equity_fcff_dcf/v1':
        expressions = {'terminal_value': binary('divide', binary('multiply', input_('terminal_cash_flow'),
                binary('add', {'op': 'constant', 'value': '1'}, input_('growth'))), binary('subtract', input_('rate'), input_('growth'))),
            'equity_bridge': binary('subtract', binary('subtract', binary('subtract', binary('add',
                binary('subtract', input_('enterprise'), input_('net_debt')), input_('nonoperating_assets')),
                input_('minority_interest')), input_('preferred_equity')), input_('other_claims')),
            'value_per_share': binary('divide', input_('equity'), input_('diluted_shares'))}
    else:
        raise ValueError('Unsupported versioned valuation template')
    return {'version': 'bounded-financial-arithmetic/v1', 'template': template, 'max_depth': 8, 'max_nodes': 50, 'expressions': expressions}
