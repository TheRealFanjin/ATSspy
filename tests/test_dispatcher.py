"""Tests for ATSspy.dispatcher.CircuitBreaker — the Akamai block state machine."""

from ATSspy.dispatcher import CircuitBreaker


def test_breaker_trips_after_threshold_consecutive_blocks():
    breaker = CircuitBreaker(3)
    assert breaker.tripped is False
    breaker.record_block()
    breaker.record_block()
    assert breaker.tripped is False  # 2 < 3
    breaker.record_block()
    assert breaker.tripped is True   # 3rd consecutive block


def test_breaker_stays_tripped_even_after_success():
    breaker = CircuitBreaker(2)
    breaker.record_block()
    breaker.record_block()
    assert breaker.tripped is True
    breaker.record_success()  # resets the counter but does not un-trip
    assert breaker.tripped is True


def test_success_resets_consecutive_count_before_threshold():
    breaker = CircuitBreaker(3)
    breaker.record_block()
    breaker.record_block()
    breaker.record_success()  # consecutive back to 0
    breaker.record_block()
    breaker.record_block()
    assert breaker.tripped is False  # only 2 consecutive since the reset
    breaker.record_block()
    assert breaker.tripped is True
