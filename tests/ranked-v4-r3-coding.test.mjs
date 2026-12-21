import test from "node:test";
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {coding} from "../lib/ranked-v4/r3/coding.mjs";

test("coding r3 changes one boundary observation per pair within the one-turn budget",()=>{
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
      assert.ok(Buffer.byteLength(instructions+"\n"+c.input)+90<=1800);
      assert.ok(Buffer.byteLength(JSON.stringify(c.answer))<=52);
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
    xs,k=re.search(r"(?:run|probe)\((\[.*\]),(\d+)\)",line).groups()
    return json.loads(xs),int(k)

def spec(xs,d,a,b):
    if name=="buffers":
        u=[0,0]
        size=[k,k+1]
        if d: size.reverse()
        events=[]
        active=0
        for t,x in enumerate(xs,1):
            if x:
                u[active]+=x
                if u[active]<size[active]: continue
                excess=u[active]-size[active]
                u[active]=0
                u[1-active if a else active]+=excess
                events.append((t,size[active]))
            active=1-active
        return [sum(m*(t if b else i) for i,(t,m) in enumerate(events,1)),*u]
    if name=="coalesce":
        # Model top at the left and combine the first two stack entries.
        s=[]
        margins=[]
        for x in xs:
            if not x:
                if s: s.pop(0 if a else -1)
                continue
            s.insert(0,x)
            while len(s)>1:
                limit=k+int(len(s)%2==d)
                gap=abs(s[0]-s[1])
                if gap>=limit: break
                margins.append(limit-gap)
                total=s[0]+s[1]
                s[:2]=[(total+1)//2 if b else total]
        weighted=lambda ys: sum(i*v for i,v in enumerate(ys,1))
        return [weighted(margins),weighted(reversed(s)),len(s)]
    if name=="reserve":
        bleft=f=score=0
        for t,x in enumerate(xs,1):
            if x>=0: bleft+=2*x if a else x
            elif -x>bleft:
                f+=1
                bleft+=2 if b else 1
            else:
                score+=abs(x)*t
                bleft-=abs(x)
            bleft=min(bleft,k+((d+f)%2))
        return [score,f,bleft]
    assert name=="carousel"
    size=k+d
    stamps={}
    score=pos=0
    direction=1
    for t,x in enumerate(xs,1):
        step=direction if x>=0 else -direction
        for _ in range(abs(x)):
            nxt=(pos+step)%size
            if {pos,nxt}=={0,size-1}: score+=t
            pos=nxt
        if pos in stamps:
            direction*=-1
            score+=stamps[pos] if a else t-stamps[pos]
        if not b or pos not in stamps: stamps[pos]=t
    return [score,pos,sum(stamps.values())]

def second(xs,d,a,b):
    z,p,q=spec(xs,d,a,b)
    prefix=[q+1,-(z%k+1),p] if name=="reserve" else [z%(2*k),p,q]
    return prefix+xs[::-1]

def replay(xs,d,a,b):
    return spec(second(xs,d,a,b),d,a,b)

for case in json.load(sys.stdin):
    lines=case["input"].splitlines()
    name=case["scenario"]
    first,second_mode=lines[1:3]
    a=first.startswith(("Move","Discard top","Charge 2x","Bonus is stored"))
    b=second_mode.startswith(("Score packet size times 1-based input","New x is mean","Top up two","Keep first"))
    sample,k=args(lines[-2])
    probe,pk=args(lines[-1])
    clue=int(lines[-2].split(" == ")[1])
    assert k==pk
    d,=[v for v in (0,1) if spec(sample,v,a,b)[0]==clue]
    expected=replay(probe,d,a,b)
    assert expected==case["answer"]["probe"]
    assert expected!=replay(probe,d,not a,b)
    assert expected!=replay(probe,d,a,not b)
    assert expected!=replay(probe,1-d,a,b)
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
    checks=[sample,probe,second(probe,d,a,b),[]]
    if name=="buffers":
        values=[0,1,k-1,k,k+1,2*k+2]
    elif name=="coalesce":
        values=[0,1,2,k+1,k+2,2*k+3]
        checks.append([1,k+2,2*k+3,0])
    elif name=="reserve":
        values=[-2*k,-k-1,-1,0,1,k+2]
    else:
        values=[-k-1,-1,0,1,k,k+1]
    checks.extend(list(xs) for xs in itertools.product(values,repeat=4))
    tests=[(xs,spec(xs,d,a,b)) for xs in checks]
    matches=[]
    for patch in itertools.product(range(4),repeat=6):
        scope["patch"]=patch
        try:
            if all(run(xs,k)==answer for xs,answer in tests):
                assert scope["probe"](probe,k)==expected
                matches.append("".join("WXYZ"[i] for i in patch))
        except IndexError:
            # A mismatched ring size and modulus can address a nonexistent cell.
            assert name=="carousel"
    assert matches==[case["answer"]["edits"]], (name,case["id"],matches)
print("all 32 verified")
`;

test("each rendered Python puzzle has exactly one valid six-edit repair",()=>{
  const output=execFileSync(process.env.PYTHON || (process.platform==="win32"?"python":"python3"),
    ["-IB","-c",replay],{input:JSON.stringify(coding().cases),encoding:"utf8",timeout:30000});
  assert.equal(output.trim(),"all 32 verified");
});
