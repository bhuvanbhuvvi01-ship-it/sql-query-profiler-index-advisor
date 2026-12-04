'use client';

import { ChevronLeft, ChevronRight, History, Search } from 'lucide-react';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { Badge, Button, Card, EmptyState, ErrorState, Input, PageHeader, TableSkeleton, td, th } from '@/components/ui';
import type { AnalysisSummary, Paged } from '@/lib/api';
import { formatMs, timeAgo } from '@/lib/format';
import { useApi } from '@/lib/hooks';

export default function HistoryPage() {
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const t = setTimeout(() => {
      setQ(search.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);
  const query = `/analyses?page=${page}&pageSize=20${q ? `&q=${encodeURIComponent(q)}` : ''}`;
  const { data, loading, error, reload } = useApi<Paged<AnalysisSummary>>(query);

  return (
    <>
      <PageHeader title="History" description="Every query your team has profiled." />
      <div className="relative mb-4 max-w-md">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" />
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search SQL…" className="pl-9" aria-label="Search analyses" />
      </div>
      <Card>
        {loading && !data ? (
          <TableSkeleton rows={8} />
        ) : error ? (
          <ErrorState message={error.message} onRetry={() => void reload()} />
        ) : !data || data.data.length === 0 ? (
          <EmptyState
            icon={<History className="size-5" />}
            title={q ? 'No matching analyses' : 'No analyses yet'}
            description={q ? 'Try a different search.' : 'Profile your first query to see it here.'}
            action={!q ? <Link href="/analyze" className="text-sm font-medium text-accent hover:underline">Analyze a query →</Link> : undefined}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead className="border-b border-border">
                <tr>
                  <th className={th}>Query</th>
                  <th className={th}>Runtime</th>
                  <th className={th}>Findings</th>
                  <th className={th}>Best index</th>
                  <th className={`${th} text-right`}>When</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {data.data.map((a) => (
                  <tr key={a.id} className="hover:bg-surface-2/60">
                    <td className={`${td} max-w-md`}>
                      <Link href={`/analyses/${a.id}`} className="block truncate font-mono text-xs hover:text-accent" title={a.sql}>
                        {a.sql.replace(/\s+/g, ' ')}
                      </Link>
                    </td>
                    <td className={`${td} tabular-nums`}>{a.executionMs !== null ? formatMs(a.executionMs) : <span className="text-muted">plan only</span>}</td>
                    <td className={td}>{a.warningCount ? <Badge tone="warn">{a.warningCount}</Badge> : <Badge tone="ok">0</Badge>}</td>
                    <td className={`${td} tabular-nums`}>
                      {a.bestImprovementPct !== null ? <span className="font-medium text-ok">−{a.bestImprovementPct}%</span> : <span className="text-muted">—</span>}
                    </td>
                    <td className={`${td} text-right text-muted`}>{timeAgo(a.createdAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > 0 && (
          <div className="flex items-center justify-between border-t border-border px-5 py-3 text-sm text-muted">
            <span>
              Page {data.page} of {data.totalPages} · {data.total} analyses
            </span>
            <div className="flex gap-1">
              <Button size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)} aria-label="Previous page">
                <ChevronLeft className="size-4" />
              </Button>
              <Button size="sm" disabled={page >= data.totalPages} onClick={() => setPage((p) => p + 1)} aria-label="Next page">
                <ChevronRight className="size-4" />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </>
  );
}
