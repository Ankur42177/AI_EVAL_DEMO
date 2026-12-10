package dev.kevanalyst.gateway.ask;

import java.net.ConnectException;
import java.util.function.Supplier;

import com.fasterxml.jackson.databind.JsonNode;
import dev.kevanalyst.gateway.web.RequestIdFilter;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

/**
 * Calls the Python agent service (FastAPI). Python counterpart: an httpx client.
 *
 * <p>Retry policy: exactly one retry, and ONLY when the connection could not be opened. A
 * connect failure means the request never reached the agent, so retrying is safe. A read
 * timeout is NOT retried: the agent may already be running tools, and /ask is not idempotent.
 */
@Component
public class AgentClient {

    private static final Logger log = LoggerFactory.getLogger(AgentClient.class);
    private final RestClient rest;

    public AgentClient(RestClient agentRestClient) {
        this.rest = agentRestClient;
    }

    public JsonNode ask(Object body, String requestId) {
        return withConnectRetry(() -> rest.post().uri("/ask")
                .contentType(MediaType.APPLICATION_JSON)
                .header(RequestIdFilter.HEADER, requestId)
                .body(body)
                .retrieve()
                .body(JsonNode.class));
    }

    /** The agent's GET /health ({"status": "ok", "model": "..."}): used by GET /status. */
    public JsonNode health(String requestId) {
        return rest.get().uri("/health")
                .header(RequestIdFilter.HEADER, requestId)
                .retrieve()
                .body(JsonNode.class);
    }

    public JsonNode pending(String threadId, String requestId) {
        return withConnectRetry(() -> rest.get().uri("/tickets/pending/{id}", threadId)
                .header(RequestIdFilter.HEADER, requestId)
                .retrieve()
                .body(JsonNode.class));
    }

    public JsonNode decide(String threadId, Object body, String requestId) {
        return withConnectRetry(() -> rest.post().uri("/tickets/pending/{id}/decision", threadId)
                .contentType(MediaType.APPLICATION_JSON)
                .header(RequestIdFilter.HEADER, requestId)
                .body(body)
                .retrieve()
                .body(JsonNode.class));
    }

    private static JsonNode withConnectRetry(Supplier<JsonNode> call) {
        try {
            return call.get();
        } catch (ResourceAccessException e) {
            if (!(e.getCause() instanceof ConnectException)) {
                throw e;  // timeouts and other I/O errors: do not retry a non-idempotent call
            }
            log.warn("agent connection failed, retrying once: {}", e.getMessage());
            return call.get();
        }
    }
}
