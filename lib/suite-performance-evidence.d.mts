import type {Metric} from "./types.js";
export function deriveAttemptRates(row: Record<string, unknown>): Record<string, string | number | null>;
export function derivePerformanceMetrics(result: Record<string, unknown>): Metric[];
export function validatePerformanceResult(result: unknown): {path: string; message: string}[];
