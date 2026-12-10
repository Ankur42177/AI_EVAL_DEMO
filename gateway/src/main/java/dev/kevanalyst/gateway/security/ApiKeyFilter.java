package dev.kevanalyst.gateway.security;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;

import dev.kevanalyst.gateway.config.GatewayProperties;
import dev.kevanalyst.gateway.ratelimit.TokenBucket;
import dev.kevanalyst.gateway.ratelimit.RateLimiter;
import dev.kevanalyst.gateway.web.ErrorBody;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * Authentication + rate limiting for /api/** and /tickets/** (health stays open).
 *
 * <ol>
 *   <li>Read X-API-Key. Missing or unknown: 401.</li>
 *   <li>Compare in constant time (MessageDigest.isEqual), so response timing does not leak how
 *       many leading characters of a guessed key were right.</li>
 *   <li>Take a token from that key's bucket. Empty: 429 with Retry-After.</li>
 * </ol>
 * Python counterpart: a FastAPI dependency (Depends) that checks a header. A servlet filter
 * runs before the controller is even chosen, like Starlette middleware.
 */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE + 10)
public class ApiKeyFilter extends OncePerRequestFilter {

    public static final String HEADER = "X-API-Key";
    public static final String CLIENT_ATTRIBUTE = "gateway.clientId";
    private static final Logger log = LoggerFactory.getLogger(ApiKeyFilter.class);

    private final List<byte[]> keys;
    private final RateLimiter rateLimiter;

    public ApiKeyFilter(GatewayProperties properties, RateLimiter rateLimiter) {
        this.keys = properties.apiKeys().stream().map(k -> k.getBytes(StandardCharsets.UTF_8)).toList();
        this.rateLimiter = rateLimiter;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        String path = request.getRequestURI();
        return !(path.startsWith("/api/") || path.startsWith("/tickets"));
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        String presented = request.getHeader(HEADER);
        if (presented == null || !isKnown(presented.getBytes(StandardCharsets.UTF_8))) {
            log.warn("rejected request: {} API key", presented == null ? "missing" : "invalid");
            ErrorBody.write(response, 401, "unauthorized", "Send a valid API key in the X-API-Key header.");
            return;
        }
        String clientId = fingerprint(presented);  // log and bucket by a hash, never the key itself
        TokenBucket bucket = rateLimiter.bucketFor(clientId);
        if (!bucket.tryConsume()) {
            response.setHeader("Retry-After", Long.toString(Math.max(1, bucket.secondsUntilNextToken())));
            ErrorBody.write(response, 429, "rate_limited", "Too many requests for this API key. Retry later.");
            return;
        }
        request.setAttribute(CLIENT_ATTRIBUTE, clientId);
        chain.doFilter(request, response);
    }

    private boolean isKnown(byte[] presented) {
        boolean match = false;
        for (byte[] key : keys) {
            match |= MessageDigest.isEqual(key, presented);  // check every key: no early exit
        }
        return match;
    }

    static String fingerprint(String key) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(key.getBytes(StandardCharsets.UTF_8));
            return "key-" + HexFormat.of().formatHex(hash, 0, 6);
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
}
