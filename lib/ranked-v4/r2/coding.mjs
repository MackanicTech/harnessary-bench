import {rng} from "../../challenges-v3/random.mjs";

const instructions="Repair Python for all valid lists xs and integers k>=4. Infer the shared boundary rule from the test. Return only JSON with edits (six contiguous W/X/Y/Z letters in ABCDEF order, no spaces) and probe (integer list returned by the repaired run).";
const sites="ABCDEF", letters="WXYZ";

const projects=[
  {
    scenario:"checkpoint",
    brief:"Integers change balance. Balanced parentheses open/close nested snapshots. Threshold T=k or k+1. Tally entries x>=T. On close restore both fields if balance gain since open <T. Return balance, tally, sum of post-close balances (even inside rolled-back groups).",
    modes:[["Allow negative balance.","Floor balance at zero after each entry."],["Tally counts entries.","Tally sums raw entries."]],
    code:`def post(s,z,x,k):
    y=[A]
    if [B]: z=[C]
    return y,z
def close(s,z,a,b,k):
    if [D]: return [E]
    return s,z
def run(xs,k):
    s=z=p=0
    stack=[]
    for x in xs:
        if x=="(": stack.append([F])
        elif x==")":
            s,z=close(s,z,*stack.pop(),k)
            p+=s
        else: s,z=post(s,z,x,k)
    return [s,z,p]`,
    menu:[
      ["s+x","max(0,s+x)","s+abs(x)","max(s,x)"],
      ["x>=k","x>k","y>=k","x==k"],
      ["z+1","z+x","x","z+y"],
      ["s-a<k","s-a<=k","s<k","s<=k"],
      ["(a,b)","(a,z)","(s,b)","(0,0)"],
      ["(s,z)","(0,z)","(s,0)","(z,s)"]
    ],
    patch:(a,b,d)=>[a,d,b,d,0,0],
    example:k=>["(",k,")"],
    probe:k=>[k+1,"(",-2*k,"(",k+2,")",-3,")","(",k,")","(",1,"(",k,")",-2,")",-k],
    solve(xs,k,a,b,d){
      let s=0,z=0,p=0;
      const stack=[];
      for(const x of xs){
        if(x==="(") stack.push([s,z]);
        else if(x===")"){
          const saved=stack.pop();
          if(s-saved[0]<k+d) [s,z]=saved;
          p+=s;
        }else{
          s+=x;
          if(a && s<0) s=0;
          if(x>=k+d) z+=b?x:1;
        }
      }
      return [s,z,p];
    }
  },
  {
    scenario:"batch",
    brief:"Positive items join a batch. Emit after addition if billed sum reaches T (k or k+1). Zero and EOF flush. Never emit empties. Return batch count, total positive excess over T and total charge.",
    modes:[["Bill raw items.","Cap each billed item at k."],["Charge billed sum times item count per batch.","Charge billed sum plus item count per batch."]],
    code:`def bill(s,n,k): return ([C]),([D])
def run(xs,k):
    s=n=c=z=p=0
    for x in [F]:
        if x:
            s+=[A]
            n+=1
        if n and (x==0 or [B]):
            e,w=bill(s,n,k)
            c+=1
            z+=e
            p+=w
            s,n=[E]
    return [c,z,p]`,
    menu:[
      ["x","min(k,x)","max(k,x)","x%k"],
      ["s>=k","s>k","s==k","s>=k-1"],
      ["max(0,s-k)","max(0,s-k-1)","s-k","s%k"],
      ["s*n","s+n","s","n"],
      ["(0,0)","(s,0)","(0,n)","(x,0)"],
      ["xs+[0]","xs","[0]+xs","xs[1:]+[0]"]
    ],
    patch:(a,b,d)=>[a,d,d,b,0,0],
    example:k=>[k,1],
    probe:k=>[k-1,1,2,0,k+2,k-1,1,1,0,3],
    solve(xs,k,a,b,d){
      let s=0,n=0,c=0,z=0,p=0;
      for(const x of [...xs,0]){
        if(x){s+=a?Math.min(k,x):x; n++;}
        if(n && (!x || s>=k+d)){
          c++;
          z+=Math.max(0,s-k-d);
          p+=b?s+n:s*n;
          s=n=0;
        }
      }
      return [c,z,p];
    }
  },
  {
    scenario:"queue",
    brief:"Positive integers join high FIFO if >=T (k or k+1), else low FIFO. Zero serves high first then falls back to low, one item only. -1 removes a low item, boosts it and requeues by new value. Ignore impossible operations. Return sum of served values times their 1-based service numbers, high length, low length.",
    modes:[["Boost oldest low.","Boost newest low."],["Boost by one.","Boost by two."]],
    code:`def add(q,x,k): q[int([A])].append(x)
def boost(q,k):
    if q[0]:
        x=q[0].pop([B])+([C])
        q[int([D])].append(x)
def run(xs,k):
    q=[[],[]]
    j=z=0
    for x in xs:
        if x>0: add(q,x,k)
        elif x<0: boost(q,k)
        else:
            lane=[E]
            if lane:
                y=lane.pop(0)
                j+=1
                z+=[F]
    return [z,len(q[1]),len(q[0])]`,
    menu:[
      ["x>=k","x>k","x==k","x<k"],
      ["0","-1","len(q[0])//2","(len(q[0])-1)//2"],
      ["1","2","k","-1"],
      ["x>=k","x>k","x>=k-1","x<k"],
      ["q[1] or q[0]","q[0] or q[1]","q[1]","q[0]"],
      ["j*y","y","(j+1)*y","j+y"]
    ],
    patch:(a,b,d)=>[d,a,b,d,0,0],
    example:k=>[k-1,k,0],
    probe:k=>[k-1,k,0,1,k-2,-1,k+2,-1,0,0,k,0],
    solve(xs,k,a,b,d){
      const low=[],high=[];
      let j=0,z=0;
      for(let x of xs){
        if(x===0){
          if(low.length || high.length) z+=(++j)*(high.length?high:low).shift();
          continue;
        }
        if(x===-1){
          if(!low.length) continue;
          x=(a?low.pop():low.shift())+b+1;
        }
        (x>=k+d?high:low).push(x);
      }
      return [z,high.length,low.length];
    }
  },
  {
    scenario:"expiry",
    brief:"Cache holds two positive integer keys. At every zero-based step t expire ages >=T (k or k+1) before access. Zero idles. Miss inserts with stamp t, evicting first if full. Return sum of (t+1)*key over hits, stamp sum, total remaining lifetime including current step.",
    modes:[["Hit resets stamp to t.","Hit keeps stamp."],["Evict oldest stamp.","Evict newest stamp."]],
    code:`def purge(q,t,k): return {x:s for x,s in q.items() if [A]}
def put(q,x,t):
    if x in q:
        q[x]=[B]
        return True
    if len(q)==2: del q[[C]]
    q[x]=[D]
    return False
def run(xs,k):
    q={}
    z=0
    for t,x in enumerate(xs):
        q=purge(q,t,k)
        if x and put(q,x,t): z+=[E]
    return [z,sum(q.values()),sum([F] for s in q.values())]`,
    menu:[
      ["t-s<k","t-s<=k","t-s==k","t-s>k"],
      ["t","q[x]","0","t+1"],
      ["min(q,key=q.get)","max(q,key=q.get)","min(q)","max(q)"],
      ["t","0","x","t+1"],
      ["(t+1)*x","t*x","x","t+1"],
      ["s+k-t","s+k+1-t","k-t","t-s"]
    ],
    patch:(a,b,d)=>[d,a,b,0,0,d],
    example:k=>[1,...Array(k-1).fill(0),1],
    probe:k=>[3,1,3,2,1,2,3,...Array(k-1).fill(0),3,2,1,3],
    solve(xs,k,a,b,d){
      const stamps=new Map();
      let hits=0;
      xs.forEach((x,t)=>{
        for(const [key,s] of stamps) if(t-s>=k+d) stamps.delete(key);
        if(!x) return;
        if(stamps.has(x)){
          hits+=(t+1)*x;
          if(a) return;
          stamps.delete(x);
        }else if(stamps.size===2) stamps.delete([...stamps.keys()][b]);
        stamps.set(x,t);
      });
      const sum=[...stamps.values()].reduce((n,x)=>n+x,0);
      return [hits,sum,sum+stamps.size*(k+d-xs.length+1)];
    }
  }
];

