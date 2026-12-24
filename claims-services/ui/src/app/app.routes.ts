import { Routes } from '@angular/router';

// Section 9: one route per screen. Lazy-loaded, so the dashboard comes up fast.
export const routes: Routes = [
  { path: '', title: 'Dashboard', loadComponent: () => import('./pages/dashboard').then((m) => m.Dashboard) },
  { path: 'claims', title: 'Claims', loadComponent: () => import('./pages/claims').then((m) => m.Claims) },
  {
    path: 'claims/:id',
    title: 'Claim',
    loadComponent: () => import('./pages/claim-detail').then((m) => m.ClaimDetailPage),
  },
  { path: 'files', title: 'Files', loadComponent: () => import('./pages/files').then((m) => m.Files) },
  {
    path: 'files/:id',
    title: 'File',
    loadComponent: () => import('./pages/file-detail').then((m) => m.FileDetailPage),
  },
  { path: 'queues', title: 'Queues', loadComponent: () => import('./pages/queues').then((m) => m.Queues) },
  { path: 'errors', title: 'Errors', loadComponent: () => import('./pages/errors').then((m) => m.Errors) },
  { path: 'submit', title: 'Submit claim', loadComponent: () => import('./pages/submit').then((m) => m.Submit) },
  { path: '**', redirectTo: '' },
];
