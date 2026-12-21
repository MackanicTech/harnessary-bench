import {rng} from "../challenges-v3/random.mjs";

const instructions = [
  "Repair three Python modules for all integer lists xs as described and integer k>=4. The test fixes one convention throughout.",
  "Replace [A] through [E] with the matching expressions. Return only JSON with keys edits (five W/X/Y/Z letters in ABCDE order) and probe (the repaired run's integer list)."
].join("\n");
const letters = "WXYZ", sites = "ABCDE";
const projects = [
  {
    scenario: "alarm",
    brief: "Apply signed deltas from zero. Count transitions from normal to hot. Hot means either >=k or >k. Sum the resulting levels at transitions.",
    modes: [["Allow negative levels.", "Clamp each level to at least zero."],
            ["Also report the peak including zero.", "Also report the sum of all post-step levels."]],
    code: `# sensor.py
def level(s,x):
    return [A]
# alarm.py
def rises(s,y,k):
    return ([B]) and ([C])
# report.py
from sensor import level
from alarm import rises
def run(xs,k):
    s=n=z=p=0
    for x in xs:
        y=level(s,x)
        if rises(s,y,k):
            n+=1
            z=[D]
        p=[E]
        s=y
    return [n,z,p]`,
    menu: [
      ["s+x","max(0,s+x)","s+abs(x)","max(s,x)"],
      ["s<k","s<=k","s>=k","s!=k"],
      ["y>=k","y>k","y==k","y<=k"],
      ["z+y","z+x","z+s","y"],
      ["max(p,y)","p+y","max(p,s)","p+x"]
    ],
    example: k => [k-2,2,-1],
    probe: k => [-2,k,2,1,-4,4],
    domain: k => [-k,-2,0,1,k,k+2],
    solve(xs,k,[floor,strict,total]) {
      const levels=[0];
      for (const x of xs) levels.push(Math.max(floor?0:-Infinity,levels.at(-1)+x));
      const threshold=k+strict;
      const jumps=levels.slice(1).filter((y,i)=>levels[i]<threshold && y>=threshold);
      return [jumps.length,sum(jumps),total?sum(levels):Math.max(...levels)];
    },
    execute(xs,k,[a,b,c,d,e]) {
      let s=0,n=0,z=0,p=0;
      for (const x of xs) {
        const y=[s+x,Math.max(0,s+x),s+Math.abs(x),Math.max(s,x)][a];
        if ([s<k,s<=k,s>=k,s!==k][b] && [y>=k,y>k,y===k,y<=k][c]) {
          n++; z=[z+y,z+x,z+s,y][d];
        }
        p=[Math.max(p,y),p+y,Math.max(p,s),p+x][e];
        s=y;
      }
      return [n,z,p];
    }
  },
  {
    scenario: "meter",
    brief: "Each nonnegative reading bills whole blocks of k. Round every reading down or every reading up. Slack is the absolute difference between billed and billable units per reading.",
    modes: [["All units are billable.", "At most 2*k units per reading are billable."],
            ["Return total blocks and largest slack.", "Return largest block count and total slack."]],
    code: `# rates.py
def units(x,k):
    return [A]
# meter.py
def split(u,k):
    return ([B]),([C])
# invoice.py
from rates import units
from meter import split
def run(xs,k):
    blocks=slack=0
    for x in xs:
        n,r=split(units(x,k),k)
        blocks=[D]
        slack=[E]
    return [blocks,slack]`,
    menu: [
      ["x","min(x,2*k)","min(x,k)","max(0,x-k)"],
      ["u//k","(u+k-1)//k","(u+1)//k","u//k+1"],
      ["u%k","(-u)%k","k-u%k","u//k"],
      ["blocks+n","max(blocks,n)","n","blocks+n+1"],
      ["max(slack,r)","slack+r","r","slack+r+1"]
    ],
    example: k => [k+1,k-1],
    probe: k => [k,2*k+2,1,1],
    domain: k => [0,1,k-1,k,k+2,3*k+1],
    solve(xs,k,[cap,up,peak]) {
      const bill=xs.map(x=>cap?Math.min(2*k,x):x);
      const blocks=bill.map(u=>up?Math.ceil(u/k):Math.floor(u/k));
      const slack=bill.map((u,i)=>Math.abs(u-k*blocks[i]));
      return [peak?Math.max(0,...blocks):sum(blocks),peak?sum(slack):Math.max(0,...slack)];
    },
    execute(xs,k,[a,b,c,d,e]) {
      let blocks=0,slack=0;
      for (const x of xs) {
        const u=[x,Math.min(x,2*k),Math.min(x,k),Math.max(0,x-k)][a];
        const n=[Math.floor(u/k),Math.ceil(u/k),Math.floor((u+1)/k),Math.floor(u/k)+1][b];
        const r=[u%k,(k-u%k)%k,k-u%k,Math.floor(u/k)][c];
        blocks=[blocks+n,Math.max(blocks,n),n,blocks+n+1][d];
        slack=[Math.max(slack,r),slack+r,r,slack+r+1][e];
      }
      return [blocks,slack];
    }
  },
  {
    scenario: "visits",
    brief: "Integer visit times are nondecreasing. A gap is late if it exceeds a grace of k or k-1. Count late gaps and measure ticks beyond grace. Each gap starts at the preceding visit.",
    modes: [["Include a baseline visit at time zero.", "Ignore time before the first visit."],
            ["Report total excess and number of on-time gaps.", "Report largest excess and total duration of on-time gaps."]],
    code: `# log.py
def times(xs):
    return [A]
# sla.py
def check(g,k):
    return ([B]),([C])
# audit.py
from log import times
from sla import check
def run(xs,k):
    ts=times(xs)
    n=z=p=0
    for a,b in zip(ts,ts[1:]):
        g=b-a
        late,extra=check(g,k)
        if late:
            n+=1
            z=[D]
        else:
            p=[E]
    return [n,z,p]`,
    menu: [
      ["[0]+xs","xs","xs[1:]","[0]+xs[1:]"],
      ["g>k","g>=k","g==k","g>=k-1"],
      ["g-k","g-k+1","g","k-g"],
      ["z+extra","max(z,extra)","extra","z+g+extra"],
      ["p+1","p+g","p+g+1","1"]
    ],
    example: k => [1,k+1,k+3],
    probe: k => [k,k+1,2*k+1,3*k+3,3*k+3],
    domain: k => [0,1,k-1,k,k+1,2*k+1],
    visits: true,
    solve(xs,k,[skip,early,peak]) {
      const gaps=xs.map((x,i)=>x-(xs[i-1]??0)).slice(skip);
      const grace=k-early;
      const late=gaps.filter(g=>g>grace).map(g=>g-grace);
      const other=gaps.filter(g=>g<=grace);
      return [late.length,peak?Math.max(0,...late):sum(late),peak?sum(other):other.length];
    },
    execute(xs,k,[a,b,c,d,e]) {
      const ts=[[0,...xs],xs,xs.slice(1),[0,...xs.slice(1)]][a];
      let n=0,z=0,p=0;
      for(let i=1;i<ts.length;i++) {
        const g=ts[i]-ts[i-1];
        const extra=[g-k,g-k+1,g,k-g][c];
        if ([g>k,g>=k,g===k,g>=k-1][b]) {
          n++;z=[z+extra,Math.max(z,extra),extra,z+g+extra][d];
        } else p=[p+1,p+g,p+g+1,1][e];
      }
      return [n,z,p];
    }
  },
  {
    scenario: "wallet",
    brief: "Process signed transfers in order from balance zero. Credits are either all positive or all negative entries. Apply their magnitudes as deposits. Reject a debit if it would overdraw. Report balance and rejected debits.",
    modes: [["Ignore transfers smaller than k in magnitude.", "Ignore transfers of magnitude k or less."],
            ["Report rejection count.", "Report total rejected magnitude."]],
    code: `# import_rows.py
def keep(x,k):
    return [A]
# account.py
def post(s,x):
    if [B]:
        return s+abs(x),False
    y=[C]
    if [D]:
        return s,True
    return y,False
# closing.py
from import_rows import keep
from account import post
def run(xs,k):
    s=z=0
    for x in xs:
        if keep(x,k):
            s,failed=post(s,x)
            if failed: z=[E]
    return [s,z]`,
    menu: [
      ["abs(x)>=k","abs(x)>k","x>=k","abs(x)<k"],
      ["x>0","x<0","abs(x)>s","x!=0"],
      ["s+x","s-x","abs(x)-s","x-s"],
      ["y<0","y<=0","s<0","s==0"],
      ["z+1","z+abs(x)","abs(x)","max(z,abs(x))"]
    ],
    example: k => [k+1,-k-2],
    probe: k => [k,-k-1,k+3,-k-3,-k-2,k+1],
    domain: k => [-2*k,-k-1,-k,1,k,k+1,2*k],
    solve(xs,k,[strict,negative,total]) {
      let balance=0,rejected=0;
      for (const raw of xs) {
        if (Math.abs(raw)<k+strict) continue;
        const amount=negative?-raw:raw;
        if (balance+amount<0) rejected+=total?-amount:1;
        else balance+=amount;
      }
      return [balance,rejected];
    },
    execute(xs,k,[a,b,c,d,e]) {
      let s=0,z=0;
      for(const x of xs) {
        const v=Math.abs(x);
        if (![v>=k,v>k,x>=k,v<k][a]) continue;
        if ([x>0,x<0,v>s,x!==0][b]) {s+=v; continue;}
        const y=[s+x,s-x,v-s,x-s][c];
        if ([y<0,y<=0,s<0,s===0][d]) z=[z+1,z+v,v,Math.max(z,v)][e];
        else s=y;
      }
      return [s,z];
    }
  }
];

