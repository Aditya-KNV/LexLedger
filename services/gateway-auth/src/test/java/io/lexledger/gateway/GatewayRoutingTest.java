package io.lexledger.gateway;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import tools.jackson.databind.json.JsonMapper;

@SpringBootTest(properties = {
    "gateway.jwt-secret=test-secret-that-is-at-least-32-bytes-long",
    "USER_PASSWORD=user-password-123",
    "REVIEWER_PASSWORD=reviewer-password-123",
    "PIPELINE_PASSWORD=pipeline-password-123",
    "gateway.rate-limits.login.capacity=100",
})
@AutoConfigureMockMvc
class GatewayRoutingTest {

    private record Seen(String method, String uri, Headers headers, String body) {
    }

    private static final List<Seen> SEEN = new ArrayList<>();
    private static final HttpServer UPSTREAM = startUpstream();

    private static HttpServer startUpstream() {
        try {
            HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/", exchange -> {
                SEEN.add(new Seen(exchange.getRequestMethod(), exchange.getRequestURI().toString(),
                        exchange.getRequestHeaders(), new String(
                                exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8)));
                byte[] reply = "{\"ok\":true}".getBytes(StandardCharsets.UTF_8);
                exchange.getResponseHeaders().set("Content-Type", "application/json");
                exchange.sendResponseHeaders(200, reply.length);
                exchange.getResponseBody().write(reply);
                exchange.close();
            });
            server.start();
            return server;
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
    }

    @DynamicPropertySource
    static void upstreams(DynamicPropertyRegistry registry) {
        String url = "http://127.0.0.1:" + UPSTREAM.getAddress().getPort();
        for (String name : List.of("orchestrator", "retrieval", "ingestion", "audit")) {
            registry.add("gateway.upstream." + name, () -> url);
        }
    }

    @AfterAll
    static void stop() {
        UPSTREAM.stop(0);
    }

    @Autowired
    MockMvc mvc;

    @Autowired
    JsonMapper json;

    private String bearer(String user) throws Exception {
        String response = mvc.perform(post("/api/v1/auth/login")
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"%s\",\"password\":\"%s-password-123\"}"
                                .formatted(user, user)))
                .andExpect(status().isOk()).andReturn().getResponse().getContentAsString();
        return "Bearer " + json.readTree(response).get("token").asString();
    }

    @Test
    void rejectsWrongPasswordsAndMissingTokens() throws Exception {
        mvc.perform(post("/api/v1/auth/login").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"username\":\"user\",\"password\":\"nope\"}"))
                .andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/versions")).andExpect(status().isUnauthorized());
        mvc.perform(get("/api/v1/versions").header(HttpHeaders.AUTHORIZATION, "Bearer junk"))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void forwardsWithTrustedIdentityHeaders() throws Exception {
        SEEN.clear();
        mvc.perform(post("/api/v1/ask").header(HttpHeaders.AUTHORIZATION, bearer("user"))
                        .header("X-User-Role", "pipeline").header("X-User-Id", "someone-else")
                        .contentType(MediaType.APPLICATION_JSON).content("{\"question\":\"q\"}"))
                .andExpect(status().isOk());
        Seen seen = SEEN.getLast();
        assertThat(seen.uri()).isEqualTo("/v1/ask");
        assertThat(seen.body()).isEqualTo("{\"question\":\"q\"}");
        assertThat(seen.headers().get("X-User-Role")).containsExactly("user");
        assertThat(seen.headers().get("X-User-Id")).containsExactly("user");
        assertThat(seen.headers().containsKey("Authorization")).isFalse();
    }

    @Test
    void enforcesRoles() throws Exception {
        String user = bearer("user");
        mvc.perform(post("/api/v1/versions").header(HttpHeaders.AUTHORIZATION, user))
                .andExpect(status().isForbidden());
        mvc.perform(get("/api/v1/challenges").header(HttpHeaders.AUTHORIZATION, user))
                .andExpect(status().isForbidden());
        mvc.perform(post("/api/v1/versions/v1/promote")
                        .header(HttpHeaders.AUTHORIZATION, bearer("pipeline"))
                        .contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(status().isOk());
        mvc.perform(get("/api/v1/challenges?status=open")
                        .header(HttpHeaders.AUTHORIZATION, bearer("reviewer")))
                .andExpect(status().isOk());
        assertThat(SEEN.getLast().uri()).isEqualTo("/v1/challenges?status=open");
    }

    @Test
    void internalRoutesAreNotExposed() throws Exception {
        mvc.perform(post("/api/v1/receipts").header(HttpHeaders.AUTHORIZATION, bearer("user")))
                .andExpect(status().isNotFound());
    }

    @Test
    void limitsEachCaller() throws Exception {
        String reviewer = bearer("reviewer");
        int limited = 0;
        for (int i = 0; i < 80; i++) {
            var response = mvc.perform(get("/api/v1/audit/head")
                    .header(HttpHeaders.AUTHORIZATION, reviewer)).andReturn().getResponse();
            if (response.getStatus() == 429) {
                limited++;
                assertThat(response.getHeader(HttpHeaders.RETRY_AFTER)).isNotNull();
            }
        }
        assertThat(limited).isPositive();
        mvc.perform(get("/health/liveness")).andExpect(status().isOk())
                .andExpect(header().exists(RequestIdFilter.HEADER));
    }
}
