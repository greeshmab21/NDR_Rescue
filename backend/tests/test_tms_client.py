from datetime import datetime, timedelta, timezone

import pytest

from app.tms.client import TMSClient, TMSError, RetryPolicy, idempotency_key
from app.tms.fake import FakeTMS
from app.tms.ratelimit import SlidingWindowLimiter

IST = timezone(timedelta(hours=5, minutes=30))
MONDAY = datetime(2026, 12, 21, 10, 0, tzinfo=IST)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def make(fake: FakeTMS, clock: FakeClock, max_calls=25, **retry):
    fake.clock = clock
    lim = SlidingWindowLimiter(max_calls=max_calls, clock=clock, sleep=clock.sleep)
    return TMSClient("http://tms.test", "k", transport=fake.transport(), limiter=lim,
                     sleep=clock.sleep, clock=clock, seed=1, retry=RetryPolicy(**retry) if retry else None)


def test_pagination_reads_everything():
    fake = FakeTMS(today=MONDAY)
    fake.seed_sample(123)
    c = make(fake, FakeClock())
    assert len(list(c.iter_ndrs())) == 123
    assert sum(1 for m, p in fake.calls if p == "/v1/ndr") == 3


def test_retries_through_random_500s():
    fake = FakeTMS(error_rate=0.4, today=MONDAY)
    fake.seed_sample(60)
    c = make(fake, FakeClock(), max_attempts=10, total_budget_s=10_000)
    assert len(list(c.iter_ndrs())) == 60
    assert c.stats.server_errors > 0


def test_never_exceeds_server_rate_limit():
    clock = FakeClock()
    fake = FakeTMS(rpm=30, today=MONDAY)
    fake.seed_sample(1)
    c = make(fake, clock, max_calls=25, total_budget_s=10_000)
    for _ in range(80):
        c.get_shipment("DLVTEST000000")
    assert c.stats.rate_limited == 0
    assert clock.t - 1000 >= 120  # had to wait for the window, didn't hammer


def test_honours_retry_after_on_429():
    clock = FakeClock()
    fake = FakeTMS(rpm=5, today=MONDAY)
    fake.seed_sample(1)
    c = make(fake, clock, max_calls=100, max_attempts=10, total_budget_s=10_000)
    for _ in range(12):
        c.get_shipment("DLVTEST000000")
    assert c.stats.rate_limited >= 1


@pytest.mark.parametrize("as_timeout", [False, True])
def test_lost_write_response_does_not_double_book(as_timeout):
    """The write lands but the response is lost: exactly one reschedule."""
    fake = FakeTMS(lose_write_rate=1.0, lose_as_timeout=as_timeout, today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock(), max_attempts=4)
    key = idempotency_key(ndr["awb"], ndr["ndr_id"], "reattempt", {"date": "2026-12-22", "slot": "evening"})
    res = c.reattempt(ndr["awb"], "2026-12-22", "evening", idem_key=key)
    assert res["next_attempt"] == {"date": "2026-12-22", "slot": "evening"}
    assert len(fake.events(ndr["awb"], "REATTEMPT_SCHEDULED")) == 1
    assert c.stats.verified_after_failure == 1


def test_lost_response_even_if_tms_ignores_idempotency_key():
    fake = FakeTMS(lose_write_rate=1.0, honour_idempotency=False, today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock())
    c.reattempt(ndr["awb"], "2026-12-22", "morning", idem_key="k1")
    assert len(fake.events(ndr["awb"], "REATTEMPT_SCHEDULED")) == 1


def test_repeat_same_outcome_is_a_noop():
    fake = FakeTMS(today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock())
    key = idempotency_key(ndr["awb"], ndr["ndr_id"], "reattempt", {"date": "2026-12-22", "slot": "morning"})
    for _ in range(3):
        c.reattempt(ndr["awb"], "2026-12-22", "morning", idem_key=key)
    assert len(fake.events(ndr["awb"], "REATTEMPT_SCHEDULED")) == 1


def test_validation_errors_are_not_retried():
    fake = FakeTMS(today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock())
    with pytest.raises(TMSError) as e:
        c.reattempt(ndr["awb"], "2026-12-27", "morning", idem_key="sun")  # Sunday
    assert e.value.code == "BAD_DATE"
    assert c.stats.retries == 0


def test_writes_require_idempotency_key():
    fake = FakeTMS(today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock())
    with pytest.raises(ValueError):
        c._request("POST", f"/v1/shipments/{ndr['awb']}/rto", body={"reason": "x"})


def test_address_and_pincode():
    fake = FakeTMS(today=MONDAY)
    (ndr,) = fake.seed_sample(1)
    c = make(fake, FakeClock())
    assert c.check_pincode("40002") == {"pincode": "40002", "valid": False, "serviceable": False}
    assert c.check_pincode("400021")["serviceable"]
    c.update_address(ndr["awb"], "Flat 302, Shanti Apartments", "SBI ATM", "Mumbai", "400021", idem_key="a1")
    assert fake.shipments[ndr["awb"]]["address"]["pincode"] == "400021"


def test_budget_caps_total_time():
    clock = FakeClock()
    fake = FakeTMS(error_rate=1.0, today=MONDAY)
    fake.seed_sample(1)
    c = make(fake, clock, max_attempts=50, total_budget_s=20)
    with pytest.raises(TMSError):
        c.get_shipment("DLVTEST000000")
    assert clock.t - 1000 <= 20
