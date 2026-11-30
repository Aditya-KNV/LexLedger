package io.lexledger.audit;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Re-checks a receipt from first principles. */
@Service
class VerificationService {

    private static final Logger log = LoggerFactory.getLogger(VerificationService.class);

    enum Status { PASS, FAIL, SKIPPED }

    enum Verdict { VALID, INVALID, INCONCLUSIVE }

    record Check(String name, Status status, String detail) {
    }

    record Report(UUID receiptId, Verdict verdict, List<Check> checks) {

        static Report of(UUID id, List<Check> checks) {
            Verdict verdict = Verdict.VALID;
            if (checks.stream().anyMatch(c -> c.status() == Status.FAIL)) {
                verdict = Verdict.INVALID;
            } else if (checks.stream().anyMatch(c -> c.status() == Status.SKIPPED)) {
                verdict = Verdict.INCONCLUSIVE;
            }
            return new Report(id, verdict, checks);
        }
    }

    private record Provision(String title, String body, String contentHash) {
    }

    private final JdbcClient jdbc;
    private final AuditChain chain;
    private final Signer signer;
    private final CorpusSource corpus;
    private final JsonMapper json;

    VerificationService(JdbcClient jdbc, AuditChain chain, Signer signer, CorpusSource corpus,
                        JsonMapper json) {
        this.jdbc = jdbc;
        this.chain = chain;
        this.signer = signer;
        this.corpus = corpus;
        this.json = json;
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    Report verify(ReceiptService.Stored receipt) {
        List<Check> checks = new ArrayList<>();
        boolean signed = signer.verify(receipt.payload(), receipt.signature());
        checks.add(check("signature", signed, "Ed25519 signature matches the receipt",
                "receipt text or signature was altered"));
        checks.add(checkChain());
        checks.add(checkAuditEntry(receipt));
        if (!signed) {
            // An unsigned payload cannot be trusted to say what to compare against.
            return Report.of(receipt.id(), checks);
        }
        JsonNode body = json.readTree(receipt.payload()).get("receipt");
        checks.add(checkProvisions(body));
        checks.add(checkSource(body));
        checks.add(checkAnchors());
        return Report.of(receipt.id(), checks);
    }

    private Check checkChain() {
        AuditChain.Check result = chain.verify();
        return check("auditChain", result.valid(), result.entries() + " entries linked correctly",
                "broken at entry " + result.brokenAtSeq() + ": " + result.reason());
    }

    private Check checkAuditEntry(ReceiptService.Stored receipt) {
        Optional<AuditChain.Entry> entry = chain.find(receipt.auditSeq());
        boolean matches = entry.isPresent()
                && entry.get().intact()
                && entry.get().eventType().equals("RECEIPT_ISSUED")
                && entry.get().refId().equals(receipt.id().toString())
                && Hashes.sha256(receipt.payload()).equals(
                        json.readTree(entry.get().payload()).path("receiptHash").asString(""));
        return check("auditEntry", matches, "receipt is recorded in the audit log",
                "audit log does not record this receipt");
    }

    private Check checkProvisions(JsonNode body) {
        for (JsonNode chunk : body.get("chunks")) {
            long id = chunk.get("chunkId").asLong();
            String expected = chunk.get("contentHash").asString();
            Optional<Provision> row = provision(id);
            if (row.isEmpty() || !row.get().contentHash().equals(expected)
                    || !Hashes.sha256(row.get().title() + "\n" + row.get().body())
                            .equals(expected)) {
                return new Check("storedPassages", Status.FAIL,
                        "stored passage " + id + " differs from the receipt");
            }
        }
        return new Check("storedPassages", Status.PASS, "stored passages match their hashes");
    }

    private Check checkSource(JsonNode body) {
        String name = "corpusSource";
        if (!corpus.available()) {
            return new Check(name, Status.SKIPPED, "corpus repository is not available");
        }
        String tag = body.get("corpusTag").asString();
        String commit = body.get("corpusCommit").asString();
        try {
            Optional<String> tagged = corpus.commitOfTag(tag);
            if (tagged.isEmpty()) {
                return new Check(name, Status.SKIPPED, "tag " + tag + " is not in the repository");
            }
            if (!tagged.get().equals(commit)) {
                return new Check(name, Status.FAIL, "tag " + tag + " no longer points at " + commit);
            }
            for (JsonNode chunk : body.get("chunks")) {
                Optional<Provision> row = provision(chunk.get("chunkId").asLong());
                Optional<String> file = corpus.read(commit, chunk.get("docPath").asString());
                boolean found = row.isPresent() && file.isPresent()
                        && Hashes.sha256(row.get().title() + "\n" + row.get().body())
                                .equals(chunk.get("contentHash").asString())
                        && file.get().contains(row.get().body())
                        && file.get().contains(": " + row.get().title());
                if (!found) {
                    return new Check(name, Status.FAIL, "cited text is not in "
                            + chunk.get("docPath").asString() + " at " + tag);
                }
            }
            return new Check(name, Status.PASS, "cited text found in Git at " + tag);
        } catch (IOException e) {
            log.warn("could not read the corpus repository", e);
            return new Check(name, Status.SKIPPED, "corpus repository could not be read");
        }
    }

    /** Compares the log with chain heads previously recorded outside the database. */
    private Check checkAnchors() {
        String name = "anchors";
        if (!corpus.available()) {
            return new Check(name, Status.SKIPPED, "corpus repository is not available");
        }
        try {
            List<CorpusSource.Anchor> anchors = corpus.anchors();
            for (CorpusSource.Anchor anchor : anchors) {
                boolean same = chain.find(anchor.seq())
                        .map(e -> e.entryHash().equals(anchor.entryHash())).orElse(false);
                if (!same) {
                    return new Check(name, Status.FAIL,
                            "log differs from the head anchored at entry " + anchor.seq());
                }
            }
            return new Check(name, Status.PASS, anchors.size() + " anchored heads match");
        } catch (IOException e) {
            log.warn("could not read anchors", e);
            return new Check(name, Status.SKIPPED, "corpus repository could not be read");
        }
    }

    private Optional<Provision> provision(long id) {
        return jdbc.sql("SELECT title, body, content_hash FROM provisions WHERE id = :id")
                .param("id", id)
                .query((rs, n) -> new Provision(rs.getString("title"), rs.getString("body"),
                        rs.getString("content_hash")))
                .optional();
    }

    private static Check check(String name, boolean passed, String pass, String fail) {
        return new Check(name, passed ? Status.PASS : Status.FAIL, passed ? pass : fail);
    }
}
