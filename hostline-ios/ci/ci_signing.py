"""One Apple Distribution certificate for every CI build: created once, then reused.

  ensure <bundle-id> <outdir>   reuse (or, only if none is usable, create once) the identity,
                                find or create the bundle's App Store profile for it, and write
                                <outdir>/dist.p12 and <outdir>/app.mobileprovision
  list                          list the team's distribution certificates (read-only)
  check                         say whether this repo's key opens the stored identity, and print
                                this repo's handoff public key (read-only)
  share                         for each ci-signing/recipients/<name>.pub, encrypt the stored
                                identity to that public key as ci-signing/handoff/<name>.handoff
                                (read-only on Apple's side; creates nothing)

Where the identity lives, in order:
  1. secrets DIST_P12_B64 + DIST_P12_PASSWORD, when a person has added them;
  2. ci-signing/apple-distribution.sealed in this repo: the .p12 and its password, encrypted
     with AES-GCM under a key derived from the App Store Connect API key (KEY_PATH). Anyone able
     to open it already holds that API key, which can create certificates anyway.
  3. ci-signing/apple-distribution.handoff: the same identity, encrypted by another pipeline on
     the team (`share`) to this repo's X25519 handoff key, which is derived from this repo's App
     Store Connect key. This lets two repos with different API keys sign with ONE certificate.
A certificate is created only when none of these exists or the stored one is no longer valid; the
workflow then commits the new sealed file. This script never revokes or deletes a certificate
or a profile.

GITHUB_OUTPUT: p12_password (masked), cert_id, profile_name, profile_uuid, sealed=reused|new|secret.
Needs ASC_KEY_ID, ASC_ISSUER_ID, KEY_PATH; pip packages pyjwt and cryptography.
"""
import base64, datetime, hashlib, hmac, json, os, secrets, sys, time, urllib.error, urllib.parse, urllib.request

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

API = "https://api.appstoreconnect.apple.com"
SEALED = os.environ.get("SEALED_PATH", "ci-signing/apple-distribution.sealed")
HANDOFF = os.environ.get("HANDOFF_PATH", "ci-signing/apple-distribution.handoff")


def token():
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 900, "aud": "appstoreconnect-v1"},
                      open(os.environ["KEY_PATH"]).read(), algorithm="ES256",
                      headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def call(method, path, body=None, soft=False):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:600]
        if soft:
            return None
        hint = ""
        if e.code == 409 and path.startswith("/v1/certificates"):
            hint = (" Apple refused a new distribution certificate: the team is at its limit. Nothing was revoked. "
                    "Keep the certificates other build pipelines use, revoke one unused Apple Distribution "
                    "certificate in Certificates, Identifiers & Profiles, then re-run.")
        print(f"::error::{method} {path} returned {e.code}.{hint} {detail}")
        sys.exit(1)


def seal_key():
    return hmac.new(_asc_scalar(), b"visera-ci-apple-distribution-v1", hashlib.sha256).digest()


def _asc_scalar():
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    k = load_pem_private_key(open(os.environ["KEY_PATH"], "rb").read(), None)
    return k.private_numbers().private_value.to_bytes(32, "big")


def handoff_private():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    return X25519PrivateKey.from_private_bytes(hmac.new(_asc_scalar(), b"visera-ci-handoff-x25519-v1", hashlib.sha256).digest())


def _raw_pub(pub):
    return pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def handoff_pubkey():
    return base64.b64encode(_raw_pub(handoff_private().public_key())).decode()


def _handoff_key(shared, eph_pub, rcpt_pub):
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(hashes.SHA256(), 32, salt=eph_pub + rcpt_pub, info=b"visera-ci-handoff-v1").derive(shared)


def seal_for(payload, rcpt_b64):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
    rcpt_pub = base64.b64decode(rcpt_b64.strip())
    eph = X25519PrivateKey.generate()
    eph_pub = _raw_pub(eph.public_key())
    key = _handoff_key(eph.exchange(X25519PublicKey.from_public_bytes(rcpt_pub)), eph_pub, rcpt_pub)
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key).encrypt(nonce, json.dumps(payload).encode(), b"h1")
    return "h1:" + base64.b64encode(eph_pub + nonce + ct).decode() + "\n"


def open_handoff(text):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    if not text.startswith("h1:"):
        raise ValueError("unknown handoff format")
    blob = base64.b64decode(text[3:].strip())
    eph_pub, nonce, ct = blob[:32], blob[32:44], blob[44:]
    priv = handoff_private()
    key = _handoff_key(priv.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub, _raw_pub(priv.public_key()))
    return json.loads(AESGCM(key).decrypt(nonce, ct, b"h1"))


def stored_identity():
    """(payload or None, problem or None) from the sealed file or a handoff. Creates nothing."""
    problems = []
    for path, opener in ((SEALED, unseal), (HANDOFF, open_handoff)):
        if os.path.exists(path):
            try:
                return opener(open(path).read()), None
            except Exception as e:
                problems.append(f"{path} ({type(e).__name__})")
    return None, ("; ".join(problems) or None)


