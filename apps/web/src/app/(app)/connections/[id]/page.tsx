'use client';

import { ArrowLeft, Table2 } from 'lucide-react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { Badge, Card, CardHeader, EmptyState, ErrorState, Skeleton } from '@/components/ui';
import type { TableInfo } from '@/lib/api';
import { formatBytes, formatNumber, timeAgo } from '@/lib/format';
import { useApi } from '@/lib/hooks';

export default function SchemaPage() {
  const { id } = useParams<{ id: string }>();
  const { data, loading, error, reload } = useApi<{ tables: TableInfo[] }>(`/connections/${id}/schema`);

  if (loading && !data) {
    return (
      <div className="space-y-4">
        {Array.from({ length: 3 }, (_, i) => (
          <Skeleton key={i} className="h-40 w-full" />
        ))}
      </div>
    );
  }
  if (error || !data) return <Card><ErrorState message={error?.message ?? 'Could not load schema'} onRetry={() => void reload()} /></Card>;

  return (
    <>
      <Link href="/connections" className="mb-4 inline-flex items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Databases
      </Link>
      <h1 className="text-xl font-semibold tracking-tight">Schema &amp; index health</h1>
      <p className="mb-6 mt-1 text-sm text-muted">
        Tables by size, with scan statistics since the last stats reset. A high share of sequential scans on a large table usually means a missing index.
      </p>
      {data.tables.length === 0 ? (
        <Card>
          <EmptyState icon={<Table2 className="size-5" />} title="No tables" description="This database has no user tables." />
        </Card>
      ) : (
        <div className="space-y-4">
          {data.tables.map((t) => {
            const scans = t.seqScans + t.indexScans;
            const seqShare = scans ? t.seqScans / scans : 0;
            return (
              <Card key={`${t.schema}.${t.table}`}>
                <CardHeader
                  title={
                    <span className="font-mono">
                      {t.schema !== 'public' && <span className="text-muted">{t.schema}.</span>}
                      {t.table}
                    </span>
                  }
                  description={`~${formatNumber(t.estimatedRows)} rows · ${formatBytes(t.totalBytes)} · analyzed ${t.lastAnalyzed ? timeAgo(t.lastAnalyzed) : 'never'}`}
                  action={
                    scans > 0 && t.estimatedRows > 10_000 && seqShare > 0.5 ? (
                      <Badge tone="warn">{Math.round(seqShare * 100)}% sequential scans</Badge>
                    ) : (
                      <Badge>{formatNumber(scans)} scans</Badge>
                    )
                  }
                />
                <ul className="divide-y divide-border">
                  {t.indexes.length === 0 && <li className="px-5 py-3 text-sm text-warn">No indexes at all.</li>}
                  {t.indexes.map((ix) => (
                    <li key={ix.name} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3">
                      <span className="font-mono text-xs">{ix.name}</span>
                      <span className="text-xs text-muted">({ix.columns.join(', ')})</span>
                      {ix.isPrimary && <Badge tone="accent">primary key</Badge>}
                      {!ix.isPrimary && ix.isUnique && <Badge tone="accent">unique</Badge>}
                      {ix.unused && <Badge tone="warn">never used</Badge>}
                      <span className="ml-auto text-xs tabular-nums text-muted">
                        {formatNumber(ix.scans)} scans · {formatBytes(ix.bytes)}
                      </span>
                    </li>
                  ))}
                </ul>
              </Card>
            );
          })}
        </div>
      )}
    </>
  );
}
