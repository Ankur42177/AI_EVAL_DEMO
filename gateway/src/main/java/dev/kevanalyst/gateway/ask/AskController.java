package dev.kevanalyst.gateway.ask;

import java.util.Map;

import com.fasterxml.jackson.databind.JsonNode;
import dev.kevanalyst.gateway.spend.SpendTracker;
import dev.kevanalyst.gateway.web.ErrorBody;
import dev.kevanalyst.gateway.web.RequestIdFilter;
import jakarta.validation.Valid;
import jakarta.validation.constraints.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * The public API. Auth and rate limiting already happened in ApiKeyFilter; this class adds
 * the daily spend cap and forwards to the Python agent.
 */
@RestController
@RequestMapping("/api")
public class AskController {

    private static final Logger log = LoggerFactory.getLogger(AskController.class);
    private static final String THREAD_ID = "[A-Za-z0-9_.:-]{1,100}";

    private final AgentClient agent;
    private final SpendTracker spend;

    public AskController(AgentClient agent, SpendTracker spend) {
        this.agent = agent;
        this.spend = spend;
    }

    @PostMapping("/ask")
    public ResponseEntity<?> ask(@Valid @RequestBody AskRequest request) {
        if (spend.overCap()) {
            return spendCapReached();
        }
        JsonNode result = agent.ask(request, MDC.get(RequestIdFilter.MDC_KEY));
        record(result);
        return ResponseEntity.ok(result);
    }

    @GetMapping("/tickets/pending/{threadId}")
    public JsonNode pending(@PathVariable @Pattern(regexp = THREAD_ID) String threadId) {
        return agent.pending(threadId, MDC.get(RequestIdFilter.MDC_KEY));
    }

    @PostMapping("/tickets/pending/{threadId}/decision")
    public ResponseEntity<?> decide(@PathVariable @Pattern(regexp = THREAD_ID) String threadId,
                                    @Valid @RequestBody DecisionRequest request) {
        if (spend.overCap()) {
            return spendCapReached();
        }
        JsonNode result = agent.decide(threadId, request, MDC.get(RequestIdFilter.MDC_KEY));
        record(result);
        return ResponseEntity.ok(result);
    }

    @GetMapping("/spend")
    public Map<String, Object> spendToday() {
        return Map.of("spent_today_usd", spend.spentTodayUsd(),
                "cap_usd", spend.capUsd(),
                "unpriced_requests_today", spend.unpricedRequestsToday());
    }

    private void record(JsonNode result) {
        JsonNode cost = result == null ? null : result.path("usage").path("cost_usd");
        Double usd = cost == null || cost.isMissingNode() || cost.isNull() ? null : cost.asDouble();
        spend.record(usd);
        log.info("agent call done status={} agent_trace_id={} cost_usd={}",
                result == null ? null : result.path("status").asText(),
                result == null ? null : result.path("trace_id").asText(), usd);
    }

    private ResponseEntity<ErrorBody> spendCapReached() {
        // 402 Payment Required is rarely used but says exactly what happened; 429 is the
        // common alternative. Either way the body explains it.
        return ResponseEntity.status(HttpStatus.PAYMENT_REQUIRED).body(new ErrorBody("spend_cap_reached",
                "The daily model spend cap of $%.2f is used up. Try again after 00:00 UTC.".formatted(spend.capUsd())));
    }
}
