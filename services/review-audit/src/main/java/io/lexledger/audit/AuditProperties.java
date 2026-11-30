package io.lexledger.audit;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.validation.annotation.Validated;

/**
 * Settings. The keys and token have no defaults, so a missing secret stops the service.
 *
 * @param signingPrivateKey base64 PKCS#8 Ed25519 private key
 * @param signingPublicKey  base64 X.509 Ed25519 public key
 * @param internalToken     shared secret required to issue receipts
 * @param corpusRepo        local clone of the corpus repository; blank disables source checks
 */
@Validated
@ConfigurationProperties("audit")
public record AuditProperties(
        @NotBlank String signingPrivateKey,
        @NotBlank String signingPublicKey,
        @NotBlank @Size(min = 16) String internalToken,
        String corpusRepo) {
}
