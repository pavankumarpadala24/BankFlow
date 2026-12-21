import {Component,EventEmitter,Input,OnChanges,Output} from '@angular/core';
import type {Snapshot,Transfer} from './desk';
import {summarize} from './analytics';

@Component({selector:'payment-insights',standalone:true,templateUrl:'./insights.html'})
export class PaymentInsights implements OnChanges {
  @Input({required:true}) data!:Snapshot;
  @Input() maker=false;
  @Output() inspect=new EventEmitter<Transfer>();
  ranges=[{key:1,label:'Today'},{key:7,label:'7 days'},{key:30,label:'30 days'},{key:0,label:'All time'}];
  days=7;
  result!:ReturnType<typeof summarize>;
  currency=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
  money(value:number){ return this.currency.format(value/100); }
  ngOnChanges(){this.choose(this.days);}
  choose(days:number){this.days=days; this.result=summarize(this.data,days);}
}
