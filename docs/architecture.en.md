# Architecture and data flow

[简体中文](architecture.md) · [Deployment and data management](deployment.en.md) · [English quickstart](quickstart.en.md)

The application consists of public pages, a private workspace and read-only handoff cards. The server scopes private-item operations to the authenticated account. The web application does not send documents to a third-party document service; original files reside on the operator's disk or in a private object bucket.

| Data | Self-hosted | Edge |
| --- | --- | --- |
| Accounts, sessions, items, deadlines and records | SQLite | D1 |
| Original documents | Attachment subdirectory within the data directory | Private R2 bucket |
| Pages and static assets | Same-origin static directory | Bundled into the Worker module |
| Email | Optional SMTP ownership verification and recovery for verified addresses | Does not send mail |
| Backups | Stopped-service SQLite snapshot, registered originals and verified recovery | Database recovery and object backups configured separately |

## Language, regional format and output contract

Versioned `locales/*.json` files supply language resources. The Chinese pages and generated English pages share the same message keys; `scripts/build-locales.py --check` verifies entries, placeholders and generated assets. Public pages prefer a valid single `lang` parameter, then the site's `foliorill_locale` preference, then the browser's `Accept-Language`, falling back to `zh-CN`. Private pages use the site preference or browser language. The language and independent regional format (`foliorill_region`) are site-scoped browser cookies, not synchronized account data. Supported interface languages are `zh-CN` and `en`; supported regional formats are `zh-CN`, `en-US` and `en-GB`. Switching the interface does not rewrite items, private text, dates, currency codes or originals. Standard service-record types use a common vocabulary for their displayed names; unknown custom types retain the original text. Purchase, warranty and return dates are civil calendar dates; regional formatting changes presentation only. Handoff expiration is an absolute instant, displayed using the viewer's browser time zone, date, clock time and UTC offset.

Existing API paths, authentication, write semantics and authorization remain unchanged. A client that wants explicitly localized errors or output can send `X-Foliorill-Locale: en` or `zh-CN`. When that header is sent, structured errors include a stable `code` as well as localized `detail` and, where applicable, `field`, `row` and `reason`. The response identifies the language with `Content-Language`. Clients without an explicit language retain the original Chinese detail / existing response semantics. Programmatic branches use the error `code` rather than matching translated messages.

| API | Language selection | Data boundary |
| --- | --- | --- |
| `GET /api/items/export.csv` | `?lang=en`, `?lang=zh-CN`, or `X-Foliorill-Locale` | Only the current account's inventory fields; original dates, currency, price and text remain unchanged. |
| `GET /api/items/{item_id}/export.zip` | Same as above | One item's originals and records; report labels use the selected language. |
| `GET /api/calendar.ics` | Same as above | One-time calendar snapshot; labels are localized, not the user-supplied title text. |
| `POST /api/items/{item_id}/service-kit.zip` | Request body `lang` (`zh-CN` or `en`, default Chinese) | Selected records and originals; existing authorization, version and selection checks apply. |
| `PATCH /api/calendar/subscription` | Request body `{"lang":"en"}` | Updates only the existing subscription language, without changing its URL, event UID or time zone. |

An explicit query language takes precedence over the request header for one-off exports; when no language is specified, Chinese is the default. Both English and Chinese CSV column headers retain the same `Foliorill CSV 1` marker, escaping rules, fields and optional archive-time column. The current importer recognizes both valid exported header sets. For transfers to older versions use the Chinese format. Stored text and date values are not rewritten to match regional display preferences. On self-hosted installations, SMTP registration, recovery and reset notifications use the explicitly requested language, defaulting to Chinese without one. Workers do not send mail.

## Private serial lookup

When the inventory advertises the `serial_lookup` capability, `POST /api/items/lookup-serial` accepts `{"query":"device serial"}`. A full serial matches the entire value; a four-character input also matches the suffix. Matching normalizes full-width and half-width characters, letter case, common separators and spaces. Several items can share the same final four characters.

The lookup is read-only and includes active and archived items belonging to the current account. The query travels in the request body, not the URL. Results contain only the name, model, seller, date, state and identifier needed to distinguish a record. Neither the general inventory nor the lookup result returns the original serial number. Public handoff cards keep a separate allowlist of fields.

## Create an item and confirm a save