def key_fingerprint():
    return hashlib.sha256(b"fingerprint:" + seal_key()).hexdigest()[:12]


def seal(payload):
    nonce = secrets.token_bytes(12)
    ct = AESGCM(seal_key()).encrypt(nonce, json.dumps(payload).encode(), b"v1")
    return "v1:" + base64.b64encode(nonce + ct).decode() + "\n"


def unseal(text):
    if not text.startswith("v1:"):
        raise ValueError("unknown sealed format")
    blob = base64.b64decode(text[3:].strip())
    return json.loads(AESGCM(seal_key()).decrypt(blob[:12], blob[12:], b"v1"))


def distribution_certs():
    out = []
    for t in ("DISTRIBUTION", "IOS_DISTRIBUTION"):
        out += call("GET", f"/v1/certificates?filter[certificateType]={t}&limit=200")["data"]
    return out


def still_valid(cert_id):
    c = call("GET", f"/v1/certificates/{cert_id}", soft=True)
    if not c:
        return False
    exp = c["data"]["attributes"].get("expirationDate")
    if exp:
        when = datetime.datetime.fromisoformat(exp.replace("Z", "+00:00"))
        if when < datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7):
            return False
    return True


def create_identity():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Visera CI"),
                                    x509.NameAttribute(NameOID.COUNTRY_NAME, "AU")]))
           .sign(key, hashes.SHA256()))
    pem = csr.public_bytes(serialization.Encoding.PEM).decode()
    body = "".join(l for l in pem.splitlines() if "-----" not in l)
    data = call("POST", "/v1/certificates", {"data": {"type": "certificates",
                "attributes": {"certificateType": "DISTRIBUTION", "csrContent": body}}})["data"]
    cert = x509.load_der_x509_certificate(base64.b64decode(data["attributes"]["certificateContent"]))
    password = secrets.token_urlsafe(24)
    # Legacy PKCS#12 encryption: macOS `security import` cannot read the newer AES form.
    enc = (serialization.PrivateFormat.PKCS12.encryption_builder()
           .kdf_rounds(50000)
           .key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC)
           .hmac_hash(hashes.SHA1())
           .build(password.encode()))
    p12 = pkcs12.serialize_key_and_certificates(b"Visera CI Apple Distribution", key, cert, None, enc)
    return {"cert_id": data["id"], "serial": data["attributes"].get("serialNumber"),
            "p12_b64": base64.b64encode(p12).decode(), "p12_password": password,
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "expires": data["attributes"].get("expirationDate")}


def cert_id_for_p12(p12_bytes, password):
    _, cert, _ = pkcs12.load_key_and_certificates(p12_bytes, password.encode())
    serial = format(cert.serial_number, "X")
    for c in distribution_certs():
        if (c["attributes"].get("serialNumber") or "").upper().lstrip("0") == serial.lstrip("0"):
            return c["id"]
    return None


def output(name, value, mask=False):
    if mask:
        print(f"::add-mask::{value}")
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{name}={value}\n")


def identity():
    """Return (payload, source). Creates a certificate only when nothing usable exists."""
    if os.environ.get("DIST_P12_B64") and os.environ.get("DIST_P12_PASSWORD"):
        raw = base64.b64decode(os.environ["DIST_P12_B64"])
        cid = cert_id_for_p12(raw, os.environ["DIST_P12_PASSWORD"])
        if cid and still_valid(cid):
            return {"cert_id": cid, "p12_b64": os.environ["DIST_P12_B64"], "p12_password": os.environ["DIST_P12_PASSWORD"]}, "secret"
        print("::warning::The DIST_P12_B64 secret's certificate is not a valid distribution certificate any more; ignoring it.")
    payload, problem = stored_identity()
    if payload is None and problem:
        print(f"::error::The stored signing identity cannot be opened with this repo's App Store Connect key: {problem}. "
              f"Key fingerprint here: {key_fingerprint()}; handoff public key: {handoff_pubkey()}. "
              f"Have the pipeline that holds the certificate run `ci_signing.py share` for this key. Nothing was created.")
        sys.exit(1)
    if payload is not None:
        if still_valid(payload["cert_id"]):
            return payload, "reused"
        print(f"::warning::The stored certificate {payload['cert_id']} was revoked or is about to expire; creating its replacement.")
    return create_identity(), "new"


