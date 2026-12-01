package io.lexledger.audit;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Base64;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerMapping;
import org.yaml.snakeyaml.Yaml;

/** The routes in code and in the committed OpenAPI contract must be the same. */
@SpringBootTest
class ContractTest {

    @DynamicPropertySource
    static void keys(DynamicPropertyRegistry registry) throws Exception {
        var pair = SignerTest.keyPair();
        var base64 = Base64.getEncoder();
        registry.add("audit.signing-private-key",
                () -> base64.encodeToString(pair.getPrivate().getEncoded()));
        registry.add("audit.signing-public-key",
                () -> base64.encodeToString(pair.getPublic().getEncoded()));
        registry.add("audit.internal-token", () -> "test-internal-token");
        // Routes can be listed without a database.
        registry.add("spring.datasource.url",
                () -> "jdbc:postgresql://127.0.0.1:1/unused");
    }

    @Autowired
    @Qualifier("requestMappingHandlerMapping")
    RequestMappingHandlerMapping mappings;

    @Test
    @SuppressWarnings("unchecked")
    void routesMatchTheContract() throws Exception {
        Path contract = Path.of("..", "..", "contracts", "openapi", "review-audit.yaml");
        Map<String, Object> document = new Yaml().load(Files.readString(contract));
        Set<String> declared = new TreeSet<>();
        ((Map<String, Map<String, Object>>) document.get("paths")).forEach(
                (path, operations) -> operations.keySet().forEach(
                        method -> declared.add(method.toUpperCase() + " " + path)));

        Set<String> implemented = new TreeSet<>();
        mappings.getHandlerMethods().keySet().forEach(info -> info.getPatternValues().stream()
                .filter(path -> !path.equals("/error"))
                // Drop inline patterns: {tag:[a-z]{1,3}} is documented as {tag}.
                .map(path -> path.replaceAll(":(?:[^{}]|\\{[^{}]*})+(?=})", ""))
                .forEach(path -> info.getMethodsCondition().getMethods().forEach(
                        method -> implemented.add(method.name() + " " + path))));

        assertThat(implemented).isEqualTo(declared);
    }
}