Each new-item form receives its own request marker. On deployments advertising `creation_idempotency`, `POST /api/items` accepts an `Idempotency-Key` of 32 lowercase hexadecimal characters. Repeating the same marked request for the same account creates an item only once; retry returns the current contents of that item. Separate forms can create distinct items with the same name. The same marker on another account does not mix records. If a save does not return a complete result, the form retains its input and offers a save-result confirmation for up to 24 hours. If you decide to close it, first return to the inventory to verify the result. The browser does not preserve a form draft across a reload.

Item-creation markers and spreadsheet batches occupy separate namespaces, with no additional database migration needed for the markers. The server stores the item and confirmation receipt in one transaction. The receipt contains the marker, validation digest, returned identifier and timestamp only; it does not duplicate the item body. The next item creation by the same account cleans up creation receipts older than 48 hours. Deleting an item clears its digest and identifier from still-valid receipts so a late retry cannot recreate the deleted item. Deleting the account removes its receipts.

Service-record creation uses its own marker. On deployments advertising `event_idempotency`, a submitted repair or maintenance record is tied to the account, item and entered values. Confirming it again does not append a duplicate or change the item's updated timestamp. Deleted records do not reappear through stale requests. Opening a new record form again lets a user record a separate service on the same date.

Use `PATCH /api/items/{item_id}/events/{event_id}` to edit a record's title, type, date or detailed description. `DELETE /api/items/{item_id}/events/{event_id}` supports an `If-Match` precondition; with a stale version it returns HTTP 412 and does not delete the record. Editing requests use the item detail's `If-Match` version marker. One transaction verifies ownership, updates the service record and item version, and preserves the record's identifier and creation time. The browser reviews differences between views of a record; if saved values conflict with current user input, the user chooses which value to keep. An earlier creation receipt still represents the original creation operation and does not overwrite a corrected record. An open service packet keeps selections by record identifier and checks changes again before output. The two record lists share in-page search, type filters and pagination. Search is scoped to the selected item in the current account; text and page position are not written to the URL or persistent storage. Pagination affects display only; service-packet output includes every selected record identifier.

## Collect and save several originals

Selected files remain in the current workspace and are submitted only when the user chooses save. Each file produces an independent attachment and original-file record. Repeating a successful upload from the same collection window can return the same attachment. Closing or reloading the browser, or switching accounts, ends the pending selection of unsaved files. Personal migration archives include saved originals and service data, not temporary selections or upload request markers.

Deleting an attachment removes its original-file association and content fingerprint. Only the random upload marker for that item remains for a short time, preventing a late retry from another page from restoring it. The marker is valid for 24 hours and is cleaned up by maintenance or a later related operation; deleting the item or account also removes it. To deliberately add a deleted original again, return to the item and select the file anew.

The homepage paper-shape transitions use locally loaded, on-demand d3-interpolate-path. Motion supplies spring and stagger timing for the workspace and public pages. Public styles and assets use `ETag` to verify versions; private originals and responses containing account data are excluded from that caching path.

## Browser presentation

Browser motion on public pages and the private workspace belongs to the presentation layer. Actual data comes from the existing pages and API. A local Motion generator provides spring curves and staggered delays, with the Web Animations API executing short effects. Reduced-motion preferences, departure from a page and successive operations cancel nonessential effects. Animation does not write business state. Once account access has been verified, the browser reads original image bytes into a dedicated document viewer for inspection and zooming. Closing the viewer or leaving the record releases its temporary image. Full downloads and backups continue to use the original files.

## Foreground data consistency

When the browser returns to the foreground, open inventory and item details read the current account data as needed, without continuous polling. Item data and handoff cards are checked independently, since creating or revoking a card need not change the item version. A read result is applied only if the original page, item and account still match and the local version used when the request began is still current. Leaving a page cancels outstanding reads; new saves take precedence over older requests. An active editing, uploading or review dialog is not replaced by a background refresh.

An item detail redraws only regions that actually changed, preserving unaffected search controls, types, page position, expanded notes and reading position. When a record disappears, focus returns to a neighboring record or control in the relevant section. A service packet has an explicit review state: updated data first identifies the selected materials affected; the user then applies the changes. Output and direct printing cannot use a stale projection while review remains outstanding.

## Handoff and revocation

