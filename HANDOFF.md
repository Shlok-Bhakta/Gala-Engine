# Gala Engine handoff, 2026-10-04

Another agent used Gala from Linux and filed six complaints. This session fixed five of them, the sixth was dropped on purpose (see below), and it also added a build queue, Mac cleanup, and a code review pass. That work and the follow-through are now committed and pushed in `fdaacfc` on `main`.

## Follow-up: delivery of an existing IPA

The owner asked for agents to control their own build cycle and use Gala only for signing and delivery. This follow-up implements that flow and makes skill updates part of the working instructions.

- `gala push /path/to/app.ipa` is an alias for `gala publish`. Both accept an explicit IPA from any directory without `ios-build.sh` or `ios-test.sh`. They only prepare storage, upload, sign on the Mac, and publish with the existing notification path. They never sync source, test, or build.
- Existing Gala projects keep their delivery identity. Without a recipe, the current directory identifies the delivery and stores `.gala/` results. `--name my-app` gives a stable name across directories or machines. Omitting the IPA still selects the latest Gala build and requires a recipe project.
- Publishing now takes the same client lock as building, validates input before contacting the worker, and records prepare/upload/publish timings. `--json` works for both command names on success and failure.
- Six new publish regression tests cover external IPAs, recipe identity, latest-artifact selection, invalid input, JSON errors, and no-argument behavior. Queue tests now mock the Xcode identity so the worker unit tests can run on Linux too. The Mac and crabcake each pass all 22 Python tests. APNs passes all 4 Node tests on the Mac.
- `gala doctor` passed from this Mac and crabcake. The UIKitHello build passed. Crabcake then pushed its IPA from `/tmp/gala-existing-ipa.0rIpQk`, which contains no build or test recipes. Delivery took 1.4 seconds, and an HTTPS download of the signed IPA matched its SHA-256. Device installation and launch were not checked.
- Validation delivery: `https://shloks-macbook-air.taildb44.ts.net/gala/uikithello-existing-ipa-validation/`. Detailed result: `/Volumes/BlenderBuild/gala-engine/existing-ipa-validation-result.json`. This is an ordinary delivery and expires after 48 hours.
- Updated the README and `~/.agents/skills/gala-engine/SKILL.md` with the existing-IPA workflow. The skill now requires documenting Gala behavior changes and syncing the changed skill to crabcake, checking hashes, and recording offline clients here. The skill validator passed on crabcake.
- Copied the changed CLI, README, publish and queue tests, and this handoff to crabcake. Synced the Gala skill to crabcake and kiwi, with matching SHA-256 hashes. The Mac CLI symlink already points to this checkout. ThinkPad timed out over SSH and still needs the updated CLI and skill when online.
- These changes use the existing worker API and signing path, so the running Mac service needed no restart. Its service.py snapshot still contains the prior CLI code; copy the current `bin/gala` there when doing the next service deployment. This section records the earlier follow-up. It is now committed along with the handoff follow-through. Crabcake's previous copied changes are preserved in a named stash.

## Handoff follow-through

The owner asked to continue the older next steps as well as the existing-IPA request.

