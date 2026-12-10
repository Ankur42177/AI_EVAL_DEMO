package dev.kevanalyst.gateway.config;

import java.net.http.HttpClient;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

/** The RestClient used to call the Python agent, with explicit timeouts. */
@Configuration
public class HttpClientConfig {

    @Bean
    RestClient agentRestClient(RestClient.Builder builder, GatewayProperties properties) {
        // Without a connect timeout a dead host can hang a request thread for minutes.
        HttpClient http = HttpClient.newBuilder().connectTimeout(properties.connectTimeout()).build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(properties.readTimeout());
        return builder.baseUrl(properties.agentBaseUrl()).requestFactory(factory).build();
    }
}
