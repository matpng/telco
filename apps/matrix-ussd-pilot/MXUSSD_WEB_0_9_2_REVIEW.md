# MxUSSD web 0.9.2 — 8 December 2026 (PNG)

This is a web/API update. Android remains the immutable MxUSSD 0.9.1 build 13, package net.matrixpng.ussd. Google sign-in stays disabled in both clients and the backend. The admin password/session remains required.

## Changes

- Profile requests carry the expected profile ID in addition to the HttpOnly session and CSRF protection. The ID is a consistency check, never an authentication credential. A mismatch returns 409/profile_changed. Cached older clients remain compatible.
- Client profile epochs and abort controllers reject old history/profile responses, queue acknowledgements and scan callbacks after local clearing or a profile change. Overlapping history refreshes retain the newest response.
- Tabs notify each other of profile changes using a random notification and profile ID, without names, phone numbers, PINs or cookies. Session creation/auth/logout use the Web Locks API when supported.
- Desktop browsers prepare a local phone QR code instead of claiming that a dialler opened. It contains a tel URI with the command, including a voucher PIN when applicable. No voucher/command is uploaded or saved in history or the event queue. A pinned self-hosted QR library produces it locally.
- QR display clears after two minutes, edits, profile changes, page hiding or an explicit Hide action. The time limit hides the display; it cannot revoke a photograph or copied command. Copying uses the browser clipboard only after a deliberate click, with a reminder to clear it.
- Desktop QR preparation never reserves a voucher as redeemed or opened in a dialler. Telemetry records only the enum handoff_ready and network/screen. Actual carrier results remain unconfirmed in browsers. Some phone cameras do not support USSD tel links; the native Android app is the reliable full flow.
- Scan output and progress stay bound to the initiating profile, scan and voucher network. Changes cancel obsolete output. Original image pixels and recognized text remain local.
- Device mode says Ready / Device profile. Google account wording is removed from the visible Google-disabled flow.
- Activity retry idempotency survives a web version change without rewriting append-only audit records.

## Validation

Python signature, activity, web session and device suites and the voucher policy checks run before publication. Browser acceptance uses real local OCR and independently decodes the QR pixels. The isolation test deliberately ignores AbortSignal for old history/profile requests, then releases their responses after a different tab clears and creates a new profile. Both profile details and history must stay with the replacement profile. The test also checks QR expiry and editing, and zero voucher digits in API request bodies. No voucher is redeemed by a test.

The publication workflow requires successful acceptance receipts and integrity-checked assets, then deploys only the existing MxUSSD backend and public files. It checks the admin password flow, unchanged unrelated Nginx sites/master, public asset hashes, disabled Google routes, profile binding, and retained release versions 13/12/11. Build 13 SHA-256: e206087d77cd56b22e3729ecb8a23f80cda43cb0f7b480783e41a10717e4f5ab.

## Limits carried forward

- Android real-carrier redemption, real SIM selection and network response behavior require testing on a physical phone. Emulator/browser checks cannot certify carrier success.
- Web first use needs internet. Android device mode supports offline first use.
- Existing Google-linked profiles and administrator records remain retained. Device profiles are pseudonymous installations, not verified unique people.
- Backup copies are currently private daily backups on the same VPS. An off-host backup destination has not been configured.
- Google Play automatic delivery still needs the initial Console app and listing/policy setup. The prepared Play automation instructions remain in MXUSSD_GOOGLE_PLAY_AUTOMATION.md; this web patch does not publish to Google Play.

## Published evidence

- Runtime source: matpng/telco commit 2240bd23e681fdbd3ec866b24ea8bd7b35cf9d28 (branch matrix-ussd-web-pilot).
- Successful browser/server acceptance: https://github.com/matpng/auth247/actions/runs/47961269996 (artifact 16122528638).
- Successful publication and exact public asset checks: https://github.com/matpng/auth247/actions/runs/47961487570 (artifact 16122779366).
- Native runtime/source and signed APK remain 0.9.1 build 13. Download: https://ussd.matrixpng.net/download/matrix-ussd-13.apk .
- Web: https://ussd.matrixpng.net/app . Admin: https://ussd.matrixpng.net/admin .

The shared VPS was under heavy load during publication (load average 148.38 at the initial measurement). Local TLS checks of public pages/API returned 200 in approximately 0.5–1.4 seconds after deployment. Other applications were preserved; this patch does not resolve the shared host's overall capacity pressure.
