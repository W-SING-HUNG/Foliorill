<p align="center"><img src="web/mark.svg" width="60" height="60" alt=""></p>
<h1 align="center">Foliorill · 物续笺</h1>
<p align="center">A service record for the things you own.</p>
<p align="center"><a href="README.md" lang="zh-CN">简体中文</a> · <strong>English</strong></p>

When a camera goes in for repair, find the receipt and the number from its last service. When you sell it, pass on the model and warranty end date without handing over your receipt. Foliorill keeps original documents, deadlines and history together by item. You choose what leaves the record.

**[Download a release](https://github.com/W-SING-HUNG/Foliorill/releases/latest)** · [Run locally](#run-locally) · [Self-host](docs/deployment.en.md) · [What's new in 2.3.0](docs/releases/v2.3.0.md#english)

<picture>
  <source media="(max-width: 600px)" srcset="web/showcase/service-sheet-phone-en.webp">
  <source media="(max-width: 1024px)" srcset="web/showcase/service-workspace-tablet-en.webp">
  <img src="web/showcase/service-workspace-en.webp" alt="A camera repair packet showing the shutter issue, selected item details and the packet for the repair shop">
</picture>

*The Field 35 camera example. On a computer, review the packet beside your selections; on a phone, open the packet on its own.* [See the tablet view](web/showcase/service-workspace-tablet-en.webp)

## From purchase to handoff

**Keep the originals when you buy.** Start with an item name. Add its shop, serial number, return deadline or warranty end date when you have them. Save the receipt, invoice and warranty card together. If two invoices in the upload list share a name, select a known local copy before saving to identify matching files by content. Bring in an existing spreadsheet by pasting cells or importing CSV or TSV.

**Find the right document for a repair.** Search across items with a filename or repair reference. If all you have is the device, look up the full serial or its last four characters. Link originals to the service record and schedule a follow-up for the agreed date. For a return or repair, choose the records and files to send. Preview and print the summary, or download the packet with the selected originals. The recipient can extract the ZIP and open `index.html` offline: **File 01**, **File 02** and so on point to the corresponding documents.

**Pass on the item, not your private paperwork.** Preview the fields, then create a handoff card with an expiry date. The recipient can save an independent copy. Receipts, serial numbers, prices and private notes stay in your own record. Revoking the link stops further access but does not erase a copy the recipient has saved.

[Find a document](docs/media/material-search-en.png) · [Trace a document to a repair](docs/media/linked-records-en.png) · [Review upcoming follow-ups](docs/media/followups-desktop.png) · [See a buyer's handoff card (Chinese)](docs/media/public-pass.jpg)

## Run locally

1. Install [Python 3.12](https://www.python.org/downloads/) and extract the [release source archive](https://github.com/W-SING-HUNG/Foliorill/releases/latest). Open a terminal in the directory that contains `scripts/`.
2. Run the command for your system:

   **Windows PowerShell**
   ```powershell
   py -3.12 scripts/start.py
   ```

   **macOS / Linux**
   ```bash
   python3.12 scripts/start.py
   ```

3. Once the server starts, open [the local camera example](http://127.0.0.1:8000/demo?lang=en) to try assembling a service packet without signing in. To keep your own records, create an account on [the local homepage](http://127.0.0.1:8000/?lang=en) and save your recovery key.

The first launch needs an internet connection to install the pinned dependencies. Later launches can reuse the local environment offline. By default, only this computer can connect, and your records live in `data/`. Press Ctrl+C to stop. If port 8000 is busy, append `--port 8001` and open the page on that port. [Verify a download](docs/deployment.en.md#download-and-verification) · [Installation location](docs/deployment.en.md#local-installation-location) · [Upgrade an existing library](docs/deployment.en.md#upgrade-from-an-older-version)

<details>
<summary>Start with Docker Compose</summary>

From the source directory, run:

```sh
docker compose --env-file .env.example up --build --detach --wait --wait-timeout 180
```

Open the same local address. Stop the service with `docker compose stop`. To connect from another device or computer, follow the [deployment guide](docs/deployment.en.md#external-access) to configure HTTPS and persistent storage.
</details>

## Hosting and portability

- **Host it yourself.** The Python server uses FastAPI, SQLite and local files, with optional email verification and password recovery. The same interface also runs on [Cloudflare Workers with D1 and private R2 storage](docs/deployment.en.md#edge-deployment). Each deployment has its own accounts and data.
- **Use the same library across devices.** Open your installation on a phone, tablet or computer. Switch between English and Simplified Chinese and choose a regional format for dates and numbers. Item names, files and original currencies stay as entered.
- **Keep deadlines and follow-ups distinct.** Export return and warranty dates as a calendar. A private calendar feed is also available when enabled. Service follow-ups appear separately in the private workspace.
- **Move your library.** Export a complete personal archive in **Backup & transfer** and restore it into an empty account on another installation. This keeps your items, originals, history, document links and follow-ups together. A service packet, by contrast, holds only what you select for that request. [Personal archives and recovery](docs/deployment.en.md#move-your-full-personal-library-between-installations)

## Documentation and contribution

[User guide](docs/quickstart.en.md) · [Hosting and backups](docs/deployment.en.md) · [Accounts and recovery](docs/deployment.en.md#accounts-and-calendar-subscriptions) · [Architecture and data flow](docs/architecture.en.md) · [Changelog](CHANGELOG.md)

[Get help](SUPPORT.md) · [Contribute](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Report a security issue privately](SECURITY.md)

## Maintainer and license

Maintained by [翁成航 (Chenghang Weng)](https://github.com/W-SING-HUNG) · GitHub: `W-SING-HUNG`

Copyright (c) 2026 翁成航 (Chenghang Weng)

Original code and documentation are [MIT licensed](LICENSE) for self-hosting, modification and commercial use. Keep the copyright and license notice when redistributing. See [third-party notices](THIRD_PARTY.md) for dependencies and assets.
