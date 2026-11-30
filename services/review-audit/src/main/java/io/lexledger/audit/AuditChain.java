package io.lexledger.audit;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Optional;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/**
 * Append-only, hash-chained log. Tamper-evident, not tamper-proof: whoever can rewrite the
 * whole table can rebuild the chain, which is why the head is also anchored in Git.
 */
@Repository
class AuditChain {

    static final String GENESIS = "0".repeat(64);
    private static final long LOCK_ID = 727_003;

    record Entry(long seq, String eventType, String refId, String payload, String createdAt,
                 String prevHash, String entryHash) {

        /** The payload goes last: it is the only field that may contain newlines. */
        static String hash(long seq, String eventType, String refId, String createdAt,
                           String prevHash, String payload) {
            return Hashes.sha256(String.join("\n", Long.toString(seq), eventType, refId,
                    createdAt, prevHash, payload));
        }

        boolean intact() {
            return entryHash.equals(hash(seq, eventType, refId, createdAt, prevHash, payload));
        }
    }

    record Check(boolean valid, long entries, Long brokenAtSeq, String reason) {
    }

    private static final RowMapper<Entry> MAPPER = (rs, n) -> new Entry(
            rs.getLong("seq"), rs.getString("event_type"), rs.getString("ref_id"),
            rs.getString("payload"), rs.getString("created_at"), rs.getString("prev_hash"),
            rs.getString("entry_hash"));

    private final JdbcClient jdbc;

    AuditChain(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    /**
     * Appends inside the caller's transaction. The advisory lock is held until commit, so two
     * writers can never extend the same head and fork the chain.
     */
    @Transactional(propagation = Propagation.MANDATORY)
    Entry append(String eventType, String refId, String payload) {
        jdbc.sql("SELECT pg_advisory_xact_lock(:id)").param("id", LOCK_ID)
                .query((rs, n) -> 0).single();
        Optional<Entry> head = head();
        long seq = head.map(e -> e.seq() + 1).orElse(1L);
        String prevHash = head.map(Entry::entryHash).orElse(GENESIS);
        String createdAt = Instant.now().truncatedTo(ChronoUnit.MICROS).toString();
        Entry entry = new Entry(seq, eventType, refId, payload, createdAt, prevHash,
                Entry.hash(seq, eventType, refId, createdAt, prevHash, payload));
        jdbc.sql("""
                INSERT INTO audit_log
                    (seq, event_type, ref_id, payload, created_at, prev_hash, entry_hash)
                VALUES (:seq, :type, :ref, :payload, :createdAt, :prev, :hash)
                """)
                .param("seq", seq).param("type", eventType).param("ref", refId)
                .param("payload", payload).param("createdAt", createdAt)
                .param("prev", prevHash).param("hash", entry.entryHash())
                .update();
        return entry;
    }

    Optional<Entry> head() {
        return jdbc.sql("SELECT * FROM audit_log ORDER BY seq DESC LIMIT 1")
                .query(MAPPER).optional();
    }

    Optional<Entry> find(long seq) {
        return jdbc.sql("SELECT * FROM audit_log WHERE seq = :seq").param("seq", seq)
                .query(MAPPER).optional();
    }

    /** Walks the whole chain from the beginning, one page at a time. */
    Check verify() {
        long expectedSeq = 1;
        String expectedPrev = GENESIS;
        while (true) {
            var page = jdbc.sql("SELECT * FROM audit_log WHERE seq >= :from ORDER BY seq LIMIT 500")
                    .param("from", expectedSeq).query(MAPPER).list();
            if (page.isEmpty()) {
                long below = jdbc.sql("SELECT count(*) FROM audit_log WHERE seq < 1")
                        .query(Long.class).single();
                return below == 0
                        ? new Check(true, expectedSeq - 1, null, null)
                        : new Check(false, expectedSeq - 1, 0L, "unexpected entry before start");
            }
            for (Entry entry : page) {
                String problem = null;
                if (entry.seq() != expectedSeq) {
                    problem = "entry " + expectedSeq + " is missing";
                } else if (!entry.prevHash().equals(expectedPrev)) {
                    problem = "link to the previous entry is broken";
                } else if (!entry.intact()) {
                    problem = "entry content does not match its hash";
                }
                if (problem != null) {
                    return new Check(false, expectedSeq - 1, expectedSeq, problem);
                }
                expectedSeq++;
                expectedPrev = entry.entryHash();
            }
        }
    }
}
