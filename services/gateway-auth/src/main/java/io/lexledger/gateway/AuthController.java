package io.lexledger.gateway;

import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.time.Instant;
import java.util.Map;
import java.util.UUID;
import java.util.function.Function;
import java.util.stream.Collectors;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.JwsHeader;
import org.springframework.security.oauth2.jwt.JwtClaimsSet;
import org.springframework.security.oauth2.jwt.JwtEncoder;
import org.springframework.security.oauth2.jwt.JwtEncoderParameters;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
class AuthController {

    private static final Logger log = LoggerFactory.getLogger(AuthController.class);

    record Login(@NotBlank @Size(max = 64) String username,
                 @NotBlank @Size(max = 72) String password) {
    }

    private record Account(String passwordHash, String role) {
    }

    private final Map<String, Account> accounts;
    private final String dummyHash;
    private final PasswordEncoder encoder;
    private final JwtEncoder tokens;
    private final RateLimiter limiter;
    private final GatewayProperties properties;

    AuthController(GatewayProperties properties, PasswordEncoder encoder, JwtEncoder tokens,
                   RateLimiter limiter) {
        this.properties = properties;
        this.encoder = encoder;
        this.tokens = tokens;
        this.limiter = limiter;
        this.accounts = properties.users().stream().collect(Collectors.toMap(
                GatewayProperties.User::name,
                Function.<GatewayProperties.User>identity()
                        .andThen(u -> new Account(encoder.encode(u.password()), u.role()))));
        this.dummyHash = encoder.encode(UUID.randomUUID().toString());
    }

    @PostMapping("/api/v1/auth/login")
    ResponseEntity<?> login(@Valid @RequestBody Login login, HttpServletRequest request) {
        // The bundled reverse proxy overwrites X-Real-IP with the true client address.
        String address = request.getHeader("X-Real-IP");
        long wait = limiter.retryAfterSeconds(
                "login", address != null ? address : request.getRemoteAddr());
        if (wait > 0) {
            return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS)
                    .header(HttpHeaders.RETRY_AFTER, Long.toString(wait))
                    .body(Map.of("status", 429, "detail", "too many login attempts"));
        }
        Account account = accounts.get(login.username());
        // Hash even for unknown users, so timing does not reveal which names exist.
        boolean matches = encoder.matches(
                login.password(), account == null ? dummyHash : account.passwordHash());
        if (account == null || !matches) {
            log.warn("failed login attempt");
            return ResponseEntity.status(HttpStatus.UNAUTHORIZED)
                    .body(Map.of("status", 401, "detail", "invalid username or password"));
        }
        Instant now = Instant.now();
        JwtClaimsSet claims = JwtClaimsSet.builder()
                .issuer(SecurityConfig.ISSUER)
                .subject(login.username())
                .issuedAt(now)
                .expiresAt(now.plus(properties.tokenTtl()))
                .claim(SecurityConfig.ROLE_CLAIM, account.role())
                .build();
        String token = tokens.encode(JwtEncoderParameters.from(
                JwsHeader.with(MacAlgorithm.HS256).build(), claims)).getTokenValue();
        return ResponseEntity.ok(Map.of(
                "token", token,
                "role", account.role(),
                "expiresIn", properties.tokenTtl().toSeconds()));
    }
}
