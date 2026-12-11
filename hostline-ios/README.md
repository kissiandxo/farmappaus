# Hostline for iPhone & iPad

A SwiftUI companion app for the Hostline box. It shows live wait times, the
queue length, table status, walk-outs and alerts, and raises a notification
when a new alert fires. It suits a manager's phone or a tablet at the host
stand: the screen stays on while the app is open.

The app talks only to the on-site box (`GET /api/status`, the same endpoint as
the web dashboard). It never receives video, images or faces.

## Build

On a Mac with Xcode 15 or newer:

```bash
brew install xcodegen
cd ios
xcodegen                     # writes Hostline.xcodeproj from project.yml
open Hostline.xcodeproj
```

Set `DEVELOPMENT_TEAM` and, if needed, `PRODUCT_BUNDLE_IDENTIFIER`
(default `com.hostline.app`) in `project.yml`, then run `xcodegen` again.
Then: **Product → Archive → Distribute App → App Store Connect**, or use
`xcodebuild archive` / fastlane in CI.

Requirements: iOS 17+, iPhone and iPad.

## Using it

1. Settings → enter the box address (e.g. `192.168.1.20`; port 8080 is assumed)
   and the `HOSTLINE_API_TOKEN` if one is set.
2. The phone must be on the restaurant's network, because the box serves plain
   HTTP on the LAN (ATS `NSAllowsLocalNetworking`). iOS asks once for
   local-network permission.
3. **Demo mode** shows a sample restaurant with no box. Use it for sales demos
   and App Review.

## App Store submission notes

* **App Review access:** reviewers can't reach a customer's LAN. Tell them in the
  review notes: *"Tap 'Try the demo' on the first screen to see the app with
  sample data. In production it connects to a Hostline device on the
  restaurant's local network."*
* **Privacy label:** Data Not Collected. The app sends nothing off the local
  network and has no analytics or tracking. A privacy policy URL is still
  required.
* **Encryption:** `ITSAppUsesNonExemptEncryption = NO` is already set.
* **Category:** Business. Suggested subtitle: "Live wait times & tables".
* **Still needed before submitting:** screenshots (6.9" iPhone and 13" iPad;
  capture them in demo mode), a privacy policy URL, a support URL, and a
  description.
* **Risk:** Apple guideline 4.2 / 2.1 can reject apps that only work with
  hardware the reviewer doesn't have. Demo mode is the mitigation. Say so
  explicitly in the review notes.
