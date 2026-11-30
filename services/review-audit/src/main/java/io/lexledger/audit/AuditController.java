package io.lexledger.audit;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

/**
 * Identity headers are set by the gateway, which strips any sent by clients. This service is
 * only reachable inside the cluster.
 */
@RestController
@RequestMapping("/v1")
class AuditController {

    private static final String USER = "X-User-Id";
    private static final String ROLE = "X-User-Role";
    private static final Set<String> STAFF = Set.of("reviewer", "pipeline");

    record ChallengeRequest(@NotNull UUID receiptId,
                            @NotBlank @Size(max = 2000) String reason) {
    }

    record DecisionRequest(@NotBlank @Pattern(regexp = "upheld|dismissed") String decision,
                           @NotBlank @Size(max = 2000) String note) {
    }

    private final ReceiptService receipts;
    private final VerificationService verification;
    private final ChallengeService challenges;
    private final AuditChain chain;
    private final byte[] internalToken;

    AuditController(ReceiptService receipts, VerificationService verification,
                    ChallengeService challenges, AuditChain chain, AuditProperties properties) {
        this.receipts = receipts;
        this.verification = verification;
        this.challenges = challenges;
        this.chain = chain;
        this.internalToken = properties.internalToken().getBytes(StandardCharsets.UTF_8);
    }

    @PostMapping("/receipts")
    @ResponseStatus(HttpStatus.CREATED)
    Map<String, Object> issue(
            @RequestHeader(name = "X-Internal-Token", defaultValue = "") String token,
            @Valid @RequestBody ReceiptRequest request) {
        // Only the orchestrator may obtain a signature.
        if (!MessageDigest.isEqual(internalToken, token.getBytes(StandardCharsets.UTF_8))) {
            throw new ResponseStatusException(HttpStatus.UNAUTHORIZED, "invalid internal token");
        }
        return receipts.view(receipts.issue(request));
    }

    @GetMapping("/receipts/{id}")
    Map<String, Object> receipt(@PathVariable UUID id,
                                @RequestHeader(USER) String user,
                                @RequestHeader(ROLE) String role) {
        return receipts.view(visible(id, user, role));
    }

    @GetMapping("/receipts/{id}/verify")
    VerificationService.Report verify(@PathVariable UUID id,
                                      @RequestHeader(USER) String user,
                                      @RequestHeader(ROLE) String role) {
        return verification.verify(visible(id, user, role));
    }

    @GetMapping("/audit/head")
    Map<String, Object> head() {
        return chain.head()
                .<Map<String, Object>>map(e -> Map.of("seq", e.seq(), "entryHash", e.entryHash()))
                .orElse(Map.of("seq", 0, "entryHash", AuditChain.GENESIS));
    }

    @GetMapping("/audit/verify")
    AuditChain.Check verifyChain() {
        return chain.verify();
    }

    @PostMapping("/challenges")
    @ResponseStatus(HttpStatus.CREATED)
    ChallengeService.Challenge raise(
            @RequestHeader(USER) String user,
            @RequestHeader(ROLE) String role,
            @RequestHeader(name = "Idempotency-Key", required = false) String idempotencyKey,
            @Valid @RequestBody ChallengeRequest request) {
        visible(request.receiptId(), user, role);
        if (idempotencyKey != null && idempotencyKey.length() > 100) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "idempotency key too long");
        }
        return challenges.raise(request.receiptId(), user, request.reason(), idempotencyKey);
    }

    @GetMapping("/challenges")
    List<ChallengeService.Challenge> list(@RequestHeader(ROLE) String role,
                                          @RequestParam(required = false) String status) {
        requireReviewer(role);
        return challenges.list(status);
    }

    @PostMapping("/challenges/{id}/decision")
    ChallengeService.Challenge decide(@PathVariable UUID id,
                                      @RequestHeader(USER) String user,
                                      @RequestHeader(ROLE) String role,
                                      @Valid @RequestBody DecisionRequest request) {
        requireReviewer(role);
        return challenges.decide(id, user, request.decision(), request.note());
    }

    /** Receipts contain the question asked, so users see only their own. */
    private ReceiptService.Stored visible(UUID id, String user, String role) {
        return receipts.find(id)
                .filter(r -> r.userId().equals(user) || STAFF.contains(role))
                .orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND,
                        "unknown receipt"));
    }

    private static void requireReviewer(String role) {
        if (!"reviewer".equals(role)) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, "reviewer role required");
        }
    }
}
