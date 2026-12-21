import {changedRows, refresh, workflows} from "./workflow.mjs";

const id = "v4-reschedule";
const families = ["closure", "confirmation", "handoff", "turnaround"];
const offers = [..."ABC"].flatMap(crew => [1,2,3,4,5].map(hour => crew + hour));

function schedule({menus, old, lock, closed, after, lag, spacing}) {
  const [before, next] = [...after].map(n => Number(n) - 1);
  const times = [];
  let best, score = Infinity;
  function search(plan, worst, moves, sum) {
    const row = plan.length;
    if (row === menus.length) {
      if (times[next][1] - times[before][1] < lag) return;
      // At most four moves and a rank sum of twelve. Search breaks ties
      // by visiting plans in increasing order.
      const cost = (worst * 5 + moves) * 13 + sum;
      if (cost < score) {
        score = cost;
        best = {plan, moves};
      }
      return;
    }
    for (const [i, slot] of menus[row].split(" ").entries()) {
      const rank = i + 1, moved = rank !== Number(old[row]);
      if (slot === closed || (moved && row + 1 === lock)) continue;
      if (times.some(t => t[0] === slot[0] && Math.abs(t[1] - slot[1]) < spacing)) continue;
      times.push(slot);
      search(plan + rank, Math.max(worst, rank), moves + Number(moved), sum + rank);
      times.pop();
    }
  }
  search("", 0, 0, 0);
  return best ?? {plan:"WAIT", moves:0};
}

function generate(scenario, i, {int, shuffle, pick}) {
  for (let tries = 0; tries < 1000; tries++) {
    const menus = Array.from({length:4}, () => shuffle(offers).slice(0,3).join(" "));
    const a = {menus, old:menus.map(() => int(1,3)).join(""), lock:0,
      closed:"-", after:shuffle([1,2,3,4]).slice(0,2).join(""), lag:1, spacing:2};
    if (scenario !== "closure") a.closed = pick(menus).split(" ")[int(0,2)];
    if (scenario !== "confirmation" && i % 2) a.lock = int(1,4);
    if (scenario === "turnaround") a.spacing = 1;
    const first = schedule(a);
    if (first.plan === "WAIT" || first.moves === 0) continue;
    const b = {...a};
    const row = int(0,3);
    switch (scenario) {
      case "closure": b.closed = menus[row].split(" ")[first.plan[row]-1]; break;
      case "confirmation": b.lock = row + 1; break;
      case "handoff": b.lag++; break;
      case "turnaround": b.spacing++; break;
    }
    const second = schedule(b);
    if ((second.plan === "WAIT") !== (i === 3)) continue;
    if (changedRows(first.plan, second.plan) < 2) continue;
    return [{state:a, answer:first}, {state:b, answer:second}];
  }
  throw Error("No rescheduling pair for " + scenario + "/" + i);
}

export function reschedule() {
  return {id, title:"Repair a crew schedule after a change",
    instructions:[
      refresh,
      "Book one offer per job. Each menu lists crew+start hour by rank 1 to 3. Same crew starts must differ by at least spacing hours. For after=XY, job Y starts at least lag hours after X. Job numbers are 1-based. Exclude closed (- means none). The old digits are ranks in job order. Job lock must keep its old rank (0 means none).",
      "Minimize worst rank, then moves from old, then rank sum, then plan alphabetically. Return {\"plan\":\"<rank digits in job order>\",\"moves\":<changed jobs>}. If impossible return {\"plan\":\"WAIT\",\"moves\":0}."
    ].join("\n"),
    cases:workflows(id, families, generate)};
}
