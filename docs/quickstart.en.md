# Foliorill

Foliorill is a self-hostable record of what happens to an item after you buy it. Save a receipt, see when a return window ends, keep a repair history, and give the next owner a copy of just the details you choose. The current interface is in Simplified Chinese.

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

The first launch creates its own environment and installs pinned dependencies. Use Ctrl+C to stop; later launches from the same directory work offline. A newly extracted folder starts with an empty library. To upgrade an existing library, keep the original data directory and follow the [upgrade guide](deployment.md#从旧版本升级). Docker and manual developer installation are described in the [English README](../README.en.md#run-locally).

Open [localhost:8000](http://127.0.0.1:8000). Choose **体验样例** (try the example) to work with a fictional camera. To keep your own records, choose **创建账户** (create an account), save the one-time recovery key, and open **我的物品** (my items). The public example is separate from your library.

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
| You have the serial from a device label | Choose **查序列号** in the inventory. Enter the full serial or the final four characters. Compare the model, shop and purchase date if several items match, then open the right record. |
| You need after-sales service | Open **售后资料单** (service packet) on the item. Choose a return or repair, review the item details, service events and original files to include, then copy or print the summary or download a ZIP. If another session updates the item, your draft stays open; explicitly review changed or unavailable selections before output. For a backup of the entire item, use the separate full export. |
| You hand an item to someone | Review the actual name and selected values, then set an expiry. If the record has changed while the form was open, review it again before creating the card. The recipient can read this snapshot, then sign in to save an independent copy. Prices, notes, serial numbers and original documents are not in the handoff. Revoking the link does not erase saved copies. |
| You no longer use an item | Archive it to remove it from the active library and deadlines; its documents and history remain available. Restore it when needed. Replace any previously imported calendar snapshot with a newly downloaded file. |
| You already keep a spreadsheet | Import CSV or TSV, map columns and review duplicates before accepting. Exporting the inventory CSV preserves item fields, not documents or service history. |

## Move your private records between installations

Open **备份与迁移** (Backup and migration) from your private workspace. Export your full personal library as one ZIP, then on the destination installation sign in to an empty account and choose that archive. Review the contents and target account before restoring. If interrupted, keep the original archive and resume in the same browser and account. The optional desktop tool [personal_archive.py](../scripts/personal_archive.py) supports the same personal archive format and is useful for larger libraries or browsers that lack the required capabilities.

Version 2 archives preserve item archive status; version 1 archives remain readable with items treated as active. Restore an archive containing archived items to a 1.3.0 or newer installation. Personal archive migration does not transfer account credentials, sessions, share links or calendar subscriptions. The [migration guide](deployment.md#在两个部署间迁移自己的完整资料) explains both recovery options.

## Saving several documents

In an item's **凭证与文件** section, choose **添加文件**. Add PDF, JPEG, PNG or WebP documents, review their names, then select **保存**. You can keep up to 12 documents per item, up to 12 MiB each, within the 128 MiB account allowance. On a phone or tablet, use the file picker. On a computer with a mouse, you can also drop files into the collector.

Each row shows its own result. Choose **暂停后续** to finish the current file and pause the rest; choose **继续保存** to continue. If a connection drops, leave the collector open and retry the unfinished files there. Saved documents are already in the item. Closing or reloading ends the current selection; reopen the item's document list before selecting anything again. Switching accounts clears the selection. Original images and PDFs keep their contents and metadata. To share a copy without personal details, prepare that copy before attaching it to a service packet.

## Hosting and ownership

The Python server stores its SQLite database and original files on your own persistent storage. HTTPS, backup retention and the optional SMTP verification service are deployment settings. An alternative Worker implementation uses D1 for records and a private R2 bucket for files. Each installation has its own accounts and data.

The self-hosted backup tool supports `create`, `verify`, and `restore`. It checks the database, references and committed originals. All three commands compare each covered file with its upload-time SHA-256, so a change is detected even when the size is unchanged. New uploads and older files with an upload receipt are covered. For older files without a recorded checksum, verify the content against your original. If a check fails, keep the current data directory and restore a known-good backup into a separate directory to compare. The verification command uses a disposable private recovery copy.

- [Deployment, backup and restore](deployment.md)
- [Account security and recovery](accounts.md)
- [Architecture and data boundaries](architecture.md)
- [Third-party notices](../THIRD_PARTY.md) · [License](../LICENSE)

For upgrades from releases earlier than 1.7.0 on Workers, keep the existing D1 and R2 bindings; apply pending migrations in order, including 0009 (original-file checksums) and 0010 (calendar time zones), before deploying the Worker. Existing subscriptions retain their original UTC offset. To follow daylight-saving changes, choose “使用本设备时区” (use this device’s time zone) in Foliorill, without replacing the link in your calendar app.
