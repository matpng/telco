# Matrix USSD web pilot
Isolated from TelcoCredit's existing corporate top-up application. This is an HTTPS-only pilot, not a production-certified service.
1. Copy .env.example to .env and configure independent high-entropy secrets. Do not commit .env. Do not reuse TelcoCredit's seed credentials.
2. Run docker compose up -d --build in this folder. Check curl http://127.0.0.1:18080/healthz.
3. Configure an existing HTTPS reverse proxy to forward ussd.matrixpng.net to 127.0.0.1:18080. Verify origin TLS before configuring Cloudflare DNS; do not replace unrelated virtual hosts or global TLS settings.
4. Admin is /admin. API POST /api/results accepts bearer DEVICE_TOKEN and JSON id,device,command,status,response (all strings). Only enquiry codes are accepted. No remote execution is implemented.
5. Before publishing APKs, verify with Android apksigner and independently compare the signing certificate fingerprint with the approved key. Generate SHA-256 and place the APK and a JSON manifest in the persistent /data/releases directory: file, version, versionCode (integer), sha256, notes. Only the latest three distinct version codes with matching files and hashes are displayed. Release directory must be writable only by authorised release operators.
6. Verify live HTTP, HTTPS, login, logout, authenticated API, denied unauthenticated API, APK checksum, and all three carriers. Back up SQLite data. Do not enable real subscriber results until retention, per-device credentials, rate limits, and privacy terms are reviewed.
