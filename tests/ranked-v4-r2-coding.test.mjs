import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {coding} from "../lib/ranked-v4/r2/coding.mjs";

test("coding r2 changes one boundary observation per pair within the one-turn budget",()=>{
  const {instructions,cases}=coding();
  assert.deepEqual(cases,coding().cases);
  assert.equal(new Set(cases.map(c=>c.id)).size,32);
  assert.equal(new Set(cases.map(c=>c.pairId)).size,16);
  const families=new Map();
  for(let i=0;i<cases.length;i+=2){
    const [a,b]=cases.slice(i,i+2);
    assert.equal(a.scenario,b.scenario);
    assert.equal(a.pairId,b.pairId);
    if(!families.has(a.scenario)) families.set(a.scenario,new Set());
    families.get(a.scenario).add(a.input.split("\n").slice(1,3).join("\n"));
    assert.notEqual(a.input,b.input);
    const mask=c=>c.input.replace(/ == \d+\nProbe/," == ?\nProbe");
    assert.equal(mask(a),mask(b));
    assert.notDeepEqual(a.answer.probe,b.answer.probe);
    assert.equal([...a.answer.edits].filter((x,j)=>x!==b.answer.edits[j]).length,2);
    for(const c of [a,b]){
      assert.match(c.answer.edits,/^[WXYZ]{6}$/);
      assert.ok(Buffer.byteLength(instructions+"\n"+c.input)+90<=1750);
      assert.ok(Buffer.byteLength(JSON.stringify(c.answer))<=50);
    }
  }
  assert.equal(families.size,4);
  for(const modes of families.values()) assert.equal(modes.size,4);
});

// Only the deterministic, repository-owned Python snippets are interpreted.
// Build independent expected traces from public rules before trying all 4^6 edits.
const replay=String.raw`
import itertools, json, re, sys

def args(line):
    xs,k=re.search(r"run\((\[.*\]),(\d+)\)",line).groups()
    return json.loads(xs),int(k)

def spec(xs,T):
    if name=="checkpoint":
        values=[]
        totals=[]
        frames=[]
        def balance():
            s=0
            for x in values:
                s+=x
                if first.startswith("Floor"): s=max(0,s)
            return s
        for x in xs:
            if x=="(": frames.append((len(values),balance()))
            elif x==")":
                length,start=frames.pop()
                if balance()<start+T: del values[length:]
                totals.append(balance())
            else: values.append(x)
        good=[x for x in values if x>=T]
        return [balance(),sum(good) if "sums" in second else len(good),sum(totals)]
    if name=="batch":
        batches=[[]]
        for x in xs:
            if x: batches[-1].append(min(k,x) if first.startswith("Cap") else x)
            if not x or sum(batches[-1])>=T: batches.append([])
        costs=[(sum(b),len(b)) for b in batches if b]
        return [len(costs),sum(max(0,s-T) for s,n in costs),
                sum(s*n if "times" in second else s+n for s,n in costs)]
    if name=="queue":
        waiting=[]
        served=[]
        for x in xs:
            if x>0: waiting.append(x)
            elif x==0 and waiting:
                i=next((j for j,y in enumerate(waiting) if y>=T),0)
                served.append(waiting.pop(i))
            elif x==-1:
                low=[j for j,y in enumerate(waiting) if y<T]
                if low:
                    idx=low[0] if "oldest" in first else low[-1]
                    waiting.append(waiting.pop(idx)+(1 if "one" in second else 2))
        high=sum(y>=T for y in waiting)
        return [sum(j*y for j,y in enumerate(served,1)),high,len(waiting)-high]
    assert name=="expiry"
    order=[]
    z=0
    for t,x in enumerate(xs):
        order=[(s,y) for s,y in order if s+T>t]
        if not x: continue
        keys=[y for s,y in order]
        if x in keys:
            z+=(t+1)*x
            if "keeps" in first: continue
            order.pop(keys.index(x))
        elif len(order)==2: order.pop(0 if "oldest" in second else -1)
        order.append((t,x))
    return [z,sum(s for s,y in order),sum(s+T-len(xs)+1 for s,y in order)]

for case in json.load(sys.stdin):
    lines=case["input"].splitlines()
    name=case["scenario"]
    first,second=lines[1:3]
    sample,k=args(lines[-2])
    probe,pk=args(lines[-1])
    clue=int(lines[-2].split(" == ")[1])
    assert k==pk
    T,=[boundary for boundary in (k,k+1) if spec(sample,boundary)[0]==clue]
    assert spec(probe,T)==case["answer"]["probe"]
    source="\n".join(lines[3:-8])
    for i,row in enumerate(lines[-8:-2]):
        key,menu=row.split("  ")
        assert key=="ABCDEF"[i]
        options=menu.split(" | ")
        assert "".join(x[0] for x in options)=="WXYZ"
        assert source.count("["+key+"]")==1
        source=source.replace("["+key+"]","("+",".join(x[2:] for x in options)+")[patch[%s]]"%i)
    scope={}
    exec(source,scope)
    run=scope["run"]
    checks=[sample,probe,[]]
    if name=="checkpoint":
        for a,b,c in itertools.product([-k-1,-1,0,k-1,k,k+1],repeat=3):
            checks.extend([[a,b,c],[a,"(",b,c,")"],["(",a,"(",b,")",c,")"]])
    elif name=="queue":
        for a,b,c in itertools.product([1,2,k-1,k,k+1],repeat=3):
            checks.extend([[a,b,c,-1,0,0,0],[a,b,c,-1,-1,0],[a,0,b,-1,c]])
        checks.extend([[-1,0,1,0],[k-3,-1],[k-2,-1],[k-1,-1],[k,-1]])
    elif name=="batch":
        checks.extend(list(xs) for xs in itertools.product([0,1,k-1,k,k+1,2*k+3],repeat=4))
    else:
        checks.extend(list(xs) for xs in itertools.product([0,1,2,3],repeat=5))
        checks.extend([3,2]+[0]*n+[3,2] for n in range(k+2))
    tests=[(xs,spec(xs,T)) for xs in checks]
    matches=[]
    for patch in itertools.product(range(4),repeat=6):
        scope["patch"]=patch
        if all(run(xs,k)==answer for xs,answer in tests):
            matches.append("".join("WXYZ"[i] for i in patch))
    assert matches==[case["answer"]["edits"]], (name,case["id"],matches)
print("all 32 verified")
`;

test("each rendered Python puzzle has exactly one valid six-edit repair",()=>{
  const output=execFileSync(process.env.PYTHON || (process.platform==="win32"?"python":"python3"),
    ["-IB","-c",replay],{input:JSON.stringify(coding().cases),encoding:"utf8",timeout:30000});
  assert.equal(output.trim(),"all 32 verified");
});
