package dev.bankflow;

import java.util.Map;
import java.util.UUID;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.RecoverableDataAccessException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.http.ResponseEntity;
import org.springframework.security.oauth2.server.resource.authentication.JwtAuthenticationToken;
import org.springframework.transaction.annotation.*;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.transaction.TransactionSystemException;
import org.springframework.transaction.TransactionTimedOutException;
import org.springframework.web.bind.annotation.*;
import org.springframework.http.converter.HttpMessageNotReadableException;
import static dev.bankflow.Ledger.*;

@RestController
@RequestMapping("/api")
public class Api {
    private final Ledger ledger;
    private final SnapshotReader reader;
    private final SnapshotResilience resilience;
    private final String instance;
    Api(PgStore store, SnapshotReader reader, SnapshotResilience resilience,
        @Value("${BANKFLOW_INSTANCE:single}") String instance) {
        this.ledger = new Ledger(store);
        this.reader = reader;
        this.resilience = resilience;
        this.instance = instance;
    }
    public record Review(Decision decision, String note) {}
    private Actor actor(JwtAuthenticationToken auth) {
        Role role = Role.valueOf(auth.getToken().getClaimAsString("role"));
        return new Actor(auth.getName(), role);
    }
    @GetMapping("/snapshot")
    public ResponseEntity<Snapshot> snapshot() {
        return ResponseEntity.ok().header("X-BankFlow-Instance", instance)
            .body(resilience.read(reader::read));
    }
    @GetMapping("/reliability")
    public Map<String, Object> reliability() {
        return resilience.status(instance);
    }

    @PostMapping(value="/transfers", consumes="application/json", headers="X-BankFlow=1")
    @Transactional(timeout=5)
    public Transfer submit(JwtAuthenticationToken auth, @RequestHeader("Idempotency-Key") UUID key,
                           @RequestBody Order order) {
        return ledger.submit(actor(auth), key, order);
    }
    @PostMapping(value="/transfers/{id}/decision", consumes="application/json", headers="X-BankFlow=1")
    @Transactional(timeout=5)
    public Transfer decide(JwtAuthenticationToken auth, @PathVariable("id") UUID id, @RequestBody Review review) {
        return ledger.decide(actor(auth), id, review.decision(), review.note());
    }
    // No retry wrapper surrounds submit/decide. A disconnected client must
    // reconcile the transfer status; the write might already have committed.
    @ExceptionHandler({CallNotPermittedException.class, DataAccessResourceFailureException.class,
        RecoverableDataAccessException.class, TransientDataAccessException.class,
        CannotCreateTransactionException.class, TransactionTimedOutException.class,
        TransactionSystemException.class})
    public ResponseEntity<Map<String,String>> unavailable() {
        return ResponseEntity.status(503).header("X-BankFlow-Instance", instance)
            .header("Retry-After", "5")
            .body(Map.of("message", "Ledger temporarily unavailable. Check transfer status before retrying a write."));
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
