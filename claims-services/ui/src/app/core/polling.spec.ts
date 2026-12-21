import { HttpErrorResponse } from '@angular/common/http';
import { ApplicationRef, Injector, runInInjectionContext, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Observable, Subject, of, throwError } from 'rxjs';

import { testProviders } from '../testing/setup';
import { Live, describeError, livePoll, poll } from './polling';

function sleep(ms: number): Promise<void> {
  return new Promise((r) => setTimeout(r, ms));
}

describe('livePoll', () => {
  let injector: Injector;

  beforeEach(() => {
    TestBed.configureTestingModule({ providers: testProviders(20) });
    injector = TestBed.inject(Injector);
  });

  async function flush(): Promise<void> {
    TestBed.inject(ApplicationRef).tick(); // toObservable emits from an effect
    await sleep(0);
  }

  it('fetches at once and then every interval', async () => {
    let calls = 0;
    const live = runInInjectionContext(injector, () => poll(() => of(++calls)));
    expect(live.loading()).toBeTrue();
    await flush();
    expect(live.value()).toBe(1);
    expect(live.loading()).toBeFalse();
    await sleep(70);
    expect(calls).toBeGreaterThanOrEqual(3);
    expect(live.previous()).toBe(live.value()! - 1);
  });

  it('keeps the last good value when a poll fails, and clears the error after', async () => {
    const answers: Observable<number>[] = [
      of(1),
      throwError(() => new HttpErrorResponse({ status: 503, error: { detail: 'database not found' } })),
      of(2),
    ];
    let i = 0;
    const live = runInInjectionContext(injector, () => poll(() => answers[Math.min(i++, 2)]));
    await flush();
    expect(live.value()).toBe(1);
    await sleep(30);
    expect([live.value(), live.error(), live.status()]).toEqual([1, '503: database not found', 503]);
    await sleep(30);
    expect([live.value(), live.error(), live.status()]).toEqual([2, null, null]);
  });

  it('restarts with fresh state when the parameters change', async () => {
    const params = signal('a');
    const seen: string[] = [];
    const live: Live<string> = runInInjectionContext(injector, () =>
      livePoll(params, (p) => {
        seen.push(p);
        return of(p.toUpperCase());
      }),
    );
    await flush();
    expect(live.value()).toBe('A');
    params.set('b');
    await flush();
    expect(live.value()).toBe('B');
    expect(live.previous()).toBeUndefined();
    expect(seen.slice(0, 2)).toEqual(['a', 'b']);
  });

  it('drops a slow request when the next tick comes (no pile-up)', async () => {
    const pending: Subject<number>[] = [];
    runInInjectionContext(injector, () =>
      poll(() => {
        const s = new Subject<number>();
        pending.push(s);
        return s;
      }),
    );
    await flush();
    await sleep(70);
    expect(pending.length).toBeGreaterThan(2);
    expect(pending.slice(0, -1).every((s) => !s.observed)).withContext('older requests unsubscribed').toBeTrue();
  });

  it('stops polling when the injector is destroyed', async () => {
    let calls = 0;
    runInInjectionContext(injector, () => poll(() => of(++calls)));
    await flush();
    TestBed.resetTestingModule(); // destroys the environment injector and its DestroyRef
    const before = calls;
    await sleep(60);
    expect(calls).toBe(before);
  });
});

describe('describeError', () => {
  it('explains unreachable APIs, API details and plain errors', () => {
    expect(describeError(new HttpErrorResponse({ status: 0 }))).toBe('The monitoring API is not reachable');
    expect(describeError(new HttpErrorResponse({ status: 404, error: { detail: 'claim X not found' } }))).toBe(
      '404: claim X not found',
    );
    expect(describeError(new HttpErrorResponse({ status: 500, statusText: 'Server Error' }))).toBe(
      '500: Server Error',
    );
    expect(describeError(new Error('bad'))).toBe('bad');
    expect(describeError('text')).toBe('text');
  });
});
