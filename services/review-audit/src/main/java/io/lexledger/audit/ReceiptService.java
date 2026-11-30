package io.lexledger.audit;

import java.sql.Timestamp;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.json.JsonMapper;

@Service
class ReceiptService {

    /** A receipt as stored: {@code payload} is exactly the text that was signed. */
    record Stored(UUID id, String userId, String payload, String signature, String keyId,
                  long auditSeq) {
    }

    private final JdbcClient jdbc;
    private final AuditChain chain;
    private final Signer signer;
    private final JsonMapper json;

    ReceiptService(JdbcClient jdbc, AuditChain chain, Signer signer, JsonMapper json) {
        this.jdbc = jdbc;
        this.chain = chain;
        this.signer = signer;
        this.json = json;
    }

    /** Signs and logs a receipt. Re-sending the same receipt ID returns the original. */
    @Transactional
    Stored issue(ReceiptRequest request) {
        // Serialise concurrent retries of one receipt before checking whether it exists.
        jdbc.sql("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))")
                .param("id", request.receiptId().toString())
                .query((rs, n) -> 0).single();
        Optional<Stored> existing = find(request.receiptId());
        if (existing.isPresent()) {
            if (!existing.get().userId().equals(request.userId())) {
                throw new ResponseStatusException(HttpStatus.CONFLICT, "receipt ID already used");
            }
            return existing.get();
        }
        Instant issuedAt = Instant.now().truncatedTo(ChronoUnit.MICROS);
        Map<String, Object> document = new LinkedHashMap<>();
        document.put("receipt", request);
        document.put("issuedAt", issuedAt.toString());
        document.put("keyId", signer.keyId());
        String payload = json.writeValueAsString(document);
        String signature = signer.sign(payload);
        AuditChain.Entry entry = chain.append("RECEIPT_ISSUED", request.receiptId().toString(),
                json.writeValueAsString(Map.of(
                        "receiptHash", Hashes.sha256(payload), "signature", signature)));
        jdbc.sql("""
                INSERT INTO receipts (id, user_id, payload, signature, key_id, audit_seq, created_at)
                VALUES (:id, :user, :payload, :signature, :keyId, :seq, :createdAt)
                """)
                .param("id", request.receiptId()).param("user", request.userId())
                .param("payload", payload).param("signature", signature)
                .param("keyId", signer.keyId()).param("seq", entry.seq())
                .param("createdAt", Timestamp.from(issuedAt))
                .update();
        return new Stored(request.receiptId(), request.userId(), payload, signature,
                signer.keyId(), entry.seq());
    }

    Optional<Stored> find(UUID id) {
        return jdbc.sql("SELECT * FROM receipts WHERE id = :id").param("id", id)
                .query((rs, n) -> new Stored(rs.getObject("id", UUID.class),
                        rs.getString("user_id"), rs.getString("payload"),
                        rs.getString("signature"), rs.getString("key_id"),
                        rs.getLong("audit_seq")))
                .optional();
    }

    Map<String, Object> view(Stored stored) {
        Map<String, Object> view = new LinkedHashMap<>();
        view.put("receiptId", stored.id());
        view.put("payload", stored.payload());
        view.put("signature", stored.signature());
        view.put("keyId", stored.keyId());
        view.put("publicKey", signer.publicKeyBase64());
        view.put("auditSeq", stored.auditSeq());
        return view;
    }
}
