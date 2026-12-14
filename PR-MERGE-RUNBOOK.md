# Firstmate PR merge runbook

This runbook supplies this repository's project-specific landing steps and supplements the shared `/land-pr` procedure.

1. `.github/workflows/auto-merge-after-ci.yml` squash-merges open, non-draft PRs at the exact tested head commit once `CI` and all checks pass. For manual merges, use `bin/fm-pr-merge.sh` with the task ID and full pull request URL.
2. Continue only after the merge proves that the pull request landed.
3. Once installed, `firstmate-sync-main.timer` runs `scripts/firstmate_sync_main.py` every ten minutes to fast-forward `~/firstmate` for non-runtime changes; changes under `bin/`, `src/`, `*.service`, `*.timer`, or `scripts/firstmate_sync_main.py` stop for manual landing (`bin/fm-fleet-sync.sh` + `/updatefirstmate`, then `python3 scripts/firstmate_sync_main.py --complete-pending "$(git rev-parse HEAD)"`).
4. Invoke `/updatefirstmate` whenever runtime code (`bin/`, `src/`) changes so the running firstmate and registered secondmate homes receive the landed tracked code.
5. Report any skipped or blocked sync or update target in plain language.

Install the local landing timer once from `~/firstmate`:

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user ~/.local/state/firstmate
ln -sfn "$PWD/scripts/firstmate_sync_main.py" ~/.local/bin/firstmate-sync-main.sh
ln -sfn "$PWD/docs/local-dev/firstmate-sync-main.service" ~/.config/systemd/user/firstmate-sync-main.service
ln -sfn "$PWD/docs/local-dev/firstmate-sync-main.timer" ~/.config/systemd/user/firstmate-sync-main.timer
systemctl --user daemon-reload
systemctl --user enable --now firstmate-sync-main.timer
```
