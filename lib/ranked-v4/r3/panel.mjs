import {limit} from "../panel.mjs";
import {prepare} from "../r2/panel.mjs";
import {inventory} from "../inventory.mjs";
import {dispatch} from "../r2/dispatch.mjs";
import {coding} from "./coding.mjs";
import {reschedule} from "./reschedule.mjs";
import {evidence} from "./evidence.mjs";

export const revision="v4-pilot-3";

export function panel() {
  const tasks=[coding(),reschedule(),evidence(),inventory("v4-r3-inventory"),dispatch("v4-r3-dispatch")];
  return {revision,limit,tasks:tasks.map(t=>prepare(t,revision))};
}
