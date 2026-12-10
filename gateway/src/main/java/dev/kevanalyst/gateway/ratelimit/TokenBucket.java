package dev.kevanalyst.gateway.ratelimit;

import java.util.function.LongSupplier;

/**
 * A token bucket, written by hand so you can see every line of it.
 *
 * <p>The bucket holds up to {@code capacity} tokens and gains {@code refillPerSecond} tokens per
 * second. Each request takes one token; with none left the request is refused. So a client can
 * burst {@code capacity} requests at once, then sustain {@code refillPerSecond} per second.
 *
 * <p>Refill is lazy: instead of a timer adding tokens, every call computes how many tokens the
 * elapsed time has earned. The clock is injected so tests can move time without sleeping.
 */
public final class TokenBucket {

    private final double capacity;
    private final double refillPerNano;
    private final LongSupplier nanoClock;
    private double tokens;
    private long lastRefill;

    public TokenBucket(int capacity, double refillPerSecond, LongSupplier nanoClock) {
        if (capacity <= 0 || refillPerSecond <= 0) {
            throw new IllegalArgumentException("capacity and refillPerSecond must be positive");
        }
        this.capacity = capacity;
        this.refillPerNano = refillPerSecond / 1_000_000_000d;
        this.nanoClock = nanoClock;
        this.tokens = capacity;          // a new client starts with a full bucket
        this.lastRefill = nanoClock.getAsLong();
    }

    /** Take one token if available. synchronized: two threads must not spend the same token. */
    public synchronized boolean tryConsume() {
        refill();
        if (tokens >= 1) {
            tokens -= 1;
            return true;
        }
        return false;
    }

    /** Seconds until the next token arrives (for the Retry-After header). */
    public synchronized long secondsUntilNextToken() {
        refill();
        if (tokens >= 1) {
            return 0;
        }
        return (long) Math.ceil((1 - tokens) / refillPerNano / 1_000_000_000d);
    }

    synchronized double availableTokens() {
        refill();
        return tokens;
    }

    private void refill() {
        long now = nanoClock.getAsLong();
        tokens = Math.min(capacity, tokens + (now - lastRefill) * refillPerNano);  // never above capacity
        lastRefill = now;
    }
}