def profile_for(bundle_id, cert_id):
    q = urllib.parse.quote(bundle_id)
    bundles = [b for b in call("GET", f"/v1/bundleIds?filter[identifier]={q}&limit=20")["data"]
               if b["attributes"]["identifier"] == bundle_id]
    if not bundles:
        bundles = [call("POST", "/v1/bundleIds", {"data": {"type": "bundleIds", "attributes": {
            "identifier": bundle_id, "name": bundle_id.replace(".", " "), "platform": "IOS"}}})["data"]]
    bundle = bundles[0]
    names = set()
    for p in call("GET", f"/v1/bundleIds/{bundle['id']}/profiles?limit=200")["data"]:
        a = p["attributes"]
        names.add(a.get("name"))
        if a.get("profileType") != "IOS_APP_STORE" or a.get("profileState") != "ACTIVE":
            continue
        certs = call("GET", f"/v1/profiles/{p['id']}/relationships/certificates?limit=50")["data"]
        if any(c["id"] == cert_id for c in certs):
            return p, "reused"
    name = f"{bundle_id} App Store CI"
    n = 2
    while name in names:
        name = f"{bundle_id} App Store CI {n}"
        n += 1
    p = call("POST", "/v1/profiles", {"data": {"type": "profiles",
             "attributes": {"name": name, "profileType": "IOS_APP_STORE"},
             "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle["id"]}},
                               "certificates": {"data": [{"type": "certificates", "id": cert_id}]}}}})["data"]
    return p, "new"


def list_certs():
    print(f"App Store Connect key fingerprint: {key_fingerprint()}")
    certs = distribution_certs()
    print(f"Distribution certificates on the team: {len(certs)}")
    for c in certs:
        a = c["attributes"]
        print(f"  {c['id']}  {a.get('certificateType')}  {a.get('displayName') or a.get('name')}  expires {a.get('expirationDate')}")
    return certs


def ensure(bundle_id, outdir):
    os.makedirs(outdir, exist_ok=True)
    payload, source = identity()
    if source == "new":
        os.makedirs(os.path.dirname(SEALED) or ".", exist_ok=True)
        with open(SEALED, "w") as f:
            f.write(seal(payload))
        print(f"Created ONE Apple Distribution certificate ({payload['cert_id']}) and sealed it in {SEALED}; later builds reuse it.")
    else:
        print(f"Reusing Apple Distribution certificate {payload['cert_id']} ({source}).")
    with open(os.path.join(outdir, "dist.p12"), "wb") as f:
        f.write(base64.b64decode(payload["p12_b64"]))
    profile, how = profile_for(bundle_id, payload["cert_id"])
    with open(os.path.join(outdir, "app.mobileprovision"), "wb") as f:
        f.write(base64.b64decode(profile["attributes"]["profileContent"]))
    print(f"App Store profile '{profile['attributes']['name']}' ({how}).")
    others = [c for c in list_certs() if c["id"] != payload["cert_id"]]
    if others:
        print(f"Other valid distribution certificates: {len(others)}. Left alone: other build pipelines may sign with them.")
    output("p12_password", payload["p12_password"], mask=True)
    output("cert_id", payload["cert_id"])
    output("profile_name", profile["attributes"]["name"])
    output("profile_uuid", profile["attributes"]["uuid"])
    output("sealed", source)


def check():
    print(f"App Store Connect key fingerprint: {key_fingerprint()}")
    print(f"Handoff public key (safe to share): {handoff_pubkey()}")
    payload, problem = stored_identity()
    if payload is None:
        if problem:
            print(f"::warning::Stored identity does not open with this key: {problem}. An upload would stop without creating anything.")
        else:
            print(f"No stored identity here; the first upload would create one certificate.")
        return
    ok = still_valid(payload["cert_id"])
    print(f"Stored identity opens: certificate {payload['cert_id']}, {'valid' if ok else 'NOT valid'}; uploads will reuse it.")


def share(recipients="ci-signing/recipients", outdir="ci-signing/handoff"):
    payload, problem = stored_identity()
    if payload is None:
        print(f"::error::No stored identity this key can open ({problem or 'none here'}). Nothing shared.")
        sys.exit(1)
    if not still_valid(payload["cert_id"]):
        print(f"::error::The stored certificate {payload['cert_id']} is not valid any more. Nothing shared.")
        sys.exit(1)
    os.makedirs(outdir, exist_ok=True)
    names = sorted(n for n in os.listdir(recipients) if n.endswith(".pub")) if os.path.isdir(recipients) else []
    for n in names:
        pub = open(os.path.join(recipients, n)).read().strip()
        if len(base64.b64decode(pub)) != 32:
            print(f"::warning::{n} is not an X25519 public key; skipped.")
            continue
        out = os.path.join(outdir, n[:-4] + ".handoff")
        with open(out, "w") as f:
            f.write(seal_for(payload, pub))
        print(f"Shared certificate {payload['cert_id']} with {n[:-4]} -> {out}")
    if not names:
        print(f"No recipients in {recipients}.")


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        list_certs()
    elif len(sys.argv) >= 2 and sys.argv[1] == "check":
        check()
    elif len(sys.argv) >= 2 and sys.argv[1] == "share":
        share()
    elif len(sys.argv) == 4 and sys.argv[1] == "ensure":
        ensure(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
        sys.exit(2)
