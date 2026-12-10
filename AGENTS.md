# AGENTS.md

## What this is

Two Python scripts, no package, no framework, no tests:

- [`download-tickets.py`](download-tickets.py) downloads supercard.ch digital receipts as PDFs. It owns the browser session: `supercard_session()` launches the browser, injects cookies, signs in and lists purchases; `add_browser_arguments()` adds the browser options.
- [`suggest-coupons.py`](suggest-coupons.py) parses those PDFs, matches items against the current digital coupons, and activates the ones the user picks. It loads `download-tickets.py` with `importlib` (the hyphen makes it unimportable by name) and reuses both functions.

`README.md` is the user documentation and records the protocol details under *Notes and gotchas*. Keep it in sync when behaviour changes.

## Environment

Use `.venv/` explicitly; agent shells have no activation step. Pin new dependencies to an exact version in `requirements.txt`, then `.venv/bin/pip install -r requirements.txt`.

CI (`.github/workflows/ci.yml`) calls the shared Python CI of `nyg/workflows`: it installs `requirements.txt`, compiles every file and runs both scripts with `--help`, on the Python version in `.tool-versions`. A new script belongs in its `scripts` list. Renovate updates `requirements.txt`, `.tool-versions` and the workflow pin.

## Running it

**Never run either script end to end unattended.** A real run reads the user's browser cookies (Keychain prompt on macOS), opens a browser window on their live supercard.ch session and writes files. `suggest-coupons.py` can also activate coupons on their account: never answer its prompt for them.

Safe without asking: `--help`, syntax checks, and the pure functions: `find_browser_binary`, `supports_platform`, `resolve_driver`, `receipt_filename`, and in `suggest-coupons.py` `parse_receipt`, `read_receipt_lines` on PDFs already on disk, `match_coupon`, `suggest`, `parse_selection`. `detect_cookie_browser`, `read_cookies` and `collect_cookies` touch the real profile and are not safe.

```bash
.venv/bin/python -c "
import importlib.util
spec = importlib.util.spec_from_file_location('dt', 'download-tickets.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
print(m.find_browser_binary('brave'))
"
```

## Code conventions

No comments and no docstrings. Intent goes in names; rationale goes in `README.md`. Match the existing style: standard-library-first imports, `UPPER_SNAKE` module constants, `async def` for anything touching the CDP tab, `SystemExit` with an actionable message for user-facing failures, f-strings, type hints on signatures.

`BROWSERS` is the one table to edit for browser support. An entry with `commands` is Chromium-based and can be driven; one with `platforms` can only be a cookie source. Every `browser_cookie3` function with a matching name is offered to `--cookies-from`.

## Things that will bite you

Each is explained in `README.md`. Do not "clean up" any of them without reading it.

- Cookies are `mycdp.network.CookieParam` with `expires` as `network.TimeSinceEpoch`; injected after opening the site, never on `about:blank`.
- Never pass the live browser profile as `user_data_dir`.
- Login state is the status of `getPurchases.json`, never the page. A refused listing triggers one sign-in through `_loginLink`.
- `getPurchases.json` pages by the last item's `endtimestamp`, not `currentPage`.
- Every request is an in-page `fetch`; Python HTTP clients get DataDome `403`.
- Coupon calls need `X-Client-ID` and the bearer token from `configs.json`, which only has a token after the purchase listing succeeded.
- Receipts are parsed from pypdf's plain extraction; patterns anchor on the numbers at the end of each line.

## Git

Default branch is `master`. Commit messages are a Conventional Commits subject only (`feat:`, `fix:`, `docs:`), imperative, no trailing period.
