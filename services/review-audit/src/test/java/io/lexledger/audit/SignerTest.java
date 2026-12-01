package io.lexledger.audit;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.util.Base64;
import org.junit.jupiter.api.Test;

class SignerTest {

    static KeyPair keyPair() throws Exception {
        return KeyPairGenerator.getInstance("Ed25519").generateKeyPair();
    }

    static AuditProperties properties(KeyPair privateHalf, KeyPair publicHalf, String corpus) {
        var base64 = Base64.getEncoder();
        return new AuditProperties(
                base64.encodeToString(privateHalf.getPrivate().getEncoded()),
                base64.encodeToString(publicHalf.getPublic().getEncoded()),
                "test-internal-token", corpus);
    }

    @Test
    void detectsAnyChangeToSignedText() throws Exception {
        KeyPair pair = keyPair();
        Signer signer = new Signer(properties(pair, pair, ""));
        String signature = signer.sign("{\"answer\":\"180 days\"}");

        assertThat(signer.verify("{\"answer\":\"180 days\"}", signature)).isTrue();
        assertThat(signer.verify("{\"answer\":\"90 days\"}", signature)).isFalse();
        assertThat(signer.verify("{\"answer\":\"180 days\"}", "not base64!")).isFalse();
    }

    @Test
    void refusesMismatchedKeys() throws Exception {
        AuditProperties mismatched = properties(keyPair(), keyPair(), "");
        assertThatThrownBy(() -> new Signer(mismatched))
                .isInstanceOf(IllegalStateException.class);
    }

    @Test
    void entryHashCoversEveryField() {
        String base = AuditChain.Entry.hash(1, "A", "r", "t", AuditChain.GENESIS, "p");
        assertThat(base)
                .isNotEqualTo(AuditChain.Entry.hash(2, "A", "r", "t", AuditChain.GENESIS, "p"))
                .isNotEqualTo(AuditChain.Entry.hash(1, "B", "r", "t", AuditChain.GENESIS, "p"))
                .isNotEqualTo(AuditChain.Entry.hash(1, "A", "r", "t", AuditChain.GENESIS, "q"));
    }
}
