# Matrix USSD Gateway

Live site: https://ussd.matrixpng.net/ · [Downloads](https://ussd.matrixpng.net/download) · [Administration](https://ussd.matrixpng.net/admin) · [Voucher guide](https://ussd.matrixpng.net/vouchers).

## Website and runtime

The interface uses server-rendered semantic HTML and modern responsive CSS, with no client JavaScript bundle, remote fonts or analytics. It includes Features, Getting started, Voucher top-ups, Help, About, Privacy, Terms, Cookies and Accessibility pages. Layouts reflow from 320 pixels to desktop, follow system dark appearance and reduced-motion settings, and offer keyboard navigation, a skip link and large touch targets.

The existing VPS at 76.13.190.157 runs `matrix-ussd-gateway.service` as `matrixussd-gw` on 127.0.0.1:18080 behind its own Nginx virtual host. Limits are 25% CPU, 128 MB memory and 64 tasks. Active application files are `server.py` and `web_ui.py`. Data, private configuration, releases, backups and the deployment receipt are under `/opt/matrix-ussd-gateway`. The accepted functional source is telco commit `57c48fe6282f6ba28a3779fade5a0ddaff17297a`.

Only the USSD service, its virtual host and its Cloudflare DNS name are managed by `deploy_host.py`. The existing Cloudflare API credential and Let's Encrypt DNS-01 configuration provide DNS and HTTPS. Existing hosted applications, unrelated DNS/Nginx configuration and containers are preserved. Docker is not used by this deployment; the shared host's previously stalled Docker control path is left untouched. The Compose and Docker scripts are alternative historical deployment options.

## Devices and privacy

Administrators create a separate token per phone, shown once. Tokens are hashed on the server and encrypted with Android Keystore on the phone. Bearer `GET /api/device` verifies enrollment; `POST /api/results` accepts supported account enquiry results, supplies the enrolled device identity and rejects conflicting retries. Sharing requires an explicit action. The administrator password is separate and unchanged by website updates.

Browser sign-in uses an HTTPS-only session cookie and strict same-origin POST checks. The response referrer policy is `same-origin`, preserving browser form origin information while suppressing cross-origin referrers. Logout invalidates the session. Administrator times use Papua New Guinea time.

Voucher photos, complete PINs and redemption requests never go to this backend. Voucher redemption happens on the Android phone after PIN/SIM review. Only ordinary supported account enquiries can be shared.

## Genuine Android releases

The latest three distinct signed version codes appear at `/download` and `/api/releases`:

| Version | Code | Behavior |
| --- | --- | --- |
| 0.6.0-preview | 7 | On-device photo OCR, voucher PIN/SIM review, self-top-up commands and duplicate protection |
| 0.5.0-preview | 6 | Modern Enquiries, searchable message-style History, Settings and light/dark appearance |
| 0.4.1-preview | 5 | Upgrade-safe history and stable upload identifiers |

All use `net.matrixpng.ussd` and the same privately retained release identity. Certificate SHA-256: `1bba66776a16d383f8b60913e8f4015fa858cddf496d99105e6ff803b55030ce`. `publish.py` verifies actual signatures, package names and checksums. Published version codes cannot be overwritten with different APK bytes. These are genuine newly compiled previews rather than invented historical production releases.

## Verification and operations

HTTP integration tests cover administrator sessions, origin enforcement, device enrollment/revocation, authenticated identity, idempotency, escaping and release filtering. Browser acceptance covers all public pages at 320/390/768/1440 pixels, mobile navigation, dark appearance, actual HTTPS administrator forms, mobile results and logout. Android acceptance covers signed upgrades, native navigation, larger text, history migration/search, bundled OCR, duplicate protection, PIN redaction and live gateway enrollment/upload/revocation.

Physical camera, carrier redemption, SMS confirmation and dual-SIM testing remain pending. No carrier certification is claimed. See the native repository's `PHYSICAL_ACCEPTANCE.md`.

Monitor `systemctl status matrix-ussd-gateway`, `journalctl -u matrix-ussd-gateway` and `/healthz`. Back up the SQLite database using its backup API, private runtime configuration, release metadata/APKs and the signing identity. Clearing phone history does not erase server copies; clearing app storage removes its local voucher duplicate guard.

Accepted live publication: [https://github.com/matpng/auth247/actions/runs/47580884673](https://github.com/matpng/auth247/actions/runs/47580884673). All three public APK bodies were independently downloaded and checked against their published SHA-256 values. The live Android device enrolled, uploaded idempotently and was revoked afterward.

## Timeout recovery

A 504 investigation found the busy shared host repeatedly hashing the 43.7 MB OCR APK during homepage/download requests. The API now caches verification by inode, size, modification time and change time, and rejects modified files when that fingerprint changes. Three integration tests cover this behavior and the existing authenticated flows.

Public HTML, release metadata and the three approved APKs are now generated once at publication under `/var/www/matrix-ussd-public/current` and served directly by this hostname's Nginx configuration. APK delivery is immutable and supports Nginx's normal static-file handling. The small isolated Python service continues to handle administrator sessions, device authentication, enquiry ingestion and actual backend health.

`harden_runtime.py` validates existing APK receipts, snapshots only the gateway's configuration, switches public files atomically, checks administrator/API behavior and preserves other virtual hosts, the Nginx master, DNS and containers. Future manual publication invokes this step as well. Recovery acceptance: https://github.com/matpng/auth247/actions/runs/47582981793. Repeated external page checks returned HTTP 200 in approximately 0.9–2.6 seconds despite the host load remaining above 100. Physical SIM acceptance remains separate.
