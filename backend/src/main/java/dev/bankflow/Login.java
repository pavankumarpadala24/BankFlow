package dev.bankflow;

import java.time.Instant;
import java.util.Map;
import org.springframework.http.ResponseEntity;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.AuthenticationException;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.web.bind.annotation.*;

@RestController
public class Login {
    public record Credentials(String username, String password) {}
    public record Session(String token, String username, String role, Instant expiresAt) {}
    private final AuthenticationManager manager;
    private final JwtEncoder encoder;
    Login(AuthenticationManager manager, JwtEncoder encoder) {
        this.manager=manager;
        this.encoder=encoder;
    }

    @PostMapping(value="/api/login", consumes="application/json")
    public ResponseEntity<?> login(@RequestBody Credentials input) {
        if (input.username()==null || input.password()==null || input.password().length()>72
            || input.username().length()>64) return denied();
        try {
            var principal = manager.authenticate(UsernamePasswordAuthenticationToken.unauthenticated(
                input.username().strip(), input.password()));
            String role = principal.getAuthorities().iterator().next().getAuthority().substring("ROLE_".length());
            Instant now = Instant.now();
            Instant expiry = now.plusSeconds(900);
            var claims = JwtClaimsSet.builder().issuer(BankFlow.ISSUER).subject(principal.getName())
                .issuedAt(now).expiresAt(expiry).claim("role", role).build();
            var header = JwsHeader.with(MacAlgorithm.HS256).build();
            var token = encoder.encode(JwtEncoderParameters.from(header,claims));
            return ResponseEntity.ok(new Session(token.getTokenValue(), principal.getName(), role, expiry));
        } catch (AuthenticationException invalid) {
            return denied();
        }
    }
    private ResponseEntity<?> denied() {
        return ResponseEntity.status(401).body(Map.of("message","Check your username and password."));
    }
}
