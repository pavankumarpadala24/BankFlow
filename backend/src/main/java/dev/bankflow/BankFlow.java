package dev.bankflow;

import com.nimbusds.jose.jwk.source.ImmutableSecret;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.SecretKeySpec;
import java.util.Base64;
import java.security.NoSuchAlgorithmException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.http.HttpMethod;
import org.springframework.security.authentication.AuthenticationManager;
import org.springframework.security.authentication.ProviderManager;
import org.springframework.security.authentication.dao.DaoAuthenticationProvider;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.http.SessionCreationPolicy;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.userdetails.User;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.oauth2.jose.jws.MacAlgorithm;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.security.provisioning.InMemoryUserDetailsManager;
import org.springframework.security.web.SecurityFilterChain;

@SpringBootApplication
public class BankFlow {
    public static void main(String[] args) { SpringApplication.run(BankFlow.class, args); }
    static final String ISSUER = "urn:bankflow:local";

    @Bean AuthenticationManager passwordLogin(@Value("${MAKER_PASSWORD}") String maker,
                                                @Value("${CHECKER_PASSWORD}") String checker) {
        if (maker.equals(checker) || maker.isBlank() || checker.isBlank())
            throw new IllegalStateException("Provide distinct sandbox passwords");
        var encoder = new BCryptPasswordEncoder();
        var users = new InMemoryUserDetailsManager(
            User.withUsername("maya").password(encoder.encode(maker)).roles("MAKER").build(),
            User.withUsername("ravi").password(encoder.encode(checker)).roles("CHECKER").build());
        var provider = new DaoAuthenticationProvider(users);
        provider.setPasswordEncoder(encoder);
        return new ProviderManager(provider);
    }

    // Default single-instance demo rotates its key on restart. The isolated
    // reliability lab supplies one private, generated key to both replicas.
    @Bean SecretKey signingKey(@Value("${BANKFLOW_JWT_SECRET:}") String shared) throws NoSuchAlgorithmException {
        if (!shared.isBlank()) {
            byte[] bytes;
            try { bytes = Base64.getDecoder().decode(shared); }
            catch (IllegalArgumentException bad) {
                throw new IllegalStateException("BANKFLOW_JWT_SECRET must be valid base64");
            }
            if (bytes.length != 32)
                throw new IllegalStateException("BANKFLOW_JWT_SECRET must decode to 32 bytes");
            return new SecretKeySpec(bytes, "HmacSHA256");
        }
        var generator = KeyGenerator.getInstance("HmacSHA256");
        generator.init(256);
        return generator.generateKey();
    }
    @Bean JwtEncoder jwtEncoder(SecretKey key) {
        return new NimbusJwtEncoder(new ImmutableSecret<>(key));
    }
    @Bean JwtDecoder jwtDecoder(SecretKey key) {
        var decoder = NimbusJwtDecoder.withSecretKey(key).macAlgorithm(MacAlgorithm.HS256).build();
        decoder.setJwtValidator(JwtValidators.createDefaultWithIssuer(ISSUER));
        return decoder;
    }
    @Bean SecurityFilterChain security(HttpSecurity http) throws Exception {
        return http.sessionManagement(s -> s.sessionCreationPolicy(SessionCreationPolicy.STATELESS))
            .csrf(c -> c.ignoringRequestMatchers("/api/**"))
            .authorizeHttpRequests(a -> a
                .requestMatchers(HttpMethod.POST, "/api/login").permitAll()
                .requestMatchers(HttpMethod.GET, "/actuator/health/liveness", "/actuator/health/readiness").permitAll()
                .requestMatchers("/api/**").authenticated().anyRequest().denyAll())
            .oauth2ResourceServer(o -> o.jwt(Customizer.withDefaults())).build();
    }
}
