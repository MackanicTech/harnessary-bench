import {changedRows, refresh, workflows} from "./workflow.mjs";

const id = "v4-inventory";
const families = ["shortage", "rush", "link", "freight"];

function take(units, kit) {
  for (const part of kit) {
    if (!units.includes(part)) return null;
    units = units.replace(part, "");
  }
  return units;
}

function pack({E, W, orders, rush, link, fee}) {
  const [first, last] = [...link].map(n => Number(n) - 1);
  const candidates = [];
  function search(ship, east, west, move, net, count) {
    const i = ship.length;
    if (i === orders.length) {
      candidates.push({ship, move, net, count});
      return;
    }
    const [value, kit] = orders[i];
    for (const choice of i === last ? [ship[first]] : ["E", "W", "X"]) {
      if (choice === "X") {
        if (i+1 !== rush) search(ship + choice, east, west, move, net, count);
      } else {
        const rest = take(choice === "E" ? east : west, kit);
        if (rest !== null) search(ship + choice, choice === "E" ? rest : east,
          choice === "W" ? rest : west, move, net + value, count + 1);
      }
    }
  }
  search("", E, W, "-", 0, 0);
  for (const c of new Set(E)) search("", E.replace(c, ""), W+c, "E"+c, -fee, 0);
  for (const c of new Set(W)) search("", E+c, W.replace(c, ""), "W"+c, -fee, 0);
  candidates.sort((a,b) => b.net-a.net || b.count-a.count || a.move.length-b.move.length ||
    (a.ship+a.move < b.ship+b.move ? -1 : a.ship+a.move > b.ship+b.move ? 1 : 0));
  const best = candidates[0];
  return best && {ship:best.ship, move:best.move, net:best.net};
}

function generate(scenario, i, {int, pick, shuffle}) {
  const parts = shuffle([..."JKLMNPQ"]).slice(0,4);
  const bag = n => Array.from({length:n}, () => pick(parts)).sort().join("");
  const link = () => shuffle([1,2,3,4,5]).slice(0,2).sort().join("");
  for (let tries = 0; tries < 1000; tries++) {
    const orders = Array.from({length:5}, () => [int(3,9), bag(2)]);
    const a = {E:bag(5), W:bag(4), orders, rush:int(1,5), link:link(), fee:int(1,3)};
    const b = {...a};
    switch (scenario) {
      case "shortage": {
        const depot = pick(["E","W"]);
        b[depot] = a[depot].replace(pick(a[depot]), "");
        break;
      }
      case "rush": b.rush = (a.rush + int(1,4) - 1) % 5 + 1; break;
      case "link": b.link = link(); break;
      case "freight": b.fee = a.fee + 1; break;
    }
    const one = pack(a), two = pack(b);
    if (!one || !two || changedRows(one.ship, two.ship) < 2) continue;
    if ([one,two].some(p => p.ship.replaceAll("X","").length < 2)) continue;
    if (one.move === two.move) continue;
    return [{state:a, answer:one}, {state:b, answer:two}];
  }
  throw Error("No inventory pair for " + scenario + "/" + i);
}

export function inventory(seed=id) {
  return {id, title:"Route linked orders between two depots",
    instructions:[
      refresh,
      "E and W list stock. One letter per unit. Order rows [value,kit] each ship whole from E or W, or skip (X). No unit reuse. Rows are 1-based. Ship rush. Both rows in link must have the same choice, including X. Before packing, optionally transfer one unit to the other depot for fee.",
      "Maximize net (shipped value minus transfer cost), then orders shipped, then prefer no transfer, then alphabetically first ship then move. Return {\"ship\":\"<E/W/X in row order>\",\"move\":\"<source depot followed by unit>\",\"net\":<integer>}. Use \"-\" for no move."
    ].join("\n"),
    cases:workflows(seed, families, generate)};
}
