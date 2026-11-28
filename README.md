# PUSHGIT-AT

**Smart GitHub Push, Build & Release Automation — one colorful terminal menu.**

PROGRAMMER : AMIR TAHERI · Telegram : OrcaNet_Ir

Push a folder or a ZIP file to GitHub, build your Android app on GitHub Actions
(any version/flavor), publish the APK as a Release, manage repositories, and let
the built-in **Doctor** diagnose and fix problems for you.

## Features

- **Smart push** — folder or ZIP (auto-finds ZIPs in your Downloads, safe extraction, strips the
  extra root folder, supports password-protected ZIPs). Creates the repository if it does not exist.
- **Live progress** — real progress bar parsed from `git push`, colored timestamped log, log file.
- **Preflight** — project-type detection, `.gitignore` generation, large-file handling (ignore or
  Git LFS), secret/keystore scan, and automatic `gradlew` executable-bit fix (ZIPs from phones lose it).
- **Auto-diagnosis** — rejected pushes, unrelated histories, bad token, missing `workflow` scope,
  files over 100 MB, stale `index.lock`, flaky connections, push protection and more.
- **Android CI generator** — workflow with debug / release / both, flavors, modules, automatic APK
  signing from secrets, GitHub Release, and tag-triggered builds.
- **Build pipeline** — run several variants at once, watch them live, download artifacts, publish a
  Release. Failed build? The logs are downloaded and analysed for you.
- **Repository management** — create, edit, delete, branches, protection, releases, runs, Actions secrets.
- **Proxy support**, config stored with `0600` permissions, token never written to `.git/config`.

## Install

```bash
pip install -r requirements.txt     # optional: pip install pynacl  (Actions secrets)
python pushgit_at.py
```

Termux (Android):

```bash
pkg install python git
termux-setup-storage                # lets the tool read your Download folder
pip install -r requirements.txt
python pushgit_at.py
```

First run: **Settings → GitHub Access Token**. Create a classic token at
https://github.com/settings/tokens with scopes **repo**, **workflow** (and **delete_repo** only if you
want to delete repositories).

## Usage

Interactive menu: `python pushgit_at.py`

Non-interactive (for scripts and other developers):

```bash
python pushgit_at.py --push ./my-project --repo my-project --private -m "first commit" -y
python pushgit_at.py --zip ~/storage/downloads/app.zip --repo MyApp -y
python pushgit_at.py --doctor ./my-project
python pushgit_at.py --bootstrap            # generate this whole project folder
```

## Typical Android flow

1. **[2] Push a ZIP** — extract, preflight, create repo, push.
2. **[13] Build → Watch → Release** — pick variants (debug/release, flavor), watch the builds,
   download the APKs and publish them in a GitHub Release.
3. For signed release APKs: **[17] Actions secrets → keystore** once.

## License

MIT — see `LICENSE`.
