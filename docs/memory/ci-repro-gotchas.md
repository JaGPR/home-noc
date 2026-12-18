---
name: ci-repro-gotchas
description: How to reproduce home-noc CI (Ubuntu/UTC) on this PC — no gh CLI, WSL random-port quirk, logs need sign-in
metadata:
  type: reference
---

- `gh` is not installed; CI status via public API: api.github.com/repos/JaGPR/home-noc/actions/runs (+ /jobs, /check-runs/<job>/annotations). Job logs need a GitHub sign-in.
- CI runs Ubuntu in UTC with Linux fonts; Windows runs can pass while CI fails (fonts were 28 px wider on the Energy header, 2026-12-18).
- Reproduce in WSL "Ubuntu" (python3 3.12, no venv/ensurepip): `pip install --target /tmp/hnci-lib` the CI packages, PYTHONPATH=/tmp/hnci-lib. WSL falls back to VirtioProxy networking, where servers on port 0 (random port) refuse connections: add a sitecustomize.py in /tmp/hnci-lib that binds port 0 to fixed ports from 21000. WSL /tmp is wiped on restart. Run WSL scripts from PowerShell (Git Bash rewrites /mnt paths). Full UI suite in WSL takes ~13 min with timeout noise; run `-k energy`-style subsets.