The owner reviews the item's actual name and selected values, then creates an independent snapshot. `POST /api/items/{item_id}/passes` supports an `If-Match` item version, which the current workspace sends on creation. The server checks the version when writing; HTTP 412 requests a fresh review and creates no card. A previously confirmed creation receipt represents the original snapshot and is not replaced with later item edits. A legacy client without that precondition still receives an atomic snapshot of the then-current item. A public link does not reveal the source account or original files; the fields it can retrieve are allowlisted on the server. A signed-in recipient can save the disclosed fields to their own library, independently of the source item. Later source changes do not alter an existing snapshot. Expiration and revocation are enforced by the server.

## Service packet

For a return, exchange or repair, the owner chooses the fields, related service records and original documents to submit. The page provides preview, copy and print actions. When it creates a ZIP, the server rechecks item ownership, selected material and the current item version. If data has changed it must be reviewed again. The exported ZIP contains `index.html`, `request.txt` and the selected original files; service-record information is limited to date, type and title. A service packet neither creates a public link nor changes the item or handoff cards.

## Import and export

Ordinary CSV and TSV are previewed and mapped within the browser. Purchase, repair, maintenance and other service records count against per-item and account-wide limits: 500 per item and 5,000 per account. Each small confirmed import batch commits in one database transaction. Retrying the same batch identifier and content does not insert duplicates. A full exported Foliorill inventory preserves its escape information and can be imported again. It includes private item metadata, not historical documents; individual item ZIPs and instance backups serve different purposes. A large sheet exceeding the single-batch limit is written in segments, with completion counts displayed and remaining batches resumable after a network interruption.

## Item archiving

Archived items retain their owner, item identifier, originals, service records and previously created handoff cards. `items.archived_at` is a nullable UTC timestamp: null means active, a value means archived. Archive and restore actions verify the item version the user saw. The active collection, deadline calculations and dynamic calendar exclude archived items; full inventory exports, personal archives and instance backups still include them. Archiving does not free item or attachment capacity, and permanent deletion is a separate operation. A previously downloaded calendar file is a static snapshot; download a new copy to reflect changes.

CSV 1 retains its format marker, stored values and escaping, with optional archive-time column and Chinese or English exported headers. The personal archive format `foliorill.personal/2` retains archive state, and `/1` archives remain readable with items treated as active.

## Personal backup and migration

The browser backup page composes a personal archive through existing authenticated item, record, original-file and import APIs. It checks file format and digests and restores to the destination account only after user review. A full personal archive differs from an instance database backup. Browser and command-line tools use the same personal archive format. The browser accepts ZIP32 Store and Deflate forms, verifying file sizes, CRC32, SHA-256 and original-file formats. The first restoration import batch atomically checks that the account is empty; confirmed batches of the same archive can be retried using their receipts. Web Locks coordinate restoration across same-origin browser tabs. Recovery progress is scoped to the site, account, source-file fingerprint and newly created record IDs; the browser does not persist original files, passwords or record bodies in progress state. After a network interruption, use the same archive and matching progress state to continue, checking the already confirmed records individually.

## Dates and reminders

Purchase, warranty and return deadlines are stored as dates. Lists filter against the user-selected local date range. Countdowns update at the device's local date boundary or on return from the background. Creating or rotating a subscription saves the device's IANA time zone, which determines its local current date when generating events. Legacy fixed-offset subscriptions remain valid. **Use this device's time zone** switches to regional rules without changing the existing link. ICS uses all-day events, and the external calendar follows its own subscription refresh schedule. Subscription language lives in `calendar_locales` in SQLite or D1 independently of the time zone. Existing subscriptions default to Chinese; changing language preserves event UIDs, dates and URLs. The external calendar receives updated labels and modification timestamps when it next refreshes. A one-off ICS file does not change subscription settings. Offline document packages allow opening HTML, reading the structured manifest and retrieving originals without a running server.

API request examples are available in `tests/test_lifecycle.py`, `tests/test_portability.py` and `tests/test_items.py`. Use a temporary account to understand creation, revocation and deletion effects before working with your own data.

## Collection read and date rules

Inventory filters, deadline order, document counts and summary statistics are computed by `web/collection-model.js` using the device's local civil calendar date. Inventory and detail responses are compared using item identifiers, versions and related record counts. Returning to the collection or refocusing the page rechecks current records without continuous polling. Stale requests cannot overwrite a new submission, another route or another account. An active form is not replaced by background reads; the application rechecks data after it is closed. Real updates preserve the current filter, input, focus and reachable reading position.