- Added the simulator and helper reaper to startup and hourly housekeeping. `SIMULATOR_MAX_AGE` is 12 hours. It uses simctl's `lastBootedAt`, with persisted first-observation fallback. A queue lock prevents a Gala job starting during cleanup, and publishing also prevents cleanup. Old orphaned helpers must have unchanged CPU usage between checks, belong to this user, have no live children, and still match their original PID/start time before termination. Includes Xcode's newer `SWBBuildService` name. Every action is logged; cleanup errors do not stop the worker.
- Deployed the reaper and observed it shut down the two old simulators and close Simulator.app. The Mac's internal free space rose to 53 GB. The refreshed doctor and UIKitHello build passed. After the final worker deployment, doctor and UIKitHello passed again. Crabcake verified publishing, the dashboard list, the OTA manifest, the signed IPA HTTPS download and checksum, and completed transfer status through the refactored installer. The running worker matches the repository CLI byte for byte.
- Tried launchd with external stdout/stderr, which failed with EX_CONFIG. Tried a local diagnostic log, which let Python start, but a process sample showed it hanging in `open` while reading the USB `service.py`. The TCC entry still names an older Homebrew Python version. Requested Full Disk Access for `/opt/homebrew/bin/python3` from the owner. Restored the manual service while that setting is pending. The plist keeps `/dev/null` for startup; Python now redirects its own stdout/stderr to external `service.log` after checking volume access. Pending retry after the setting changes.
- Removed repeated installer expiry logic, extracted project-list/manifest/file-streaming helpers, and cached Tailscale DNS for 60 seconds. Legacy `/build` and `/test` endpoints and `build.lock` stay until ThinkPad is updated, as the older handoff requires.
- Updated the recipes in MB-Notes, MB-Document-Scanner, MB-converter, MB-converter-feature-block, MB-Music-Tools, MB-Rice, QR-Scanner, d-zero, and keyboard-test. Xcodebuild package caches now stay beside Gala's DerivedData on the external volume. Gala-only recipes require `GALA_BUILD_DIR` instead of falling back to internal scratch. Notes and Document Scanner create temporary iPhone simulators and shut down/delete them on success, failure, or a handled signal. QR Scanner's archive script still supports CI without Gala and places the package cache beside its selected DerivedData.
- All 12 changed recipe files passed shell syntax checks. Temporary-device cleanup and preservation of xcodebuild's exit status passed with statuses 0 and 7 for both Notes and Document Scanner. The real Document Scanner Gala test passed in 106.6 seconds. Native Gala passed its typecheck/bundle gate and built an unsigned device IPA. The extra full Notes validation was cancelled after about 14 minutes in the compiler, with no compiler diagnostic. Its temporary simulator was deleted, and the command recorded cancellation as exit code 130. Notes full app tests remain unverified; simulator lifecycle and shell syntax checks passed.
- Current repo checks pass 34 Python tests and 4 Node APNs tests. Worker tests now close recipe stdout pipes, eliminating the earlier ResourceWarnings. Crabcake pulled `fdaacfc` with a clean checkout and also passed all 34 Python tests. Its prior copied work is saved as `stash@{0}`, named `gala-handoff-before-clean-sync-2026-10-04`. The updated Gala skill documents worker upkeep, recipes, upgrade precautions, and skill synchronization. Its SHA-256 matches on this Mac, crabcake, and kiwi. The skill validator passed.
- App recipe edits are in their own local checkouts. Several recipes are ignored local configuration; other app source changes were preserved. Do not commit or reset unrelated app work.

## What changed

Most worker and CLI changes are in `bin/gala`. The current snapshot is deployed as `/Volumes/BlenderBuild/gala-engine/service.py`. The worker runs manually until macOS access is fixed for launchd.

- **Build queue.** The Mac runs one job at a time across every project and client, because it has 8 GB of RAM. Clients print their queue position and what is ahead of them, then stream the log live. `gala queue` shows what is running. Ctrl-C or killing the client cancels its job. If a client vanishes, the Mac drops its queued job after 2 minutes and stops its running job after 5.
- **Timings and `--json`.** Every project command ends with a timing line for prepare, sync, queue, test, build, fetch, and publish. With `--json`, stdout is a single object and progress goes to stderr. That object is also saved to `.gala/last-result.json`.
- **Test caching.** `deliver` and `--gate` skip `ios-test.sh` when the client source and the Xcode version are unchanged since the last pass. `--retest` forces it. An explicit `gala test` always runs.
- **`gala exec -- '<cmd>'`.** Runs a command in the Mac mirror and fetches anything written to `$GALA_ARTIFACT_DIR`. A round trip is about 3 s from crabcake.
- **Device reports.** Copy `examples/GalaReporter/GalaReporter.swift` into an app. It sends console output, screenshots, and crash diagnostics to `/gala/<project>/report`. `gala reports` fetches them. Mac signing writes `GalaReportURL` into the app's `Info.plist`. The upload was tested over Tailscale HTTPS, and the Swift file type-checks, but it has not run inside a real app yet.
- **Quiet delivery.** `gala deliver` prints `Delivered <app> build N: <url>` and nothing about notifications, as requested.
- **Metal.** `xcrun metal` was failing even though Xcode listed the component as installed. Running `xcodebuild -downloadComponent MetalToolchain` fixed it. `gala doctor` now checks Metal, free disk space, and the queue.
- **Mac cleanup.**
  - Scratch directories are wiped when the service starts.
  - Mirrors unused for 21 days are deleted.
  - The Mac keeps 50 logs, 20 crashes, and 20 screenshots per project.
  - `service.log` is trimmed at 20 MB.
  - The module cache is cleared when Xcode changes.
  - Jobs get `TMPDIR`, the clang module cache, and a fixed `PATH`, with the first two on the external volume.
