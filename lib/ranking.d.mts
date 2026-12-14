import type {RecordEntry} from "./types.js";
export type MetricIdentity = [id: string, unit: string, method: string, sampleSize: number | null];
export type LeaderboardSelection = {protocolId: string; metric: MetricIdentity; direction: "max" | "min"; execution: string | null; origin: string | null; limit: number};
export type LeaderboardCursor = {value: number; id: string};
export type LeaderboardPoint = {id: string; name: string; execution: string; value: number; rank: number; tied: number; summary: Record<string,number>|null; verification: string; origin: string; evidenceFormat: string | null};
export type FrontierSelection = {protocolId: string; quality: MetricIdentity; resource: MetricIdentity; qualityDirection: "max" | "min"; resourceDirection: "max" | "min"; execution: string | null; machine: {gpu: string; count: number; ramMiB: number; vramMiB: number; mode: "inventory" | "capacity"} | null; limit: number};
export type FrontierCursor = {rr: number; rq: number; id: string};
export type FrontierPoint = {id: string; name: string; execution: string; quality: number; resource: number; verification: string; rq: number; rr: number};
export class ComparisonQueryError extends Error {}
export const comparisonPolicyVersion: string;
export function parseLeaderboard(params: URLSearchParams): {selection: LeaderboardSelection; scope: string; after: LeaderboardCursor | null};
export function parseFrontier(params: URLSearchParams): {selection: FrontierSelection; scope: string; after: FrontierCursor | null};
export function rankLeaderboard(records: RecordEntry[], selection: LeaderboardSelection, after?: LeaderboardCursor | null): {eligibleCount: number; rows: LeaderboardPoint[]};
export function rankFrontier(records: RecordEntry[], selection: FrontierSelection, after?: FrontierCursor | null): {eligibleCount: number; nondominatedCount: number; rows: FrontierPoint[]};
export function buildLeaderboardQuery(selection: LeaderboardSelection, after?: LeaderboardCursor | null): {text: string; values: unknown[]};
export function buildFrontierQuery(selection: FrontierSelection, after?: FrontierCursor | null): {text: string; values: unknown[]};
