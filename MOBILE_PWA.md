# Mobile account / PWA pilot — 2026-11-30

Status: prepared on a branch; production and paid service configuration unchanged.
Base: main b61919f (PR #63).

## Implemented
- Install manifest with stable `/account` id, start URL, standalone display, existing brand monogram icons (192/512), theme color and Apple touch icon.
- Optional install button when supported, plus manual Safari/Android instructions. Installation does not change account permissions or MFA.
- Network status notice, generic offline page and return link. No background submissions, push, search or notification permissions.
- Worker scope `/account`; only generic offline HTML and its CSS are precached without credentials. Account HTML, API responses, profile photos, chats, findings and PDF never enter Cache Storage. HTTP error responses are retained, not masked by an offline screen. Static assets remain network-loaded; this is not offline account access.
- Mobile input text at least 16px to reduce keyboard zoom; safe-area padding in standalone/mobile layout.
- Existing same-origin session, CSRF protection, MFA, chat and download controllers reused. No new login token or session storage.

## Audit and evidence
- Browser preview at 375×812 and 768×1024: login/register, password control, install help and generic offline page inspected. Phone width 375, scroll width 375. No real registration, SMS or email sent.
- Current environment has no authenticated test-account browser session. Therefore authenticated mobile chat, completed MFA, report download and profile save have **not** been repeated end-to-end in browser for this change. Existing automated tests cover these controllers and server security; this is not a physical-device pass.
- Local preview uses a deliberately isolated router and no production DB. A setup warning in that preview is due to HTTP preview origin (production requires HTTPS), not an application login defect.
- Offline navigation behavior, non-interception of private requests, and absence of private writes are covered by worker tests. Actual device installation and airplane-mode lifecycle remain acceptance checks.
- Resources: MDN installability https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Making_PWAs_installable and offline operation https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Offline_and_background_operation

## Automated results
- Full Python suite with disposable native PostgreSQL: **688 passed**, no skipped tests (23.54 s).
- JavaScript interface suite: **58 passed**, 0 failed/skipped.
- First full run: 687 passed / 1 failed because local PostgreSQL returned the same instant with +01:00 while the test compared it to +00:00. Repeated with PGOPTIONS='-c timezone=UTC', matching CI expectations: all 688 passed. No unrelated production code was changed for this environment issue.
- Production credentials, users and paid flags were not used or changed.

## Required before publication / acceptance
1. Deploy branch to an HTTPS test environment; verify manifest, worker MIME type, Service-Worker-Allowed and CSP through the Timeweb proxy. Do not merge/deploy just for a real-user install test.
2. On actual iPhone Safari and Android Chrome: install from browser, launch standalone, sign in and complete enabled email/TOTP MFA (including switching to mail/authenticator and back). Do not store codes in logs.
3. Test existing account: chat input and keyboard; start one agreed test check; report status; manual single PDF download and open/share; navigate back without repeat downloads.
4. Profile: open/close dialog, keyboard visibility, name/theme save and reload; photo upload; logout then another account, confirming no previous data shown.
5. Airplane mode: generic offline page after an online visit; no private content offline; reconnect must not submit searches or replay writes. Test expired session and app/browser restart.
6. Verify existing paid flags remain off (SMS live sends, HIBP subscription, scheduled monitoring, OpenAI and payments). This branch does not edit any flags.

## Rollback / updating
The worker does not call skipWaiting or clients.claim: a newly installed worker takes control on a later navigation and updates wait for old clients to close. Offline cache is versioned. A functional rollback should retain a no-op worker at the same URL long enough to retire existing registrations; reverting only the HTML does not unregister an installed worker. No sensitive data needs cache migration because none is cached.
