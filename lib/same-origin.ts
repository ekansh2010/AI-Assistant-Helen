import { NextResponse } from 'next/server';

/**
 * Blocks cross-site requests to local-only API routes (e.g. a malicious web page
 * POSTing to http://localhost:3000/api/config). Same-origin browser requests and
 * non-browser clients without an Origin header are allowed.
 */
export function rejectCrossOrigin(request: Request): NextResponse | null {
  const origin = request.headers.get('origin');
  if (!origin) return null;

  const host = request.headers.get('host');
  try {
    if (host && new URL(origin).host === host) return null;
  } catch {
    // malformed Origin header -> reject below
  }
  return NextResponse.json({ error: 'Cross-origin request blocked' }, { status: 403 });
}
