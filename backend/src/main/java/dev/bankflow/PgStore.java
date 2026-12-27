package dev.bankflow;

import java.sql.*;
import java.util.UUID;
import java.time.Instant;
import java.util.HashMap;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Repository;
import static dev.bankflow.Ledger.*;

@Repository
public class PgStore implements Store {
    private final JdbcTemplate db;
    PgStore(JdbcTemplate db) { this.db = db; }
    private static final RowMapper<Account> ACCOUNT = (r,i) ->
        new Account(r.getInt("id"), r.getString("name"), r.getLong("balance"));
    private static final RowMapper<Transfer> TRANSFER = (r,i) -> new Transfer(
        r.getObject("id", UUID.class), new Order(r.getInt("src"), r.getInt("dst"),
        r.getLong("amount"), r.getString("memo")), r.getString("maker"),
        State.valueOf(r.getString("status")), r.getTimestamp("created").toInstant(),
        r.getBoolean("rapid"), r.getString("review_note"));

    public Transfer lock(UUID id) {
        db.queryForObject("select pg_advisory_xact_lock(?)", (rs,n) -> 1, id.getMostSignificantBits());
        return db.query("select * from transfers where id=? for update", TRANSFER, id)
            .stream().findFirst().orElse(null);
    }
    public Account lockAccount(int id) {
        return db.query("select * from accounts where id=? for update", ACCOUNT, id)
            .stream().findFirst().orElse(null);
    }
    public int submissionsSince(int source, Instant from) {
        return db.queryForObject("select count(*) from transfers where src=? and created>=?",
                Integer.class, source, Timestamp.from(from));
    }
    public long postedSince(int source, Instant from) {
        return db.queryForObject("""
                select coalesce(sum(t.amount),0)
                from transfers t join events e on t.id=e.transfer
                where t.src=? and e.action='POSTED' and e.occurred>=?
                """, Long.class, source, Timestamp.from(from));
    }
    public void setBalance(int id, long amount) {
        if (db.update("update accounts set balance=? where id=?", amount, id) != 1)
            throw new IllegalStateException("Missing account");
    }
    public void save(Transfer t) {
        Order o = t.order();
        if (t.status() == State.PENDING) {
            db.update("insert into transfers(id,src,dst,amount,memo,maker,status,created,rapid) values(?,?,?,?,?,?,?,?,?)",
                t.id(), o.source(), o.destination(), o.amount(), o.memo(), t.maker(),
                t.status().name(), Timestamp.from(t.created()),t.rapid());
        } else if (db.update("update transfers set status=?, review_note=? where id=? and status='PENDING'",
                t.status().name(), t.reviewNote(), t.id()) != 1) {
            throw new Problem(409, "Transfer already reviewed.");
        }
    }
    public void record(Event e) {
        db.update("insert into events(transfer,actor,action,occurred) values(?,?,?,?)",
            e.transfer(), e.actor(), e.action(), Timestamp.from(e.time()));
    }
    public Snapshot snapshot() {
        var accounts = db.query("select * from accounts order by id", ACCOUNT);
        var remaining = new HashMap<Integer,Long>();
        var start = Ledger.midnight(Instant.now());
        // One grouped query, not one postedSince query per account. The
        // per-account posting check still runs under locks in Ledger.
        var posted = new HashMap<Integer,Long>();
        db.query("""
                select t.src, sum(t.amount) as posted
                from transfers t join events e on t.id=e.transfer
                where e.action='POSTED' and e.occurred>=?
                group by t.src
                """, rs -> { posted.put(rs.getInt("src"), rs.getLong("posted")); }, Timestamp.from(start));
        for (Account a : accounts)
            remaining.put(a.id(), Math.max(0L, DAILY_CAP-posted.getOrDefault(a.id(),0L)));
        return new Snapshot(accounts,
            db.query("select * from transfers order by created desc", TRANSFER),
            db.query("select * from events order by occurred desc, seq desc", (r,i) -> new Event(
                r.getObject("transfer", UUID.class), r.getString("actor"),
                r.getString("action"), r.getTimestamp("occurred").toInstant())), remaining, DAILY_CAP, HIGH_VALUE);
    }
}
