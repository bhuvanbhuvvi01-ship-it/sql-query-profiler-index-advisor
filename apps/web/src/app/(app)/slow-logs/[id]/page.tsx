'use client';

import { ArrowLeft, Play } from 'lucide-react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useState } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/components/auth';
import { Button, Card, CardHeader, ErrorState, Select, Skeleton, td, th } from '@/components/ui';
import { ApiError, api, type Analysis, type Connection, type SlowLog } from '@/lib/api';
import { formatMs, formatNumber, formatDateTime } from '@/lib/format';
import { useApi } from '@/lib/hooks';

export default function SlowLogPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { can } = useAuth();
  const { data, loading, error, reload } = useApi<SlowLog>(`/slow-logs/${id}`);
  const connections = useApi<{ data: Connection[] }>('/connections');
  const [connectionId, setConnectionId] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  if (loading && !data) return <Skeleton className="h-96 w-full" />;
  if (error || !data) return <Card><ErrorState message={error?.message ?? 'Log not found'} onRetry={() => void reload()} /></Card>;

  const conn = connectionId || connections.data?.data[0]?.id || '';
  const maxTotal = Math.max(1, ...data.queries.map((q) => q.totalMs));

  const analyze = async (queryId: string, sql: string) => {
    setBusy(queryId);
    try {
      const res = await api<Analysis>('/analyses', { method: 'POST', json: { connectionId: conn, sql } });
      router.push(`/analyses/${res.id}`);
    } catch (err) {
      // Extended-protocol statements contain $1 placeholders: let the user fill them in.
      if (err instanceof ApiError && /\$\d|parameter/i.test(err.message)) {
        router.push(`/analyze?sql=${encodeURIComponent(sql)}&connection=${conn}`);
        toast.info('Replace the $n placeholders with real values, then run it.');
      } else {
        toast.error(err instanceof ApiError ? err.message : 'Analysis failed');
      }
      setBusy(null);
    }
  };

  return (
    <>
      <Link href="/slow-logs" className="mb-4 inline-flex items-center gap-1 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" /> Slow-query logs
      </Link>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{data.name}</h1>
          <p className="mt-1 text-sm text-muted">
            {formatNumber(data.entryCount)} slow statements · {data.queryCount} patterns · {formatMs(data.totalMs)} total · uploaded {formatDateTime(data.createdAt)}
          </p>
        </div>
        {can('ANALYST') && connections.data && connections.data.data.length > 0 && (
          <label className="flex items-center gap-2 text-sm text-muted">
            Analyze against
            <Select value={conn} onChange={(e) => setConnectionId(e.target.value)}>
              {connections.data.data.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </label>
        )}
      </div>
      <Card>
        <CardHeader title="Query patterns" description="Literals are replaced with ? so identical queries group together. The slowest concrete example is kept for profiling." />
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-border">
              <tr>
                <th className={th}>Pattern</th>
                <th className={th}>Calls</th>
                <th className={th}>Mean</th>
                <th className={th}>p95</th>
                <th className={th}>Max</th>
                <th className={th}>Total</th>
                {can('ANALYST') && <th className={`${th} text-right`}>Profile</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.queries.map((q) => (
                <tr key={q.id}>
                  <td className={`${td} max-w-md`}>
                    <p className="line-clamp-2 font-mono text-xs" title={q.normalizedSql}>
                      {q.normalizedSql}
                    </p>
                    <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-surface-2">
                      <div className="h-full rounded-full bg-err/80" style={{ width: `${(q.totalMs / maxTotal) * 100}%` }} />
                    </div>
                  </td>
                  <td className={`${td} tabular-nums`}>{q.calls}</td>
                  <td className={`${td} tabular-nums`}>{formatMs(q.meanMs)}</td>
                  <td className={`${td} tabular-nums`}>{formatMs(q.p95Ms)}</td>
                  <td className={`${td} tabular-nums`}>{formatMs(q.maxMs)}</td>
                  <td className={`${td} font-medium tabular-nums`}>{formatMs(q.totalMs)}</td>
                  {can('ANALYST') && (
                    <td className={`${td} text-right`}>
                      <Button size="sm" loading={busy === q.id} disabled={!conn} onClick={() => void analyze(q.id, q.exampleSql)}>
                        <Play className="size-3.5" /> Analyze
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  );
}
