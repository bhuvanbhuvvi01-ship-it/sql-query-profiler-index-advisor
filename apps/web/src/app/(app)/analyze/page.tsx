'use client';

import { Database, Play } from 'lucide-react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Suspense, useState, type KeyboardEvent } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/components/auth';
import { Button, Card, CardHeader, EmptyState, Field, PageHeader, Select, Skeleton } from '@/components/ui';
import { ApiError, api, type Analysis, type Connection } from '@/lib/api';
import { useApi } from '@/lib/hooks';

const EXAMPLES = [
  { label: 'Customer order history', sql: 'SELECT *\nFROM orders\nWHERE customer_id = 4211\nORDER BY created_at DESC\nLIMIT 20' },
  { label: 'Line items for an order', sql: 'SELECT *\nFROM order_items\nWHERE order_id = 120044' },
  {
    label: 'Revenue by category (30 days)',
    sql: "SELECT p.category, sum(oi.quantity * oi.unit_cents) AS revenue\nFROM order_items oi\nJOIN products p ON p.id = oi.product_id\nJOIN orders o ON o.id = oi.order_id\nWHERE o.status = 'delivered'\n  AND o.created_at >= now() - interval '30 days'\nGROUP BY p.category\nORDER BY revenue DESC",
  },
  { label: 'Enterprise customers in India', sql: "SELECT id, email\nFROM customers\nWHERE country = 'IN' AND tier = 'enterprise'" },
];

function Analyzer() {
  const router = useRouter();
  const params = useSearchParams();
  const { can } = useAuth();
  const connections = useApi<{ data: Connection[] }>('/connections');
  const [sql, setSql] = useState(params.get('sql') ?? EXAMPLES[0]!.sql);
  const [connectionId, setConnectionId] = useState(params.get('connection') ?? '');
  const [analyze, setAnalyze] = useState(true);
  const [advise, setAdvise] = useState(true);
  const [running, setRunning] = useState(false);

  const list = connections.data?.data ?? [];
  const selected = connectionId || list[0]?.id || '';

  const run = async () => {
    if (!selected || !sql.trim()) return;
    setRunning(true);
    try {
      const res = await api<Analysis>('/analyses', { method: 'POST', json: { connectionId: selected, sql, analyze, advise } });
      router.push(`/analyses/${res.id}`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : 'Analysis failed');
      setRunning(false);
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      void run();
    }
  };

  if (!can('ANALYST')) {
    return (
      <Card>
        <EmptyState icon={<Play className="size-5" />} title="Analysts only" description="Running analyses executes queries against a database, so it needs the analyst role." />
      </Card>
    );
  }

  return (
    <>
      <PageHeader
        title="Analyze a query"
        description="Runs EXPLAIN (ANALYZE, BUFFERS) in a read-only transaction that is always rolled back, then tests candidate indexes with what-if analysis."
      />
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="SQL" description="One SELECT statement · ⌘/Ctrl + Enter to run" />
          <div className="space-y-4 p-5">
            <textarea
              value={sql}
              onChange={(e) => setSql(e.target.value)}
              onKeyDown={onKey}
              spellCheck={false}
              aria-label="SQL query"
              rows={14}
              className="w-full resize-y rounded-lg border border-border bg-surface-2 p-4 font-mono text-sm leading-relaxed focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={analyze} onChange={(e) => setAnalyze(e.target.checked)} className="size-4 accent-[var(--accent)]" />
                Execute (EXPLAIN ANALYZE)
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={advise} onChange={(e) => setAdvise(e.target.checked)} className="size-4 accent-[var(--accent)]" />
                What-if index advice
              </label>
              <Button variant="primary" className="ml-auto" loading={running} disabled={!selected || !sql.trim()} onClick={() => void run()}>
                <Play className="size-4" /> {running ? 'Profiling…' : 'Analyze'}
              </Button>
            </div>
          </div>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader title="Database" />
            <div className="p-5">
              {connections.loading && !connections.data ? (
                <Skeleton className="h-9 w-full" />
              ) : list.length === 0 ? (
                <EmptyState
                  icon={<Database className="size-5" />}
                  title="No databases"
                  description="An admin needs to add a PostgreSQL connection first."
                  action={<Link href="/connections" className="text-sm font-medium text-accent hover:underline">Databases →</Link>}
                />
              ) : (
                <Field label="Run against">
                  <Select className="w-full" value={selected} onChange={(e) => setConnectionId(e.target.value)}>
                    {list.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.name} ({c.displayTarget})
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </div>
          </Card>
          <Card>
            <CardHeader title="Examples" description="For the demo shop database" />
            <ul className="divide-y divide-border">
              {EXAMPLES.map((ex) => (
                <li key={ex.label}>
                  <button className="w-full px-5 py-3 text-left text-sm hover:bg-surface-2/60" onClick={() => setSql(ex.sql)}>
                    {ex.label}
                  </button>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}

export default function AnalyzePage() {
  return (
    <Suspense fallback={<Skeleton className="h-96 w-full" />}>
      <Analyzer />
    </Suspense>
  );
}
