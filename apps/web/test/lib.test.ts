import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, UNAUTHORIZED_EVENT } from '@/lib/api';
import { formatBytes, formatMs, formatNumber, prettyBody, timeAgo } from '@/lib/format';

describe('format helpers', () => {
  it('formats durations across magnitudes', () => {
    expect(formatMs(0.0421)).toBe('0.042 ms');
    expect(formatMs(4.5)).toBe('4.50 ms');
    expect(formatMs(412.6)).toBe('413 ms');
    expect(formatMs(1288)).toBe('1.29 s');
    expect(formatMs(null)).toBe('—');
  });

  it('formats byte sizes', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(8192)).toBe('8.0 kB');
    expect(formatBytes(23_000_000)).toBe('22 MB');
    expect(formatBytes(undefined)).toBe('—');
  });

  it('formats relative time, numbers and JSON', () => {
    expect(timeAgo(new Date(Date.now() - 3 * 3_600_000).toISOString())).toBe('3h ago');
    expect(formatNumber(undefined)).toBe('—');
    expect(prettyBody('{"a":1}')).toBe('{\n  "a": 1\n}');
  });
});

describe('api client', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('posts JSON to the same-origin proxy', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('{"id":"anl_1"}', { status: 201 }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/analyses', { method: 'POST', json: { sql: 'SELECT 1' } })).resolves.toEqual({ id: 'anl_1' });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('/api/analyses');
    expect(init.body).toBe('{"sql":"SELECT 1"}');
  });

  it('surfaces validation and database errors as messages', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ error: { code: 'QUERY_ERROR', message: 'column "nope" does not exist' } }), { status: 422 })),
    );
    const err = (await api('/analyses').catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe('QUERY_ERROR');
    expect(err.message).toContain('nope');
  });

  it('announces expired sessions', async () => {
    const listener = vi.fn();
    const target = new EventTarget();
    target.addEventListener(UNAUTHORIZED_EVENT, listener);
    vi.stubGlobal('window', target);
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 401 })));
    await expect(api('/stats')).rejects.toMatchObject({ status: 401 });
    expect(listener).toHaveBeenCalledOnce();
  });
});