- **Review fixes.**
  - Build numbers are tracked per bundle ID in `build-numbers.json`.
  - Publishes run one at a time, and `current.json` is written atomically.
  - A push failure can no longer fail a finished delivery.
  - The client reuses one SSH connection.
  - A second service instance fails before touching scratch directories.
  - `gala run` checks its USB tools before building.
  - IPAs in subfolders are found.
  - Expired web push subscriptions are removed.
- **Tests.** `tests/test_queue.py` is new. `python3 -m unittest discover -s tests` passes 16 of 16, and `node --test mac/apns.test.js` passes 4 of 4.
- **Docs.** The README covers all of the above. The shared skill at `~/.agents/skills/gala-engine/SKILL.md` was rewritten short and synced to the Mac, crabcake, and kiwi.

## Where things are installed

| Machine | CLI | Skill |
|---|---|---|
| Mac | `~/.local/bin/gala` is a symlink to this repo | updated |
| crabcake | clean `main` checkout updated by `git pull --ff-only`; earlier copied work preserved in stash | updated |
| kiwi | no CLI | updated |
| ThinkPad | old version; it was off | not updated |

## Storage

The internal disk went from 21 GB free to 50 GB free.

Deleted:

| Item | Size |
|---|---|
| Xcode DerivedData | 17 GB |
| `$TMPDIR/mbnotes-test` | 3 GB |
| SwiftPM cache | 2.6 GB |
| npm and npx caches | 2.1 GB |
| bun cache | 1.9 GB |
| clang ModuleCache | 1.1 GB |
| Homebrew old versions | 1 GB |
| Old Playwright browsers | 0.5 GB |
| An old T3 installer | 0.1 GB |
| `/private/tmp` entries older than 2 days | not sized |

Left alone:

| Item | Size | Reason |
|---|---|---|
| 18 simulator devices | 41 GB | two were booted and in use |
| `/private/tmp` agent scratch from the last 2 days | about 12 GB | other sessions may be using it |
| watchOS 26.5 runtime | 7 GB | needs the owner's call |
| Trash | 1 GB | needs the owner's call |
| `~/.t3` backups and `~/.codex/sessions` | 2 GB | could be moved to the external drive |
| `/Library/Developer/CommandLineTools` | 1.9 GB | needs sudo |

Gala's own data is on the external drive. Internal-disk use from Gala now comes mostly from project test scripts that boot simulators: mb-notes and mb-document-scanner pick the 6 GB iPad Pro 13.

## Decisions made

- **Notification counts.** The client does not report who was notified. Agents only learn that the build was delivered and get the install URL.
- **Native app notifications.** Skipped for now. The owner will use the web app's push from the phone's Home Screen. The blocker, for whenever this comes back: the push-enabled profile for `com.galaengine.app` was made with a certificate whose private key is not in the Mac keychain. Regenerate the profile with the current dev cert (`C5289232…`) to unblock it.

## Remaining steps

2026-10-08 access verification: browser authentication now succeeds. Screensharingd logged `authResult = 0` and viewer initialization at 00:22:44 and 00:25:21; specific mouse/keyboard interaction was not independently observed. Current Homebrew Python 3.14.7 also passed a one-shot launchd probe reading external `service.py` and writing/reading/deleting a temporary file in the Gala root. Probe exit code was 0; its output is `~/Library/Logs/Gala-Engine/access-check.log`, and the temporary launchd job was unloaded afterward. Python has a current removable-volume grant, with no Full Disk Access entry, so another toggle is unnecessary for this access check. The real worker remains manual while a Notes test job is active; migrate only once the queue is idle, then verify doctor and UIKitHello. SSH and Gala skills reflect the verified permission and login results and are synced to crabcake and kiwi. Pre-existing Web Push changes in this checkout belong to another session and must be preserved.

2026-10-08 update: the owner ran the Remote Management repair, and readback confirmed `shlok` now has `naprivs: -2147483646`, enabling access and screen control/observation. The HTTPS viewer returns 200. Actual browser login/control awaits the owner's retry. Full Disk Access was reopened in System Settings for adding `/opt/homebrew/bin/python3`; that grant and Gala launchd migration remain pending. Updated SSH instructions are synced to crabcake and kiwi.

