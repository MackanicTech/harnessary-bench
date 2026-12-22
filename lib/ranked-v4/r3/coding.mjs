import {rng} from "../../challenges-v3/random.mjs";

const instructions='Repair run for every valid integer list xs and integer k>=4. Infer the missing rule from Test. Evaluate Probe using repaired code. Return only JSON {"edits":"WXYZWX","probe":[1,2,3]} (example shape). Give six contiguous W/X/Y/Z letters in ABCDEF order, no spaces.';
const sites="ABCDEF", letters="WXYZ";
const projects=[
  {
    scenario:"buffers",
    brief:"Nonnegative inputs. Two empty buffers have packet sizes k and k+1 in unknown order. Start at buffer 0. Zero only switches buffers. Each positive x adds x to active buffer. If possible emit exactly one whole packet from it, handle excess, then switch. Return score and both balances.",
    modes:[["Keep excess in place.","Move excess to the other buffer."],["Score packet size times 1-based emission number.","Score packet size times 1-based input position."]],
    code:`def run(xs,k):
    u=[0,0]
    i=n=z=0
    for t,x in enumerate(xs,1):
        if x==0:
            i=1-i
            continue
        u[i]+=x
        if u[i]>=[A]:
            m=[B]
            r=[C]
            u[i]=0
            u[[D]]+=r
            n+=1
            z+=m*([E])
            i=[F]
    return [z,u[0],u[1]]`,
    menu:[
      ["k+i","k+1-i","k","k+1"],
      ["k+i","k+1-i","k","k+1"],
      ["u[i]-m","u[i]%m","x-m","u[i]"],
      ["i","1-i","0","1"],
      ["n","t","n+1","t+1"],
      ["1-i","i","0","1"]
    ],
    patch:(a,b,d)=>[d,d,0,a,b,0],
    example:k=>[k],
    trace:k=>[2,k-2,k+2,0,1,2*k+1,3,0,k-1],
    solve(xs,k,a,b,d){
      let i=0,n=0,z=0;
      const u=[0,0];
      xs.forEach((x,t)=>{
        if(!x){i=1-i;return;}
        const size=k+(i^d);
        u[i]+=x;
        if(u[i]<size) return;
        u[i]-=size;
        if(a){u[1-i]+=u[i];u[i]=0;}
        n++;
        z+=size*(b?t+1:n);
        i=1-i;
      });
      return [z,...u];
    }
  },
  {
    scenario:"coalesce",
    brief:"Nonnegative inputs. Push each positive x, first repeatedly merging it with top y while |x-y|<T. T alternates k and k+1 by pre-pop stack depth parity (unknown order). Each merge scores (T-|x-y|) times 1-based merge number across run. Zero discards one item if possible. Return score, sum of values times 1-based position from bottom, depth.",
    modes:[["Discard bottom.","Discard top."],["New x is x+y.","New x is mean rounded up."]],
    code:`def run(xs,k):
    s=[]
    n=z=0
    for x in xs:
        if not x:
            if s: s.pop([A])
            continue
        while s and abs(x-s[-1])<([B]):
            y=s.pop()
            m=[C]
            n+=1
            z+=(m-abs(x-y))*([D])
            x=[E]
        s.append(x)
    return [z,sum([F] for i,v in enumerate(s,1)),len(s)]`,
    menu:[
      ["0","-1","len(s)//2","(len(s)-1)//2"],
      ["k+len(s)%2","k+1-len(s)%2","k","k+1"],
      ["k+1-len(s)%2","k+len(s)%2","k","k+1"],
      ["n","n+1","len(s)+1","1"],
      ["x+y","(x+y+1)//2","(x+y)//2","max(x,y)"],
      ["i*v","v","(i+1)*v","i+v"]
    ],
    patch:(a,b,d)=>[a,d,d,0,b,0],
    example:k=>[1,k+1],
    trace:k=>[1,k+1,2*k+2,0,k+2,k+3,2,1,2*k+3],
    solve(xs,k,a,b,d){
      const s=[];
      let n=0,z=0;
      for(let x of xs){
        if(!x){if(a) s.pop();else s.shift();continue;}
        while(s.length){
          const m=k+((s.length+d)%2), y=s.at(-1);
          const margin=m-Math.abs(x-y);
          if(margin<=0) break;
          s.pop();
          z+=margin*(++n);
          x=b?Math.ceil((x+y)/2):x+y;
        }
        s.push(x);
      }
      return [z,s.reduce((sum,x,i)=>sum+(i+1)*x,0),s.length];
    }
  },
  {
    scenario:"reserve",
    brief:"Battery starts empty. Capacity alternates k and k+1 (initial unknown), switching only on failure. Nonnegative entries charge. Negative entries request |x| units. Pay in full if possible, scoring amount times 1-based input position. Else pay nothing, switch capacity and top up. Cap after every charge or top-up. Return score, failures, balance.",
    modes:[["Charge x units.","Charge 2x units."],["Top up one unit.","Top up two units."]],
    code:`def run(xs,k):
    b=f=z=0
    for t,x in enumerate(xs,1):
        if x>=0:
            b=min([A],[B])
        elif [C]:
            b+=x
            z+=[D]
        else:
            f+=1
            b=min([E],b+([F]))
    return [z,f,b]`,
    menu:[
      ["k+f%2","k+1-f%2","k","k+1"],
      ["b+x","b+2*x","2*b+x","b+x+1"],
      ["b>=-x","b>-x","b>=x","b==-x"],
      ["-t*x","-x","t*b","t*(b-x)"],
      ["k+f%2","k+1-f%2","k","k+1"],
      ["1","2","0","k"]
    ],
    patch:(a,b,d)=>[d,a,0,0,d,b],
    example:k=>[k+1,-k-1],
    trace:k=>[k+2,-k-1,-3,2,-k,1,-k-2,-2,3,-k],
    feedback:"[q+1,-(z%k+1),p]",
    prefix:([z,p,q],k)=>[q+1,-(z%k+1),p],
    solve(xs,k,a,b,d){
      let cap=k+d,balance=0,f=0,z=0;
      xs.forEach((x,t)=>{
        if(x>=0) balance+=x*(a+1);
        else if(-x<=balance){
          balance+=x;
          z-=(t+1)*x;
        }else{
          f++;
          cap=2*k+1-cap;
          balance+=b+1;
        }
        balance=Math.min(balance,cap);
      });
      return [z,f,balance];
    }
  },
  {
    scenario:"carousel",
    brief:"Ring size k or k+1. Start at unmarked 0, direction +1. Move signed x times direction. Score 1-based step number per crossing of edge between last and 0 in either direction. Landing on marked cell reverses future direction and adds bonus. Stamp each landing. Return score, final index, stamp sum.",
    modes:[["Bonus is age since stored stamp.","Bonus is stored stamp."],["Overwrite stamp with step number.","Keep first stamp per cell."]],
    code:`def run(xs,k):
    h=[0]*([A])
    z=p=0
    d=1
    for t,x in enumerate(xs,1):
        q=p+d*x
        z+=[B]
        p=[C]
        if h[p]:
            d=[D]
            z+=[E]
        h[p]=[F]
    return [z,p,sum(h)]`,
    menu:[
      ["k","k+1","k+2","2*k"],
      ["t*abs(q//len(h))","t*(abs(q)//len(h))","abs(q//len(h))","t*abs(x//len(h))"],
      ["q%k","q%(k+1)","abs(q)%k","abs(q)%(k+1)"],
      ["-d","d","-1","1"],
      ["t-h[p]","h[p]","t","1"],
      ["t","h[p] or t","t+1","h[p]+t"]
    ],
    patch:(a,b,d)=>[d,0,d,0,a,b],
    example:k=>[k],
    trace:k=>[k,-1,1,k+1,0,-k-2,2,1,-1],
    solve(xs,k,a,b,d){
      const m=k+d,h=Array(m).fill(0);
      let p=0,dir=1,z=0;
      xs.forEach((x,t)=>{
        const next=p+dir*x;
        p=((next%m)+m)%m;
        z+=(t+1)*Math.abs((next-p)/m);
        if(h[p]){
          dir*=-1;
          z+=a?h[p]:t+1-h[p];
        }
        if(!b || !h[p]) h[p]=t+1;
      });
      return [z,p,h.reduce((sum,x)=>sum+x,0)];
    }
  }
];

