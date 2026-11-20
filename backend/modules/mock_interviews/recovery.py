"""Retry decisions shared by snapshots and mutation endpoints."""
RESPONSE_VERSION = 3
TERMINAL_FAILURES = ('failed', 'outcome_unknown', 'invalidated')


def retry_state(job):
    if not job or job['status'] not in TERMINAL_FAILURES:
        return False, None
    # A deployed response-contract fix permits a fresh bounded series for an old job.
    upgraded = int((job.get('payload') or {}).get('response_version', 1)) < RESPONSE_VERSION
    retryable = job['attempt'] < 3 or upgraded
    return retryable, None if retryable else '已达到本次生成的重试上限，可以结束面试并保留回答。'
