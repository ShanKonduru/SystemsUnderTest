import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { EnvironmentProviders, Provider, provideZonelessChangeDetection } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { POLL_INTERVAL_MS } from '../core/polling';

/** Fake HTTP, a router and (by default) a poll interval so long that only the first poll runs. */
export function testProviders(pollMs = 3_600_000): (Provider | EnvironmentProviders)[] {
  return [
    provideZonelessChangeDetection(),
    provideHttpClient(),
    provideHttpClientTesting(),
    provideRouter([]),
    { provide: POLL_INTERVAL_MS, useValue: pollMs },
  ];
}

export function http(): HttpTestingController {
  return TestBed.inject(HttpTestingController);
}

/** Answers the one pending request to `url` (path only; query parameters are ignored). */
export function answer(url: string, body: object | null): void {
  http().expectOne((r) => r.url === url).flush(body);
}

export function answerError(url: string, status: number, detail = 'boom'): void {
  http()
    .expectOne((r) => r.url === url)
    .flush({ detail }, { status, statusText: 'Error' });
}

/** Renders, then lets timers due now run (the first poll is timer(0), a macrotask). */
export async function settle<T>(fixture: ComponentFixture<T>): Promise<void> {
  fixture.detectChanges();
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r, 0));
  fixture.detectChanges();
  await fixture.whenStable();
}

/** Text of the element with this data-testid (trimmed), or null. */
export function byTestId<T>(fixture: ComponentFixture<T>, id: string): HTMLElement | null {
  return (fixture.nativeElement as HTMLElement).querySelector(`[data-testid="${id}"]`);
}

export function text<T>(fixture: ComponentFixture<T>, id: string): string | null {
  return byTestId(fixture, id)?.textContent?.replace(/\s+/g, ' ').trim() ?? null;
}
