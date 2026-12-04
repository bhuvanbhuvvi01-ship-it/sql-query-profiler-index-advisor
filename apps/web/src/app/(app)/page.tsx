'use client';

import { ArrowRight, Database, FileClock, History, Lightbulb, Play, TriangleAlert } from 'lucide-react';
import Link from 'next/link';
import { useAuth } from '@/components/auth';
import { Card, CardHeader, EmptyState, ErrorState, PageHeader, Skeleton, td, th } from '@/components/ui';
import type { AnalysisSummary, Paged, Stats } from '@/lib/api';
import { formatMs, formatNumber, timeAgo } from '@/lib/format';
import { useApi } from '@/lib/hooks';

const CODE_LABEL: Record<string, string> = {
  SEQ_SCAN_WITH_FILTER: 'Full table scans',
  ROW_MISESTIMATE: 'Bad row estimates',
  SORT_SPILLED_TO_DISK: 'Sorts spilled to disk',
  HASH_MULTIPLE_BATCHES: 'Hash spills',
  NESTED_LOOP_SEQ_SCAN: 'Repeated inner scans',
};

export default function OverviewPage() {
  const { can } = useAuth();
  const stats = useApi<Stats>('/stats');
  const recent = useApi<Paged<AnalysisSummary>>('/analyses?pageSize=6');
  const t = stats.data?.totals;
  const tiles = [
    { label: 'Analyses', value: formatNumber(t?.analyses), icon: History },
    { label: 'Verified index wins', value: formatNumber(t?.recommendations), icon: Lightbulb, tone: 'text-ok' },
    { label: 'Avg. cost reduction', value: t?.avgImprovementPct != null ? `${t.avgImprovementPct}%` : '—', icon: TriangleAlert },
    { label: 'Databases', value: formatNumber(t?.connections), icon: Database },
  ];
  const maxWarn = Math.max(1, ...(stats.data?.warningsByCode.map((w) => w.count) ?? [1]));

  return (
    <>
      <PageHeader
        title="Overview"
        description="Where your PostgreSQL time goes, and which indexes would fix it."
        action={
          can('ANALYST') && (
            <Link href="/analyze" className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-accent px-3.5 text-sm font-medium text-accent-fg hover:opacity-90">
              <Play className="size-4" /> Analyze a query
            </Link>
          )
        }
      />
      {stats.error ? (
        <Card>
          <ErrorState message={stats.error.message} onRetry={() => void stats.reload()} />
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {tiles.map(({ label, value, icon: Icon, tone }) => (
            <Card key={label} className="p-4">
              <div className="flex items-center justify-between text-muted">
                <span className="text-xs">{label}</span>
                <Icon className={`size-4 ${tone ?? ''}`} />
              </div>
              {!t ? <Skeleton className="mt-3 h-7 w-14" /> : <p className={`mt-2 text-2xl font-semibold tabular-nums ${tone ?? ''}`}>{value}</p>}
            </Card>
          ))}
        </div>
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader
            title="Slowest query patterns"
            description="By total time across uploaded slow-query logs"
            action={
              <Link href="/slow-logs" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
                All logs <ArrowRight className="size-3" />
              </Link>
            }
          />
          {!stats.data ? (
            <div className="space-y-3 p-5">
              {Array.from({ length: 4 }, (_, i) => (
                <Skeleton key={i} className="h-5 w-full" />
              ))}
            </div>
          ) : stats.data.topSlowQueries.length === 0 ? (
            <EmptyState icon={<FileClock className="size-5" />} title="No slow-query logs yet" description="Upload PostgreSQL log output to find your most expensive query patterns." />
          ) : (
            <table className="w-full">
              <thead className="border-b border-border">
                <tr>
                  <th className={th}>Pattern</th>
                  <th className={th}>Calls</th>
                  <th className={`${th} text-right`}>Total</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {stats.data.topSlowQueries.map((q) => (
                  <tr key={q.id}>
                    <td className={`${td} max-w-sm`}>
                      <p className="truncate font-mono text-xs" title={q.normalizedSql}>
                        {q.normalizedSql}
                      </p>
                      <p className="text-xs text-muted">{q.logName}</p>
                    </td>
                    <td className={`${td} tabular-nums`}>{q.calls}</td>
                    <td className={`${td} text-right tabular-nums`}>{formatMs(q.totalMs)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title="Most common problems" description="Across recent analyses" />
          {!stats.data ? (
            <Skeleton className="m-5 h-32" />
          ) : stats.data.warningsByCode.length === 0 ? (
            <p className="px-5 py-10 text-center text-sm text-muted">No findings yet.</p>
          ) : (
            <ul className="space-y-4 p-5">
              {stats.data.warningsByCode.map((w) => (
                <li key={w.code}>
                  <div className="mb-1 flex justify-between text-sm">
                    <span>{CODE_LABEL[w.code] ?? w.code}</span>
                    <span className="tabular-nums text-muted">{w.count}</span>
                  </div>
                  <div className="h-2 overflow-hidden rounded-full bg-surface-2">
                    <div className="h-full rounded-full bg-warn" style={{ width: `${(w.count / maxWarn) * 100}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card className="mt-6">
        <CardHeader
          title="Recent analyses"
          action={
            <Link href="/analyses" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              View all <ArrowRight className="size-3" />
            </Link>
          }
        />
        {!recent.data ? (
          <div className="space-y-3 p-5">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-5 w-full" />
            ))}
          </div>
        ) : recent.data.data.length === 0 ? (
          <EmptyState icon={<History className="size-5" />} title="No analyses yet" description="Profile a query to see its plan, findings and index advice." />
        ) : (
          <ul className="divide-y divide-border">
            {recent.data.data.map((a) => (
              <li key={a.id}>
                <Link href={`/analyses/${a.id}`} className="flex items-center gap-4 px-5 py-3 hover:bg-surface-2/60">
                  <span className="min-w-0 flex-1 truncate font-mono text-xs">{a.sql.replace(/\s+/g, ' ')}</span>
                  {a.bestImprovementPct !== null && <span className="text-xs font-medium text-ok">−{a.bestImprovementPct}% with index</span>}
                  <span className="w-20 text-right text-xs text-muted">{timeAgo(a.createdAt)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
