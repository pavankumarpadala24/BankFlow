package dev.bankflow;

import java.time.*;
import java.util.Map;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

/** Domain rules. All amounts are whole paise. The caller owns the transaction. */
public final class Ledger {
    public enum Role { MAKER, CHECKER }
    public enum State { PENDING, POSTED, REJECTED }
    public enum Decision { APPROVE, REJECT }
    public record Actor(String name, Role role) {}
    public record Account(int id, String name, long balance) {}
    public record Order(int source, int destination, long amount, String memo) {}
    // Fictional sandbox policy. Units are paise.
    public static final long HIGH_VALUE = 10_000_000L;
    public static final long DAILY_CAP = 50_000_000L;
    public static final int WINDOW_MINUTES = 10;
    public static final int BURST_COUNT = 3;
    public static final ZoneId ZONE = ZoneId.of("Asia/Kolkata");
    public static Instant midnight(Instant now) {
        return now.atZone(ZONE).toLocalDate().atStartOfDay(ZONE).toInstant();
    }

    public record Transfer(UUID id, Order order, String maker, State status, Instant created,
                           boolean rapid, String reviewNote) {
        public List<String> getFlags() {
            var flags = new ArrayList<String>();
            if (order.amount() >= HIGH_VALUE) flags.add("High value");
            if (rapid) flags.add("Rapid activity");
            return List.copyOf(flags);
        }
    }
    public record Event(UUID transfer, String actor, String action, Instant time) {}
    public record Snapshot(List<Account> accounts, List<Transfer> transfers, List<Event> events,
                           Map<Integer,Long> remaining, long dailyCap, long highValue) {}

    public interface Store {
        // Serialize even the first use of an idempotency key.
        Transfer lock(UUID id);
        Account lockAccount(int id);
        long postedSince(int source, Instant from);
        int submissionsSince(int source, Instant from);
        void setBalance(int id, long balance);
        void save(Transfer t);
        void record(Event event);
    }
    public static class Problem extends RuntimeException {
        public final int status;
        public Problem(int status, String message) { super(message); this.status = status; }
    }
    private final Store store;
    private final Clock clock;
    public Ledger(Store store) { this(store, Clock.systemUTC()); }
    public Ledger(Store store, Clock clock) { this.store=store; this.clock=clock; }

    public Transfer submit(Actor actor, UUID key, Order order) {
        if (actor.role() != Role.MAKER) throw new Problem(403, "Only makers can submit.");
        if (key == null || order == null || order.source() == order.destination()
                || order.amount() < 1 || order.amount() > 100_000_000L
                || order.memo() == null || order.memo().isBlank() || order.memo().length() > 80)
            throw new Problem(400, "Choose different accounts, a valid amount and a 1-80 character reference.");
        Transfer prior = store.lock(key);
        if (prior != null) {
            if (prior.maker().equals(actor.name()) && prior.order().equals(order)) return prior;
            throw new Problem(409, "Request ID already used with different details.");
        }
        Instant now = balances(order, false);
        boolean rapid = store.submissionsSince(order.source(), now.minusSeconds(60L * WINDOW_MINUTES))
                >= BURST_COUNT - 1;
        Transfer t = new Transfer(key, order, actor.name(), State.PENDING, now, rapid, null);
        store.save(t);
        store.record(new Event(key, actor.name(), "SUBMITTED", t.created()));
        return t;
    }

    public Transfer decide(Actor actor, UUID key, Decision decision) {
        return decide(actor, key, decision, null);
    }

    public Transfer decide(Actor actor, UUID key, Decision decision, String note) {
        if (actor.role() != Role.CHECKER) throw new Problem(403, "Only checkers can review.");
        if (decision == null) throw new Problem(400, "Choose approve or reject.");
        Transfer t = store.lock(key);
        if (t == null) throw new Problem(404, "Transfer not found.");
        if (actor.name().equals(t.maker())) throw new Problem(403, "Self-approval is prohibited.");
        if (t.status() != State.PENDING) throw new Problem(409, "Transfer already reviewed.");
        boolean post = decision == Decision.APPROVE;
        String reason = note == null ? "" : note.strip();
        if (!t.getFlags().isEmpty() && reason.length()<8)
            throw new Problem(400, "Provide a review note of at least 8 characters for this flag.");
        if (reason.length()>240) throw new Problem(400, "Review note must be 240 characters or less.");
        Instant now = post ? balances(t.order(), true) : clock.instant();
        Transfer next = new Transfer(key, t.order(), t.maker(), post ? State.POSTED : State.REJECTED,
                t.created(), t.rapid(), reason.isEmpty() ? null : reason);
        store.save(next);
        store.record(new Event(key, actor.name(), next.status().name(), now));
        return next;
    }

    // Pending transfers do not reserve funds. Recheck under both locks at posting.
    private Instant balances(Order o, boolean post) {
        Account low = store.lockAccount(Math.min(o.source(), o.destination()));
        Account high = store.lockAccount(Math.max(o.source(), o.destination()));
        if (low == null || high == null) throw new Problem(404, "Account not found.");
        Account from = o.source() == low.id() ? low : high;
        Account to = o.source() == low.id() ? high : low;
        if (from.balance() < o.amount()) throw new Problem(409, "Insufficient available funds.");
        // The outgoing account lock serializes limit checks across competing approvals.
        Instant now = clock.instant();
        if (o.amount() > DAILY_CAP - store.postedSince(o.source(), midnight(now)))
            throw new Problem(409, "Daily outgoing limit exceeded. Resets at midnight IST.");
        if (post) {
            long credit = Math.addExact(to.balance(), o.amount());
            store.setBalance(from.id(), from.balance() - o.amount());
            store.setBalance(to.id(), credit);
        }
        return now;
    }
}
