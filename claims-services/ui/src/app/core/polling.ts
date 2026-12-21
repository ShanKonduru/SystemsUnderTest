import { HttpErrorResponse } from '@angular/common/http';
import { DestroyRef, InjectionToken, Signal, inject, signal } from '@angular/core';
import { takeUntilDestroyed, toObservable } from '@angular/core/rxjs-interop';
import { Observable, catchError, map, of, switchMap, timer } from 'rxjs';

/** How often live views refresh (section 8: the UI polls every 2 s). */
export const POLL_INTERVAL_MS = new InjectionToken<number>('POLL_INTERVAL_MS', {
  providedIn: 'root',
  factory: () => 2000,
});

export interface Live<T> {
  /** The last good value; kept while a later poll fails, so the screen does not blank out. */
  value: Signal<T | undefined>;
  /** The good value before `value` (to see what changed between polls). */
  previous: Signal<T | undefined>;
  /** Why the last poll failed, or null. */
  error: Signal<string | null>;
  /** HTTP status of the last failure (0 = API unreachable), or null. */
  status: Signal<number | null>;
  /** True until the first answer (good or bad) arrives for the current parameters. */
  loading: Signal<boolean>;
}

/**
 * Polls `fetch(params())` now and every POLL_INTERVAL_MS, restarting at once when `params`
 * changes. Must be called in an injection context (a component field initializer); polling
 * stops when the component is destroyed. Slow answers never pile up: switchMap drops a
 * request that is still running when the next tick comes.
 */
export function livePoll<P, T>(params: Signal<P>, fetch: (p: P) => Observable<T>): Live<T> {
  const interval = inject(POLL_INTERVAL_MS);
  const destroyRef = inject(DestroyRef);
  const value = signal<T | undefined>(undefined);
  const previous = signal<T | undefined>(undefined);
  const error = signal<string | null>(null);
  const status = signal<number | null>(null);
  const loading = signal(true);

  toObservable(params)
    .pipe(
      switchMap((p) => {
        loading.set(true);
        value.set(undefined);
        previous.set(undefined);
        return timer(0, interval).pipe(
          switchMap(() =>
            fetch(p).pipe(
              map((v) => ({ ok: true as const, v })),
              catchError((e: unknown) => of({ ok: false as const, e })),
            ),
          ),
        );
      }),
      takeUntilDestroyed(destroyRef),
    )
    .subscribe((r) => {
      loading.set(false);
      if (r.ok) {
        previous.set(value());
        value.set(r.v);
        error.set(null);
        status.set(null);
      } else {
        error.set(describeError(r.e));
        status.set(r.e instanceof HttpErrorResponse ? r.e.status : null);
      }
    });

  return { value, previous, error, status, loading };
}

/** livePoll without parameters. */
export function poll<T>(fetch: () => Observable<T>): Live<T> {
  return livePoll(signal(null), () => fetch());
}

export function describeError(e: unknown): string {
  if (e instanceof HttpErrorResponse) {
    if (e.status === 0) return 'The monitoring API is not reachable';
    const detail = (e.error as { detail?: unknown } | null)?.detail;
    if (typeof detail === 'string') return `${e.status}: ${detail}`;
    return `${e.status}: ${e.statusText || 'request failed'}`;
  }
  return e instanceof Error ? e.message : String(e);
}
