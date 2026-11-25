package io.lexledger.gateway;

import java.util.concurrent.ConcurrentHashMap;
import java.util.function.LongSupplier;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

/**
 * Token bucket per caller, with the size set by role. State is in memory, so each gateway
 * replica limits independently; scaling the gateway out would need a shared store.
 */
@Component
class RateLimiter {

    private static final int MAX_BUCKETS = 10_000;

    private static final class Bucket {
        private double tokens;
        private long updatedNanos;

        private Bucket(double tokens, long now) {
            this.tokens = tokens;
            this.updatedNanos = now;
        }

        /** Returns 0 when a token was taken, else the seconds until one is available. */
        private synchronized long take(GatewayProperties.Limit limit, long now) {
            double perSecond = limit.perMinute() / 60.0;
            tokens = Math.min(limit.capacity(), tokens + (now - updatedNanos) / 1e9 * perSecond);
            updatedNanos = now;
            if (tokens >= 1) {
                tokens -= 1;
                return 0;
            }
            return Math.max(1, (long) Math.ceil((1 - tokens) / perSecond));
        }
    }

    private final ConcurrentHashMap<String, Bucket> buckets = new ConcurrentHashMap<>();
    private final GatewayProperties properties;
    private final LongSupplier clock;

    @Autowired
    RateLimiter(GatewayProperties properties) {
        this(properties, System::nanoTime);
    }

    RateLimiter(GatewayProperties properties, LongSupplier clock) {
        this.properties = properties;
        this.clock = clock;
    }

    long retryAfterSeconds(String role, String caller) {
        GatewayProperties.Limit limit = properties.rateLimits().get(role);
        if (limit == null) {
            return 60; // an unknown role gets nothing
        }
        if (buckets.size() >= MAX_BUCKETS) {
            buckets.clear(); // bounded memory matters more than perfect accounting
        }
        long now = clock.getAsLong();
        return buckets.computeIfAbsent(role + ":" + caller,
                key -> new Bucket(limit.capacity(), now)).take(limit, now);
    }
}