const sum = a => a.reduce((x,y)=>x+y,0);
const candidates = Array.from({length:1024},(_,i)=>[8,6,4,2,0].map(s=>(i>>s)&3));

function oracle(project,k,policy) {
  let matches=candidates;
  const domain=project.domain(k);
  for (const a of domain) for (const b of domain) for (const c of domain) {
    let xs=[a,b,c];
    if (project.visits) xs=[a,a+b,a+b+c];
    const expected=project.solve(xs,k,policy);
    matches=matches.filter(patch=>{
      const actual=project.execute(xs,k,patch);
      return expected.every((n,j)=>n===actual[j]);
    });
  }
  if (matches.length!==1) throw Error(project.scenario+" repairs: "+JSON.stringify(matches));
  return matches[0];
}

function pair(project,index) {
  const {scenario,brief,modes,code,menu}=project;
  const random=rng("ranked/v4/coding/"+scenario+"/"+index);
  const pairId=random.token(10), k=random.int(4,12);
  const order=menu.map(()=>random.shuffle([0,1,2,3]));
  const options=menu.map((row,i)=>sites[i]+"  "+order[i].map((j,l)=>letters[l]+" "+row[j]).join(" | "));
  const test=project.example(k), probe=project.probe(k);
  const [a,b]=[index>>1,index&1];
  const show=xs=>"run("+JSON.stringify(xs)+","+k+")";
  const twins=[0,1].map(bit=>{
    const policy=[a,bit,b];
    const patch=oracle(project,k,policy);
    const edits=patch.map((v,i)=>letters[order[i].indexOf(v)]).join("");
    const answer={edits,probe:project.solve(probe,k,policy)};
    const value=project.solve(test,k,policy)[0];
    const input=[brief,modes[0][a],modes[1][b],code,...options,
      "Test "+show(test)+"[0] == "+value,"Probe "+show(probe)].join("\n");
    return {id:"v4-coding-"+random.token(10),pairId,scenario,input,answer};
  });
  if (twins[0].input===twins[1].input) throw Error("Indistinguishable "+scenario+" test");
  return random.shuffle(twins);
}

export function coding() {
  return {id:"v4-coding",title:"Repair three Python modules and predict a regression",
    instructions,cases:projects.flatMap(p=>[0,1,2,3].flatMap(i=>pair(p,i)))};
}
