'use client';

import { ArrowLeft, CheckCircle2, Gauge, Lightbulb, ShieldCheck, Timer, TriangleAlert } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useState } from 'react';
import { PlanTree } from '@/components/plan-tree';
import { Badge, Card, CardHeader, Code, CopyButton, EmptyState, ErrorState, SeverityBadge, Skeleton } from '@/components/ui';
import type { Analysis, Recommendation } from '@/lib/api';
import { formatBytes, formatDateTime, formatMs } from '@/lib/format';
import { useApi } from '@/lib/hooks';

function CompareBar({ label, before, after, format }: { label: string; before: number; after: number; format: (n: number) => string }) {
  const max = Math.max(before, after, 1e-9);
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-muted">
        <span>{label}</span>
        <span className="tabular-nums">
          {format(before)} → <span className="font-medium text-ok">{format(after)}</span>
        </span>
      </div>
      <div className="space-y-1">
        <div className="h-2 rounded-full bg-err/70" style={{ width: `${(before / max) * 100}%` }} />
        <div className="h-2 rounded-full bg-ok" style={{ width: `${Math.max(0.8, (after / max) * 100)}%` }} />
      </div>
    </div>
  );
}

function RecommendationCard({ rec, rank }: { rec: Recommendation; rank: number }) {
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-muted">Recommendation {rank}</p>
          <h3 className="mt-1 font-semibold">
            Index <span className="font-mono text-accent">{rec.table}</span> ({rec.columns.join(', ')})
          </h3>
          <p className="mt-0.5 text-sm text-muted">Because of the {rec.reason}.</p>
        </div>
        {rec.verified ? (
          <div className="text-right">
            <p className="text-2xl font-semibold tabular-nums text-ok">−{rec.improvementPct}%</p>
            <p className="text-xs text-muted">planner cost</p>
          </div>
        ) : (
          <Badge tone="warn">not verified</Badge>
        )}
      </div>

      {rec.verified && rec.costBefore !== undefined && rec.costAfter !== undefined && (
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <CompareBar label="Estimated cost" before={rec.costBefore} after={rec.costAfter} format={(n) => n.toLocaleString()} />
          {rec.timeBeforeMs != null && rec.timeAfterMs != null && (
            <CompareBar label="Measured runtime" before={rec.timeBeforeMs} after={rec.timeAfterMs} format={formatMs} />
          )}
        </div>
      )}

      <div className="mt-4 flex items-center gap-1 rounded-lg border border-border bg-surface-2 py-1 pl-3 pr-1">
        <code className="flex-1 overflow-x-auto whitespace-nowrap font-mono text-xs">{rec.ddl}</code>
        <CopyButton value={rec.ddl} label="Copy CREATE INDEX statement" />
      </div>
      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
        {rec.verified ? (
          <span className="inline-flex items-center gap-1 text-ok">
            <ShieldCheck className="size-3.5" /> Verified what-if: index built in a rolled-back transaction and chosen by the planner
          </span>
        ) : (
          <span className="text-warn">Could not verify: {rec.error ?? 'what-if analysis unavailable'}</span>
        )}
        {rec.indexBytes != null && <span>· size ≈ {formatBytes(rec.indexBytes)}</span>}
      </p>
    </Card>
  );
}

export default function AnalysisPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error, reload } = useApi<Analysis>(`/analyses/${id}`);
  const [selected, setSelected] = useState<number | null>(null);

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-72" />
        <div className="grid grid-cols-4 gap-3">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-20" />
          ))}
        </div>
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (error || !data) return <Card><ErrorState message={error?.message ?? 'Analysis not found'} onRetry={() => void reload()} /></Card>;

  const analyzed = data.executionMs !== null;
  const best = data.recommendations.find((r) => r.verified);
  const select = (nodeId: number) => {
    setSelected(nodeId);
    document.getElementById(`plan-node-${nodeId}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const tiles = [
    { label: analyzed ? 'Execution time' : 'Mode', value: analyzed ? formatMs(data.executionMs) : 'EXPLAIN only', icon: Timer },
    { label: 'Planner cost', value: data.totalCost.toLocaleString(), icon: Gauge },
    { label: 'Findings', value: String(data.warnings.length), icon: TriangleAlert, tone: data.warnings.length ? 'text-warn' : 'text-ok' },
    { label: 'Best index win', value: best ? `−${best.improvementPct}%` : '—', icon: Lightbulb, tone: best ? 'text-ok' : undefined },
  ];

  return (
    <>
      <Link href="/analyses" className="mb-4 inline-flex items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> History
      </Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Query analysis</h1>
          <p className="mt-1 text-sm text-muted">
            {data.connectionName} · {formatDateTime(data.createdAt)} · fingerprint <span className="font-mono">{data.fingerprint}</span>
          </p>
        </div>
        <Link href={`/analyze?sql=${encodeURIComponent(data.sql)}&connection=${data.connectionId}`} className="text-sm font-medium text-accent hover:underline">
          Edit &amp; re-run →
        </Link>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map(({ label, value, icon: Icon, tone }) => (
          <Card key={label} className="p-4">
            <div className="flex items-center justify-between text-muted">
              <span className="text-xs">{label}</span>
              <Icon className={`size-4 ${tone ?? ''}`} />
            </div>
            <p className={`mt-2 text-xl font-semibold tabular-nums ${tone ?? ''}`}>{value}</p>
          </Card>
        ))}
      </div>

      <Card className="mt-6">
        <CardHeader title="SQL" action={<CopyButton value={data.sql} label="Copy SQL" />} />
        <div className="p-4">
          <Code className="max-h-48">{data.sql}</Code>
        </div>
      </Card>

      <div className="mt-6 grid gap-6 xl:grid-cols-5">
        <div className="space-y-6 xl:col-span-3">
          <Card>
            <CardHeader
              title="Execution plan"
              description={
                analyzed
                  ? `Heat shows each node’s share of runtime · planning ${formatMs(data.planningMs)}. Click a node for details.`
                  : 'Heat shows each node’s share of estimated cost. Click a node for details.'
              }
            />
            <div className="p-4">
              <PlanTree plan={data.plan} analyzed={analyzed} findings={data.warnings} selected={selected} onSelect={setSelected} />
            </div>
          </Card>
        </div>

        <div className="space-y-6 xl:col-span-2">
          <Card>
            <CardHeader title="Findings" description="Problems detected in the plan" />
            {data.warnings.length === 0 ? (
              <EmptyState icon={<CheckCircle2 className="size-5 text-ok" />} title="No problems found" description="The plan has no full scans of large tables, spills or bad estimates." />
            ) : (
              <ul className="divide-y divide-border">
                {data.warnings.map((w, i) => (
                  <li key={i}>
                    <button className="w-full px-5 py-3.5 text-left hover:bg-surface-2/60" onClick={() => select(w.nodeId)}>
                      <div className="flex items-center gap-2">
                        <SeverityBadge severity={w.severity} />
                        <span className="text-sm font-medium">{w.title}</span>
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-muted">{w.detail}</p>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>

      <section className="mt-6">
        <h2 className="mb-3 text-sm font-semibold">Index recommendations</h2>
        {data.recommendations.length === 0 ? (
          <Card>
            <EmptyState
              icon={<Lightbulb className="size-5" />}
              title="No index would help"
              description="No candidate index was used by the planner or improved the cost by at least 10%."
            />
          </Card>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {data.recommendations.map((r, i) => (
              <RecommendationCard key={r.indexName} rec={r} rank={i + 1} />
            ))}
          </div>
        )}
      </section>
    </>
  );
}
