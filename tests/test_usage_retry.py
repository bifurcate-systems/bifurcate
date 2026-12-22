from datetime import datetime, timedelta, timezone
import pytest
from fastapi import HTTPException
from app.models import UsageEventCreate, UsageEvent
from app.store import SandboxStore


def test_existing_usage_retry_ignores_observation_time_but_preserves_tenant_scope():
    now = datetime.now(timezone.utc)
    payload = UsageEventCreate(event_id='ue_' + 'a' * 32, resource_ref='cluster',
        service_class='cluster', service_definition_version=1, meter='cpu_seconds',
        quantity=1, unit='seconds', period_start=now-timedelta(minutes=2),
        period_end=now-timedelta(minutes=1), region_ref='test', evidence_sha256='b'*64)
    store = SandboxStore()
    original = UsageEvent(**payload.model_dump(), owner_tenant_ref='a',
                          observed_at=now-timedelta(seconds=30))
    store.usage_events[payload.event_id] = original
    assert store.record_usage_event('a', payload) is original
    for tenant, candidate in [('b', payload), ('a', payload.model_copy(update={'quantity': 2}))]:
        with pytest.raises(HTTPException) as error:
            store.record_usage_event(tenant, candidate)
        assert error.value.status_code == 409
