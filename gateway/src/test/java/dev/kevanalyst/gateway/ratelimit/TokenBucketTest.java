package dev.kevanalyst.gateway.ratelimit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.util.concurrent.atomic.AtomicLong;

import org.junit.jupiter.api.Test;

/** Time is a fake clock we move by hand: no Thread.sleep, no flaky tests. */
class TokenBucketTest {

    private static final long SECOND = 1_000_000_000L;
    private final AtomicLong now = new AtomicLong();

    @Test
    void burstUpToCapacityThenRefuse() {
        TokenBucket bucket = new TokenBucket(3, 1.0, now::get);
        assertThat(bucket.tryConsume()).isTrue();
        assertThat(bucket.tryConsume()).isTrue();
        assertThat(bucket.tryConsume()).isTrue();
        assertThat(bucket.tryConsume()).isFalse();
    }

    @Test
    void refillsAtTheConfiguredRate() {
        TokenBucket bucket = new TokenBucket(2, 0.5, now::get);  // one token every 2 s
        bucket.tryConsume();
        bucket.tryConsume();
        now.addAndGet(SECOND);
        assertThat(bucket.tryConsume()).as("only half a token after 1 s").isFalse();
        now.addAndGet(SECOND);
        assertThat(bucket.tryConsume()).as("a whole token after 2 s").isTrue();
    }

    @Test
    void neverHoldsMoreThanCapacity() {
        TokenBucket bucket = new TokenBucket(2, 10.0, now::get);
        now.addAndGet(3600 * SECOND);  // an hour idle
        assertThat(bucket.availableTokens()).isEqualTo(2.0);
    }

    @Test
    void retryAfterIsTheTimeToTheNextToken() {
        TokenBucket bucket = new TokenBucket(1, 0.25, now::get);  // one token every 4 s
        bucket.tryConsume();
        assertThat(bucket.secondsUntilNextToken()).isEqualTo(4);
        now.addAndGet(3 * SECOND);
        assertThat(bucket.secondsUntilNextToken()).isEqualTo(1);
    }

    @Test
    void rejectsNonsenseConfig() {
        assertThatThrownBy(() -> new TokenBucket(0, 1, now::get)).isInstanceOf(IllegalArgumentException.class);
    }
}
