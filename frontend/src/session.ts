import type {Call} from './desk';

export interface AccountSession {
  token:string;
  username:string;
  role:'MAKER'|'CHECKER';
  expiresAt:string;
}

// Store credentials only for the login request. Token lives in this tab's memory.
export class SessionClient {
  current?: AccountSession;
  timer?: ReturnType<typeof setTimeout>;
  expired:()=>void = ()=>{};

  async login(username:string,password:string){
    const response=await fetch('/api/login',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({username:username.trim(),password})
    });
    if(!response.ok) throw new Error(response.status===401?
      'Check your username and password.':'The API is unavailable. Try again shortly.');
    const info:AccountSession=await response.json();
    if(!info.token || !['MAKER','CHECKER'].includes(info.role)) throw new Error('Invalid login response.');
    this.clear();
    this.current=info;
    this.timer=setTimeout(()=>this.end(),Math.max(0,Date.parse(info.expiresAt)-Date.now()));
    return info;
  }
  clear(){
    clearTimeout(this.timer);
    this.current=undefined;
  }
  end(){
    this.clear();
    this.expired();
  }
  call:Call=async(path,body,key)=>{
    const session=this.current;
    if(!session) throw new Error('Please sign in.');
    const response=await fetch('/api'+path,{
      method:body?'POST':'GET',
      headers:{Authorization:'Bearer '+session.token,'X-BankFlow':'1',
        'Content-Type':'application/json',...(key?{'Idempotency-Key':key}:{})},
      body:body?JSON.stringify(body):undefined
    });
    if(response.status===401 && this.current===session) this.end();
    const data=await response.json().catch(()=>null);
    if(this.current!==session) throw new Error('Session ended.');
    if(!response.ok||!data) throw new Error(data?.message||'Request failed. Refresh and try again.');
    return data;
  };
}
