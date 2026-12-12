# Round 2 fixes: Registry lock, Retry-After header, and concurrency test

## Summary
Fixed findings #1 and #2 from the Round 1 audit, added a multi-threaded burst test, and
documented why `time.monotonic()` was adopted with an injectable clock for deterministic tests.

## Details
### Finding responses
1. **Finding #1 (blocker — bucket registry race): Fixed**
   - Added `self._registry_lock = threading.Lock()` in `RateLimitMiddleware.__init__` and
     wrapped bucket lookup/creation in `src/rate_limiter.py:41-48`.
   - Added `test_concurrent_first_request_burst` spawning 20 threads simultaneously for a new key
     with capacity 5; verified exactly 5 succeed and 15 receive 429.

2. **Finding #2 (major — missing `Retry-After` header): Fixed**
   - Added `TokenBucket.retry_after()` returning `math.ceil((1.0 - self._tokens) / self._rate)`
     clamped to `>= 1`, and attached `"Retry-After"` to all 429 responses (`src/rate_limiter.py:66-71`).
   - Added `test_429_includes_retry_after_header`.

3. **Finding #3 (minor — `time.monotonic()`): Fixed**
   - Switched default clock to `time.monotonic` while keeping an optional `clock` parameter for
     deterministic unit tests.

### Verification
Ran `python -m unittest discover -s tests -v`:
- 10 passed, 0 failed.
