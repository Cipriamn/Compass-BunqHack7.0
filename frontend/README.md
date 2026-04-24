# Trip Planner — Frontend

React 18 + Vite + TypeScript + Tailwind + React Query + Zustand.

## Local dev

```bash
cd frontend
npm install
npm run dev
```

Vite serves on :5173 and proxies `/api` to `http://localhost:8000`.

## Environment

Override `VITE_API_BASE` if you need to hit a backend at a different
origin (useful when deploying the static bundle to a CDN):

```bash
VITE_API_BASE=https://api.example.com npm run build
```

## Layout

* `src/main.tsx` – bootstrap + QueryClient provider.
* `src/App.tsx` – hash-based router (Home ↔ Trip).
* `src/components/` – Layout, TravelDetectionBanner, TripCreation,
  ChecklistPanel, TripAgentChat, BudgetBucketCard, BucketEditor,
  TransactionList, PlannedExpenses, UploadDropzone, TripDashboard.
* `src/pages/` – HomePage, TripPage.
* `src/api/` – typed fetch wrappers (`trips`, `agent`, `uploads`).
* `src/store/useTripStore.ts` – Zustand store.
* `src/types/` – TS types that mirror backend schemas.
