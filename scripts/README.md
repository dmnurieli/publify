# scripts

Last updated: 2026-10-29 13:19 EDT

| Script | Does |
|---|---|
| `publify` | launcher (bash 3.2+): finds python3, and for the agent hook skips python when a command cannot concern git or GitHub |
| `publify.py` | everything else, standard library only; `publify --help` and `publify <command> --help` are the usage |
| `tests/run.sh` | the test suite: `bash scripts/tests/run.sh` (set `PUBLIFY_PYTHON=/usr/bin/python3` to test the oldest python) |
