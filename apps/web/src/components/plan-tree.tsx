'use client';

import clsx from 'clsx';
import { AlertTriangle, ChevronDown, ChevronRight } from 'lucide-react';
import { useState } from 'react';
import type { Finding, PlanNode } from '@/lib/api';
import { formatMs, formatNumber } from '@/lib/format';

/** Heat colour from a node's share of total runtime (or cost). */
function heat(share: number): string {
  if (share >= 0.4) return 'var(--err)';
  if (share >= 0.15) return 'var(--warn)';
  return 'var(--ok)';
}

function misestimate(n: PlanNode): number | null {
  if (n.actualRows === null || !n.planRows) return null;
  const est = Math.max(n.planRows, 1);
  const act = Math.max(n.actualRows, 1);
  return Math.max(est / act, act / est);
}

function Detail({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] uppercase tracking-wide text-muted">{label}</dt>
      <dd className="truncate font-mono text-xs" title={typeof value === 'string' ? value : undefined}>
        {value}
      </dd>
    </div>
  );
}

function Node({
  node,
  depth,
  analyzed,
  findings,
  selected,
  onSelect,
}: {
  node: PlanNode;
  depth: number;
  analyzed: boolean;
  findings: Map<number, Finding[]>;
  selected: number | null;
  onSelect: (id: number) => void;
}) {
  const [open, setOpen] = useState(true);
  const issues = findings.get(node.id) ?? [];
  const ratio = misestimate(node);
  const isSelected = selected === node.id;
  const target = node.relation ? `${node.relation}${node.alias && node.alias !== node.relation ? ` ${node.alias}` : ''}` : null;

  return (
    <li>
      <div
        id={`plan-node-${node.id}`}
        className={clsx(
          'group relative rounded-lg border bg-surface transition-colors',
          isSelected ? 'border-accent ring-2 ring-accent/20' : 'border-border hover:border-muted/60',
        )}
      >
        <div className="absolute inset-y-0 left-0 w-1 rounded-l-lg" style={{ background: heat(node.share) }} aria-hidden />
        <button
          type="button"
          onClick={() => onSelect(node.id)}
          className="flex w-full items-start gap-2 py-2.5 pl-4 pr-3 text-left"
          aria-expanded={node.children.length ? open : undefined}
        >
          {node.children.length > 0 ? (
            <span
              role="button"
              tabIndex={0}
              aria-label={open ? 'Collapse' : 'Expand'}
              onClick={(e) => {
                e.stopPropagation();
                setOpen((o) => !o);
              }}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  e.stopPropagation();
                  setOpen((o) => !o);
                }
              }}
              className="mt-0.5 rounded text-muted hover:text-fg"
            >
              {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
            </span>
          ) : (
            <span className="w-4" />
          )}
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-semibold">{node.nodeType}</span>
              {node.joinType && <span className="text-xs text-muted">{node.joinType}</span>}
              {target && <span className="font-mono text-xs text-accent">{target}</span>}
              {node.indexName && <span className="font-mono text-xs text-ok">using {node.indexName}</span>}
              {issues.length > 0 && (
                <span className="inline-flex items-center gap-1 rounded-md bg-err/10 px-1.5 py-0.5 text-xs font-medium text-err">
                  <AlertTriangle className="size-3" /> {issues.length}
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
              {analyzed ? (
                <>
                  <span>
                    <span className="font-medium tabular-nums text-fg">{formatMs(node.selfTimeMs)}</span> self
                  </span>
                  <span className="tabular-nums">{Math.round(node.share * 100)}% of runtime</span>
                  <span className="tabular-nums">
                    {formatNumber(node.actualRows)} rows
                    {ratio !== null && ratio >= 10 && <span className="ml-1 text-warn">(est. {formatNumber(node.planRows)})</span>}
                  </span>
                  {node.loops !== null && node.loops > 1 && <span className="tabular-nums">× {formatNumber(node.loops)} loops</span>}
                </>
              ) : (
                <>
                  <span className="tabular-nums">cost {node.totalCost.toLocaleString()}</span>
                  <span className="tabular-nums">{Math.round(node.share * 100)}% of cost</span>
                  <span className="tabular-nums">~{formatNumber(node.planRows)} rows</span>
                </>
              )}
            </div>
          </div>
          <div className="hidden w-28 shrink-0 pt-1.5 sm:block" aria-hidden>
            <div className="h-1.5 overflow-hidden rounded-full bg-surface-2">
              <div className="h-full rounded-full" style={{ width: `${Math.max(2, node.share * 100)}%`, background: heat(node.share) }} />
            </div>
          </div>
        </button>
        {isSelected && (
          <dl className="grid grid-cols-2 gap-3 border-t border-border px-4 py-3 sm:grid-cols-3">
            {node.filter && <Detail label="Filter" value={node.filter} />}
            {node.indexCond && <Detail label="Index cond" value={node.indexCond} />}
            {node.joinCond && <Detail label="Join cond" value={node.joinCond} />}
            {node.rowsRemovedByFilter ? <Detail label="Rows removed" value={formatNumber(node.rowsRemovedByFilter)} /> : null}
            {node.sortKey && <Detail label="Sort key" value={node.sortKey.join(', ')} />}
            {node.sortMethod && <Detail label="Sort" value={`${node.sortMethod} (${node.sortSpaceType}, ${formatNumber(node.sortSpaceKb)} kB)`} />}
            {node.hashBatches ? <Detail label="Hash batches" value={node.hashBatches} /> : null}
            <Detail label="Cost" value={`${node.startupCost.toLocaleString()} … ${node.totalCost.toLocaleString()}`} />
            <Detail label="Estimated rows" value={formatNumber(node.planRows)} />
            {analyzed && <Detail label="Total time" value={formatMs(node.totalTimeMs)} />}
            {node.sharedHitBlocks !== null && (
              <Detail label="Buffers hit / read" value={`${formatNumber(node.sharedHitBlocks)} / ${formatNumber(node.sharedReadBlocks)}`} />
            )}
          </dl>
        )}
      </div>
      {open && node.children.length > 0 && (
        <ul className="ml-4 mt-2 space-y-2 border-l border-dashed border-border pl-4">
          {node.children.map((c) => (
            <Node key={c.id} node={c} depth={depth + 1} analyzed={analyzed} findings={findings} selected={selected} onSelect={onSelect} />
          ))}
        </ul>
      )}
    </li>
  );
}

/** Collapsible execution-plan tree, heat-mapped by each node's share of runtime. */
export function PlanTree({
  plan,
  analyzed,
  findings,
  selected,
  onSelect,
}: {
  plan: PlanNode;
  analyzed: boolean;
  findings: Finding[];
  selected: number | null;
  onSelect: (id: number) => void;
}) {
  const byNode = new Map<number, Finding[]>();
  for (const f of findings) byNode.set(f.nodeId, [...(byNode.get(f.nodeId) ?? []), f]);
  return (
    <ul className="space-y-2" aria-label="Execution plan">
      <Node node={plan} depth={0} analyzed={analyzed} findings={byNode} selected={selected} onSelect={onSelect} />
    </ul>
  );
}
