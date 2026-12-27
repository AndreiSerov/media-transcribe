# 05: Failures and credit

**What to build:** A Cloud Run survives short outages and explains the failures it can't survive. See the spec's Failures and Cost.

**Blocked by:** 03

**Status:** ready-for-agent

- [x] 429, 5xx, timeouts and dropped connections are retried up to 3 times per Chunk, with a growing pause, or the pause `Retry-After` asks for up to 60 seconds. Tests don't really wait.
- [x] A retry prints one line to stderr. After the last one the Run fails with a clear message.
- [x] 402 is not retried and says that the OpenRouter credit has run out. Other 4xx are not retried either.
- [x] After a failure downloaded Media is kept, nothing is stored in the Library, and a rerun sends every Chunk again.
- [x] The cost of the Chunks already paid for is printed after a failure too.
- [x] The client's timeout is longer than the documented 60 seconds of the provider.
- [x] A request has an overall limit, so a trickling server can't hold a Run forever. The client's timeout today is per socket operation, not per request.
