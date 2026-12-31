import random

from infra.jobs.policy import JobPolicy, PermanentJobError, backoff_seconds, should_retry


def test_backoff_is_exponential_capped_and_jittered():
    p = JobPolicy(backoff_base_s=10, backoff_max_s=100, jitter=0)
    assert [backoff_seconds(p, n) for n in range(5)] == [10, 20, 40, 80, 100]
    pj = JobPolicy(backoff_base_s=10, jitter=0.2)
    vals = {backoff_seconds(pj, 1, rng=random.Random(i)) for i in range(20)}
    assert all(16 <= v <= 24 for v in vals) and len(vals) > 1


def test_should_retry_rules():
    p = JobPolicy(max_retries=2, no_retry_on=("KeyError",))
    assert should_retry(p, RuntimeError(), 0) and should_retry(p, RuntimeError(), 1)
    assert not should_retry(p, RuntimeError(), 2)
    assert not should_retry(p, PermanentJobError(), 0)
    assert not should_retry(p, KeyError(), 0)


def test_policy_roundtrip_and_override():
    base = JobPolicy(max_retries=5, timeout_s=60)
    over = JobPolicy.from_kwargs({"max_retries": 1, "unknown": 3}, base)
    assert over.max_retries == 1 and over.timeout_s == 60
    assert JobPolicy.from_kwargs(base.to_kwargs()) == base
