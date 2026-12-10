package dev.kevanalyst.gateway;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.forwardedUrl;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.net.ConnectException;
import java.net.http.HttpTimeoutException;
import java.nio.file.Path;

import com.fasterxml.jackson.databind.ObjectMapper;
import dev.kevanalyst.gateway.ask.AgentClient;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.annotation.DirtiesContext;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.web.client.ResourceAccessException;

/**
 * The whole Spring app with MockMvc (no real port). The Python agent is a Mockito mock.
 * Rate limit 3 and spend cap $1.00 are set below so tests can trip them quickly.
 */
@SpringBootTest
@AutoConfigureMockMvc
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_EACH_TEST_METHOD)  // fresh buckets/spend per test
class GatewayIntegrationTest {

    @TempDir
    static Path tmp;

    @DynamicPropertySource
    static void props(DynamicPropertyRegistry r) {
        r.add("gateway.api-keys", () -> "test-key,other-key");
        r.add("gateway.rate-limit.capacity", () -> "3");
        r.add("gateway.rate-limit.refill-per-second", () -> "0.001");
        r.add("gateway.daily-spend-cap-usd", () -> "1.00");
        r.add("gateway.tickets-path", () -> tmp.resolve("tickets.json").toString());
    }

    @Autowired
    MockMvc mvc;

    @Autowired
    ObjectMapper json;

    @MockitoBean
    AgentClient agent;

    private static final String ASK = "{\"question\":\"When was CVE-2021-44228 added?\"}";

    private void answerCosting(double usd) throws Exception {
        when(agent.ask(any(), any())).thenReturn(json.readTree(
                "{\"status\":\"answered\",\"answer\":\"2021-12-10\",\"usage\":{\"cost_usd\":" + usd + "}}"));
    }

    @Test
    void healthIsOpenWithoutAKey() throws Exception {
        mvc.perform(get("/actuator/health")).andExpect(status().isOk());
    }

    @Test
    void missingOrWrongKeyIs401AndTheAgentIsNeverCalled() throws Exception {
        mvc.perform(post("/api/ask").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isUnauthorized())
                .andExpect(jsonPath("$.error").value("unauthorized"));
        mvc.perform(post("/api/ask").header("X-API-Key", "wrong").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isUnauthorized());
        verify(agent, never()).ask(any(), anyString());
    }

    @Test
    void validKeyIsForwardedAndTheRequestIdIsEchoed() throws Exception {
        answerCosting(0.001);
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key").header("X-Request-Id", "abc-123")
                        .contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isOk())
                .andExpect(header().string("X-Request-Id", "abc-123"))
                .andExpect(jsonPath("$.answer").value("2021-12-10"));
    }

    @Test
    void invalidBodyIs400BeforeAnyModelSpend() throws Exception {
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key")
                        .contentType(MediaType.APPLICATION_JSON).content("{\"question\":\"\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("validation_failed"));
        verify(agent, never()).ask(any(), anyString());
    }

    @Test
    void fourthRequestInABurstIs429WithRetryAfter_perKey() throws Exception {
        answerCosting(0.0);
        for (int i = 0; i < 3; i++) {
            mvc.perform(post("/api/ask").header("X-API-Key", "test-key")
                    .contentType(MediaType.APPLICATION_JSON).content(ASK)).andExpect(status().isOk());
        }
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isTooManyRequests())
                .andExpect(header().exists("Retry-After"))
                .andExpect(jsonPath("$.error").value("rate_limited"));
        // a different key has its own bucket
        mvc.perform(post("/api/ask").header("X-API-Key", "other-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isOk());
    }

    @Test
    void spendCapBlocksFurtherCallsOnceReached() throws Exception {
        answerCosting(0.60);
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isOk());
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isOk());  // total now $1.20: this call overshot, the next is refused
        mvc.perform(post("/api/ask").header("X-API-Key", "other-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isPaymentRequired())
                .andExpect(jsonPath("$.error").value("spend_cap_reached"));
    }

    @Test
    void ticketCreateIsIdempotent() throws Exception {
        String body = "{\"cveId\":\"CVE-2021-44228\",\"summary\":\"Patch Log4j\"}";
        String first = mvc.perform(post("/tickets").header("X-API-Key", "test-key").header("Idempotency-Key", "k1")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isCreated())
                .andReturn().getResponse().getContentAsString();
        String id = json.readTree(first).path("id").asText();

        mvc.perform(post("/tickets").header("X-API-Key", "test-key").header("Idempotency-Key", "k1")
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isOk())                       // a replay, not a new ticket
                .andExpect(jsonPath("$.id").value(id));

        mvc.perform(post("/tickets").header("X-API-Key", "test-key").header("Idempotency-Key", "k1")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"cveId\":\"CVE-2023-34362\",\"summary\":\"Other\"}"))
                .andExpect(status().isConflict())
                .andExpect(jsonPath("$.error").value("idempotency_conflict"));

        // a second key: test-key's bucket (capacity 3) is used up by the three POSTs above
        mvc.perform(get("/tickets").header("X-API-Key", "other-key"))
                .andExpect(jsonPath("$.length()").value(1));
    }

    @Test
    void ticketCreateNeedsAnIdempotencyKeyAndAValidCve() throws Exception {
        mvc.perform(post("/tickets").header("X-API-Key", "test-key").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"cveId\":\"CVE-2021-44228\",\"summary\":\"x\"}"))
                .andExpect(status().isBadRequest());
        mvc.perform(post("/tickets").header("X-API-Key", "test-key").header("Idempotency-Key", "k2")
                        .contentType(MediaType.APPLICATION_JSON).content("{\"cveId\":\"log4shell\",\"summary\":\"x\"}"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("validation_failed"));
    }

    // ------------------------------------------------------------------ Ask UI + /status

    @Test
    void askUiIsServedWithoutAKeyButTheApiStillNeedsOne() throws Exception {
        mvc.perform(get("/")).andExpect(status().isOk()).andExpect(forwardedUrl("index.html"));
        mvc.perform(get("/index.html"))
                .andExpect(status().isOk())
                .andExpect(content().contentTypeCompatibleWith(MediaType.TEXT_HTML))
                .andExpect(content().string(containsString("Ask the KEV agent")));
        mvc.perform(post("/api/ask").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isUnauthorized());
        verify(agent, never()).ask(any(), any());
    }

    @Test
    void statusIsOpenAndReportsTheAgentModel() throws Exception {
        when(agent.health(any())).thenReturn(json.readTree("{\"status\":\"ok\",\"model\":\"ollama:qwen3:8b\"}"));
        mvc.perform(get("/status"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.gateway").value("UP"))
                .andExpect(jsonPath("$.agent.reachable").value(true))
                .andExpect(jsonPath("$.agent.model").value("ollama:qwen3:8b"));
    }

    @Test
    void statusSaysWhenTheAgentIsUnreachable() throws Exception {
        when(agent.health(any())).thenThrow(new ResourceAccessException("down", new ConnectException("refused")));
        mvc.perform(get("/status"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.agent.reachable").value(false));
    }

    @Test
    void agentReadTimeoutIs504NotA502() throws Exception {
        when(agent.ask(any(), any())).thenThrow(new ResourceAccessException("slow", new HttpTimeoutException("read timed out")));
        mvc.perform(post("/api/ask").header("X-API-Key", "test-key").contentType(MediaType.APPLICATION_JSON).content(ASK))
                .andExpect(status().isGatewayTimeout())
                .andExpect(jsonPath("$.error").value("agent_timeout"));
    }
}

