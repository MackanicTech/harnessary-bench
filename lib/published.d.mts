import type {Run} from "./types.js";
export type PublishedReport={id:string;benchmark:string;version:string|null;publisher:string;source:string;date:string|null;scope:string;method:string;sampleSize:number|null;note:string};
export type PublishedRecord={id:string;reportId:string;model:string;harness:string|null;provider:string;tool:string|null;accuracy:number;stderr:number|null};
export const publishedCatalog:{schemaVersion:1;observedDate:string;provenance:string;reports:PublishedReport[];records:PublishedRecord[]};
export function publishedRun(recordId:string):Run|null;
export function validatePublished(run:Run):{path:string;message:string}[];
