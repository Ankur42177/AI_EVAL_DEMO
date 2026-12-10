package dev.kevanalyst.gateway.status;

import java.util.LinkedHashMap;
import java.util.Map;

import com.fasterxml.jackson.databind.JsonNode;
import dev.kevanalyst.gateway.ask.AgentClient;
import dev.kevanalyst.gateway.web.RequestIdFilter;
import org.slf4j.MDC;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * GET /status: is the gateway up, can it reach the Python agent, and which model does the agent
 * use? Read by the Ask UI's header. Deliberately outside /api/**, so it needs no API key and
 * does not spend a rate-limit token (the UI polls it). It exposes no secrets: just up/down and
 * the configured model name. Python counterpart: the agent's own GET /health.
 */
@RestController
public class StatusController {

    private final AgentClient agent;

    public StatusController(AgentClient agent) {
        this.agent = agent;
    }

    @GetMapping("/status")
    public Map<String, Object> status() {
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("gateway", "UP");
        Map<String, Object> agentStatus = new LinkedHashMap<>();
        try {
            JsonNode health = agent.health(MDC.get(RequestIdFilter.MDC_KEY));
            agentStatus.put("reachable", true);
            agentStatus.put("status", health == null ? null : health.path("status").asText(null));
            agentStatus.put("model", health == null ? null : health.path("model").asText(null));
        } catch (RuntimeException e) {
            agentStatus.put("reachable", false);
            agentStatus.put("error", e.getClass().getSimpleName());
        }
        body.put("agent", agentStatus);
        return body;
    }
}
