export type Host={id:string;os:string;cpu:string|null;ramMiB:number|null;gpus:{name:string;vramMiB:number|null;count:number}[]};
export type Component={id:string;kind:string;name:string;version:string|null;hostId:string|null;config:Record<string,unknown>};
export type Stack={name:string;execution:string;hosts:Host[];components:Component[];edges:{from:string;to:string;relation:string}[]};
export type Benchmark={id:string;version:string;protocol:string;taskSet:string;constraints:Record<string,unknown>};
export type Metric={id:string;value:number|null;unit:string;method:string;sampleSize:number|null};
export type Attempt={taskId:string;repeat:number;status:string;elapsedMs:number;answer:string|null;promptTokens:number|null;completionTokens:number|null};
export type ToolAttempt=Attempt&{requestCount:number;toolRecordId:string|null;toolResult:string|null};
export type NativeEvidence={format:"llama-bench-json-v1";reportSha256:string;rowIndex:number;modelSha256:string;modelFileBytes:number;buildCommit:string;testTime:string;settings:Record<string,string|number|boolean|null>;samplesNs:number[]};
export type PerfAttempt={request:number;startMs:number;elapsedMs:number;status:string;firstOutputMs:number|null;firstVisibleMs:number|null;lastOutputMs:number|null;outputEvents:number;visibleBytes:number;reasoningBytes:number;finishReason:string|null;promptTokens:number|null;completionTokens:number|null;reasoningTokens:number|null};
export type PerfEvidence={format:"openai-sse-v1";suiteSha256:string;batchWallMs:number;warmups:PerfAttempt[];attempts:PerfAttempt[];telemetry:{method:string;samples:{elapsedMs:number;ramUsedMiB:number|null;gpuUsedMiB:number[]|null}[];truncated:boolean}};
export type ArcAttempt=[status:string,elapsedMs:number,choice:string|null,target:string,promptTokens:number|null,completionTokens:number|null,choiceCount:number];
export type ArcEvidence={format:"arc-choice-v1";attempts:ArcAttempt[]};
export type ExternalRow=[sampleSha256:string,status:"scored"|"error"|"missing"|"unscored",score:number|null,elapsedMs:number|null,inputTokens:number|null,outputTokens:number|null,modelEvents:number|null,toolEvents:number|null,traceSha256:string|null];
export type ExternalEvidence={format:"external-eval-v1";artifactSha256:string;artifactKind:"inspect-eval-log"|"harbor-result-set";upstreamStatus:string;observedModel:string|null;observedAgent:string|null;rows:ExternalRow[];eventOutline?:({sampleSha256:string;totalEvents:number;events:string[]}|null)[]};
export type PublishedEvidence={format:"published-report-v1";recordId:string;extractionSha256:string};
export type LmEvalEvidence={format:"lm-eval-summary-v1";artifactSha256:string;rows:{id:string;value:number|null;higherIsBetter:boolean|null}[]};
export type SuiteEvidence={format:"benchmark-suite-v1";planSha256:string;recipeSha256:string;cellId:string;repeat:number;plannedCellCount:number;benchmarkId:string;resultSha256:string;result:{schemaVersion:1;kind:"workload"|"performance"|"upstream";benchmarkId:string;protocolVersion:string;startedAt:string;finishedAt:string;settings:Record<string,unknown>;metrics:Metric[];attempts:Record<string,unknown>[];artifacts:{path:string;sha256:string;bytes:number;mediaType?:string;sensitivity?:string}[];evidenceSummary?:{format:"upstream-evidence-summary-v1";detailMode:"private-artifacts";attemptCount:number;retainedAttemptCount:number;metricCount:number;retainedMetricCount:number;verification:string}}};
export type RepeatRow=[caseId:string,status:"passed"|"miss"|"length_limit"|"invalid_output",answerCorrect:boolean,elapsedMs:number];
export type RankedRow=[caseId:string,status:RepeatRow[1]|"turn_limit"|"fenced",answerCorrect:boolean,elapsedMs:number,route:string|null,peakReasoningTokens:number|null];
export type RepeatEvidence={format:"repeat-v1";passes:{startedAt:string;rows:RepeatRow[]|ArcAttempt[]}[]}
  |{format:"repeat-v2";passes:{startedAt:string;rows:RankedRow[]|ArcAttempt[]}[]}
  |{format:"repeat-v3";passes:{startedAt:string;rows:HardPlanningRow[]}[]};
export type HardPlanningRow=[...RankedRow,totals:[exactFields:boolean,points:number|null,cost:number|null,finish:number|null]|null];
export type Evidence=RepeatEvidence|SuiteEvidence|LmEvalEvidence|PublishedEvidence|ExternalEvidence|ArcEvidence|PerfEvidence|NativeEvidence|{format:"chat-smoke-v1";suiteSha256:string;attempts:Attempt[]}|{format:"tool-smoke-v1";suiteSha256:string;attempts:ToolAttempt[]};
export type Run={schemaVersion:1;recordedAt:string;stack:Stack;benchmark:Benchmark;metrics:Metric[];source:{kind:string;reference:string|null};evidence?:Evidence};
export type RecordEntry={id:string;verification:"reported"|"synthetic";run:Run};
export type Machine={gpu:string;count:number;vramMiB:number;ramMiB:number};
export type RunResult={mode:"demo"|"live";records:RecordEntry[];truncated:boolean};