Authentication correction, 2026-10-05: the 00:33:45 iPhone retry successfully verified shlok's password. Open Directory logged `Verified password` with `ODNoError` for shlok's UUID, then screensharingd denied remote access with `authResult = 1`. Earlier advice treating that code as failed password verification was incorrect. The Mac runs Remote Management, whose privileges are separate from Screen Sharing group membership. Shlok has no `naprivs` mask and there are no global ARD privileges. The pending repair is `sudo /System/Library/CoreServices/RemoteManagement/ARDAgent.app/Contents/Resources/kickstart -configure -users shlok -access -on -privs -ControlObserve -restart -agent`, also saved as `~/Projects/MacosServerify/fix-remote-access.command`. Noninteractive sudo required a password and made no change. The owner must run it in a Mac terminal, then retry the viewer; actual desktop access remains unverified. No credentials were captured. The viewer's clearer Mac login labels and synthetic DH/MD5/AES comparison remain in place. Corrected instructions are in the SSH skill, synced to crabcake and kiwi. Gala's Full Disk Access and launchd migration are still separate pending steps.

Browser desktop follow-up: `https://shloks-macbook-air.taildb44.ts.net:10443/` now serves noVNC 1.6.0 over tailnet-only HTTPS, using the existing Mac Screen Sharing login. Source is `~/Projects/MacosServerify`; the internal runtime at `~/.local/share/mac-desktop` starts through `com.shlok.mac-desktop` after user login. The fixed WebSocket bridge listens on localhost:6080 and connects only to localhost:5900. Existing T3, Gala, and unrelated Funnel routes were preserved. HTTP assets, invalid-origin/path rejection, and the Apple authentication challenge passed; crabcake also verified HTTPS and the WebSocket Screen Sharing banner. Actual desktop control awaits the owner's Mac login in the viewer. Full Disk Access was opened in System Settings but has not been granted. There is no supported sudo grant command on an unmanaged Mac. The manual Gala worker remains running. Operating commands are in the source README and the shared SSH skill; both SSH and Gala skills are synced to crabcake and kiwi with matching hashes. ThinkPad remains pending.

1. Finish launchd migration after the active Notes test job completes. The current Python passed its launchd volume-access probe; Full Disk Access is not a remaining prerequisite for that probe. When Gala's queue is empty, stop the manual service, copy the current `bin/gala` to `/Volumes/BlenderBuild/gala-engine/service.py`, and bootstrap `~/Library/LaunchAgents/com.gala.engine.plist`. Verify actual worker health with `gala doctor` and a UIKitHello build; a loaded job is insufficient. Python opens the external service log itself.
2. Notes full app tests remain unverified after the extra validation compile was cancelled. Its simulator cleanup was verified, and Document Scanner passed the real simulator test. Native Gala passed its gate and unsigned build. The implementation is pushed and crabcake is clean.
3. ThinkPad is still offline. Update its Gala CLI and skill when reachable, then remove the legacy `/build` and `/test` API and the unused `build.lock` file.
4. Before the macOS, Xcode, and SDK upgrade, download and expand the Xcode `.xip` on the external drive. After upgrading, remove the old unused simulator dyld cache `/Library/Developer/CoreSimulator/Caches/dyld/25F80`, re-run `xcodebuild -downloadComponent MetalToolchain`, add the desired iPhone simulator runtime, and run `gala doctor`. No operating-system or SDK upgrade was requested in this follow-through.
5. Native push remains intentionally deferred. Regenerate the explicit `com.galaengine.app` profile with the current development certificate only when returning to native notifications. The owner's current notification path is the Home Screen web app.

## Web Push repair, 2026-10-08

The owner reported that the installed Home Screen web app did not receive alerts. Its subscription was present, but a live send to `web.push.apple.com` returned `403 BadJwtToken`. `mac/webpush.js` used `mailto:gala@localhost` as its VAPID subject. Replaced that with the project's public GitHub URL and deployed the sender atomically to the external storage root. No worker restart or key rotation was needed, so the running Notes job was left alone.

A second send through the worker's notification function succeeded: one registered device, one sent, zero failed. The test title was `Gala alert check`; actual display on the owner's phone still awaits confirmation. New `webpush-status.json` diagnostics retain push-service status codes and rejection reasons without subscription URLs or auth secrets. Four new sender regression tests pass, along with all 34 Python tests, four existing APNs tests, `gala doctor`, and the UIKitHello build. Updated the README and Gala skill; synced the skill to crabcake and kiwi with matching hashes. ThinkPad's existing offline follow-up remains pending.

## Stateless simulators and toolchain upkeep, 2026-10-24

