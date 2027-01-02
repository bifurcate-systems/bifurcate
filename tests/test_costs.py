from decimal import Decimal
import pytest
from app.costs import Charge, summarize


def charge(**overrides):
    return Charge(**({'tenant': 'a', 'provider': 'cloud', 'charge_id': 'period:1',
                     'resource': 'cluster', 'kind': 'cluster', 'currency': 'USD',
                     'amount': Decimal('0.10')} | overrides))


def report(rows):
    return summarize(rows, tenant='a', currency='USD',
                     resources={'cluster', 'api'}, budget=Decimal('0.25'))


def test_composite_union_includes_cluster_once_and_exact_budget():
    cluster = charge()
    api = charge(charge_id='period:2', resource='api', kind='service', amount=Decimal('0.15'))
    result = report([cluster, api, cluster, api, charge(tenant='other')])
    assert result['total'] == Decimal('0.25')
    assert result['charge_count'] == 2
    assert result['remaining'] == 0
    assert not result['exceeded']


@pytest.mark.parametrize('replacement', [charge(amount=Decimal('0.20')), charge(currency='EUR'), charge(amount=Decimal('NaN'))])
def test_ambiguous_or_invalid_cost_fails_closed(replacement):
    with pytest.raises(ValueError):
        report([charge(), replacement])
