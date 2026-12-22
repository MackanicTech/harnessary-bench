import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import test from "node:test";
import {coding} from "../lib/ranked-v4/coding.mjs";

test("one changed assertion affects two repairs and the predicted output",()=>{
  const task=coding();
  assert.deepEqual(task,coding());
  assert.equal(task.cases.length,32);
  assert.equal(new Set(task.cases.map(c=>c.id)).size,32);
  const groups=Object.values(Object.groupBy(task.cases,c=>c.pairId));
  assert.equal(groups.length,16);
  assert.deepEqual(Object.values(Object.groupBy(groups,([c])=>c.scenario)).map(p=>p.length),[4,4,4,4]);
  const labels=Array.from({length:5},()=>new Set());
  for(const twins of groups) {
    assert.equal(twins.length,2);
    const [a,b]=twins;
    const mask=c=>c.input.replace(/\[0\] == \d+\nProbe/,"[0] == ?\nProbe");
    assert.equal(mask(a),mask(b));
    assert.notEqual(a.input,b.input);
    assert.notDeepEqual(a.answer.probe,b.answer.probe);
    assert.equal([...a.answer.edits].filter((v,i)=>v!==b.answer.edits[i]).length,2);
    for (const c of twins) {
      const prompt=task.instructions+"\n"+c.input;
      assert.ok(Buffer.byteLength(prompt)<=1400);
      assert.match(c.answer.edits,/^[WXYZ]{5}$/);
      for(const hint of [c.pairId,c.id,c.answer.edits]) assert.ok(!prompt.includes(hint));
      [...c.answer.edits].forEach((ch,i)=>labels[i].add(ch));
    }
  }
  assert.deepEqual(labels.map(s=>s.size),[4,4,4,4,4]);
});

// This script only receives the built-in fixtures. No model response, log or
// user-supplied file can become source code. Decode policy from the visible
// text, then exercise all 4^5 repairs against independently constructed cases.
const replay=String.raw`
import ast, itertools, json, sys
from itertools import accumulate, pairwise

def spec(name, modes, clue, xs, k):
    first, second = modes
    if name == "alarm":
        levels = [0]
        for x in xs:
            y=levels[-1]+x
            levels.append(max(0,y) if first.startswith("Clamp") else y)
        def hot(v): return v>=k if clue else v>k
        crossings=[y for x,y in pairwise(levels) if hot(y) and not hot(x)]
        return [len(crossings),sum(crossings),max(levels) if "peak" in second else sum(levels)]
    if name == "meter":
        blocks,slack=[0],[0]
        for x in xs:
            u=x if first.startswith("All") else min(x,2*k)
            q,r=divmod(u,k)
            up=clue>1 and r!=0
            blocks.append(q+int(up))
            slack.append(k-r if up else r)
        if "largest slack" in second: return [sum(blocks),max(slack)]
        return [max(blocks),sum(slack)]
    if name == "visits":
        ts=([0] if first.startswith("Include") else [])+xs
        early="largest" in second
        late,excess,on_time=0,0,0
        for a,b in pairwise(ts):
            delta=b-a-k+clue
            if delta>0:
                late+=1
                excess=max(excess,delta) if early else excess+delta
            else: on_time+=b-a if early else 1
        return [late,excess,on_time]
    assert name=="wallet"
    balance=0
    rejected=[]
    for x in xs:
        if abs(x)<k+int("or less" in first): continue
        amount=-x if clue==k+2 else x
        if amount+balance<0: rejected.append(abs(amount))
        else: balance+=amount
    return [balance,len(rejected) if "count" in second else sum(rejected)]

def args(line):
    return ast.literal_eval("("+line.split("run(")[1].split(")")[0]+")")

for case in json.load(sys.stdin):
    lines=case["input"].splitlines()
    name=case["scenario"]
    sample,k=args(lines[-2])
    probe,pk=args(lines[-1])
    clue=int(lines[-2].split(" == ")[1])
    expected=lambda xs: spec(name,lines[1:3],clue,xs,k)
    assert k==pk and expected(sample)[0]==clue,(name,k,clue,expected(sample))
    assert expected(probe)==case["answer"]["probe"],(name,k,clue,expected(probe),case["answer"]["probe"])
    # Resolve the imports in memory. Each rendered expression is defined even
    # for invalid repairs, so indexing an eagerly evaluated tuple is safe.
    source="\n".join(s for s in lines[3:-7] if not s.startswith("from "))
    for i,row in enumerate(lines[-7:-2]):
        key,menu=row.split("  ")
        assert key=="ABCDE"[i]
        options=menu.split(" | ")
        assert "".join(x[0] for x in options)=="WXYZ"
        assert source.count("["+key+"]")==1
        source=source.replace("["+key+"]","("+",".join(x[2:] for x in options)+")[patch[%s]]"%i)
    scope={}
    exec(source,scope)
    run=scope["run"]
    values=[0,1,k-1,k,k+1,2*k+3]
    if name in ("alarm","wallet"): values.extend([-1,-k,-k-1,-2*k-3])
    checks=[sample,probe,[]]
    for xs in itertools.product(values,repeat=3):
        checks.append(list(accumulate(xs)) if name=="visits" else list(xs))
    tests=[(xs,expected(xs)) for xs in checks]
    matches=[]
    for patch in itertools.product(range(4),repeat=5):
        scope["patch"]=patch
        if all(run(xs,k)==answer for xs,answer in tests):
            matches.append("".join("WXYZ"[i] for i in patch))
    assert matches==[case["answer"]["edits"]], (name,case["id"],matches)
print("all 32 verified")
`;

test("rendered Python has one valid patch per case, including boundary and signed inputs",()=>{
  const output=execFileSync(process.env.PYTHON || (process.platform==="win32"?"python":"python3"),
    ["-IB","-c",replay],{input:JSON.stringify(coding().cases),encoding:"utf8",timeout:30000});
  assert.equal(output.trim(),"all 32 verified");
});
