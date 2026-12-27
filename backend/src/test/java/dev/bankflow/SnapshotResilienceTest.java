package dev.bankflow;

import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.springframework.dao.DataAccessResourceFailureException;
import static org.junit.jupiter.api.Assertions.*;

class SnapshotResilienceTest {
    private final CircuitBreaker breaker = CircuitBreaker.of("test", CircuitBreakerConfig.custom()
        .slidingWindowSize(4).minimumNumberOfCalls(4).failureRateThreshold(50)
        .waitDurationInOpenState(Duration.ofSeconds(30))
        .permittedNumberOfCallsInHalfOpenState(2)
        .recordException(SnapshotResilience::dependencyFailure)
        .ignoreException(e -> !SnapshotResilience.dependencyFailure(e)).build());
    private final Retry retry = Retry.of("test", RetryConfig.custom().maxAttempts(3)
        .waitDuration(Duration.ofMillis(1))
        .retryOnException(SnapshotResilience::dependencyFailure).build());
    private final SnapshotResilience resilience = new SnapshotResilience(breaker, retry);

    @Test void transientReadIsRetriedUntilSuccessful() {
        AtomicInteger attempts = new AtomicInteger();
        assertEquals("ok", resilience.read(() -> {
            if (attempts.incrementAndGet() <= 2) throw new DataAccessResourceFailureException("offline");
            return "ok";
        }));
        assertEquals(3, attempts.get());
        assertEquals(1, retry.getMetrics().getNumberOfSuccessfulCallsWithRetryAttempt());
        assertEquals(1, breaker.getMetrics().getNumberOfSuccessfulCalls());
    }

    @Test void exhaustedRetriesOpenCircuitAndHalfOpenProbesRecover() {
        AtomicInteger attempts = new AtomicInteger();
        for (int i = 0; i < 4; i++) assertThrows(DataAccessResourceFailureException.class,
            () -> resilience.read(() -> {
                attempts.incrementAndGet();
                throw new DataAccessResourceFailureException("offline");
            }));
        assertEquals(12, attempts.get());
        assertEquals(CircuitBreaker.State.OPEN, breaker.getState());
        assertThrows(CallNotPermittedException.class,
            () -> resilience.read(() -> { attempts.incrementAndGet(); return "never"; }));
        assertEquals(12, attempts.get());
        breaker.transitionToHalfOpenState();
        assertEquals("ok", resilience.read(() -> "ok"));
        assertEquals("ok", resilience.read(() -> "ok"));
        assertEquals(CircuitBreaker.State.CLOSED, breaker.getState());
    }

    @Test void applicationErrorsDoNotRetryOrTripCircuit() {
        AtomicInteger attempts = new AtomicInteger();
        assertThrows(IllegalArgumentException.class, () -> resilience.read(() -> {
            attempts.incrementAndGet();
            throw new IllegalArgumentException("invalid");
        }));
        assertEquals(1, attempts.get());
        assertEquals(0, breaker.getMetrics().getNumberOfFailedCalls());
    }
}