function pair(project,index){
  const {scenario,brief,modes,code,menu}=project;
  const seed="ranked/v4/r3/coding/"+scenario+"/"+index;
  const random=rng(seed), order=rng(seed+"/order"), traces=rng(seed+"/trace");
  const pairId=random.token(10),k=random.int(4,8);
  const slots=menu.map(()=>order.shuffle([0,1,2,3]));
  const options=menu.map((row,i)=>sites[i]+"  "+slots[i].map((j,l)=>letters[l]+" "+row[j]).join(" | "));
  const [a,b]=[index>>1,index&1];
  const feedback=project.feedback??"[z%(2*k),p,q]";
  const prefix=project.prefix??(([z,p,q],k)=>[z%(2*k),p,q]);
  const replay="def probe(xs,k):\n    z,p,q=run(xs,k)\n    return run("+feedback+"+xs[::-1],k)";
  const probe=(xs,u,v,d)=>{
    const first=project.solve(xs,k,u,v,d);
    const next=[...prefix(first,k),...xs.slice().reverse()];
    return project.solve(next,k,u,v,d);
  };
  // Only use traces where changing any one policy changes the final result.
  let xs;
  for(let attempt=0;attempt<256;attempt++){
    const candidate=traces.shuffle(project.trace(k));
    const result=(u,v,d)=>probe(candidate,u,v,d).join();
    if([0,1].every(d=>{
      const out=result(a,b,d);
      return out!==result(a,b,1-d) && out!==result(1-a,b,d) && out!==result(a,1-b,d);
    })){xs=candidate;break;}
  }
  if(!xs) throw Error("No distinguishing trace for "+seed);
  const sample=project.example(k);
  const show=list=>"("+JSON.stringify(list)+","+k+")";
  const twins=[0,1].map(d=>{
    const edits=project.patch(a,b,d).map((v,i)=>letters[slots[i].indexOf(v)]).join("");
    const answer={edits,probe:probe(xs,a,b,d)};
    const value=project.solve(sample,k,a,b,d)[0];
    const input=[brief,modes[0][a],modes[1][b],code,replay,...options,
      "Test run"+show(sample)+"[0] == "+value,"Probe probe"+show(xs)].join("\n");
    return {id:"v4-coding-"+random.token(10),pairId,scenario,input,answer};
  });
  if(twins[0].input===twins[1].input) throw Error("Indistinguishable test for "+seed);
  return order.shuffle(twins);
}

export function coding(){
  return {id:"v4-coding",title:"Repair Python state transitions and replay a trace",
    instructions,cases:projects.flatMap(p=>[0,1,2,3].flatMap(i=>pair(p,i)))};
}
