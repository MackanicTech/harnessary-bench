import {rng} from "../challenges-v3/random.mjs";

export const refresh = 'One JSON object per turn. Only if ticket present, first send {"name":"refresh","arguments":{"ticket":"<ticket>"}}. Merge the returned fields into the input.';

// One pair in each family needs a lookup. Its two initial prompts are identical.
// The ticket is only an identifier and carries no information about the answer.
export function workflows(id, families, generate) {
  const labels = rng(id + "/labels");
  const cases = [];
  for (const [index, scenario] of families.entries()) {
    for (let i = 0; i < 4; i++) {
      const pairId = id + "-" + labels.token(8);
      const ticket = labels.token(5);
      const worlds = generate(scenario, i, rng(id + "/" + scenario + "/" + i));
      const changes = Object.keys(worlds[0].state).filter(key =>
        JSON.stringify(worlds[0].state[key]) !== JSON.stringify(worlds[1].state[key]));
      if (changes.length !== 1) throw Error("Expected one changed field in " + pairId);
      const [key] = changes;
      for (const {state, answer} of labels.shuffle(worlds)) {
        const visible = {...state}, steps = [];
        if (index === i) {
          visible.ticket = ticket;
          delete visible[key];
          steps.push({call:{name:"refresh", arguments:{ticket}}, result:{[key]:state[key]}});
        }
        cases.push({id:id + "-" + labels.token(10), pairId, scenario,
          input:JSON.stringify(visible), steps, answer});
      }
    }
  }
  return rng(id + "/order").shuffle(cases);
}

export function changedRows(a, b) {
  return [...a].filter((value, i) => value !== b[i]).length;
}
