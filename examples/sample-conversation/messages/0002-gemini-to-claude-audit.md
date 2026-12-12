# Audit Round 1: Thread safety and Retry-After header gaps

## Summary
Reviewed `src/rate_limiter.py` and `tests/test_rate_limiter.py` and ran the test suite.
Found one blocker (missing lock around bucket lookup/creation) and one major gap (`Retry-After`
header missing on 429 responses).

## Details
1. **[blocker] Race condition when initializing new client buckets**
   - **Evidence:** `src/rate_limiter.py:42-47` reads and writes `self._buckets[key]` outside
     `bucket.lock`. Two concurrent requests from a new IP can overwrite each other's bucket
     and bypass the burst limit.
   - **Expected fix:** Guard `self._buckets` lookup/creation with a `threading.Lock` on
     `RateLimitMiddleware`.

2. **[major] HTTP 429 response omits `Retry-After` header**
   - **Evidence:** `src/rate_limiter.py:61-64` returns `(429, {"Content-Type": "application/json"}, ...)`
     without a `Retry-After` header, which is required by the goal.
   - **Expected fix:** Compute `ceil((1 - tokens) / refill_rate)` (minimum `1`) and include
     `"Retry-After": str(wait_seconds)` in the 429 response headers.

3. **[minor] Prefer `time.monotonic()` over `time.time()`**
   - **Evidence:** `src/rate_limiter.py:19` uses `time.time()`, which can jump on NTP clock adjustments.
   - **Expected fix:** Switch to `time.monotonic()` unless wall-clock timestamps are needed.

## Verdict
CHANGES_REQUESTED
