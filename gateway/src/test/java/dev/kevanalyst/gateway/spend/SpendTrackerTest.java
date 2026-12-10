package dev.kevanalyst.gateway.spend;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;

import org.junit.jupiter.api.Test;

class SpendTrackerTest {

    private static Clock at(String instant) {
        return Clock.fixed(Instant.parse(instant), ZoneOffset.UTC);
    }

    @Test
    void capIsReachedWhenTheDaysTotalHitsIt() {
        SpendTracker spend = new SpendTracker(1.00, at("2026-12-10T10:00:00Z"));
        spend.record(0.60);
        assertThat(spend.overCap()).isFalse();
        spend.record(0.40);
        assertThat(spend.overCap()).isTrue();
    }

    @Test
    void unpricedRequestsAreCountedNotAddedAsZeroDollars() {
        SpendTracker spend = new SpendTracker(1.00, at("2026-12-10T10:00:00Z"));
        spend.record(null);
        assertThat(spend.unpricedRequestsToday()).isEqualTo(1);
        assertThat(spend.spentTodayUsd()).isZero();
    }

    @Test
    void aNewUtcDayStartsFromZero() {
        MutableClock clock = new MutableClock(Instant.parse("2026-12-10T23:59:00Z"));
        SpendTracker spend = new SpendTracker(1.00, clock);
        spend.record(5.0);
        assertThat(spend.overCap()).isTrue();
        clock.now = Instant.parse("2026-12-11T00:00:01Z");
        assertThat(spend.overCap()).isFalse();
        assertThat(spend.spentTodayUsd()).isZero();
    }

    static final class MutableClock extends Clock {
        Instant now;

        MutableClock(Instant now) {
            this.now = now;
        }

        @Override
        public java.time.ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(java.time.ZoneId zone) {
            return this;
        }

        @Override
        public Instant instant() {
            return now;
        }
    }
}
