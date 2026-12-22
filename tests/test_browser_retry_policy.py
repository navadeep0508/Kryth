from tools.browser.retry_policy import RetryPolicy


def test_retry_delay_backoff():
    rp = RetryPolicy(base_delay=1.0, max_delay=4.0, multiplier=2.0)
    assert rp.delay_for(1) == 1.0
    assert rp.delay_for(2) == 2.0
    assert rp.delay_for(3) == 4.0
    assert rp.delay_for(4) == 4.0


def test_retry_eligible():
    rp = RetryPolicy()
    assert rp.eligible("click", consequential=False, uncertain=False, auth_required=False, approval_pending=False) is True
    assert rp.eligible("click", consequential=True, uncertain=False, auth_required=False, approval_pending=False) is False
    assert rp.eligible("click", consequential=False, uncertain=True, auth_required=False, approval_pending=False) is True
    assert rp.eligible("click", consequential=True, uncertain=True, auth_required=False, approval_pending=False) is False
    assert rp.eligible("click", consequential=False, uncertain=False, auth_required=True, approval_pending=False) is False
    assert rp.eligible("purchase", consequential=False, uncertain=False, auth_required=False, approval_pending=False) is False


def test_retry_sleep_cancelled():
    rp = RetryPolicy(base_delay=10.0)
    cancelled = {"v": False}
    def cancel():
        cancelled["v"] = True
        return True
    # cancel immediately
    assert rp.sleep(1, cancel_check=cancel) is False
