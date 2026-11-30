package io.lexledger.audit;

import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.UUID;

/** What the orchestrator asks to have signed. */
record ReceiptRequest(
        @NotNull UUID receiptId,
        @NotBlank @Size(max = 100) String userId,
        @NotBlank @Size(max = 1000) String question,
        @NotNull @Size(max = 20000) String answer,
        @NotBlank @Size(max = 40) String mode,
        @NotBlank @Size(max = 16) String sector,
        @NotBlank @Pattern(regexp = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}") String corpusTag,
        @NotBlank @Pattern(regexp = "[0-9a-f]{7,64}") String corpusCommit,
        int corpusSeq,
        @NotBlank @Pattern(regexp = "[0-9a-f]{64}") String promptHash,
        @NotNull @Size(max = 20) List<@Valid Chunk> chunks,
        @NotNull @Size(max = 50) List<@Valid ClaimVerdict> claims) {

    record Chunk(
            long chunkId,
            @NotBlank @Size(max = 200) String docPath,
            @NotBlank @Size(max = 20) String provisionKey,
            @NotBlank @Pattern(regexp = "[0-9a-f]{64}") String contentHash) {
    }

    record ClaimVerdict(
            @NotNull @Size(max = 4000) String text,
            long chunkId,
            @NotBlank @Size(max = 20) String verdict) {
    }
}
