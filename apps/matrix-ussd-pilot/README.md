# Matrix USSD Gateway

Public homepage, Android release downloads, administrator login and per-device enquiry API for https://ussd.matrixpng.net. This service is isolated from TelcoCredit; it never starts its seeded accounts, databases, workers or top-up engine.

Run `python3 test_gateway.py` for HTTP acceptance checks. Runtime uses Python 3.12 standard library. Use a separate Compose project `matrix-ussd`, loopback port 18080 and persistent volume. Configure PUBLIC_ORIGIN, a high-entropy ADMIN_PASSWORD and the approved RELEASE_CERTIFICATE_SHA256 in a private .env. Keep the existing host Nginx on ports 80/443 and add only the ussd.matrixpng.net virtual host. Verify origin TLS before changing the single Cloudflare DNS record. Preserve other virtual hosts, records, containers and volumes.

The administrator signs in at /admin, creates a token per phone and can revoke each independently. Tokens are shown once; the server stores only token hashes. Android stores its token with Keystore encryption. GET /api/device checks enrollment. POST /api/results accepts bearer authentication and JSON strings id,command,status,response. The server supplies the enrolled device identity. Identical retries are idempotent; conflicting contents return 409. Only supported enquiry codes and statuses are accepted. Sharing requires an explicit action in the phone app. No remote purchases, transfers, automatic financial retries or background SMS collection are enabled.

Publish APKs with publish.py, which verifies package, signature and the pinned certificate before computing SHA-256. The latest three distinct verified version codes appear on /download and /api/releases. Release files must be writable only by release operators.

The recovered 0.3.0 prototype, 0.4.0 integration and 0.4.1 history migration fix are separate preview source snapshots being compiled on 5 December 2026. These are new preview builds, not pre-existing historical releases; expose them only after compilation, signature verification and acceptance succeed. The dedicated package net.matrixpng.ussd is separate from the preserved older com.example.ussdhelperpng app in matpng/ussd.

Physical Digicel, Vodafone and Telikom testing, dual-SIM routing, actual carrier responses and installation updates on real phones remain required before carrier certification. Emulator checks verify native launch, installation upgrades and SQLite migration. Back up the persistent data volume and signing identity. Sessions expire after one hour; maintain server and reverse proxy security updates.
