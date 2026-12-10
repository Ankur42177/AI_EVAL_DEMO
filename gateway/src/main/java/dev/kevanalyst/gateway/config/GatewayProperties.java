package dev.kevanalyst.gateway.config;

import java.time.Duration;
import java.util.List;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.Positive;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/**
 * Typed settings bound from the "gateway" block of application.yml (or env vars).
 * A record + @Validated means a bad config fails at startup, not on the first request.
 * Python counterpart: config.py's Settings dataclass read from environment variables.
 */
@Validated
@ConfigurationProperties(prefix = "gateway")
public record GatewayProperties(
        @NotBlank String agentBaseUrl,
        @NotEmpty List<String> apiKeys,
        Duration connectTimeout,
        Duration readTimeout,
        @Valid RateLimit rateLimit,
        @Positive double dailySpendCapUsd,
        @NotBlank String ticketsPath) {

    public record RateLimit(@Positive int capacity, @Positive double refillPerSecond) {
    }
}
