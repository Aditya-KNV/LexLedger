package io.lexledger.gateway;

import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.util.UriComponentsBuilder;

/** Forwards an authenticated request, replacing any identity headers the client sent. */
@Component
class Proxy {

    private static final Logger log = LoggerFactory.getLogger(Proxy.class);
    private static final Pattern IDEMPOTENCY_KEY = Pattern.compile("[A-Za-z0-9._-]{1,100}");

    private final RestClient client;
    private final int maxBodyBytes;

    Proxy(GatewayProperties properties) {
        // HTTP/1.1 explicitly: the upstream servers do not speak h2c upgrades.
        var http = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(3))
                .build();
        var factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(properties.upstream().timeout());
        this.client = RestClient.builder().requestFactory(factory).build();
        this.maxBodyBytes = properties.upstream().maxBodyBytes();
    }

    /**
     * @param base upstream service
     * @param path fixed upstream path template; variables are encoded, never concatenated
     */
    ResponseEntity<byte[]> forward(HttpServletRequest request, JwtAuthenticationToken caller,
                                   URI base, String path, Object... variables) {
        var builder = UriComponentsBuilder.fromUri(base).path(path);
        URI target = builder.buildAndExpand(variables).encode().toUri();
        String status = request.getParameter("status");
        if (status != null) {
            target = UriComponentsBuilder.fromUri(target)
                    .queryParam("status", "{status}").build(status);
        }
        HttpMethod method = HttpMethod.valueOf(request.getMethod());
        byte[] body = read(request);
        var spec = client.method(method).uri(target).headers(headers -> {
            headers.set("X-User-Id", caller.getName());
            headers.set("X-User-Role",
                    caller.getToken().getClaimAsString(SecurityConfig.ROLE_CLAIM));
            headers.set(RequestIdFilter.HEADER, MDC.get(RequestIdFilter.MDC_KEY));
            if (request.getContentType() != null) {
                headers.set(HttpHeaders.CONTENT_TYPE, request.getContentType());
            }
            String key = request.getHeader("Idempotency-Key");
            if (key != null && IDEMPOTENCY_KEY.matcher(key).matches()) {
                headers.set("Idempotency-Key", key);
            }
        });
        if (body.length > 0) {
            spec.body(body);
        }
        try {
            return spec.exchange((sent, response) -> {
                var reply = ResponseEntity.status(response.getStatusCode());
                var type = response.getHeaders().getContentType();
                if (type != null) {
                    reply.contentType(type);
                }
                return reply.body(response.getBody().readAllBytes());
            });
        } catch (ResourceAccessException e) {
            log.warn("upstream {} unreachable: {}", base.getHost(), e.getMessage());
            throw new ResponseStatusException(HttpStatus.BAD_GATEWAY, "upstream unavailable");
        }
    }

    private byte[] read(HttpServletRequest request) {
        try {
            byte[] body = request.getInputStream().readNBytes(maxBodyBytes + 1);
            if (body.length > maxBodyBytes) {
                throw new ResponseStatusException(HttpStatus.CONTENT_TOO_LARGE,
                        "request body too large");
            }
            return body;
        } catch (IOException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "unreadable request body");
        }
    }
}
