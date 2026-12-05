# Matrix USSD Gateway

Live pilot: https://ussd.matrixpng.net/ · [Downloads](https://ussd.matrixpng.net/download) · [Administration](https://ussd.matrixpng.net/admin).

This standalone service is isolated from TelcoCredit. Its seeded accounts, databases, workers and top-up engine are not deployed.

## Active deployment

The existing VPS at 76.13.190.157 runs `matrix-ussd-gateway.service` as the dedicated unprivileged `matrixussd-gw` user. Python 3.12 serves only 127.0.0.1:18080 behind the existing Nginx. The service is limited to 25% CPU, 128 MB memory and 64 tasks. Docker is not used for this active deployment: its existing daemon metadata requests were stalled, so existing containers were left untouched.

Runtime files are under `/opt/matrix-ussd-gateway`:

- `current`: symlink to the deployed release; the accepted application source is telco commit `0e6665a6948d7126b0e407503807512b03683798`.
- `runtime.env`: private configuration; `data/results.sqlite3` and `data/releases`: persistent database and APKs.
- `administrator-access.txt`: root-only administrator access instructions.
- `deployment-receipt.json` and `backups/`: acceptance receipt and ingress/DNS snapshots.

`deploy_host.py` configures only this service, its own Nginx virtual host and the single Cloudflare DNS name. Existing API credentials configure the DNS-only A record. Let's Encrypt HTTPS uses DNS-01 with automatic certificate renewal and an Nginx reload hook. Acceptance checks compare unrelated DNS records and Nginx hashes and preserve the Nginx master and existing containers. `deploy_vps.py` and Compose are alternative deployment options, not the active runtime.

Back up the persistent database, release files, runtime configuration and private signing identity. Use SQLite's backup API for a consistent live database copy. Check `systemctl status matrix-ussd-gateway`, `journalctl -u matrix-ussd-gateway` and `/healthz` for this service. The shared VPS has high background load and a stalled Docker control path; this deployment did not restart or repair other workloads.

## Administrator and device flow

Sign in at `/admin` using the separately delivered private password. Create a token for each phone and enter it in the native app's gateway settings. Tokens are displayed once; the server stores only SHA-256 hashes and Android stores its token with Keystore encryption. Revoke phones independently from administration.

Bearer-authenticated `GET /api/device` checks enrollment. `POST /api/results` accepts JSON strings `id, command, status, response`; the server supplies the authenticated device identity. Identical retries are idempotent and conflicting contents return 409. Only supported enquiry codes and statuses are accepted. Sharing requires an explicit action in the phone app. Admin sessions expire after one hour.

## Signed Android downloads

The dedicated package is `net.matrixpng.ussd`, separate from the preserved older `com.example.ussdhelperpng` app in matpng/ussd. Three distinct preview snapshots were compiled and signed:

| Version | Version code | Source behavior |
| --- | --- | --- |
| 0.3.0-preview | 3 | Recovered native enquiry prototype |
| 0.4.0-preview | 4 | Encrypted device enrollment and manual result sharing |
| 0.4.1-preview | 5 | Upgrade-safe history and stable upload identifiers |

These are newly built previews, not historical production releases. All share certificate SHA-256 `1bba66776a16d383f8b60913e8f4015fa858cddf496d99105e6ff803b55030ce`. The private key is retained outside Git and artifacts. `publish.py` verifies the package and pinned signing certificate before computing checksums. `/download` and `/api/releases` expose the latest three verified version codes.

## Verification and limits

`python3 test_gateway.py` passes HTTP integration checks for administrator sessions, origin enforcement, enrollment, hashed tokens, revocation, authenticated identity, idempotency, conflicts, escaping and release filtering.

Public HTTPS acceptance passed for administrator login/logout, device enrollment/revocation, result upload and all three APK downloads with matching SHA-256. Android API 34 emulator checks passed signed installation upgrades 3 → 4 → 5, launch, legacy SQLite migration and stable identifiers. The actual native client also enrolled over public HTTPS, uploaded a result twice successfully, and its disposable device was revoked afterward.

Physical Digicel, Vodafone and Telikom tests, dual-SIM routing, handset dialogs, SMS-returned balances and real carrier responses remain pending. No carrier certification is claimed. Interactive menus remain manual where routing is uncertain. Purchases, transfers, automatic financial retries and background SMS collection are not enabled.
