# Foliorill

Foliorill is a self-hostable record of what happens to an item after you buy it. Save a receipt, see when a return window ends, keep a repair history, and give the next owner a copy of just the details you choose. The site and workspace support English and Simplified Chinese.

## Try it

Install Python 3.12, extract the source and run one command from the project folder:

```powershell
# Windows PowerShell
py -3.12 scripts/start.py
```

```sh
# macOS / Linux
python3.12 scripts/start.py
```

The first launch creates its own environment and installs pinned dependencies. Use Ctrl+C to stop; later launches from the same directory work offline. A newly extracted folder starts with an empty library. To upgrade an existing library, keep the original data directory and follow the [upgrade guide](deployment.en.md#upgrade-from-an-older-version). Docker and manual developer installation are described in the [English README](../README.en.md#run-locally).

Open [the English homepage](http://127.0.0.1:8000/?lang=en), or select English on the home page. Choose **Try demo** to work with a fictional camera. To keep your own records, choose **Sign up**, save the one-time recovery key, and open **My items**. The public example is separate from your library.

## Choose a language and regional format

Switch between English and Simplified Chinese from the navigation or **Account → Language & region**. Choose the China, United States or United Kingdom regional format separately. The preference is remembered by this browser for the current site; switching language does not translate your item names, notes or attachments, change your dates, or convert currencies. Finish a save or recovery operation before changing language if the page asks you to wait.

For one-off exports, use the language appropriate to the recipient. To change the language of an existing private calendar subscription, choose **Calendar language** in the subscription settings; the link, event IDs, date and time-zone settings stay the same. Your calendar service determines when the updated descriptions appear.

## Verify the download

Get the named source ZIP and its matching `.sha256` file from the [release page](https://github.com/W-SING-HUNG/Foliorill/releases/latest). Keep both in one directory. The digest belongs to the named asset, not GitHub's automatically generated “Source code” download. Replace `VERSION` with the actual version:

- Windows PowerShell: `Get-FileHash -Algorithm SHA256 -LiteralPath './Foliorill-VERSION-source.zip'`. Compare the Hash field with the first 64 hexadecimal characters in the checksum file; case does not matter.
- macOS: `shasum -a 256 -c Foliorill-VERSION-source.zip.sha256`.
- Linux: `sha256sum -c Foliorill-VERSION-source.zip.sha256`.

For a compact archive, use the checksum for that archive. Extract only after the values match.

The local launcher uses your configured package source, not a global installation destination. If it reports a target, prefix or root set in a pip configuration file, disable file configuration for this launch: on macOS / Linux run `PIP_CONFIG_FILE=/dev/null python3.12 scripts/start.py`; on Windows open a fresh PowerShell, run `$env:PIP_CONFIG_FILE='nul'`, then `py -3.12 scripts/start.py`. Set `PIP_INDEX_URL` there if you need a specific mirror. Close the terminal afterward; no system configuration needs to change.

If setup was interrupted while creating the local package installer, run the same launch command again. Python restores the installer from its bundled files. If Python reports missing venv/ensurepip support, install the virtual-environment component for Python 3.12 and retry. First-time installation of the application dependencies still needs a package source. If the launcher instead reports setup already in progress, let the other launch finish. After a forced shutdown, check that no setup process is running before removing the named `setup.lock` file; leave your data directory untouched.

## Everyday tasks

| When | What to do |
| --- | --- |
| You buy something | Create an item with its name. Add the merchant, purchase date, serial number or receipt when you have them. |
| A return or warranty ends | Put the deadline on the record. Download an ICS calendar snapshot, or use a revocable private subscription if your operator has enabled it. External calendar applications choose their own refresh and notification schedules. |
| You have the serial from a device label | Choose **Serial lookup** in the inventory. Enter the full serial or the final four characters. Compare the model, shop and purchase date if several items match, then open the right record. |
| You need after-sales service | Open **Service packet** on the item. Choose a return or repair, review the item details, service events and original files to include, then copy or print the summary or download a ZIP. If another session updates the item, your draft stays open; explicitly review changed or unavailable selections before output. For a backup of the entire item, use the separate full export. |
| A shop gives you a date to check back | Open the item’s follow-ups and add the agreed date. When the work is done, mark the follow-up complete, link a saved service record, or record the result. These reminders stay in your private workspace. |
| You hand an item to someone | Review the actual name and selected values, then set an expiry. If the record has changed while the form was open, review it again before creating the card. The recipient can read this snapshot, then sign in to save an independent copy. Prices, notes, serial numbers and original documents are not in the handoff. Revoking the link does not erase saved copies. |
| You no longer use an item | Archive it to remove it from the active library and deadlines; its documents and history remain available. Restore it when needed. Replace any previously imported calendar snapshot with a newly downloaded file. |
| You already keep a spreadsheet | Import CSV or TSV, map columns and review duplicates before accepting. Exporting the inventory CSV preserves item fields, not documents or service history. It offers Chinese or English column headings; both retain the Foliorill CSV 1 format indicator, and the importer recognizes both. Keep civil dates as `YYYY-MM-DD` and currencies as their ISO codes; these values are not translated. |

### Open a service packet offline

Extract the entire ZIP into one folder, then open `index.html` in a browser. Keep `files/` beside it so the links still open the selected originals. If two files have the same name, use the packet’s **File 01**, **File 02** labels to tell them apart in the summary and in the folder. `request.txt` contains the same request in plain text.

## Move your private records between installations

Open **Backup & transfer** from your private workspace. Export your full personal library as one ZIP, then on the destination installation sign in to an empty account and choose that archive. Review the contents and target account before restoring. If interrupted, keep the original archive and resume in the same browser and account. The optional desktop tool [personal_archive.py](../scripts/personal_archive.py) supports the same personal archive format and is useful for larger libraries or browsers that lack the required capabilities. On a current installation, the V4 archive includes archived items, original documents, service history, links between records and documents, and follow-ups with their dates, states and linked records. Use the current tools on both installations and pause edits while transferring.

Earlier archives remain readable: V3 includes document links but no follow-ups; V2 includes archive status without links; V1 treats its items as active. The restore preview checks whether the target can keep everything the archive contains. Account credentials, sessions, handoff URLs and calendar subscriptions stay on the original installation. The [migration guide](deployment.en.md#move-your-full-personal-library-between-installations) covers verification and recovery.

## Saving several documents

In an item's **Documents & files** section, choose **Add files**. Add PDF, JPEG, PNG or WebP documents, review their names, then save. You can keep up to 12 documents per item, up to 12 MiB each, within the 128 MiB account allowance. On a phone or tablet, use the file picker. On a computer with a mouse, you can also drop files into the collector.

If documents in the selection share a name, choose **Match a local file** and pick a known copy. The matching row is identified by its file contents, without sending the comparison file or changing your selection. Each row shows its own result. Choose **Pause remaining** to finish the current file and pause the rest; use the resume action to continue. If a connection drops, leave the collector open and retry the unfinished files there. Saved documents are already in the item. Closing or reloading ends the current selection; reopen the item's document list before selecting anything again. Switching accounts clears the selection. Original images and PDFs keep their contents and metadata. To share a copy without personal details, prepare that copy before attaching it to a service packet.

## Hosting and ownership

The Python server stores its SQLite database and original files on your own persistent storage. HTTPS, backup retention and the optional SMTP verification service are deployment settings. If enabled on a self-hosted installation, verification and recovery mail uses the language of the requesting page. The Worker implementation uses recovery keys; it does not send SMTP mail. An alternative Worker implementation uses D1 for records and a private R2 bucket for files. Each installation has its own accounts and data.

The self-hosted backup tool supports `create`, `verify`, and `restore`. It checks the database, references and committed originals. All three commands compare each covered file with its upload-time SHA-256, so a change is detected even when the size is unchanged. New uploads and older files with an upload receipt are covered. For older files without a recorded checksum, verify the content against your original. If a check fails, keep the current data directory and restore a known-good backup into a separate directory to compare. The verification command uses a disposable private recovery copy.

- [Deployment, backup and restore](deployment.en.md)
- [Accounts and SMTP configuration](deployment.en.md#accounts-and-calendar-subscriptions)
- [Architecture and data boundaries](architecture.en.md)
- [Third-party notices](../THIRD_PARTY.md) · [License](../LICENSE)

For Worker upgrades, keep the existing D1 and R2 bindings and apply all pending migrations in order before deploying, including 0009 (original-file checksums), 0010 (calendar time zones), 0011 (calendar language), 0012 (record-to-original links and recovery identities), and [0013](../edge/migrations/0013_item_actions.sql) (follow-ups and their record references). SQLite upgrades add the required structures on startup. Existing subscriptions retain their URL, event IDs and time zone, and default to Chinese unless a language has been set. **Use this device’s time zone** and **Calendar language** update their respective settings without replacing the link. Back up first and follow the [upgrade and rollback guide](deployment.en.md#upgrade-from-an-older-version).
