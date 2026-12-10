package dev.kevanalyst.gateway.web;

import java.net.SocketTimeoutException;
import java.net.http.HttpTimeoutException;
import java.util.stream.Collectors;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import dev.kevanalyst.gateway.tickets.IdempotencyConflictException;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.MissingRequestHeaderException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.method.annotation.HandlerMethodValidationException;

/** Turns exceptions into the gateway's one JSON error shape. Python counterpart: HTTPException. */
@RestControllerAdvice
public class GlobalExceptionHandler {

    private static final Logger log = LoggerFactory.getLogger(GlobalExceptionHandler.class);
    private final ObjectMapper json;

    public GlobalExceptionHandler(ObjectMapper json) {
        this.json = json;
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ResponseEntity<ErrorBody> invalidBody(MethodArgumentNotValidException e) {
        String details = e.getBindingResult().getFieldErrors().stream()
                .map(f -> f.getField() + " " + f.getDefaultMessage()).collect(Collectors.joining("; "));
        return ResponseEntity.badRequest().body(new ErrorBody("validation_failed", details));
    }

    /** Thrown instead of the above when constraints sit on method parameters (e.g. a header). */
    @ExceptionHandler(HandlerMethodValidationException.class)
    ResponseEntity<ErrorBody> invalidParameters(HandlerMethodValidationException e) {
        String details = e.getAllErrors().stream()
                .map(err -> err.getDefaultMessage()).collect(Collectors.joining("; "));
        return ResponseEntity.badRequest().body(new ErrorBody("validation_failed", details));
    }

    @ExceptionHandler({MissingRequestHeaderException.class, HttpMessageNotReadableException.class})
    ResponseEntity<ErrorBody> badRequest(Exception e) {
        return ResponseEntity.badRequest().body(new ErrorBody("bad_request", e.getMessage()));
    }

    @ExceptionHandler(IdempotencyConflictException.class)
    ResponseEntity<ErrorBody> conflict(IdempotencyConflictException e) {
        return ResponseEntity.status(409).body(new ErrorBody("idempotency_conflict", e.getMessage()));
    }

    /** The agent answered with an error (e.g. 404 no pending action, 409 thread paused): pass it on. */
    @ExceptionHandler(RestClientResponseException.class)
    ResponseEntity<?> agentError(RestClientResponseException e) {
        try {
            JsonNode body = json.readTree(e.getResponseBodyAsString());
            return ResponseEntity.status(e.getStatusCode()).body(body);
        } catch (Exception parse) {
            return ResponseEntity.status(e.getStatusCode()).body(new ErrorBody("agent_error", e.getStatusText()));
        }
    }

    @ExceptionHandler(ResourceAccessException.class)
    ResponseEntity<ErrorBody> agentUnavailable(ResourceAccessException e) {
        if (e.getCause() instanceof SocketTimeoutException || e.getCause() instanceof HttpTimeoutException) {
            // The agent got the request but did not finish in time (slow local model, long tool
            // loop). 504 tells the client "upstream too slow", unlike 502 "upstream unreachable".
            log.error("agent timed out: {}", e.getMessage());
            return ResponseEntity.status(504).body(new ErrorBody("agent_timeout",
                    "The agent did not finish within the gateway's read timeout (gateway.read-timeout)."));
        }
        log.error("agent unreachable: {}", e.getMessage());
        return ResponseEntity.status(502).body(new ErrorBody("agent_unavailable",
                "The agent service did not answer. Try again shortly."));
    }
}
