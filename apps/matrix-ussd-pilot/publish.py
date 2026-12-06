"""Verify an APK and publish metadata atomically; never manufacture release history."""
import argparse, hashlib, json, os, re, shutil, subprocess, tempfile
from pathlib import Path

def publish(apk, destination, certificate, notes, apksigner="apksigner", aapt="aapt"):
    verification = subprocess.check_output([apksigner, "verify", "--verbose", "--print-certs", str(apk)], text=True)
    fingerprints = re.findall(r"(?m)^(?:Signer #\d+|V\d+(?:\.\d+)? Signer):? certificate SHA-256 digest: ([0-9a-fA-F]{64})\s*$", verification)
    expected = certificate.replace(":", "").lower()
    if set(x.lower() for x in fingerprints) != {expected} or not re.search(r"Number of signers:\s*1\b", verification):
        raise ValueError("APK signing certificate differs from the pinned release certificate")
    badging = subprocess.check_output([aapt, "dump", "badging", str(apk)], text=True)
    match = re.search(r"package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging)
    if not match or match[1] != "net.matrixpng.ussd":
        raise ValueError("Unexpected Android package")
    package, code, version = match.groups()
    digest = hashlib.file_digest(open(apk, "rb"), "sha256").hexdigest()
    destination.mkdir(parents=True, exist_ok=True)
    name = f"matrix-ussd-{int(code)}.apk"
    metadata = dict(file=name, package=package, version=version, versionCode=int(code), sha256=digest,
                    certificateSha256=expected, size=apk.stat().st_size, notes=notes)
    target = destination / name
    if target.exists() and hashlib.file_digest(open(target, "rb"), "sha256").hexdigest() != digest:
        raise ValueError("A different APK already uses this versionCode")
    with tempfile.NamedTemporaryFile(dir=destination, delete=False) as f:
        with open(apk, "rb") as source: shutil.copyfileobj(source, f)
        temporary = Path(f.name)
    os.replace(temporary, target)
    temporary = destination / (name + ".json.tmp")
    temporary.write_text(json.dumps(metadata, indent=2) + "\n")
    os.replace(temporary, destination / (name + ".json"))
    return metadata

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("apk", type=Path)
    p.add_argument("destination", type=Path)
    p.add_argument("--certificate", required=True)
    p.add_argument("--notes", required=True)
    args = p.parse_args()
    print(json.dumps(publish(args.apk, args.destination, args.certificate, args.notes)))
