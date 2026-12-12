export type ChallengeDepth="quick"|"standard"|"extended";
type FieldValue=string|number|boolean|null|FieldValue[]|{[key:string]:FieldValue};
export interface FieldTest {
 id:string;title:string;label:string;metric:string;description:string;instructions:string;version:number;
 depth?:ChallengeDepth;
 upstreamId?:string;
 tools?:Record<string,FieldValue>[];
 cases:{id:string;input:string;answer:Record<string,FieldValue>;observations?:Record<string,FieldValue>[]}[];
}
type Summary=Omit<FieldTest,"version"|"depth"|"cases">;
export type FieldSuite=Summary & {
 version:3;
 depth:ChallengeDepth;
 variant:string;
 cases:(FieldTest["cases"][number] & {pairId:string;scenario:string;explanation:string;world?:unknown})[];
};
export const fieldLibrary:Summary[];
export function promptRows(set:FieldSuite):string;
export function selectField(id:string,depth?:ChallengeDepth,variant?:string):FieldSuite;
export function fieldDownload(selection:FieldSuite|FieldSuite[]):string;
