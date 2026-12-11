"""One Apple Distribution certificate for every CI build: created once, then reused.

  ensure <bundle-id> <outdir>   reuse (or, only if none is usable, create once) the identity,
                                find or create the bundle's App Store profile for it, and write
                                <outdir>/dist.p12 and <outdir>/app.mobileprovision
  list                          list the team's distribution certificates (read-only)

Where the identity lives, in order:
  1. secrets DIST_P12_B64 + DIST_P12_PASSWORD, when a person has added them;
  2. ci-signing/apple-distribution.sealed in this repo: the .p12 and its password, encrypted
     with AES-GCM under a key derived from the App Store Connect API key (KEY_PATH). Anyone able
     to open it already holds that API key, which can create certificates anyway.
A certificate is created only when neither exists or the stored one is no longer valid; the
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
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    k = load_pem_private_key(open(os.environ["KEY_PATH"], "rb").read(), None)
    raw = k.private_numbers().private_value.to_bytes(32, "big")
    return hmac.new(raw, b"visera-ci-apple-distribution-v1", hashlib.sha256).digest()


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
    if os.path.exists(SEALED):
        try:
            payload = unseal(open(SEALED).read())
        except Exception as e:
            print(f"::error::{SEALED} cannot be opened with this repo's App Store Connect key ({type(e).__name__}). "
                  f"Key fingerprint here: {key_fingerprint()}. Nothing was created.")
            sys.exit(1)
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


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "list":
        list_certs()
    elif len(sys.argv) == 4 and sys.argv[1] == "ensure":
        ensure(sys.argv[2], sys.argv[3])
    else:
        print(__doc__)
        sys.exit(2)
