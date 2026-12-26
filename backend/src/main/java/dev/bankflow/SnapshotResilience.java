package dev.bankflow;

import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.core.IntervalFunction;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;
import java.time.Duration;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.dao.DataAccessResourceFailureException;
import org.springframework.dao.RecoverableDataAccessException;
import org.springframework.dao.TransientDataAccessException;
import org.springframework.stereotype.Component;
import org.springframework.transaction.CannotCreateTransactionException;
import org.springframework.transaction.TransactionSystemException;
import org.springframework.transaction.TransactionTimedOutException;

/** Per-process circuit protecting idempotent ledger reads. Never decorate payment writes. */
@Component
public class SnapshotResilience {
    private final CircuitBreaker breaker;
    private final Retry retry;

    public SnapshotResilience() {
        this(CircuitBreaker.of("ledgerSnapshot", CircuitBreakerConfig.custom()
                .slidingWindowSize(4).minimumNumberOfCalls(4).failureRateThreshold(50)
                .waitDurationInOpenState(Duration.ofSeconds(15))
                .permittedNumberOfCallsInHalfOpenState(2)
                .recordException(SnapshotResilience::dependencyFailure)
                .ignoreException(e -> !dependencyFailure(e)).build()),
            Retry.of("ledgerSnapshot", RetryConfig.custom()
                .maxAttempts(3)
                .intervalFunction(IntervalFunction.ofExponentialBackoff(150L, 2.0))
                .retryOnException(SnapshotResilience::dependencyFailure).build()));
    }

    SnapshotResilience(CircuitBreaker breaker, Retry retry) {
        this.breaker = breaker;
        this.retry = retry;
    }

    static boolean dependencyFailure(Throwable e) {
        return e instanceof TransientDataAccessException
            || e instanceof RecoverableDataAccessException
            || e instanceof DataAccessResourceFailureException
            || e instanceof CannotCreateTransactionException
            || e instanceof TransactionSystemException
            || e instanceof TransactionTimedOutException;
    }

    public <T> T read(Supplier<T> action) {
        // Count one breaker outcome per logical read, not per retry. A rejection
        // by the breaker is not itself retried. SQL/JDBC timeouts bound each attempt.
        return CircuitBreaker.decorateSupplier(breaker, Retry.decorateSupplier(retry, action)).get();
    }

    Map<String, Object> status(String instance) {
        var b = breaker.getMetrics();
        var r = retry.getMetrics();
        return Map.of("instance", instance, "circuit", breaker.getState().name(),
            "failedReads", b.getNumberOfFailedCalls(),
            "successfulReads", b.getNumberOfSuccessfulCalls(),
            "rejectedReads", b.getNumberOfNotPermittedCalls(),
            "retriedSuccess", r.getNumberOfSuccessfulCallsWithRetryAttempt(),
            "retriedFailure", r.getNumberOfFailedCallsWithRetryAttempt());
    }
}
