'use client';

import { Database, Plus, Trash2 } from 'lucide-react';
import Link from 'next/link';
import { useState, type FormEvent } from 'react';
import { toast } from 'sonner';
import { useAuth } from '@/components/auth';
import { Button, Card, Dialog, EmptyState, ErrorState, Field, Input, PageHeader, TableSkeleton, td, th } from '@/components/ui';
import { ApiError, api, type Connection } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { useApi } from '@/lib/hooks';

export default function ConnectionsPage() {
  const { can } = useAuth();
  const { data, loading, error, reload } = useApi<{ data: Connection[] }>('/connections');
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);

  const create = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setSaving(true);
    try {
      const res = await api<{ server: { version: string } }>('/connections', { method: 'POST', json: { name: f.get('name'), dsn: f.get('dsn') } });
      toast.success(`Connected: ${res.server.version}`);
      setOpen(false);
      await reload();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : 'Could not add database');
    } finally {
      setSaving(false);
    }
  };

  const test = async (c: Connection) => {
    setTesting(c.id);
    try {
      const res = await api<{ server: { database: string; version: string } }>(`/connections/${c.id}/test`, { method: 'POST', json: {} });
      toast.success(`${res.server.database}: ${res.server.version}`);
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : 'Connection failed');
    } finally {
      setTesting(null);
    }
  };

  const remove = async (c: Connection) => {
    if (!window.confirm(`Remove “${c.name}” and its analysis history?`)) return;
    try {
      await api(`/connections/${c.id}`, { method: 'DELETE' });
      toast.success('Database removed');
      await reload();
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : 'Delete failed');
    }
  };

  const addButton = can('ADMIN') ? (
    <Button variant="primary" onClick={() => setOpen(true)}>
      <Plus className="size-4" /> Add database
    </Button>
  ) : null;

  return (
    <>
      <PageHeader title="Databases" description="PostgreSQL databases QueryLens can profile. Connection strings are encrypted at rest and never shown again." action={addButton} />
      <Card>
        {loading && !data ? (
          <TableSkeleton rows={3} cols={3} />
        ) : error ? (
          <ErrorState message={error.message} onRetry={() => void reload()} />
        ) : !data || data.data.length === 0 ? (
          <EmptyState icon={<Database className="size-5" />} title="No databases yet" description="Add a staging or replica database to start profiling." action={addButton} />
        ) : (
          <table className="w-full">
            <thead className="border-b border-border">
              <tr>
                <th className={th}>Name</th>
                <th className={th}>Target</th>
                <th className={th}>Added</th>
                <th className={`${th} text-right`}>Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.data.map((c) => (
                <tr key={c.id}>
                  <td className={td}>
                    <Link href={`/connections/${c.id}`} className="font-medium hover:text-accent">
                      {c.name}
                    </Link>
                  </td>
                  <td className={`${td} font-mono text-xs text-muted`}>{c.displayTarget}</td>
                  <td className={`${td} text-muted`}>{formatDateTime(c.createdAt)}</td>
                  <td className={`${td} text-right`}>
                    <div className="flex justify-end gap-1">
                      <Link href={`/connections/${c.id}`} className="inline-flex h-8 items-center rounded-lg px-2.5 text-xs font-medium text-muted hover:bg-surface-2 hover:text-fg">
                        Schema
                      </Link>
                      <Button size="sm" variant="ghost" loading={testing === c.id} onClick={() => void test(c)}>
                        Test
                      </Button>
                      {can('ADMIN') && (
                        <Button size="sm" variant="ghost" aria-label={`Remove ${c.name}`} onClick={() => void remove(c)}>
                          <Trash2 className="size-3.5 text-err" />
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <p className="mt-4 text-xs leading-relaxed text-muted">
        What-if analysis builds candidate indexes inside a transaction that is always rolled back. Building an index briefly takes a lock that blocks writes to that table,
        so point QueryLens at a staging database or a copy of production rather than your primary.
      </p>

      <Dialog open={open} onClose={() => setOpen(false)} title="Add database">
        <form onSubmit={(e) => void create(e)} className="space-y-4">
          <Field label="Name">
            <Input name="name" required maxLength={100} placeholder="Staging" autoFocus />
          </Field>
          <Field label="Connection string" hint="The connection is tested before saving, then encrypted with Fernet (AES).">
            <Input name="dsn" type="password" required placeholder="postgresql://user:password@host:5432/dbname" className="font-mono" autoComplete="off" />
          </Field>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={saving}>
              Test &amp; save
            </Button>
          </div>
        </form>
      </Dialog>
    </>
  );
}
