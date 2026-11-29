# Homepage and account overview

The account now opens on «Обзор» for a fresh /account visit. Existing #section-chat/reports/etc. links still select their requested tab. A mobile horizontal tab strip replaces the large navigation grid; keyboard navigation is retained.

The overview uses the existing first page of account history, with no additional provider queries. It displays the most recent valid job's saved summary, real report availability and links to findings/history. PDF buttons reuse the guarded downloader. Loading, failed-history and empty-account states stay distinct. Choosing a search mode only opens its preparation interface, without submitting an order. On sign-out the overview's private text is cleared.

`workspace.css` applies the same dark surfaces and cool-blue actions to overview, sign-in and the existing account tools. `landing-presentation.js` progressively adds a semantic hero, an explicitly fictional result preview, benefits and a compact footer. It preserves the Tilda form, handoff logic, account icon handler and existing links. Without the enhancement, the existing Tilda content remains available.

## Tilda publication

The authoritative source for homepage presentation is `account_ui/landing.css` and `account_ui/landing-presentation.js`. Copy these into the homepage HEAD as inline style/script, preserving the existing handoff script and account-icon handler. Inline publication avoids a new Render dependency for the site's appearance. Initialize at document `interactive` or DOMContentLoaded, idempotently. Remove obsolete homepage-only viewport fixes when replacing them; their original Zero Block is retained as the fallback.

Only the homepage is changed. Other Tilda pages keep their existing content. No plans, SMS, HIBP, monitoring, payment or infrastructure settings are enabled by this release.
