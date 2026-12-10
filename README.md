# supercard-receipts

Get your Coop [Supercard](https://www.supercard.ch) digital receipts as PDFs, and find out which of the current digital coupons fit what you actually buy.

- `download-tickets.py` saves every receipt (*ticket de caisse*) in a date range as a PDF, one file per purchase.
- `suggest-coupons.py` reads those receipts, matches the items on them against the coupons on offer (*Bons numériques*), and activates the ones you pick.

Neither script asks for your password. They reuse the login you already have in your everyday browser, by copying its supercard.ch cookies into a browser window they control.

## Contents

- [Install](#install)
- [Usage](#usage)
  - [Download receipts](#download-receipts)
  - [Suggest coupons](#suggest-coupons)
  - [Choose the browser](#choose-the-browser)
- [Notes and gotchas](#notes-and-gotchas)

## Install

You need Python 3.10 or later, and a Chromium-based browser (Brave, Chrome, Edge, …) that is logged in to supercard.ch.

```bash
git clone https://github.com/nyg/supercard-receipts.git
cd supercard-receipts
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Usage

Log in to supercard.ch in your browser, then quit the browser completely: the scripts read its cookies from disk, and a running browser keeps them locked. On macOS, answer the Keychain prompt for *"\<Browser\> Safe Storage"* with *Always Allow*.

### Download receipts

```bash
.venv/bin/python download-tickets.py --from 2026-01-01 --to 2026-12-31
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--from YYYY-MM-DD` | January 1st of this year | Start of the range |
| `--to YYYY-MM-DD` | December 31st of this year | End of the range |
| `--out DIR` | `./tickets` | Where to write the PDFs |
| `--warranties` | off | Also save the warranty PDF of purchases that have one |

Files are named `<date>_<time>_<store>_<total>CHF.pdf`, for example `2024-03-15_181200_Lausanne_42.50CHF.pdf`. Files already there are skipped, so a second run only fetches what is new.

### Suggest coupons

Download the receipts first, then:

```bash
.venv/bin/python suggest-coupons.py
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--from YYYY-MM-DD` | one year ago | Oldest purchase to learn from |
| `--tickets DIR` | `./tickets` | Where the receipts are |
| `--language fr\|de\|it` | `fr` | Language of the coupon texts; pick the one your receipts are printed in |

The suggestions come in three groups: coupons for brands and products on your receipts, coupons on the whole purchase (with how many of your purchases reached the minimum amount), and weaker matches to check first, such as a Betty Bossi baking coupon when you buy Betty Bossi pizza. The script then asks which ones to activate, as numbers and ranges like `1,3-5`. Pressing Enter activates nothing. Supercard allows 20 active coupons at a time.

Matching compares words, so it misses some coupons: receipts abbreviate product names, coupons describe them in prose, and neither carries a product number.

### Choose the browser

Both scripts take these options:

| Option | Default | Meaning |
| --- | --- | --- |
| `--cookies-from BROWSER` | the first browser found with a supercard.ch login | Browser whose login to reuse: `brave`, `chrome`, `chromium`, `edge`, `vivaldi`, `opera`, `opera_gx`, `arc`, `firefox`, `librewolf` or `safari` |
| `--browser BROWSER` | the cookie source if it is Chromium-based, else the first Chromium browser installed | Browser to launch; must be Chromium-based |
| `--browser-path PATH` | detected | The binary to launch, when detection picks the wrong one |

Use the same Chromium-based browser for both. The site's bot protection (DataDome) ties its cookie to the browser that earned it, so a login copied from Firefox or Safari into Chromium usually gets blocked.

## Notes and gotchas

**Reading the cookies fails.**

- **macOS:** the read waits until you answer the Keychain prompt. Safari's cookies need *Full Disk Access* for your terminal. `Details: authorization denied` usually means macOS does not let the app you run the script from read other apps' data; `ls` on the browser's profile folder then says `Operation not permitted`. This happens in terminals built into other apps. Run the script from Terminal or iTerm and allow its *access data from other apps* prompt, or give the app *Full Disk Access*.
- **Linux:** the desktop keyring may prompt for the browser's key.
- **Windows:** recent Chrome, Brave and Edge use app-bound encryption, which `browser_cookie3` cannot read. Use Firefox as the cookie source, or try [`rookiepy`](https://pypi.org/project/rookiepy/).

**An empty page instead of receipts** is the DataDome interstitial: the cookies did not make it in.

**Being logged in in your browser does not mean the cookies on disk still work.** The site session (`CMSSESSIONID` on `www.supercard.ch`) expires a short while after your last visit, and your browser hides this because the long-lived single sign-on cookie (`TGC` on `login.supercard.ch`) logs you back in. When the listing is refused, the scripts follow the page's own login link (`_loginLink`) once, and the single sign-on cookie completes it without a password. If Supercard ID shows its login form instead, log in again in your browser.

**Login state comes from the listing, not the page.** Anonymous visitors get the purchases page at the same URL and with the same title. A `401` or `403` from `getPurchases.json` is the only reliable signal.

**Pagination is cursor-based.** `getPurchases.json` ignores `currentPage` past 0; the next batch of 20 comes from passing the last item's `endtimestamp`.

**Cookies must be `mycdp.network.CookieParam` objects with `expires` wrapped in `network.TimeSinceEpoch`.** Plain dicts or floats fail without an error: the cookies are just not set. `Network.setCookies` also does nothing on `about:blank`, so the browser opens the site before injecting them.

**Do not point CDP Mode at your live browser profile** with `user_data_dir`: it causes lock conflicts and windows that are not under control. That is why cookies are copied instead.

**Every request is a `fetch` from inside the page.** A plain HTTP client gets a DataDome `403`, even on `configs.json`.

**Coupon requests need headers.** `webapi.supercard.ch` answers `400` without `X-Client-ID`, and the `protected` endpoints need `Authorization: Bearer <jwtToken>`. Both values come from `configs.json`, which only returns a token once the site session is signed in.

**Receipts are read with pypdf's plain extraction.** Each item line ends in quantity, unit price, optional promotion price, line total and VAT code, which is what the pattern anchors on. pypdf prints the total as `SommeCHF`. Discount lines such as `Rabais Bell -7.40` carry only an amount; counting them, every receipt adds up to its printed total.

**Jumbo purchases are listed under format `bh`** (from Coop Bau+Hobby), while Jumbo coupons say `jumbo`.

The endpoints, found in the site's scripts (`libs.coop.ch/digital-receipt/prod/script-foot.js` and `libs.coop.ch/components/dc-module/v0.10.0/prod/browser/main.js`):

| Endpoint | Purpose |
| --- | --- |
| `GET /bin/coop/supercard/digitalReceipt/getPurchases.json?dateMin=…&dateMax=…` | Purchase listing |
| `GET /bin/coop/kbk/kassenzettelpoc?bc=<encBarcode>&pdfType=receipt` | The PDF of one in-store purchase |
| `GET /bin/coop/kbk/kassenzettelpoc?bc=<encTransNumber>&pdfType=prontoReceipt` | The PDF of a Coop Pronto purchase (`formatId` `pronto`), which carries no `encBarcode` |
| `GET /bin/coop/kbk/kassenzettelpoc?bc=<encTransNumber>&pdfType=bill&format=<formatId>` | The bill of an online purchase |
| `GET /bin/coop/supercard/oidc/pwa/configs.json` | `gatewayBaseUrl`, `xClientId`, and `jwtToken` when signed in |
| `GET {gateway}/digital-coupons/api/v1/protected/dc?pageSize=9999&language=fr` | Coupons with your status for each (`OPEN`, `ACTIVE`, …), `activeCountMax` and `counts.active`; `public/dc` is the anonymous list |
| `PUT {gateway}/digital-coupons/api/v1/protected/dc/action/activate?language=fr` | Activates `{"codes": [...]}`; a coupon with a `group` activates through its children's codes. `deactivate`, `favorite`, `unfavorite`, `hide` and `unhide` take the same body |

The page picks the purchase PDF by `online` first, then by `location.specificFormatId` falling back to `location.formatId`, and the script mirrors that choice. The bill's `format` parameter is the plain `location.formatId`, as in the page's script.
