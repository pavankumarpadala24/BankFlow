package dev.bankflow;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

/** Each retry passes through this separate Spring proxy and owns a fresh read-only transaction. */
@Service
public class SnapshotReader {
    private final PgStore store;
    SnapshotReader(PgStore store) { this.store = store; }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ, timeout = 4)
    public Ledger.Snapshot read() { return store.snapshot(); }
}