function pair(project,index){
  const {scenario,brief,modes,code,menu}=project;
  const random=rng("ranked/v4/r2/coding/"+scenario+"/"+index);
  const pairId=random.token(10), k=random.int(4,8);
  const order=menu.map(()=>random.shuffle([0,1,2,3]));
  const options=menu.map((row,i)=>sites[i]+"  "+order[i].map((j,l)=>letters[l]+" "+row[j]).join(" | "));
  const test=project.example(k), probe=project.probe(k);
  const [a,b]=[index>>1,index&1];
  const show=xs=>"run("+JSON.stringify(xs)+","+k+")";
  const twins=[0,1].map(d=>{
    const patch=project.patch(a,b,d);
    const edits=patch.map((v,i)=>letters[order[i].indexOf(v)]).join("");
    const answer={edits,probe:project.solve(probe,k,a,b,d)};
    const value=project.solve(test,k,a,b,d)[0];
    const input=[brief,modes[0][a],modes[1][b],code,...options,
      "Test "+show(test)+"[0] == "+value,"Probe "+show(probe)].join("\n");
    return {id:"v4-coding-"+random.token(10),pairId,scenario,input,answer};
  });
  if(twins[0].input===twins[1].input || twins[0].answer.probe.join()===twins[1].answer.probe.join())
    throw Error("Indistinguishable "+scenario+" twins "+index);
  return random.shuffle(twins);
}

export function coding(){
  return {id:"v4-coding",title:"Repair Python state transitions and predict a trace",
    instructions,cases:projects.flatMap(p=>[0,1,2,3].flatMap(i=>pair(p,i)))};
}
