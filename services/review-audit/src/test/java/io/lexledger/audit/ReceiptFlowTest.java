package io.lexledger.audit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.security.KeyPair;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;

/** Needs a migrated, disposable database. Its receipt tables are wiped. */
@SpringBootTest
@AutoConfigureMockMvc
@EnabledIfEnvironmentVariable(named = "TEST_DATABASE_JDBC_URL", matches = ".+")
class ReceiptFlowTest {

    @DynamicPropertySource
    static void properties(DynamicPropertyRegistry registry) throws Exception {
        KeyPair keys = SignerTest.keyPair();
        var base64 = Base64.getEncoder();
        registry.add("spring.datasource.url", () -> System.getenv("TEST_DATABASE_JDBC_URL"));
        registry.add("spring.datasource.username", () -> System.getenv("TEST_DATABASE_USER"));
        registry.add("spring.datasource.password", () -> System.getenv("TEST_DATABASE_PASSWORD"));
        registry.add("audit.signing-private-key",
                () -> base64.encodeToString(keys.getPrivate().getEncoded()));
        registry.add("audit.signing-public-key",
                () -> base64.encodeToString(keys.getPublic().getEncoded()));
        registry.add("audit.internal-token", () -> "test-internal-token");
    }

    @Autowired
    MockMvc mvc;

    @Autowired
    JdbcClient jdbc;

    @Autowired
    AuditChain chain;

    @BeforeEach
    void clean() {
        jdbc.sql("TRUNCATE challenges, receipts, audit_log").update();
    }

    private static String body(UUID id) {
        return """
                {"receiptId":"%s","userId":"alice","question":"How long?","answer":"180 days [1]",
                 "mode":"extractive","sector":"law","corpusTag":"v1","corpusCommit":"%s",
                 "corpusSeq":1,"promptHash":"%s","chunks":[],"claims":[]}
                """.formatted(id, "a".repeat(40), "b".repeat(64));
    }

    private void issue(UUID id) throws Exception {
        mvc.perform(post("/v1/receipts").contentType(MediaType.APPLICATION_JSON)
                        .header("X-Internal-Token", "test-internal-token").content(body(id)))
                .andExpect(status().isCreated());
    }

    private org.springframework.test.web.servlet.ResultActions verify(UUID id) throws Exception {
        return mvc.perform(get("/v1/receipts/{id}/verify", id)
                .header("X-User-Id", "alice").header("X-User-Role", "user"));
    }

    @Test
    void refusesToSignWithoutTheInternalToken() throws Exception {
        mvc.perform(post("/v1/receipts").contentType(MediaType.APPLICATION_JSON)
                        .content(body(UUID.randomUUID())))
                .andExpect(status().isUnauthorized());
    }

    @Test
    void issuingTwiceRecordsOneEntry() throws Exception {
        UUID id = UUID.randomUUID();
        issue(id);
        issue(id);
        assertThat(chain.verify().entries()).isEqualTo(1);
    }

    @Test
    void editingAnAuditRowFailsVerification() throws Exception {
        UUID first = UUID.randomUUID();
        UUID second = UUID.randomUUID();
        issue(first);
        issue(second);
        // Without a corpus repository the verdict can be no better than inconclusive.
        verify(second).andExpect(jsonPath("$.verdict").value("INCONCLUSIVE"));

        jdbc.sql("UPDATE audit_log SET payload = payload || ' ' WHERE seq = 1").update();

        verify(second).andExpect(jsonPath("$.verdict").value("INVALID"));
        assertThat(chain.verify().brokenAtSeq()).isEqualTo(1);
    }

    @Test
    void editingAReceiptFailsVerification() throws Exception {
        UUID id = UUID.randomUUID();
        issue(id);
        jdbc.sql("UPDATE receipts SET payload = replace(payload, '180', '90')").update();
        verify(id).andExpect(jsonPath("$.verdict").value("INVALID"))
                .andExpect(jsonPath("$.checks[0].status").value("FAIL"));
    }

    @Test
    void usersCannotReadEachOthersReceipts() throws Exception {
        UUID id = UUID.randomUUID();
        issue(id);
        mvc.perform(get("/v1/receipts/{id}", id)
                        .header("X-User-Id", "mallory").header("X-User-Role", "user"))
                .andExpect(status().isNotFound());
    }

    @Test
    void concurrentAppendsNeverForkTheChain() throws Exception {
        try (var pool = Executors.newFixedThreadPool(8)) {
            List<Future<?>> results = new ArrayList<>();
            for (int i = 0; i < 40; i++) {
                results.add(pool.submit(() -> {
                    issue(UUID.randomUUID());
                    return null;
                }));
            }
            for (Future<?> result : results) {
                result.get();
            }
        }
        assertThat(chain.verify()).isEqualTo(new AuditChain.Check(true, 40, null, null));
    }

    @Test
    void challengesFollowOneDecisionPath() throws Exception {
        UUID id = UUID.randomUUID();
        issue(id);
        String request = "{\"receiptId\":\"%s\",\"reason\":\"wrong period\"}".formatted(id);
        for (int i = 0; i < 2; i++) {
            mvc.perform(post("/v1/challenges").contentType(MediaType.APPLICATION_JSON)
                            .header("X-User-Id", "alice").header("X-User-Role", "user")
                            .header("Idempotency-Key", "k1").content(request))
                    .andExpect(status().isCreated());
        }
        UUID challenge = jdbc.sql("SELECT id FROM challenges").query(UUID.class).single();
        String decision = "{\"decision\":\"upheld\",\"note\":\"agreed\"}";
        mvc.perform(post("/v1/challenges/{id}/decision", challenge)
                        .contentType(MediaType.APPLICATION_JSON).header("X-User-Id", "alice")
                        .header("X-User-Role", "user").content(decision))
                .andExpect(status().isForbidden());
        for (int expected : new int[] {200, 409}) {
            mvc.perform(post("/v1/challenges/{id}/decision", challenge)
                            .contentType(MediaType.APPLICATION_JSON).header("X-User-Id", "rita")
                            .header("X-User-Role", "reviewer").content(decision))
                    .andExpect(status().is(expected));
        }
        assertThat(chain.verify().entries()).isEqualTo(3);
    }
}
