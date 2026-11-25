package io.lexledger.gateway;

import jakarta.validation.Valid;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/** Settings. Secrets have no defaults, so a missing one stops the gateway at startup. */
@Validated
@ConfigurationProperties("gateway")
public record GatewayProperties(
        @NotBlank @Size(min = 32) String jwtSecret,
        @NotNull Duration tokenTtl,
        @NotEmpty List<@Valid User> users,
        @NotNull @Valid Upstream upstream,
        @NotEmpty Map<String, @Valid Limit> rateLimits) {

    public record User(
            @NotBlank String name,
            @NotBlank @Size(min = 12) String password,
            @NotBlank @Pattern(regexp = "user|reviewer|pipeline") String role) {
    }

    public record Upstream(
            @NotNull URI orchestrator,
            @NotNull URI retrieval,
            @NotNull URI ingestion,
            @NotNull URI audit,
            @NotNull Duration timeout,
            @Min(1024) int maxBodyBytes) {
    }

    public record Limit(@Min(1) int capacity, @Min(1) int perMinute) {
    }
}
