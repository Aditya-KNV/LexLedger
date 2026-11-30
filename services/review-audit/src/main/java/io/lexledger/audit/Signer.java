package io.lexledger.audit;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.PrivateKey;
import java.security.PublicKey;
import java.security.Signature;
import java.security.SignatureException;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import org.springframework.stereotype.Component;

/** Ed25519 signatures over the exact receipt text. */
@Component
class Signer {

    private static final String ALGORITHM = "Ed25519";

    private final PrivateKey privateKey;
    private final PublicKey publicKey;
    private final String publicKeyBase64;
    private final String keyId;

    Signer(AuditProperties properties) throws GeneralSecurityException {
        KeyFactory factory = KeyFactory.getInstance(ALGORITHM);
        byte[] publicBytes = Base64.getDecoder().decode(properties.signingPublicKey().trim());
        this.privateKey = factory.generatePrivate(new PKCS8EncodedKeySpec(
                Base64.getDecoder().decode(properties.signingPrivateKey().trim())));
        this.publicKey = factory.generatePublic(new X509EncodedKeySpec(publicBytes));
        this.publicKeyBase64 = Base64.getEncoder().encodeToString(publicBytes);
        this.keyId = Hashes.sha256(publicBytes).substring(0, 16);
        // Fail at startup rather than issue receipts that can never verify.
        if (!verify("key-check", sign("key-check"))) {
            throw new IllegalStateException("signing keys do not belong together");
        }
    }

    String sign(String text) {
        try {
            Signature signature = Signature.getInstance(ALGORITHM);
            signature.initSign(privateKey);
            signature.update(text.getBytes(StandardCharsets.UTF_8));
            return Base64.getEncoder().encodeToString(signature.sign());
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException("signing failed", e);
        }
    }

    boolean verify(String text, String signatureBase64) {
        try {
            Signature signature = Signature.getInstance(ALGORITHM);
            signature.initVerify(publicKey);
            signature.update(text.getBytes(StandardCharsets.UTF_8));
            return signature.verify(Base64.getDecoder().decode(signatureBase64));
        } catch (SignatureException | IllegalArgumentException e) {
            return false;
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException("verification failed", e);
        }
    }

    String keyId() {
        return keyId;
    }

    String publicKeyBase64() {
        return publicKeyBase64;
    }
}
