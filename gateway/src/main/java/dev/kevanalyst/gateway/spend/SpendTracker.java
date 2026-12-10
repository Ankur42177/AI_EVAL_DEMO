package dev.kevanalyst.gateway.spend;

import java.time.Clock;
import java.time.LocalDate;

import dev.kevanalyst.gateway.config.GatewayProperties;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

/**
 * The daily spend cap: total model cost (USD) across all clients for the current UTC day.
 *
 * <p>The Python agent reports each request's cost in {@code usage.cost_usd}. We add it up
 * after the response and refuse new /api/ask calls once the day's total reaches the cap.
 * Spend is checked BEFORE a call, so one request can overshoot the cap a little: the cap
 * bounds the damage, it is not an exact meter. The Python side has its own per-request
 * token limit, which bounds that overshoot.
 */
@Component
public class SpendTracker {

    private final double capUsd;
    private final Clock clock;
    private LocalDate day;
    private double spentUsd;
    private long unpricedRequests;

    @Autowired
    public SpendTracker(GatewayProperties properties) {
        this(properties.dailySpendCapUsd(), Clock.systemUTC());
    }

    public SpendTracker(double capUsd, Clock clock) {
        this.capUsd = capUsd;
        this.clock = clock;
        this.day = LocalDate.now(clock);
    }

    public synchronized boolean overCap() {
        rollOver();
        return spentUsd >= capUsd;
    }

    /** Record one request's cost. null = the agent could not price it (counted separately). */
    public synchronized void record(Double costUsd) {
        rollOver();
        if (costUsd == null) {
            unpricedRequests++;
        } else if (costUsd > 0) {
            spentUsd += costUsd;
        }
    }

    public synchronized double spentTodayUsd() {
        rollOver();
        return spentUsd;
    }

    public synchronized long unpricedRequestsToday() {
        rollOver();
        return unpricedRequests;
    }

    public double capUsd() {
        return capUsd;
    }

    private void rollOver() {
        LocalDate today = LocalDate.now(clock);
        if (!today.equals(day)) {   // a new UTC day: start from zero
            day = today;
            spentUsd = 0;
            unpricedRequests = 0;
        }
    }
}
