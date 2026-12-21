package dev.bankflow;

import java.util.*;
import java.time.*;
import static dev.bankflow.Ledger.*;

public class LedgerChecks implements Store {
    Map<Integer,Long> money = new HashMap<>(Map.of(1, 10000L, 2, 0L));
    Map<UUID, Transfer> log = new HashMap<>();
    List<Event> events = new ArrayList<>();
    List<Integer> locks = new ArrayList<>();
    public Transfer lock(UUID id) { return log.get(id); }
    public Account lockAccount(int id) {
        locks.add(id);
        return money.containsKey(id) ? new Account(id, "test", money.get(id)) : null;
    }
    public long postedSince(int source, Instant start) {
        return events.stream().filter(e -> e.action().equals("POSTED") && !e.time().isBefore(start))
            .map(e -> log.get(e.transfer()).order()).filter(o -> o.source()==source)
            .mapToLong(Order::amount).sum();
    }
    public int submissionsSince(int source, Instant start) {
        return (int)log.values().stream().filter(t -> t.order().source()==source
            && !t.created().isBefore(start)).count();
    }
    public void setBalance(int id, long n) { money.put(id, n); }
    public void save(Transfer t) { log.put(t.id(), t); }
    public void record(Event e) { events.add(e); }
    static void check(boolean value) { if (!value) throw new AssertionError(); }
    static void expect(int status, Runnable f) {
        try { f.run(); throw new AssertionError("Expected " + status); }
        catch (Problem p) { check(status == p.status); }
    }
    public static void main(String[] args) {
        var s = new LedgerChecks();
        var l = new Ledger(s);
        var m = new Actor("maya", Role.MAKER);
        var c = new Actor("ravi", Role.CHECKER);
        var k = UUID.randomUUID();
        var a = new Order(1,2,6000,"Salary");
        expect(403, () -> l.submit(c,k,a));
        expect(400, () -> l.submit(m,k,new Order(1,1,50,"A")));
        expect(400, () -> l.submit(m,k,new Order(1,2,-1,"A")));
        expect(400, () -> l.submit(m,k,new Order(1,2,0,"A")));
        expect(400, () -> l.submit(m,k,new Order(1,2,100000001,"A")));
        expect(400, () -> l.submit(m,k,new Order(1,2,5," ")));
        expect(404, () -> l.submit(m,k,new Order(1,3,5,"A")));
        expect(409, () -> l.submit(m,k,new Order(1,2,10001,"A")));
        check(s.events.isEmpty());
        var t = l.submit(m,k,a);
        check(t.status()==State.PENDING && s.money.get(1)==10000);
        check(l.submit(m,k,a).equals(t) && s.events.size()==1);
        expect(409, () -> l.submit(m,k,new Order(1,2,10,"A")));
        expect(403, () -> l.decide(m,k,Decision.APPROVE));
        expect(403, () -> l.decide(new Actor("maya",Role.CHECKER),k,Decision.APPROVE));
        var other = UUID.randomUUID();
        l.submit(m,other,a);
        check(l.decide(c,k,Decision.APPROVE).status()==State.POSTED);
        check(s.money.get(1)==4000 && s.money.get(2)==6000);
        expect(409, () -> l.decide(c,k,Decision.APPROVE));
        check(l.submit(m,k,a).status()==State.POSTED && s.events.size()==3);
        expect(409, () -> l.decide(c,other,Decision.APPROVE));
        check(s.lock(other).status()==State.PENDING);
        check(l.decide(c,other,Decision.REJECT).status()==State.REJECTED);
        check(s.money.get(1)==4000 && s.money.get(2)==6000 && s.events.size()==4);
        s.locks.clear();
        var reverse = UUID.randomUUID();
        l.submit(m,reverse,new Order(2,1,6000,"Reverse"));
        l.decide(c,reverse,Decision.APPROVE);
        check(s.locks.equals(List.of(1,2,1,2)));
        check(s.money.get(1)==10000 && s.money.get(2)==0);
        checkLimits(m,c);
        System.out.println("Ledger, authorization, risk flags, review notes and daily reset checks passed");
    }
    static void checkLimits(Actor m, Actor c) {
        LedgerChecks s=new LedgerChecks();
        s.money.put(1, 100_000_000L);
        Instant before = Instant.parse("2026-12-21T18:29:59Z");
        var ledger=new Ledger(s, Clock.fixed(before, ZoneOffset.UTC));
        var small = new Order(1,2,HIGH_VALUE-1,"Below threshold");
        var first=ledger.submit(m,UUID.randomUUID(),small);
        check(first.getFlags().isEmpty());
        check(ledger.submit(m,first.id(),small).equals(first));
        var second=ledger.submit(m,UUID.randomUUID(),new Order(1,2,HIGH_VALUE,"Threshold"));
        check(second.getFlags().equals(List.of("High value")));
        expect(400, () -> ledger.decide(c,second.id(),Decision.APPROVE));
        expect(400, () -> ledger.decide(c,second.id(),Decision.REJECT,"   short   "));
        expect(400, () -> ledger.decide(c,second.id(),Decision.REJECT,"a".repeat(241)));
        check(s.events.size()==2 && s.money.get(1)==100_000_000L);
        check(ledger.decide(c,second.id(),Decision.REJECT,"Check failed").reviewNote().equals("Check failed"));
        var third=ledger.submit(m, UUID.randomUUID(),new Order(1,2,DAILY_CAP,"Full daily allowance"));
        check(third.getFlags().equals(List.of("High value","Rapid activity")));
        check(ledger.submit(m,UUID.randomUUID(),small).getFlags().equals(List.of("Rapid activity")));
        expect(409,()->ledger.submit(m,UUID.randomUUID(),new Order(1,2,DAILY_CAP+1,"Too large")));
        ledger.decide(c,third.id(),Decision.APPROVE,"Invoice verified");
        check(s.postedSince(1,midnight(before))==DAILY_CAP);
        expect(409,()->ledger.decide(c,first.id(),Decision.APPROVE));
        expect(409,()->ledger.submit(m,UUID.randomUUID(),new Order(1,2,1,"One paise")));
        check(s.money.get(1)==50_000_000L && s.money.get(2)==50_000_000L);
        var next=new Ledger(s,Clock.fixed(before.plusSeconds(1),ZoneOffset.UTC));
        check(next.decide(c,first.id(),Decision.APPROVE).status()==State.POSTED);
        check(s.postedSince(1,midnight(before.plusSeconds(1)))==HIGH_VALUE-1);
        var later=new Ledger(s,Clock.fixed(before.plusSeconds(601),ZoneOffset.UTC));
        check(later.submit(m,UUID.randomUUID(),small).getFlags().isEmpty());
    }
}
