type Scores = Map<string, {passed: number; total: number}>;

export interface FieldTask {
  id: string;
  title: string;
  protocolSha256: string;
  promptSha256?: string;
  outcomes: Map<string, boolean>;
  definitions: Map<string, string>;
  passed: number;
  correct: number;
  total: number;
  incomplete: number;
  pairsPassed: number;
  missedPairs: {
    key: string;
    repeat: number;
    sides: {id: string; scenario: string; status: string; category?: "move" | "hold"; flags: string[]; answerCorrect: boolean}[];
  }[];
  consistency: {always: number; mixed: number; never: number; incomplete: number} | null;
  scenarios: Scores;
  categories: Scores;
  issues: Map<string, number>;
  counts: Map<string, number>;
  timed: number;
  meanMs: number | null;
}

export interface FieldReport {
  label?: string | null;
  model: string | null;
  depth: "quick" | "standard" | "extended";
  variant: string;
  mode: "loopback" | "offline";
  repeats: number;
  maxTokensPerTurn?: number;
  temperature?: number;
  tasks: FieldTask[];
}

export class ReportError extends Error {}
export function readReport(file: File): Promise<FieldReport>;
export function parseReport(text: string): FieldReport;
export function compareReports(a: FieldReport, b: FieldReport): Array<
  {id: string; title: string} & ({reason: string} | {aWins: number; bWins: number; ties: number})
>;
