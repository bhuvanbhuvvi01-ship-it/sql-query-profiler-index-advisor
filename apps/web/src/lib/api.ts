export type Role = 'ADMIN' | 'ANALYST' | 'VIEWER';

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
  createdAt: string;
}

export interface Connection {
  id: string;
  name: string;
  displayTarget: string;
  createdAt: string;
}

export interface PlanNode {
  id: number;
  nodeType: string;
  relation: string | null;
  alias: string | null;
  indexName: string | null;
  joinType: string | null;
  strategy: string | null;
  startupCost: number;
  totalCost: number;
  planRows: number;
  actualRows: number | null;
  loops: number | null;
  totalTimeMs: number | null;
  selfTimeMs: number | null;
  share: number;
  filter: string | null;
  indexCond: string | null;
  joinCond: string | null;
  rowsRemovedByFilter: number | null;
  sortKey: string[] | null;
  sortMethod: string | null;
  sortSpaceType: string | null;
  sortSpaceKb: number | null;
  hashBatches: number | null;
  sharedHitBlocks: number | null;
  sharedReadBlocks: number | null;
  children: PlanNode[];
}

export interface Finding {
  code: string;
  severity: 'high' | 'medium' | 'low';
  nodeId: number;
  title: string;
  detail: string;
}

export interface Recommendation {
  table: string;
  columns: string[];
  reason: string;
  indexName: string;
  ddl: string;
  verified: boolean;
  usedByPlanner?: boolean;
  costBefore?: number;
  costAfter?: number;
  improvementPct?: number;
  timeBeforeMs?: number | null;
  timeAfterMs?: number | null;
  indexBytes?: number | null;
  error?: string;
}

export interface Analysis {
  id: string;
  connectionId: string;
  connectionName: string;
  sql: string;
  fingerprint: string;
  plan: PlanNode;
  totalCost: number;
  executionMs: number | null;
  planningMs: number | null;
  warnings: Finding[];
  recommendations: Recommendation[];
  createdAt: string;
}

export interface AnalysisSummary {
  id: string;
  connectionId: string;
  sql: string;
  fingerprint: string;
  totalCost: number;
  executionMs: number | null;
  warningCount: number;
  bestImprovementPct: number | null;
  createdAt: string;
}

export interface SlowQuery {
  id: string;
  fingerprint: string;
  normalizedSql: string;
  exampleSql: string;
  calls: number;
  totalMs: number;
  meanMs: number;
  p95Ms: number;
  maxMs: number;
}

export interface SlowLogSummary {
  id: string;
  name: string;
  entryCount: number;
  totalMs: number;
  queryCount: number;
  createdAt: string;
}

export interface SlowLog extends SlowLogSummary {
  queries: SlowQuery[];
}

export interface IndexInfo {
  name: string;
  definition: string;
  columns: string[];
  isUnique: boolean;
  isPrimary: boolean;
  bytes: number;
  scans: number;
  unused: boolean;
}

export interface TableInfo {
  table: string;
  schema: string;
  estimatedRows: number;
  totalBytes: number;
  seqScans: number;
  indexScans: number;
  deadRows: number;
  lastAnalyzed: string | null;
  indexes: IndexInfo[];
}

export interface Stats {
  totals: { analyses: number; connections: number; slowLogs: number; recommendations: number; avgImprovementPct: number | null };
  warningsByCode: { code: string; count: number }[];
  topSlowQueries: { id: string; logName: string; normalizedSql: string; exampleSql: string; calls: number; totalMs: number; meanMs: number }[];
}

export interface Paged<T> {
  data: T[];
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
}

/** Dispatched on window whenever an API call reports an expired or missing session. */
export const UNAUTHORIZED_EVENT = 'ql:unauthorized';

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: { path: string; message: string }[],
  ) {
    super(message);
  }
}

/** Fetch wrapper for the same-origin /api proxy; the session rides in an httpOnly cookie. */
export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const res = await fetch(`/api${path}`, {
    ...rest,
    credentials: 'same-origin',
    headers: { ...(json !== undefined ? { 'content-type': 'application/json' } : {}), ...rest.headers },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  if (res.status === 204) return undefined as T;
  const data = (await res.json().catch(() => ({}))) as {
    error?: { code: string; message: string; details?: { path: string; message: string }[] };
  };
  if (!res.ok) {
    const err = data.error ?? { code: 'HTTP_ERROR', message: `Request failed (${res.status})` };
    const detail = 'details' in err ? err.details?.[0] : undefined;
    const message = detail ? `${detail.path ? `${detail.path}: ` : ''}${detail.message}` : err.message;
    if (res.status === 401 && typeof window !== 'undefined' && !path.startsWith('/auth/')) {
      // AuthProvider listens for this and sends the user to the login page.
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw new ApiError(res.status, err.code, message, 'details' in err ? err.details : undefined);
  }
  return data as T;
}
