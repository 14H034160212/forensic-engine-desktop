# Releasing (and the checks that stop bad builds reaching a user)

A real user hit two bugs in v0.7.1 that any "install it and look once" pass would have caught: the app
reported a stale version and nagged to update, and the in-app download page showed untranslated Chinese.
These were shipped because every check was component-level; nobody launched the finished app as a user.
This file is the guard against that.

## To cut a release
1. Land the changes on `master` (PR + review).
2. Decide the version (semver). Do NOT hand-edit versions — the tag is the source of truth:
   - CI sets `tauri.conf.json` version AND bakes `forensic_app/VERSION` from the tag.
3. Tag and push: `git tag -a vX.Y.Z -m "..." && git push origin vX.Y.Z`.
4. CI (`build-installers.yml`) builds installers, runs the pre-release gates, and publishes the GitHub Release.
5. **Then do the human smoke pass below before sending the link to anyone.**

## Automated pre-release gates (in build-installers.yml, block the release if they fail)
- **Version is correct end-to-end**: the packaged sidecar is launched and `/api/version` must equal the tag
  (catches the stale-VERSION bug — a build that would wrongly tell users they're out of date).
- **No visible Chinese**: `static/*.html` must be English-only, and the `/download` page's `.zh` spans must
  stay hidden (`.zh{display:none}`). The app is English-facing; Chinese belongs only in hidden spans.

## Human smoke pass (2 minutes, before sending to a user) — the step that was missing
On at least the platform you're sending to, actually INSTALL the published installer and LOOK:
- [ ] The app launches and the top shows the version you just released (no "update available" nag on a fresh install).
- [ ] First screen renders in English — no stray Chinese, no broken text.
- [ ] Open the /download page (and any "Get the app" link): English only, links resolve.
- [ ] Run one analysis end to end (upload the sample, tick "Deep staged reasoning", get a report).
- [ ] Upgrade test: install over the previous version with the app open — it should upgrade or tell the user
      clearly to close the app. (CI's test-windows-upgrade.yml covers the uninstall-hook path.)

Only after this pass: update the Drive folders and send the link.
