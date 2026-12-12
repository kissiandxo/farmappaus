"""Make TestFlight builds reach the iPhone that already shows another app from this team.

TestFlight shows an app on a phone only when the Apple ID signed in there is a tester of
that app and has accepted its invitation. This script:

  1. finds the Apple ID(s) that accepted or installed the reference app (default
     "Farm Direct"): that is the account on the phone,
  2. for each target app (bundle IDs on the command line):
       - lists the newest builds (processing, export compliance, internal state) and
         answers export compliance (no non-exempt encryption) where Apple still asks,
       - makes sure an internal group with access to every build exists,
       - adds those Apple IDs to it and sends each a TestFlight invitation,
       - prints each tester's state for the app.

Internal testers must be App Store Connect users and need no beta review.
This repository is public, so emails are printed as first letter of name and domain only.
Creates or revokes no certificate and changes no signing.

Usage: asc_testers_reach.py <bundle-id> [<bundle-id> ...]
Env: ASC_KEY_ID, ASC_ISSUER_ID, KEY_PATH; optional REFERENCE_APP (app name).
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request

import jwt

API = "https://api.appstoreconnect.apple.com"
GROUP = "Phoenix"  # internal group, created only when the app has no internal all-builds group
REACHED = ("ACCEPTED", "INSTALLED")


def token():
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 900, "aud": "appstoreconnect-v1"},
                      open(os.environ["KEY_PATH"]).read(), algorithm="ES256",
                      headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def call(method, path, body=None, soft=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        # Apple's error text can echo the email that was sent; keep it out of the public log.
        detail = e.read().decode(errors="replace")
        try:
            errs = json.loads(detail).get("errors", [])
            detail = "; ".join(f"{x.get('code')}: {x.get('title')}" for x in errs) or detail[:200]
        except ValueError:
            detail = detail[:200]
        level = "warning" if soft else "error"
        print(f"::{level}::{method} {path.split('?')[0]} returned {e.code}: {detail}")
        if soft:
            return None
        sys.exit(1)


def mask(email):
    user, _, domain = (email or "").partition("@")
    return f"{user[:1]}***@{domain[:1]}***" if domain else "(no email)"


def group_testers(group_id):
    return (call("GET", f"/v1/betaGroups/{group_id}/betaTesters?limit=200", soft=True) or {"data": []})["data"]


def main(bundle_ids):
    apps = call("GET", "/v1/apps?limit=200")["data"]
    print(f"This key sees {len(apps)} apps.")
    # Only this family's apps (their names and bundle IDs are already in public code).
    for a in apps:
        aa = a["attributes"]
        if any(w in f"{aa.get('name')} {aa.get('bundleId')}".lower() for w in ("visera", "hostline", "vision")):
            print(f"  {aa.get('name')} ({aa.get('bundleId')}) sku={aa.get('sku')}")

    users = call("GET", "/v1/users?limit=200")["data"]
    user_by_email = {(u["attributes"].get("username") or "").lower(): u for u in users}
    print("App Store Connect users: " + ", ".join(
        f"{mask(e)} [{','.join(u['attributes'].get('roles', []))}]" for e, u in user_by_email.items()))

    # 1. The Apple ID(s) that already see the reference app on a phone.
    ref_name = (os.environ.get("REFERENCE_APP") or "Farm Direct").strip()
    ref = next((a for a in apps if (a["attributes"].get("name") or "").lower() == ref_name.lower()), None)
    reached, seen_on_ref = {}, {}
    if not ref:
        print(f"::warning::Reference app '{ref_name}' is not visible to this key.")
    else:
        print(f"{ref_name} TestFlight testers:")
        for g in (call("GET", f"/v1/apps/{ref['id']}/betaGroups?limit=50", soft=True) or {"data": []})["data"]:
            ga = g["attributes"]
            for t in group_testers(g["id"]):
                ta = t["attributes"]
                email = (ta.get("email") or "").lower()
                print(f"  {ga.get('name')} (internal={ga.get('isInternalGroup')}): {mask(email)} "
                      f"state={ta.get('state')} inviteType={ta.get('inviteType')}")
                if email:
                    seen_on_ref[email] = ta.get("state")
                    if ta.get("state") in REACHED:
                        reached[email] = ta.get("state")
    if reached:
        targets = sorted(reached)
        why = f"accepted or installed {ref_name}"
    else:
        # No accepted state reported: use every team user who is a tester of the reference app.
        targets = sorted(e for e in seen_on_ref if e in user_by_email)
        why = f"team users who are testers of {ref_name} (no accepted state reported)"
    print(f"Apple IDs to add: {', '.join(mask(e) for e in targets) or 'none'} ({why})")
    for e in targets:
        if e not in user_by_email:
            print(f"::warning::{mask(e)} is not an App Store Connect user, so it cannot be an internal tester "
                  f"(external testing needs Apple's beta review of each build).")

    # 2. Each target app.
    for bid in bundle_ids:
        app = next((a for a in apps if a["attributes"].get("bundleId") == bid), None)
        print(f"\n=== {bid} ===")
        if not app:
            print(f"::error::This key cannot see an app with bundle ID {bid}.")
            continue
        app_id = app["id"]
        print(f"  app: {app['attributes'].get('name')}")
        builds = call("GET", f"/v1/builds?filter[app]={app_id}&sort=-uploadedDate&limit=5&include=buildBetaDetail")
        details = {d["id"]: d["attributes"] for d in builds.get("included", []) if d["type"] == "buildBetaDetails"}
        if not builds["data"]:
            print("::error::No builds have reached App Store Connect for this app.")
        for b in builds["data"]:
            a = b["attributes"]
            did = (b.get("relationships", {}).get("buildBetaDetail", {}).get("data") or {}).get("id")
            d = details.get(did, {})
            print(f"  build {a.get('version')}: processing={a.get('processingState')} expired={a.get('expired')} "
                  f"nonExemptEncryption={a.get('usesNonExemptEncryption')} internal={d.get('internalBuildState')} "
                  f"external={d.get('externalBuildState')}")
            if a.get("processingState") == "VALID" and a.get("usesNonExemptEncryption") is None:
                if call("PATCH", f"/v1/builds/{b['id']}", {"data": {"type": "builds", "id": b["id"],
                        "attributes": {"usesNonExemptEncryption": False}}}, soft=True) is not None:
                    print("    -> answered export compliance (no non-exempt encryption)")

        groups = (call("GET", f"/v1/apps/{app_id}/betaGroups?limit=50", soft=True) or {"data": []})["data"]
        for g in groups:
            ga = g["attributes"]
            print(f"  group '{ga.get('name')}': internal={ga.get('isInternalGroup')} "
                  f"allBuilds={ga.get('hasAccessToAllBuilds')} testers={len(group_testers(g['id']))}")
        internal = next((g for g in groups if g["attributes"].get("isInternalGroup")
                         and g["attributes"].get("hasAccessToAllBuilds")), None)
        if not internal:
            internal = call("POST", "/v1/betaGroups", {"data": {"type": "betaGroups",
                "attributes": {"name": GROUP, "isInternalGroup": True, "hasAccessToAllBuilds": True},
                "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}})["data"]
            print(f"  -> created internal group '{GROUP}' with every build")
        gname = internal["attributes"].get("name")
        in_group = {(t["attributes"].get("email") or "").lower(): t for t in group_testers(internal["id"])}

        for email in targets:
            if email not in user_by_email:
                continue
            u = user_by_email[email]["attributes"]
            tester = in_group.get(email)
            if not tester:
                r = call("POST", "/v1/betaTesters", {"data": {"type": "betaTesters",
                    "attributes": {"email": email, "firstName": u.get("firstName") or "", "lastName": u.get("lastName") or ""},
                    "relationships": {"betaGroups": {"data": [{"type": "betaGroups", "id": internal["id"]}]}}}}, soft=True)
                if r is None:
                    found = (call("GET", f"/v1/betaTesters?filter[email]={urllib.parse.quote(email)}&limit=5", soft=True)
                             or {"data": []})["data"]
                    if found and call("POST", f"/v1/betaGroups/{internal['id']}/relationships/betaTesters",
                                      {"data": [{"type": "betaTesters", "id": found[0]["id"]}]}, soft=True) is not None:
                        r = {"data": found[0]}
                if r is None:
                    print(f"::error::Could not add {mask(email)} to '{gname}'.")
                    continue
                tester = r["data"]
                print(f"  -> added {mask(email)} to '{gname}'")
            if os.environ.get("RESEND_INVITES", "1") != "1" and email in in_group:
                print(f"  {mask(email)} is already in '{gname}' (invitation not re-sent)")
                continue
            inv = call("POST", "/v1/betaTesterInvitations", {"data": {"type": "betaTesterInvitations",
                "relationships": {"app": {"data": {"type": "apps", "id": app_id}},
                                  "betaTester": {"data": {"type": "betaTesters", "id": tester["id"]}}}}}, soft=True)
            print(f"  -> TestFlight invitation {'sent' if inv is not None else 'not sent (see warning)'} to {mask(email)}")

        print(f"  testers of '{gname}' now:")
        for t in group_testers(internal["id"]):
            ta = t["attributes"]
            print(f"    {mask(ta.get('email'))}: state={ta.get('state')} inviteType={ta.get('inviteType')}")

        if bid in (os.environ.get("PUBLIC_LINK") or "").split():
            public_link(app, apps, user_by_email)


# Test information for apps that get a public link (external testing, after Apple's beta review).
PUBLIC_TEXTS = {
    "com.hostline.app": {
        "description": (
            "Hostline shows a restaurant's floor live: who is waiting and for how long, which tables "
            "are free, and an alert before a guest walks out. Tap 'Try the demo' on the first screen to "
            "see a sample restaurant with invented data, or connect to the Hostline box in your venue."),
        "whats_new": "Tap 'Try the demo' and check the wait list, the tables and the walk-out alerts. Send feedback from TestFlight.",
        "notes": (
            "No account or hardware is needed for review: on the first screen tap 'Try the demo'. The app then "
            "shows a sample restaurant with invented data that changes every few minutes. In real use it connects "
            "to the Hostline box on the restaurant's own network, which reviewers cannot reach. Hostline only "
            "receives counts and wait times, never video, photos or faces."),
        "privacy_url": "https://visera-vision.vercel.app/#privacy",
        "marketing_url": "https://visera-vision.vercel.app",
    },
}
PUBLIC_GROUP = "Public link"


def public_link(app, apps, user_by_email):
    """External group with a public link holding the newest build, submitted for beta review once."""
    bid, app_id = app["attributes"]["bundleId"], app["id"]
    texts = PUBLIC_TEXTS.get(bid)
    if not texts:
        print(f"::warning::No public-link texts for {bid}; skipped.")
        return
    locale = app["attributes"].get("primaryLocale") or "en-AU"
    owner = next((u for u in user_by_email.values() if "ACCOUNT_HOLDER" in u["attributes"].get("roles", [])), None)
    oa = (owner or {}).get("attributes", {})
    owner_email = oa.get("username") or ""

    # Test information: description, feedback email, privacy policy and marketing URLs.
    locs = (call("GET", f"/v1/apps/{app_id}/betaAppLocalizations?limit=20", soft=True) or {"data": []})["data"]
    mine = next((l for l in locs if l["attributes"].get("locale") == locale), locs[0] if locs else None)
    have = (mine or {}).get("attributes", {})
    attrs = {"description": texts["description"], "feedbackEmail": have.get("feedbackEmail") or owner_email or None,
             "privacyPolicyUrl": have.get("privacyPolicyUrl") or texts["privacy_url"],
             "marketingUrl": have.get("marketingUrl") or texts["marketing_url"]}
    attrs = {k: v for k, v in attrs.items() if v}
    if mine:
        call("PATCH", f"/v1/betaAppLocalizations/{mine['id']}", {"data": {"type": "betaAppLocalizations",
             "id": mine["id"], "attributes": attrs}}, soft=True)
    else:
        call("POST", "/v1/betaAppLocalizations", {"data": {"type": "betaAppLocalizations",
             "attributes": {"locale": locale, **attrs},
             "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}}, soft=True)
    print(f"  test information ({locale}): description, feedback email {mask(attrs.get('feedbackEmail'))}, "
          f"privacy policy {'set' if attrs.get('privacyPolicyUrl') else 'MISSING'}")

    # Beta review contact: keep what is there, otherwise copy from another app on the team.
    detail = call("GET", f"/v1/apps/{app_id}/betaAppReviewDetail")["data"]
    da = detail["attributes"]
    keys = ("contactFirstName", "contactLastName", "contactPhone", "contactEmail")
    contact = {k: da.get(k) for k in keys}
    if not all(contact.values()):
        for o in apps:
            if o["id"] == app_id:
                continue
            od = ((call("GET", f"/v1/apps/{o['id']}/betaAppReviewDetail", soft=True) or {}).get("data") or {}).get("attributes", {})
            if od.get("contactPhone"):
                for k in keys:
                    contact[k] = contact[k] or od.get(k)
                print(f"  review contact copied from another app on the team")
                break
    contact["contactEmail"] = contact["contactEmail"] or owner_email
    contact["contactFirstName"] = contact["contactFirstName"] or oa.get("firstName")
    contact["contactLastName"] = contact["contactLastName"] or oa.get("lastName")
    patch = {k: v for k, v in contact.items() if v}
    patch.update({"demoAccountRequired": False, "notes": texts["notes"]})
    call("PATCH", f"/v1/betaAppReviewDetails/{detail['id']}", {"data": {"type": "betaAppReviewDetails",
         "id": detail["id"], "attributes": patch}}, soft=True)
    missing = [k for k in keys if not patch.get(k)]
    print(f"  review contact: " + ("complete" if not missing else f"MISSING {', '.join(missing)}"))

    # Newest processed build, its What to Test, the group and the review submission.
    builds = call("GET", f"/v1/builds?filter[app]={app_id}&filter[processingState]=VALID&sort=-uploadedDate&limit=1")["data"]
    if not builds:
        print("::error::No processed build to share.")
        return
    build = builds[0]
    blocs = (call("GET", f"/v1/builds/{build['id']}/betaBuildLocalizations?limit=20", soft=True) or {"data": []})["data"]
    bl = next((l for l in blocs if l["attributes"].get("locale") == locale), None)
    if bl:
        call("PATCH", f"/v1/betaBuildLocalizations/{bl['id']}", {"data": {"type": "betaBuildLocalizations",
             "id": bl["id"], "attributes": {"whatsNew": texts["whats_new"]}}}, soft=True)
    else:
        call("POST", "/v1/betaBuildLocalizations", {"data": {"type": "betaBuildLocalizations",
             "attributes": {"locale": locale, "whatsNew": texts["whats_new"]},
             "relationships": {"build": {"data": {"type": "builds", "id": build["id"]}}}}}, soft=True)

    groups = (call("GET", f"/v1/apps/{app_id}/betaGroups?limit=50", soft=True) or {"data": []})["data"]
    group = next((g for g in groups if g["attributes"]["name"] == PUBLIC_GROUP), None)
    if not group:
        group = call("POST", "/v1/betaGroups", {"data": {"type": "betaGroups", "attributes": {
            "name": PUBLIC_GROUP, "publicLinkEnabled": True, "publicLinkLimitEnabled": True, "publicLinkLimit": 25,
            "feedbackEnabled": True}, "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}})["data"]
        print(f"  -> created external group '{PUBLIC_GROUP}' with a public link (limit 25 testers)")
    elif not group["attributes"].get("publicLinkEnabled"):
        group = call("PATCH", f"/v1/betaGroups/{group['id']}", {"data": {"type": "betaGroups", "id": group["id"],
                     "attributes": {"publicLinkEnabled": True}}})["data"]
    call("POST", f"/v1/betaGroups/{group['id']}/relationships/builds", {"data": [{"type": "builds", "id": build["id"]}]}, soft=True)

    sub = call("GET", f"/v1/betaAppReviewSubmissions?filter[build]={build['id']}&limit=1", soft=True) or {"data": []}
    state = sub["data"][0]["attributes"].get("betaReviewState") if sub["data"] else None
    if state is None:
        r = call("POST", "/v1/betaAppReviewSubmissions", {"data": {"type": "betaAppReviewSubmissions",
                 "relationships": {"build": {"data": {"type": "builds", "id": build["id"]}}}}}, soft=True)
        state = ((r or {}).get("data") or {}).get("attributes", {}).get("betaReviewState") or (
            "submission refused (see warning)" if r is None else "submitted")
    print(f"  build {build['attributes'].get('version')}: beta review {state}")
    link = call("GET", f"/v1/betaGroups/{group['id']}")["data"]["attributes"].get("publicLink")
    print(f"  PUBLIC LINK: {link or '(Apple shows it once the build passes beta review)'}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: asc_testers_reach.py <bundle-id> [<bundle-id> ...]")
    main(sys.argv[1:])
