# Product demonstration and saved actions

`/demo` is a public static example using fictional findings. It contains no form, JavaScript, real identifiers, provider requests, or payment flow. `/account` and the Tilda homepage link to it. Styles are served from the same origin under the existing strict CSP.

In **Мои отчёты → Находки и действия**, each recommended step can be marked complete or undone. Completion is a user declaration, independent of ownership decisions and source evidence. Counts are unchanged. Actions are scoped to the original finding and report: another report does not inherit completion. Changing advice hides obsolete action IDs. “Не моё” hides personal actions.

Only stable hashes of fixed application advice are stored in `completed_actions`, inside the existing encrypted report snapshot. The owner join, report expiry, CSRF/origin checks, optimistic revision and row lock apply to both ownership and action changes. No new table or paid integration is required. Actions expire/delete with the saved report (30 days). They are shown in the LK; original PDFs and emails are unchanged. The card PDF retains ownership marks, not the action checklist.

## Validation

- Disposable PostgreSQL: private persistence, undo, encryption, owner isolation, expiry, CSRF/origin, stale revision, invalid action/value; source counts and evidence remain unchanged.
- Static demonstration: public route, no scripts/forms/inline styles, self-hosted CSS under CSP.
- Browser fixture: mark, reload, reopen, persistence; 375px mobile and 768px tablet layout.
- No SMS, paid HIBP, OpenAI, automatic monitoring, billing or external search is enabled by this change.
