package io.lexledger.audit;

import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;

/** Contested answers and the reviewer's decisions, both recorded in the audit log. */
@Service
class ChallengeService {

    record Challenge(UUID id, UUID receiptId, String raisedBy, String reason, String status,
                     String decidedBy, String decisionNote, Instant createdAt) {
    }

    private final JdbcClient jdbc;
    private final AuditChain chain;
    private final JsonMapper json;

    ChallengeService(JdbcClient jdbc, AuditChain chain, JsonMapper json) {
        this.jdbc = jdbc;
        this.chain = chain;
        this.json = json;
    }

    @Transactional
    Challenge raise(UUID receiptId, String user, String reason, String idempotencyKey) {
        if (idempotencyKey != null) {
            jdbc.sql("SELECT pg_advisory_xact_lock(hashtextextended(:key, 1))")
                    .param("key", user + "\n" + idempotencyKey)
                    .query((rs, n) -> 0).single();
            Optional<Challenge> earlier = jdbc.sql("""
                    SELECT * FROM challenges WHERE raised_by = :user AND idempotency_key = :key
                    """)
                    .param("user", user).param("key", idempotencyKey)
                    .query(ChallengeService::map).optional();
            if (earlier.isPresent()) {
                return earlier.get();
            }
        }
        UUID id = UUID.randomUUID();
        jdbc.sql("""
                INSERT INTO challenges (id, receipt_id, raised_by, reason, idempotency_key)
                VALUES (:id, :receipt, :user, :reason, :key)
                """)
                .param("id", id).param("receipt", receiptId).param("user", user)
                .param("reason", reason).param("key", idempotencyKey)
                .update();
        chain.append("CHALLENGE_RAISED", id.toString(), json.writeValueAsString(Map.of(
                "receiptId", receiptId, "raisedBy", user, "reason", reason)));
        return get(id);
    }

    List<Challenge> list(String status) {
        return jdbc.sql("""
                SELECT * FROM challenges
                WHERE CAST(:status AS text) IS NULL OR status = :status
                ORDER BY created_at DESC LIMIT 100
                """)
                .param("status", status).query(ChallengeService::map).list();
    }

    @Transactional
    Challenge decide(UUID id, String reviewer, String decision, String note) {
        int updated = jdbc.sql("""
                UPDATE challenges SET status = :status, decided_by = :reviewer,
                    decision_note = :note, decided_at = :now
                WHERE id = :id AND status = 'open'
                """)
                .param("status", decision).param("reviewer", reviewer).param("note", note)
                .param("now", Timestamp.from(Instant.now())).param("id", id)
                .update();
        Challenge challenge = get(id);
        if (updated == 0) {
            throw new ResponseStatusException(HttpStatus.CONFLICT, "challenge is already decided");
        }
        chain.append("CHALLENGE_DECIDED", id.toString(), json.writeValueAsString(Map.of(
                "decision", decision, "reviewer", reviewer, "note", note)));
        return challenge;
    }

    private Challenge get(UUID id) {
        return jdbc.sql("SELECT * FROM challenges WHERE id = :id").param("id", id)
                .query(ChallengeService::map).optional()
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND,
                        "unknown challenge"));
    }

    private static Challenge map(ResultSet rs, int row) throws SQLException {
        return new Challenge(rs.getObject("id", UUID.class),
                rs.getObject("receipt_id", UUID.class), rs.getString("raised_by"),
                rs.getString("reason"), rs.getString("status"), rs.getString("decided_by"),
                rs.getString("decision_note"), rs.getTimestamp("created_at").toInstant());
    }
}
