<p align="center"><img src="web/mark.svg" width="64" height="64" alt="Foliorill mark"></p>

<h1 align="center">Foliorill · 物续笺</h1>

<p align="center"><a href="README.md">简体中文</a> | English</p>

**Keep receipts, warranty dates, service history and follow-ups together, item by item.** When a camera needs a repair, find the original receipt and assemble the documents the shop needs. When you sell it, pass on only the information you choose.

[Download the release](https://github.com/W-SING-HUNG/Foliorill/releases/latest) · [Run locally](#run-locally) · [Self-hosting guide](docs/deployment.en.md) · [2.2.0 release notes](docs/releases/v2.2.0.md) · [MIT license](LICENSE)

![English service packet: a repair request, selected item details, and a live document preview](web/showcase/service-workspace-en.webp)

[English tablet example](web/showcase/service-workspace-tablet-en.webp) · [English phone example](web/showcase/service-sheet-phone-en.webp) · [Private inventory in Simplified Chinese](docs/media/workspace.jpg)

## One library, two languages

Use Foliorill in English or Simplified Chinese, from the public site and account screens to the collection, service history and handoff cards. Choose a language in the navigation or **Account → Language & region**. The China, United States and United Kingdom regional formats are independent of interface language. These choices change presentation, not your item names, notes, original files, dates or currencies.

Prepare service packets, inventory CSVs, item reports and calendar files in the appropriate language. An existing private calendar subscription can change its language without replacing its URL. See the [language and data contract](docs/architecture.en.md#language-regional-format-and-output-contract).

## From purchase to handoff

| When you want to… | What to do |
| --- | --- |
| Record a purchase | Start with the item name. Add a model, merchant, price, serial number or deadline. Import CSV, TSV or a pasted spreadsheet. Full serial labels distinguish otherwise identical devices in the same sheet. |
| Find a document or repair reference | Choose **Find materials** beside the inventory heading, then enter a term. You can also type into the inventory search field first and then choose **Find materials**. Filter by document or history and item status, then open the matching original or record in its item archive. |
| Check an original | Open an image receipt, fit it to the window or zoom in on a model number. Download the original file at any time. |
| Identify a device | In the inventory, choose **Serial lookup**. Enter the full serial or its last four characters to locate the matching active or archived item and its records. |
| Catch a deadline | Find upcoming returns or warranties and export an ICS calendar. Installations that enable subscriptions also offer a private calendar feed. |
| Follow up on maintenance or repair | Set a specific follow-up for an item, such as an agreed check or replacement date; review overdue, due today and future actions, then choose whether to record an actual result. |
| Connect a repair to its evidence | Link existing originals when creating or correcting a history entry. Review originals from the entry or find linked records from an original, without duplicating files. |
| Arrange a repair or return | Prepare a service packet. Download a PDF to check it before making a selection. Copy or print the summary, or export a ZIP containing just the selected originals. If the record changes, review the affected selections before continuing. |
| Correct a service record | Find the original entry by title, date, repair number, or type. Edit its details in place, and expand long notes for reading. |
| Pass an item on | Review the actual item name and selected values for a time-limited handoff. The recipient can save an independent copy; original receipts, purchase prices and personal notes stay in your archive. |
| Retire an item or move your library | Archive items while keeping their records, or export your full personal library and restore it to an empty account on another installation. |

[See the phone item editor](docs/media/item-editor-mobile.jpg). Categories can be reused or created, currencies can be searched by code or name, and the **No files** filter finds items without documents. Returning to the collection or an open item checks for changes made from another session while retaining the reading position and in-progress edits. A service packet with changed materials pauses output for review. [See the update notice on a phone](docs/media/service-update-mobile.png) and [the service record editor](docs/media/event-editor-mobile.png).

### From a device label to its record

In the inventory, choose **Serial lookup**. Enter the full serial or its final four characters, compare the model, seller, purchase date and archive state, then open the right documents and service history.

![Two records with a matching serial suffix, distinct sellers and purchase dates](docs/media/serial-lookup.jpg)

### Find a file without remembering the item

Choose **Find materials** beside the inventory heading and enter an invoice filename, a repair reference or terms from a history entry. You can also enter the term in the inventory search field before switching. Search active and archived items, and open the exact document or entry in its own record. Originals with the same filename in one item use matching, within-item numbers so you can check them separately.

![Invoice results across item records, with matching numbers for same-name originals](docs/media/material-search-en.png)

[See the exact document located on a phone](docs/media/material-location-mobile-en.png)

### Connect each service record to its evidence

When creating or correcting a history entry, explicitly select the item's existing receipts, service documents or photos. Review the originals from the entry or look up related records from the document. One original can support several entries without another copy. Removing a link does not delete the original, and earlier records are not associated automatically.

[Related originals on a phone (Chinese)](docs/media/linked-records-mobile.png) · [Find history from same-name originals](docs/media/linked-records-en.png)

### Keep the next follow-up clear

An item's follow-ups are separate from its return and warranty deadlines. Set an explicit next check from the item or an existing history entry. Dates are never inferred from notes. When it is actually completed, mark it done, link an existing result, or record the real work and its relevant originals. Rescheduling, cancelling and reopening do not delete saved history. Archiving pauses reminders; restoring the item retains the original dates and states. Follow-ups are private workspace reminders, not external notifications or recurring automation. They are not included in deadline calendars, service packets, individual-item packages or handoff cards; full current personal archives retain them.

![Follow-ups across items: overdue, due today and future work](docs/media/followups-desktop.png)

[Follow-up and linked records on a tablet (Chinese)](docs/media/followups-tablet.png)

### A packet for the service desk

For a camera repair, include the model, a description of the fault and the invoice, leaving unrelated records out. Review the selection beside the form on desktop or tap **Review packet** on a phone. Print the selected information, or take the ZIP with the selected originals. Review linked originals from a selected record, then select the files you need. The packet carries only links between records and originals explicitly selected for it.

![Preparing a service packet with a live preview, in English](web/showcase/service-workspace-tablet-en.webp)

Two originals named `invoice.pdf`? Choose **Download to check** to download each one for review. Matching numbers in the list and download names help you select the right invoice for the merchant. [See the phone view](docs/media/service-pdf-check-mobile.png)

[See search and correction in a long mobile history](docs/media/history-search-mobile.png)

### Read the fine print

Open an image receipt from an item or service packet. Fit it to the window, zoom and scroll to the detail you need. Downloads preserve the original file.

![An original camera receipt opened in the document reader](docs/media/receipt-reader.jpg)

[Phone reader](docs/media/receipt-reader-mobile.jpg) · [Tablet reader](docs/media/receipt-reader-tablet.jpg) · [Responsive homepage](docs/media/home-devices.jpg) · [Interactive example layouts](docs/media/demo-devices.jpg)

The [English quickstart](docs/quickstart.en.md) covers first launch and everyday tasks. Some linked screenshots illustrate the equivalent Simplified Chinese interface.

### Collect the documents from one purchase

Open an item and choose **Save original documents**, or **Documents & files → Add files**. Select your receipt, warranty card and delivery photo together, then save. Each file shows its own result; the progress counts only server-confirmed originals. Pause after the current file, or retry unfinished files without re-uploading the saved ones. On a phone, use the system file picker; on a computer, you can also drop files into the collector.

![Three documents selected for the same item, ready to save](docs/media/receipt-collector.jpg)

[Phone document collector](docs/media/receipt-collector-mobile.jpg) · [Homepage handoff stage](docs/media/ownership-stages.jpg)

### Move the complete library

Backup & transfer and the command-line tool share the V4 personal archive format. It preserves items and archive status, original files, history and explicit links, and follow-ups with their record references. Legitimately stored historical text, original filenames and file bytes are kept exactly, and the completed archive is checked before download. V1–V3 archives remain readable without guessing missing links or follow-ups. If a destination cannot preserve required values, an upgrade is requested before any archive data is written.

[Full backup summary on a phone (Chinese)](docs/media/archive-v4-mobile.png) · [Full personal archive and cross-deployment migration guide](docs/deployment.en.md#move-your-full-personal-library-between-installations)

## Run locally

### First launch

Install [Python 3.12](https://www.python.org/downloads/), extract the source archive, and open a terminal in the extracted folder. Run the command for your system:

**Windows PowerShell**

```powershell
py -3.12 scripts/start.py
```

**macOS / Linux**

```bash
python3.12 scripts/start.py
```

When application startup completes, choose English on **http://127.0.0.1:8000**, or open [the English homepage](http://127.0.0.1:8000/?lang=en). Explore the fictional public example or create an account and save your recovery key. The first launch prepares a project-local environment using the locked dependencies; later starts can reuse it offline. Your records live in `data/`, and the launcher listens on loopback only. Press Ctrl+C to stop, use `--port 8001` if you need a different port, or choose your own storage directory with `--data-dir`.

For a GitHub download, choose the versioned `Foliorill-…-source.zip` and its matching `.sha256` asset. See [download verification and installation troubleshooting](docs/quickstart.en.md#verify-the-download). Upgrading an existing library? Keep the old data directory and follow the [upgrade guide](docs/deployment.en.md#upgrade-from-an-older-version); a newly extracted source folder initially has its own empty library.

### Docker

With Docker Engine and Compose installed:

```bash
docker compose --env-file .env.example up --build --detach --wait --wait-timeout 180
```

The default port is local only. Use `docker compose stop` to stop the service. For hosted installations, see [deployment and configuration checks](docs/deployment.en.md).

<details>
<summary>Manual developer setup</summary>

```bash
python -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows PowerShell:
# .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

</details>

| Route | Purpose |
| --- | --- |
| `/`, `/demo`, `/guide` | Home, interactive example, user guide |
| `/register`, `/login`, `/account` | Accounts, recovery and device management |
| `/app`, `/import`, `/backup` | Private inventory, spreadsheets and full personal backup |
| `/p/…` | Revocable, time-limited handoff cards |

<details>
<summary>Additional screenshots: inventory, login, import and mobile layout</summary>

[Home and example](docs/media/home.jpg) · [Item record](docs/media/item.jpg) · [Archived items](docs/media/workspace-archived.jpg)<br>
[Handoff settings](docs/media/handoff.jpg) · [Public handoff](docs/media/public-pass.jpg) · [Personal backup](docs/media/backup.jpg) · [Mobile backup](docs/media/backup-mobile.jpg)

Screenshots show fictional records. The English examples above illustrate the localized interface; the following screenshots show the equivalent Chinese workspace.

![Account sign-in](docs/media/login.jpg)

![Account settings: profile, password recovery and signed-in devices](docs/media/account.jpg)

![Spreadsheet import workflow](docs/media/import.jpg)

![Actual desktop, tablet and phone workspaces](docs/media/devices.png)

[Phone workspace](docs/media/workspace-mobile.jpg) · [Tablet portrait workspace](docs/media/workspace-tablet.jpg) · [Tablet landscape service sheet](docs/media/service-sheet-tablet-landscape.jpg) · [Tablet split-view service packet](docs/media/service-sheet-tablet-split.jpg) · [The same packet across two window sizes](docs/media/tablet-split.png)

</details>

## Choose a deployment

- **Self-hosted:** FastAPI, SQLite and local files, with optional bilingual SMTP verification and password recovery for verified mailboxes. [Deployment and backups](docs/deployment.en.md).
- **Edge:** the same application interface on Workers, D1 and R2. [Edge setup](docs/deployment.en.md#edge-deployment).
- **Data:** items are private by default. A handoff card is a selected snapshot; revoking it stops future access, while previously saved copies remain independent. Individual archives, inventory exports and full personal-record migration serve different purposes. A current full personal archive preserves both explicit record-to-original links and follow-ups. See [the English quickstart](docs/quickstart.en.md) and [personal archive instructions](docs/deployment.en.md#move-your-full-personal-library-between-installations).

## Documentation and contribution

[English quickstart](docs/quickstart.en.md) · [Architecture](docs/architecture.en.md) · [Accounts and SMTP](docs/deployment.en.md#accounts-and-calendar-subscriptions) · [Interface conventions (中文)](docs/interface.md) · [Browser checks (中文)](docs/browser-checks.md) · [Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Support](SUPPORT.md) · [Security](SECURITY.md) · [Third-party software](THIRD_PARTY.md).

The repository includes automated checks for the Python application, JavaScript and native edge runtime, plus browser workflows. Node.js 24 is used for edge development and JavaScript checks.

## Maintainer and license

GitHub account: [@W-SING-HUNG](https://github.com/W-SING-HUNG)<br>
Copyright (c) 2026 翁成航 (Chenghang Weng)

Original code and documentation are available under the [MIT license](LICENSE), including for commercial use. Keep the copyright and license notices when redistributing. See [third-party notices](THIRD_PARTY.md) for dependencies and bundled assets.
