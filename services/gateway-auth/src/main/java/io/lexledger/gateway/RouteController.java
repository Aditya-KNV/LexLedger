package io.lexledger.gateway;

import jakarta.servlet.http.HttpServletRequest;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * The complete list of public routes. Anything not named here cannot be reached from outside;
 * in particular, receipt issuing and embedding are internal only.
 */
@RestController
@RequestMapping("/api/v1")
class RouteController {

    private static final String TAG = "{tag:[A-Za-z0-9][A-Za-z0-9._-]{0,63}}";

    private final Proxy proxy;
    private final GatewayProperties.Upstream upstream;

    RouteController(Proxy proxy, GatewayProperties properties) {
        this.proxy = proxy;
        this.upstream = properties.upstream();
    }

    @PostMapping("/ask")
    ResponseEntity<byte[]> ask(HttpServletRequest request, JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.orchestrator(), "/v1/ask");
    }

    @PostMapping("/search")
    ResponseEntity<byte[]> search(HttpServletRequest request, JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.retrieval(), "/v1/search");
    }

    @GetMapping("/versions")
    ResponseEntity<byte[]> versions(HttpServletRequest request, JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.ingestion(), "/v1/versions");
    }

    @PostMapping("/versions")
    ResponseEntity<byte[]> createVersion(HttpServletRequest request,
                                         JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.ingestion(), "/v1/versions");
    }

    @GetMapping("/versions/" + TAG)
    ResponseEntity<byte[]> version(@PathVariable String tag, HttpServletRequest request,
                                   JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.ingestion(), "/v1/versions/{tag}", tag);
    }

    @PostMapping("/versions/" + TAG + "/promote")
    ResponseEntity<byte[]> promote(@PathVariable String tag, HttpServletRequest request,
                                   JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.ingestion(),
                "/v1/versions/{tag}/promote", tag);
    }

    @PostMapping("/versions/" + TAG + "/reject")
    ResponseEntity<byte[]> reject(@PathVariable String tag, HttpServletRequest request,
                                  JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.ingestion(),
                "/v1/versions/{tag}/reject", tag);
    }

    @GetMapping("/receipts/{id}")
    ResponseEntity<byte[]> receipt(@PathVariable UUID id, HttpServletRequest request,
                                   JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/receipts/{id}", id);
    }

    @GetMapping("/receipts/{id}/verify")
    ResponseEntity<byte[]> verifyReceipt(@PathVariable UUID id, HttpServletRequest request,
                                         JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/receipts/{id}/verify", id);
    }

    @GetMapping("/audit/head")
    ResponseEntity<byte[]> auditHead(HttpServletRequest request, JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/audit/head");
    }

    @GetMapping("/audit/verify")
    ResponseEntity<byte[]> auditVerify(HttpServletRequest request,
                                       JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/audit/verify");
    }

    @GetMapping("/challenges")
    ResponseEntity<byte[]> challenges(HttpServletRequest request, JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/challenges");
    }

    @PostMapping("/challenges")
    ResponseEntity<byte[]> raiseChallenge(HttpServletRequest request,
                                          JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(), "/v1/challenges");
    }

    @PostMapping("/challenges/{id}/decision")
    ResponseEntity<byte[]> decide(@PathVariable UUID id, HttpServletRequest request,
                                  JwtAuthenticationToken caller) {
        return proxy.forward(request, caller, upstream.audit(),
                "/v1/challenges/{id}/decision", id);
    }
}
