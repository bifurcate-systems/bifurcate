"""Pure showback accounting; composite services reference original charges."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Charge:
    tenant: str
    provider: str
    charge_id: str
    resource: str
    kind: str
    currency: str
    amount: Decimal


def summarize(charges: list[Charge], *, tenant: str, currency: str,
              resources: set[str], budget: Decimal) -> dict:
    """Union cluster and service charges before comparing a tenant budget.

    Provider charge IDs must identify one immutable line item, including its
    billing period. Repeated composite references are counted only once.
    Conflicting identities fail closed rather than silently lowering costs.
    """
    if not budget.is_finite() or budget < 0:
        raise ValueError('invalid budget')
    unique = {}
    for charge in charges:
        if charge.tenant != tenant or charge.resource not in resources:
            continue
        if charge.currency != currency:
            raise ValueError('currency conversion requires an explicit rate')
        if (not charge.provider or not charge.charge_id or
                charge.kind not in {'cluster', 'service'} or
                not charge.amount.is_finite() or charge.amount < 0):
            raise ValueError('invalid charge')
        key = (charge.provider, charge.charge_id)
        if key in unique and unique[key] != charge:
            raise ValueError('conflicting charge identity')
        unique[key] = charge
    total = sum((c.amount for c in unique.values()), Decimal(0))
    return {'tenant': tenant, 'currency': currency, 'total': total,
            'remaining': budget - total, 'exceeded': total > budget,
            'charge_count': len(unique)}
