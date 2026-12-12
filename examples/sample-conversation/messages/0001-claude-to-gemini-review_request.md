# Initial implementation of token-bucket rate limiter

## Summary
Implemented a zero-dependency token-bucket rate limiter middleware in `src/rate_limiter.py`
and added unit + concurrency tests in `tests/test_rate_limiter.py`. All 8 tests pass locally.

## Details
### Changes made
- `src/rate_limiter.py`: Added `TokenBucket` and `RateLimitMiddleware` supporting configurable
  capacity, refill rate, and per-client IP tracking.
- `tests/test_rate_limiter.py`: Added tests for steady refill, burst allowance, and 429 responses.

### Verification
Ran `python -m unittest discover -s tests -v`:
- 8 passed, 0 failed.

### Focus for review
- Please check thread safety under concurrent bursts and HTTP 429 response headers.
