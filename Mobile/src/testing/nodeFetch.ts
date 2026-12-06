/**
 * Test-only fetch for the live API contract test (src/__tests__/contract.live.test.ts).
 *
 * Under jest-expo the global `fetch` is Expo's lazy native polyfill and `expo/fetch` is mocked,
 * so neither can reach a real server. This sends requests with node:http and answers a WHATWG
 * Response whose body is a ReadableStream, so the app's SSE reader (`res.body.getReader()`) streams
 * exactly as with expo/fetch on a phone. Request bodies (JSON strings, FormData, Blob) are encoded
 * by the platform's own Request class, which also sets the multipart boundary header.
 *
 * Never imported by app code.
 */
import * as http from 'node:http';

type Init = {
  method?: string;
  headers?: Record<string, string>;
  body?: BodyInit | null;
  signal?: AbortSignal | null;
};

const NULL_BODY = new Set([101, 204, 205, 304]);

async function encodeBody(init: Init, headers: Record<string, string>): Promise<Buffer | undefined> {
  if (init.body == null) return undefined;
  if (typeof init.body === 'string') return Buffer.from(init.body, 'utf8');
  const req = new Request('http://localhost/', { method: 'POST', body: init.body });
  const ct = req.headers.get('content-type');
  if (ct && !Object.keys(headers).some((k) => k.toLowerCase() === 'content-type')) headers['content-type'] = ct;
  return Buffer.from(await req.arrayBuffer());
}

export async function nodeFetch(input: string | URL, init: Init = {}): Promise<Response> {
  const url = new URL(String(input));
  const headers: Record<string, string> = { ...(init.headers ?? {}) };
  const body = await encodeBody(init, headers);
  if (body) headers['content-length'] = String(body.length);

  return new Promise<Response>((resolve, reject) => {
    const req = http.request(
      {
        hostname: url.hostname,
        port: url.port || 80,
        path: `${url.pathname}${url.search}`,
        method: init.method ?? 'GET',
        headers,
      },
      (res) => {
        const status = res.statusCode ?? 0;
        const h = new Headers();
        for (const [k, v] of Object.entries(res.headers)) {
          if (v != null) h.set(k, Array.isArray(v) ? v.join(', ') : String(v));
        }
        if (NULL_BODY.has(status)) {
          res.resume();
          resolve(new Response(null, { status, headers: h }));
          return;
        }
        const stream = new ReadableStream<Uint8Array>({
          start(ctrl) {
            res.on('data', (chunk: Buffer) => ctrl.enqueue(new Uint8Array(chunk)));
            res.on('end', () => ctrl.close());
            res.on('error', (e) => ctrl.error(e));
          },
          cancel() {
            res.destroy();
          },
        });
        resolve(new Response(stream, { status, headers: h }));
      },
    );
    req.on('error', (e) => reject(new TypeError(`fetch failed: ${e.message}`)));
    if (init.signal) {
      if (init.signal.aborted) req.destroy(new Error('aborted'));
      init.signal.addEventListener('abort', () => {
        const err = new Error('The operation was aborted');
        err.name = 'AbortError';
        req.destroy(err);
        reject(err);
      });
    }
    if (body) req.write(body);
    req.end();
  });
}
