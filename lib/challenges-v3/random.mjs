// Deterministic generation for offline tests. Use separate seeds for business
// rules, identifiers, and presentation order. No secret or private material.
export function rng(seed){
 if(typeof seed!=="string"||!seed.length)throw new TypeError("A scenario seed is required");
 let state=2166136261;
 for(let i=0;i<seed.length;i++)state=Math.imul(state^seed.charCodeAt(i),16777619);
 function next(){
  state=(state+0x6d2b79f5)|0;
  let x=Math.imul(state^(state>>>15),1|state);
  x^=x+Math.imul(x^(x>>>7),61|x);
  return ((x^(x>>>14))>>>0)/4294967296;
 }
 function int(low,high){
  if(!Number.isSafeInteger(low)||!Number.isSafeInteger(high)||high<low)throw new RangeError("Invalid range");
  return low+Math.floor(next()*(high-low+1));
 }
 function pick(items){return items[int(0,items.length-1)]}
 function shuffle(items){
  const result=[...items];
  for(let i=result.length-1;i>0;i--){
   const j=int(0,i);
   [result[i],result[j]]=[result[j],result[i]];
  }
  return result;
 }
 function token(length){
  return Array.from({length},()=>pick("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")).join("");
 }
 return {int,pick,shuffle,token};
}
