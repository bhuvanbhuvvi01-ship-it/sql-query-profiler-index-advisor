'use client';

import { FileClock, Upload } from 'lucide-react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState, type ChangeEvent, type FormEvent } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/components/auth';
import { Button, Card, Dialog, EmptyState, ErrorState, Field, Input, PageHeader, TableSkeleton, td, th } from '@/components/ui';
import { ApiError, api, type SlowLog, type SlowLogSummary } from '@/lib/api';
import { formatMs, formatNumber, timeAgo } from '@/lib/format';
import { useApi } from '@/lib/hooks';

export default function SlowLogsPage() {
  const { can } = useAuth();
  const router = useRouter();
  const { data, loading, error, reload } = useApi<{ data: SlowLogSummary[] }>('/slow-logs');
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [content, setContent] = useState('');
  const [saving, setSaving] = useState(false);

  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      toast.error('Log files are limited to 10 MB');
      return;
    }
    setContent(await file.text());
    if (!name) setName(file.name);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      const res = await api<SlowLog>('/slow-logs', { method: 'POST', json: { name, content } });
      toast.success(`Parsed ${res.entryCount} slow statements into ${res.queryCount} patterns`);
      router.push(`/slow-logs/${res.id}`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : 'Upload failed');
      setSaving(false);
    }
  };

  const uploadButton = can('ANALYST') ? (
    <Button variant="primary" onClick={() => setOpen(true)}>
      <Upload className="size-4" /> Upload log
    </Button>
  ) : null;

  return (
    <>
      <PageHeader
        title="Slow-query logs"
        description="Paste PostgreSQL output from log_min_duration_statement. Statements are grouped by pattern and ranked by total time."
        action={uploadButton}
      />
      <Card>
        {loading && !data ? (
          <TableSkeleton rows={5} cols={4} />
        ) : error ? (
          <ErrorState message={error.message} onRetry={() => void reload()} />
        ) : !data || data.data.length === 0 ? (
          <EmptyState
            icon={<FileClock className="size-5" />}
            title="No logs uploaded"
            description="Set log_min_duration_statement = 200 in postgresql.conf, then upload the server log here."
            action={uploadButton}
          />
        ) : (
          <table className="w-full">
            <thead className="border-b border-border">
              <tr>
                <th className={th}>Log</th>
                <th className={th}>Statements</th>
                <th className={th}>Patterns</th>
                <th className={th}>Total time</th>
                <th className={`${th} text-right`}>Uploaded</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.data.map((l) => (
                <tr key={l.id} className="hover:bg-surface-2/60">
                  <td className={td}>
                    <Link href={`/slow-logs/${l.id}`} className="font-medium hover:text-accent">
                      {l.name}
                    </Link>
                  </td>
                  <td className={`${td} tabular-nums`}>{formatNumber(l.entryCount)}</td>
                  <td className={`${td} tabular-nums`}>{formatNumber(l.queryCount)}</td>
                  <td className={`${td} tabular-nums`}>{formatMs(l.totalMs)}</td>
                  <td className={`${td} text-right text-muted`}>{timeAgo(l.createdAt)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <Dialog open={open} onClose={() => setOpen(false)} title="Upload slow-query log">
        <form onSubmit={(e) => void submit(e)} className="space-y-4">
          <Field label="Name">
            <Input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="prod-db-01 · Monday peak" autoFocus />
          </Field>
          <Field label="Log file" hint="Or paste the contents below.">
            <input type="file" accept=".log,.txt,text/plain" onChange={(e) => void onFile(e)} className="block w-full text-sm text-muted file:mr-3 file:rounded-md file:border-0 file:bg-surface-2 file:px-3 file:py-1.5 file:text-sm file:text-fg" />
          </Field>
          <textarea
            required
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={8}
            spellCheck={false}
            aria-label="Log contents"
            placeholder="2026-12-01 09:14:02 UTC [4121] LOG:  duration: 412.553 ms  statement: SELECT …"
            className="w-full rounded-lg border border-border bg-surface-2 p-3 font-mono text-xs focus:border-accent focus:outline-none"
          />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving} disabled={!content.trim()}>
              Parse log
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}
