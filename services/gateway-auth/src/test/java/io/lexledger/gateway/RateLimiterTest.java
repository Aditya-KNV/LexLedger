package io.lexledger.gateway;

import static org.assertj.core.api.Assertions.assertThat;

import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.Test;

class RateLimiterTest {

    private final AtomicLong now = new AtomicLong();

    private RateLimiter limiter() {
        URI any = URI.create("http://localhost");
        var upstream = new GatewayProperties.Upstream(any, any, any, any,
                Duration.ofSeconds(1), 1024);
        return new RateLimiter(new GatewayProperties("x".repeat(32), Duration.ofHours(1),
                List.of(), upstream, Map.of("user", new GatewayProperties.Limit(2, 60))),
                now::get);
    }

    @Test
    void allowsABurstThenRefillsOverTime() {
        RateLimiter limiter = limiter();
        assertThat(limiter.retryAfterSeconds("user", "a")).isZero();
        assertThat(limiter.retryAfterSeconds("user", "a")).isZero();
        assertThat(limiter.retryAfterSeconds("user", "a")).isEqualTo(1);

        now.addAndGet(Duration.ofSeconds(1).toNanos());
        assertThat(limiter.retryAfterSeconds("user", "a")).isZero();
    }

    @Test
    void callersHaveSeparateBuckets() {
        RateLimiter limiter = limiter();
        limiter.retryAfterSeconds("user", "a");
        limiter.retryAfterSeconds("user", "a");
        assertThat(limiter.retryAfterSeconds("user", "b")).isZero();
    }

    @Test
    void unknownRolesAreRefused() {
        assertThat(limiter().retryAfterSeconds("stranger", "a")).isPositive();
    }
}
