package dev.bankflow;

import java.util.Map;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.transaction.annotation.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.converter.HttpMessageNotReadableException;
import static dev.bankflow.Ledger.*;

@RestController
@RequestMapping("/api")
public class Api {
    private final PgStore store;
    private final Ledger ledger;
    Api(PgStore store) { this.store = store; ledger = new Ledger(store); }
    public record Review(Decision decision, String note) {}
    private Actor actor(JwtAuthenticationToken auth) {
        Role role = Role.valueOf(auth.getToken().getClaimAsString("role"));
        return new Actor(auth.getName(), role);
    }
    @GetMapping("/snapshot")
    @Transactional(readOnly=true, isolation=Isolation.REPEATABLE_READ)
    public Snapshot snapshot() { return store.snapshot(); }

    @PostMapping(value="/transfers", consumes="application/json", headers="X-BankFlow=1")
    @Transactional
    public Transfer submit(JwtAuthenticationToken auth, @RequestHeader("Idempotency-Key") UUID key,
                           @RequestBody Order order) {
        return ledger.submit(actor(auth), key, order);
    }
    @PostMapping(value="/transfers/{id}/decision", consumes="application/json", headers="X-BankFlow=1")
    @Transactional
    public Transfer decide(JwtAuthenticationToken auth, @PathVariable("id") UUID id, @RequestBody Review review) {
        return ledger.decide(actor(auth), id, review.decision(), review.note());
    }
    @ExceptionHandler(Problem.class)
    public ResponseEntity<Map<String,String>> problem(Problem p) {
        return ResponseEntity.status(p.status).body(Map.of("message", p.getMessage()));
    }
    @ExceptionHandler(HttpMessageNotReadableException.class)
    public ResponseEntity<Map<String,String>> badInput() {
        return ResponseEntity.badRequest().body(Map.of("message","Invalid request. Use whole paise and a valid decision."));
    }
}
