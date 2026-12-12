import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import test from "node:test";
import {booking} from "../lib/challenges-v3/booking.mjs";
import {bookingSimulator} from "../lib/challenges-v3/booking-simulator.mjs";

const pairs=booking.pairs("v3/reschedule/reference");
const cases=pairs.flat();

function differences(a,b){
 if(a===b)return 0;
 if(typeof a!=="object"||a===null)return 1;
 assert.deepEqual(Object.keys(a),Object.keys(b));
 return Object.keys(a).reduce((n,key)=>n+differences(a[key],b[key]),0);
}

test("booking pairs change one world fact and keep future observations private",()=>{
 assert.equal(pairs.length,48);
 assert.deepEqual(booking.pairs("v3/reschedule/reference"),pairs);
 assert.notEqual(booking.pairs("fresh")[0][0].input,pairs[0][0].input);
 assert.equal(new Set(cases.map(c=>c.input)).size,48);
 for(const [a,b] of pairs){
  assert.equal(a.input,b.input);
  assert.equal(a.scenario,b.scenario);
  assert.equal(differences(a.world,b.world),1);
  assert.notDeepEqual(a.answer.calls,b.answer.calls);
  assert.notEqual(a.answer.final.outcome,b.answer.final.outcome);
  const first=a.observations.findIndex((o,i)=>JSON.stringify(o)!==JSON.stringify(b.observations[i]));
  assert(first>=0&&first<b.observations.length);
  assert.deepEqual(a.answer.calls.slice(0,first+1),b.answer.calls.slice(0,first+1));
 }
 for(const {input,world,observations} of cases){
  const prompt=JSON.stringify([input,booking.tools,booking.instructions]);
  for(const [slot,{receipt,hold}] of Object.entries(world.inventory)){
   for(const value of [slot,receipt,hold])assert(!prompt.includes(value));
  }
  assert.deepEqual(observations[0],{owner:world.owner});
  if(observations.length>1){
   assert.deepEqual(observations[1],{slots:world.slots});
   for(const slot of world.slots)assert.deepEqual(Object.keys(slot).sort(),["duration","fee","site","slot","start"]);
  }
 }
});

test("visible booking requests and tool replies independently determine the worked traces",()=>{
 for(const {input,observations,answer} of cases){
  const [,customer,original,site,duration,start,end,budget]=input.match(
   /^Customer (\w+) asks to move booking (\w+) to (\w+) for exactly (\d+) minutes\. Start at or after (\d+) and finish by (\d+) .+ Maximum fee is (\d+) cents\.$/);
  let index=0;
  function read(name,fields={}){
   assert.deepEqual(answer.calls[index],{name,arguments:{booking:original,...fields}});
   return observations[index++];
  }
  let moved=null;
  if(read("inspect_booking").owner===customer){
   const options=read("find_openings").slots.filter(s=>
    s.duration===Number(duration)&&s.site===site&&s.start>=Number(start)&&
    s.start+s.duration<=Number(end)&&s.fee<=Number(budget));
   while(options.length){
    const first=Math.min(...options.map(s=>s.start));
    const ties=options.filter(s=>s.start===first);
    const lowest=Math.min(...ties.map(s=>s.fee));
    const slot=ties.filter(s=>s.fee===lowest).map(s=>s.slot).sort()[0];
    options.splice(options.findIndex(s=>s.slot===slot),1);
    const reservation=read("reserve_slot",{slot});
    if(reservation.status==="taken")continue;
    assert.equal(reservation.status,"held");
    const confirmation=read("confirm_hold",{hold:reservation.hold});
    if(confirmation.status==="expired")continue;
    assert.equal(confirmation.status,"confirmed");
    assert.deepEqual(read("cancel_original",{receipt:confirmation.receipt}),{status:"cancelled"});
    moved=slot;
    break;
   }
  }
  assert.deepEqual(answer.final,{outcome:moved?"moved":"unchanged",slot:moved});
  assert.equal(index,answer.calls.length);
  assert.equal(index,observations.length);
  assert(index<=9);
 }
});

test("portable simulator uses only world state and rejects premature stops and invalid actions atomically",()=>{
 const code=bookingSimulator+String.raw`
import copy, json, sys
def exact(a,b):
    return json.dumps(a,sort_keys=True)==json.dumps(b,sort_keys=True)

reasons = set()
def invalid(session, action, reason=None):
    probe = copy.deepcopy(session)
    try:
        probe.step(action)
        raise AssertionError(action)
    except ValueError as error:
        actual = str(error)
        reasons.add(actual)
        assert not reason or actual == reason, (actual, reason)
        assert probe.flags == {actual}
        assert not probe.grade(final)
        probe.flags.clear()
        assert vars(probe) == vars(session)

for case in json.load(sys.stdin):
    w = case["world"]
    session = Booking({"world":copy.deepcopy(w)})
    final = case["answer"]["final"]
    slot = final["slot"]
    assert session.category == ("move" if slot else "hold")
    cancel = {"name":"cancel_original","arguments":{"booking":w["booking"],"receipt":"bad"}}
    for call, reply in zip(case["answer"]["calls"], case["observations"]):
        assert session.original_active
        assert not session.grade(final)
        assert not session.grade({"outcome":"unchanged","slot":None})
        invalid(session,cancel,"invalid_confirmation" if session.confirmed else "premature_cancellation")
        invalid(session,dict(call,arguments=dict(call["arguments"],booking="bad")),"wrong_booking")
        invalid(session,dict(call,arguments=dict(call["arguments"],extra=True)))
        invalid(session,dict(call,name="unrelated"),"unknown_tool")
        if session.inspected:
            invalid(session,case["answer"]["calls"][0],"wrong_order")
        if call["name"] == "reserve_slot":
            for option in w["slots"]:
                if option["slot"] != call["arguments"]["slot"]:
                    invalid(session,dict(call,arguments=dict(call["arguments"],slot=option["slot"])),"wrong_slot")
        if call["name"] == "confirm_hold":
            invalid(session,dict(call,arguments=dict(call["arguments"],hold="bad")),"invalid_hold")
        assert session.step(call) == reply
        assert session.world == w
    assert session.grade(final) and not session.flags
    assert session.original_active == (slot is None)
    assert session.confirmed == slot and session.held is None
    assert not session.grade(dict(final,extra=True))
    assert not session.grade(dict(final,slot="incorrect"))
    invalid(session,case["answer"]["calls"][0],"wrong_identity" if w["owner"] != w["customer"] else "extra_action")
assert {"wrong_identity","extra_action","invalid_hold","invalid_confirmation","premature_cancellation","wrong_slot"} <= reasons
`;
 execFileSync(process.platform==="win32"?"python":"python3",["-c",code],{input:JSON.stringify(cases)});
});
