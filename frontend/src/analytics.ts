import type {Snapshot} from './desk';

const DAY = 86_400_000;
const indiaDay = (ms:number) => Math.floor((ms + 330*60_000)/DAY);

// Use audit decision times, not submission dates. Sums stay in integer paise.
export function summarize(data:Snapshot, days:number, now=Date.now()) {
  const today=indiaDay(now);
  const first=days===0 ? -Infinity : today-days+1;
  const byId=new Map(data.transfers.map(t=>[t.id,t]));
  const pending=data.transfers.filter(t=>t.status==='PENDING');
  const accounts=data.accounts.map(a=>({name:a.name,id:a.id,outgoing:0,incoming:0}));
  const byAccount=new Map(accounts.map(a=>[a.id,a]));
  let posted=0, rejected=0, volume=0, reviewMs=0, reviewed=0;
  for(const e of data.events) {
    const t=byId.get(e.transfer);
    const decision=Date.parse(e.time);
    const date=indiaDay(decision);
    if(!t || date<first || date>today || !Number.isFinite(date)) continue;
    if(e.action==='POSTED'){
      posted++;
      volume+=t.order.amount;
      const source=byAccount.get(t.order.source);
      const destination=byAccount.get(t.order.destination);
      if(source) source.outgoing+=t.order.amount;
      if(destination) destination.incoming+=t.order.amount;
    } else if(e.action==='REJECTED') rejected++;
    else continue;
    const elapsed=decision-Date.parse(t.created);
    if(elapsed>=0){reviewMs+=elapsed;reviewed++;}
  }
  const max=Math.max(1,...accounts.flatMap(a=>[a.outgoing,a.incoming]));
  const minutes=reviewed ? Math.round(reviewMs/reviewed/60000) : null;
  return {accounts,max,posted,rejected,volume,minutes,pending,
    flagged:pending.filter(t=>t.flags.length>0),
    awaiting:pending.reduce((total,t)=>total+t.order.amount,0)};
}