The Mac's internal disk was down to 18 GB free. Simulators held 49 GB, mostly leftover custom devices from test scripts such as "Gala MB Collaboration guest/owner" and "MB QR Store Screenshots". The owner wants every simulator stateless and only the newest Xcode and iOS. All custom and watchOS simulators, the watchOS runtime, Hugging Face models, and developer caches were removed, leaving 86 GB free.

The worker now deletes every simulator a job creates, after the job ends. On idle hourly passes it deletes custom devices and erases used stock devices that have been shut down for an hour. Housekeeping never touches runtimes. The owner wants updates only on request, so `gala update` handles macOS, Xcode, the runtime, Metal, and old-runtime removal, and it stops with the exact owner command at each step that needs root. `gala doctor` reports Xcode against the App Store version and the macOS it needs. All 48 tests pass. A live `gala exec` that created a simulator left nothing behind, and a live `gala update` stopped at the macOS step with the right command.

Pending item 1, the launchd migration, is done: the queue was empty, the manual worker was stopped, current `bin/gala` was deployed, and `com.gala.engine` was bootstrapped. `gala doctor` and the UIKitHello build passed. The previous service script is at `service.py.before-sim-cleanup` on the volume.

Item 4 is now: Xcode 27.1 (App Store, 2026-10-15, adds the iPhone Duo simulator) needs macOS 26.6. The Mac runs 26.5.1. When the owner asks, run `gala update --host local` and relay its owner command: `sudo softwareupdate --install 'macOS Tahoe 26.7.1-25G241' --restart --user shlok` (27.0.1 is also offered). Rerun it for the Xcode step, then once more for the runtime. App Store automatic updates are intentionally off. The Xcode `.xip` step is no longer needed. Clear `/Library/Developer/CoreSimulator/Caches/dyld/25F80` (root-owned) after the upgrade.

## Worker moved to the internal disk, 2026-12-18

The BlenderBuild USB volume was retired. Its hangs came from macOS privacy checks on removable volumes: SSH sessions and the newly updated T3 binary both stalled in `open()` there. The drive read cleanly on Linux. The worker code that had been running since Oct 24 was never committed; it is now on `main` as `c0b69f5` and matched the deployed `service.py` byte for byte.

- The default root is now `/Users/Shared/gala-engine` (internal disk, no removable-volume grant, reachable over SSH). Clients compare roots, so every client must pull this change.
- `mac/install.sh` installs or updates the worker from a clone at `~/Gala-Engine` on the Mac: assets, `npm ci`, LaunchAgent, and the tailnet-only `/gala` route. It is idempotent. `--secrets` restores `apns/`, `apns-subscriptions.json`, `vapid.json`, `subscriptions.json`, `provisioning/` and `build-numbers.json` without overwriting. `mac/export-secrets.sh` writes that archive. `signing/` is scratch and is not a secret. The static plist was removed; the installer renders it.
- Health checks now restart a stopped rsync daemon. Before, a worker restarted while the previous worker's daemon still held port 18730 stayed unhealthy.
- Restored secrets from the drive backup (crabcake `/mnt/ssd/Backups/BlenderBuild-2026-12-17/gala-engine-data.tar.zst`, mirrored on kiwi under `~/usb1/disaster-recovery/2026-12-17-blenderbuild/`). Old mirrors, caches, IPAs and reports were not restored; Gala rebuilds them.
- Installed the Metal toolchain for Xcode 27.2 (27B47). `gala doctor` passes and the UIKitHello build passed twice, including after an installer rerun and a forced rsync restart. A signed `gala deliver` was not run, so signing and push after the move are not yet verified on a device.
- The Mac is now a stripped build box (mac-os-debloat preset at `~/.mac-os-debloat/presets/buildbox.txt`, undo with `~/Tools/mac-os-debloat/debloat --enable-all`). Projects live on crabcake; the Mac keeps no checkouts besides `~/Gala-Engine`.
- Plate's build secrets (`Secrets.swift`, `HealthSecrets.swift`, `local.env`) exist only in the Mac's `~/.config/plate`, because Gala does not sync gitignored files. They are now backed up in crabcake's `~/.config/plate` and in the 2026-12-18 macbook archives. Plate is cloned at crabcake `~/Projects/plate`; `personal-health/app/rotate-token.sh` now delivers from there.
- The gala-engine and ssh skills were updated and match on crabcake, the Mac and kiwi (`~/.agents` at `eb637db`). Kiwi has no Gala checkout. **ThinkPad was offline:** it still needs `git pull` in `~/Projects/Gala-Engine` (its client will refuse the new root until then) and the skill update.
