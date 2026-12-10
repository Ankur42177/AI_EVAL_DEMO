package dev.kevanalyst.gateway.ask;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.client.ExpectedCount.once;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.header;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.jsonPath;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withException;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import java.net.ConnectException;
import java.net.SocketTimeoutException;

import com.fasterxml.jackson.databind.JsonNode;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

/** MockRestServiceServer stands in for the Python agent: no network, no Python needed. */
class AgentClientTest {

    private MockRestServiceServer agent;
    private AgentClient client;

    @BeforeEach
    void setUp() {
        RestClient.Builder builder = RestClient.builder().baseUrl("http://agent");
        agent = MockRestServiceServer.bindTo(builder).build();
        client = new AgentClient(builder.build());
    }

    @Test
    void forwardsTheQuestionAndRequestId() {
        agent.expect(once(), requestTo("http://agent/ask"))
                .andExpect(method(HttpMethod.POST))
                .andExpect(header("X-Request-Id", "req-1"))
                .andExpect(jsonPath("$.question").value("When was CVE-2021-44228 added?"))
                .andExpect(jsonPath("$.thread_id").value("t1"))
                .andRespond(withSuccess("{\"status\":\"answered\",\"usage\":{\"cost_usd\":0.001}}",
                        MediaType.APPLICATION_JSON));

        JsonNode result = client.ask(new AskRequest("When was CVE-2021-44228 added?", "t1"), "req-1");

        assertThat(result.path("status").asText()).isEqualTo("answered");
        agent.verify();
    }

    @Test
    void retriesOnceWhenTheConnectionFails() {
        agent.expect(once(), requestTo("http://agent/ask")).andRespond(withException(new ConnectException("refused")));
        agent.expect(once(), requestTo("http://agent/ask"))
                .andRespond(withSuccess("{\"status\":\"answered\"}", MediaType.APPLICATION_JSON));

        assertThat(client.ask(new AskRequest("q", null), "r").path("status").asText()).isEqualTo("answered");
        agent.verify();
    }

    @Test
    void doesNotRetryATimeoutBecauseAskIsNotIdempotent() {
        agent.expect(once(), requestTo("http://agent/ask"))
                .andRespond(withException(new SocketTimeoutException("read timed out")));

        assertThatThrownBy(() -> client.ask(new AskRequest("q", null), "r"))
                .isInstanceOf(ResourceAccessException.class);
        agent.verify();  // exactly one call: no retry
    }
}
