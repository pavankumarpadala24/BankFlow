export type Account = {id:number, name:string, balance:number};
export type Order = {source:number, destination:number, amount:number, memo:string};
export type Transfer = {id:string, order:Order, maker:string, status:string, created:string, rapid:boolean, flags:string[], reviewNote:string|null};
export type Snapshot = {accounts:Account[], transfers:Transfer[],
  dailyCap:number, highValue:number, remaining:Record<number,number>, events:{transfer:string, actor:string, action:string, time:string}[]};
export type Call = (path:string, body?:object, key?:string)=>Promise<any>;

export class Desk {
  data: Snapshot = {accounts:[],transfers:[],events:[],dailyCap:0,highValue:0,remaining:{}};
  role = '';
  audit = false;
  analytics = false;
  busy = false;
  dialog = false;
  selected?: Transfer;
  error = '';
  notice = '';
  filter = 'All';
  statuses = ['All','Pending','Flagged','Posted','Rejected'];
  note = '';
  from = 4101; to = 4102; amount = ''; memo = ''; key = '';
  call:Call;
  constructor(call:Call) { this.call=call; }
  get maker() { return this.role==='MAKER'; }
  get pending() { return this.data.transfers.filter(t=>t.status==='PENDING').length; }
  get rows() {
    if(this.filter==='Flagged') return this.data.transfers.filter(t=>t.flags.length>0);
    return this.data.transfers.filter(t=>this.filter==='All'||t.status===this.filter.toUpperCase());
  }
  get alerts() { return this.data.transfers.filter(t=>t.flags.length && t.status==='PENDING').length; }
  review(id:string) { return this.data.transfers.find(t=>t.id===id)?.reviewNote; }
  get high() { return Math.round(Number(this.amount)*100)>=this.data.highValue; }
  get noteNeeded() { return !!this.selected?.flags.length && this.note.trim().length<8; }
  account(id:number) { return this.data.accounts.find(a=>a.id===id)?.name || 'Unknown'; }
  ref(id:string) { return 'BF-'+id.slice(0,8).toUpperCase(); }
  label(id:string) { return this.data.transfers.find(t=>t.id===id)?.order.memo; }
  money(n:number) { return (n/100).toLocaleString('en-IN',{style:'currency',currency:'INR'}); }
  date(value:string) { return new Date(value).toLocaleString('en-IN',{day:'numeric',month:'short',hour:'numeric',minute:'2-digit'}); }
  navigate(audit:boolean,analytics=false) { this.analytics=analytics; this.audit=audit; this.notice=''; this.filter='All'; }
  open(t?:Transfer) {
    this.selected=t; this.note=''; this.error=this.notice=''; this.dialog=true;
    this.key=crypto.randomUUID(); this.amount=this.memo=''; this.from=4101; this.to=4102;
  }
  close() { if(!this.busy) { this.dialog=false; this.error=''; } }
  async refresh() {
    this.error=''; this.busy=true;
    try { this.data=await this.call('/snapshot'); }
    catch { this.error='Unable to refresh. Check the server and retry.'; }
    finally { this.busy=false; }
  }
  async send(decision?:'APPROVE'|'REJECT') {
    if(this.busy) return;
    this.error='';
    const value=this.amount.trim();
    let path='/transfers', payload:object;
    if(decision && this.selected) {
      if(this.noteNeeded){ this.error='Add a review note of at least 8 characters.'; return; }
      path+='/'+this.selected.id+'/decision'; payload={decision,note:this.note.trim()};
    } else {
      if(this.from===this.to) { this.error='Choose two different accounts.'; return; }
      const paise=Math.round(Number(value)*100);
      if(!/^\d{1,7}(\.\d{1,2})?$/.test(value)||paise<1||paise>this.data.dailyCap) {
        this.error='Enter ₹0.01 to '+this.money(this.data.dailyCap)+' with up to two decimal places.'; return;
      }
      if(!this.memo.trim() || this.memo.trim().length>80) { this.error='Enter a reference (1–80 characters).'; return; }
      payload={source:this.from,destination:this.to,amount:paise,memo:this.memo.trim()};
    }
    this.busy=true;
    try {
      const result:Transfer=await this.call(path,payload,this.key);
      this.notice=this.ref(result.id)+' · '+({POSTED:'Transfer posted',REJECTED:'Transfer rejected',PENDING:'Sent for review'} as Record<string,string>)[result.status];
      this.filter='All'; this.dialog=false; this.audit=false;
      await this.refresh();
    } catch(e) { this.error=e instanceof Error ? e.message : 'Request failed. Retry with the same details.'; }
    finally { this.busy=false; }
  }
}
