"""Write the team's shared Apple Distribution identity to $GITHUB_ENV for fastlane.

Reads ci-signing/apple-distribution.sealed (the .p12 and its password, AES-GCM encrypted under
a key derived from the App Store Connect API key; the same format as the Hostline pipeline's
ci_signing.py). Read-only: it never talks to Apple and never creates or revokes a certificate.
Needs KEY_PATH (the .p8 file) and the `cryptography` package.
"""
import base64, hashlib, hmac, json, os, sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import load_pem_private_key

key = load_pem_private_key(open(os.environ["KEY_PATH"], "rb").read(), None)
scalar = key.private_numbers().private_value.to_bytes(32, "big")
aes = hmac.new(scalar, b"visera-ci-apple-distribution-v1", hashlib.sha256).digest()

text = open(os.environ.get("SEALED_PATH", "ci-signing/apple-distribution.sealed")).read()
if not text.startswith("v1:"):
    sys.exit("::error::Unknown sealed signing format.")
blob = base64.b64decode(text[3:].strip())
try:
    payload = json.loads(AESGCM(aes).decrypt(blob[:12], blob[12:], b"v1"))
except Exception:
    sys.exit("::error::This repo's App Store Connect key does not open the sealed signing identity.")

print(f"::add-mask::{payload['p12_password']}")
print(f"Using shared Apple Distribution certificate {payload.get('cert_id')} (expires {payload.get('expires')}).")
with open(os.environ["GITHUB_ENV"], "a") as env:
    env.write(f"DIST_CERT_P12<<EOF_P12\n{payload['p12_b64']}\nEOF_P12\n")
    env.write(f"DIST_CERT_PASSWORD<<EOF_PW\n{payload['p12_password']}\nEOF_PW\n")
