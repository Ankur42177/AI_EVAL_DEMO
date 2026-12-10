package dev.kevanalyst.gateway.ratelimit;

import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.function.LongSupplier;

import dev.kevanalyst.gateway.config.GatewayProperties;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

/**
 * One token bucket per API key, held in memory.
 *
 * <p>Production note: in-memory buckets are per instance. With 3 gateway replicas a client
 * gets 3x the limit. A shared store (Redis + a Lua script, or Bucket4j's Redis backend) fixes
 * that. One instance is fine for this project.
 */
@Component
public class RateLimiter {

    private final ConcurrentMap<String, TokenBucket> buckets = new ConcurrentHashMap<>();
    private final GatewayProperties.RateLimit config;
    private final LongSupplier nanoClock;

    @Autowired  // two constructors: tell Spring which one to use (the other is for tests)
    public RateLimiter(GatewayProperties properties) {
        this(properties.rateLimit(), System::nanoTime);
    }

    RateLimiter(GatewayProperties.RateLimit config, LongSupplier nanoClock) {
        this.config = config;
        this.nanoClock = nanoClock;
    }

    public TokenBucket bucketFor(String clientId) {
        // computeIfAbsent is atomic: two first requests from one client share one bucket
        return buckets.computeIfAbsent(clientId,
                id -> new TokenBucket(config.capacity(), config.refillPerSecond(), nanoClock));
    }
}
