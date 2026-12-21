import {PaymentInsights} from './insights';
import {Component, HostListener, OnInit} from '@angular/core';
import {FormsModule} from '@angular/forms';
import {bootstrapApplication} from '@angular/platform-browser';
import {Desk} from './desk';
import {SessionClient} from './session';

const client=new SessionClient();

@Component({selector:'transfer-desk',standalone:true,imports:[FormsModule,PaymentInsights],templateUrl:'./app.html'})
class TransferDesk extends Desk implements OnInit {
  constructor(){super(client.call); this.role=client.current?.role??'';}
  ngOnInit(){void this.refresh();}
  logout(){client.clear();}
  @HostListener('document:keydown.escape') escape(){this.close();}
}

@Component({selector:'bank-app',standalone:true,imports:[FormsModule,TransferDesk],templateUrl:'./login.html'})
class BankApp {
  session=client;
  username='';
  password='';
  error='';
  busy=false;
  constructor(){client.expired=()=>{this.error='Session expired. Sign in again.';};}
  async login(){
    if(this.busy) return;
    this.busy=true;
    this.error='';
    try {
      await client.login(this.username,this.password);
      this.username='';
    } catch(e) {
      this.error=e instanceof Error ? e.message : 'Sign-in failed. Try again.';
    } finally {this.busy=false; this.password='';}
  }
}
bootstrapApplication(BankApp).catch(console.error);
