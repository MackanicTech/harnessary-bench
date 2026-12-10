import type {Metric} from "./types.js";
export function deriveAttemptRates(row: Record<string, unknown>, protocolVersion?: "1" | "2"): Record<string, string | number | null>;
export function expandPerformanceAttempts(result: Record<string, unknown>): Record<string, unknown>[];
export function derivePerformanceMetrics(result: Record<string, unknown>): Metric[];
export function validatePerformanceResult(result: unknown): {path: string; message: string}[];
