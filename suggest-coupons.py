import argparse
import asyncio
import datetime as dt
import importlib.util
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pypdf import PdfReader


def load_downloader():
    spec = importlib.util.spec_from_file_location(
        "download_tickets", Path(__file__).with_name("download-tickets.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tickets = load_downloader()

CONFIG_API = "/bin/coop/supercard/oidc/pwa/configs.json"
COUPONS_API = "digital-coupons/api/v1/protected/dc"
LANGUAGES = ["fr", "de", "it"]
OFFERED_STATUSES = {"OPEN", "ACTIVE"}
FORMAT_ALIASES = {"bh": "jumbo"}
EVIDENCE_SAMPLE = 3

HEADER = re.compile(r"^(?:Article|Artikel|Articolo)\b")
ITEM = re.compile(
    r"^(?P<name>.+?) (?P<qty>-?\d+\.\d+) (?P<price>-?\d+\.\d{2})"
    r"(?: (?P<promo>-?\d+\.\d{2}))? (?P<total>-?\d+\.\d{2}) (?P<vat>\d)(?: (?P<flags>.+))?$"
)
ADJUSTMENT = re.compile(r"^(?P<name>.+?) (?:-?\d+\.\d+ )?(?P<total>-?\d+\.\d{2})$")
TOTAL = re.compile(r"^(?:Somme|Summe|Somma|Total) ?CHF (?P<total>-?\d+\.\d{2})$")
THRESHOLD = re.compile(r"(?:CHF|Fr\.)\s*(\d+(?:[.,]\d+)?)")
WORD = re.compile(r"[^\W\d_][\w'’®-]*|\S")
WHOLE_BASKET = re.compile(r"\b(?:montant|assortiment|einkauf\w*|sortiment|importo|assortimento)\b")

GENERIC_NAMES = {
    "original", "noel", "bio", "coop", "chf", "fr", "shop",
    "weihnachten", "natale",
}
STOPWORDS = {
    "sur", "tous", "toutes", "tout", "toute", "les", "le", "la", "l", "d", "de",
    "des", "du", "au", "aux", "a", "partir", "choix", "produit", "produits",
    "article", "articles", "assortiment", "gamme", "ensemble", "pour", "achat",
    "achats", "une", "un", "et", "ou", "avec", "hors", "en", "promotion",
    "promotions", "offre", "non", "cumulable", "autres", "piece", "pieces",
    "env", "emballage", "emballages", "grand", "format", "exkl", "par", "chaque",
    "votre", "dans", "sans", "max", "maximum", "minimum", "plus", "montant",
    "valeur", "effectue", "obligation", "marque", "ses", "son", "sa",
    "auf", "alle", "das", "die", "der", "den", "dem", "und", "oder", "mit", "ab",
    "beim", "kauf", "einkauf", "sortiment", "produkte", "nach", "wahl", "stuck",
    "im", "von", "fur", "su", "tutti", "tutte", "il", "lo", "gli", "di", "da",
    "del", "della", "dei", "e", "o", "con", "prodotti", "articoli",
    "assortimento", "scelta", "acquisto", "ml", "cl", "g", "kg", "x", "cts",
    "rabatt", "sconto", "ganze", "ganzen", "gesamte", "gesamten",
    "sortiement", "artikel", "aktionsartikel", "verpackt", "ca",
    "per", "nicht", "kumulierbar", "anderen", "promotionen", "aktionen",
    "eines", "einer", "einem", "marke", "inkl", "pro", "je", "zum", "zur",
    "einkaufsbetrag", "einkaufswert", "tutto", "intero",
    "superpoints", "superpunkte", "superpunti", "punti",
}


@dataclass
class Line:
    name: str
    total: Decimal
    adjustment: bool


@dataclass
class Receipt:
    name: str
    format_id: str
    total: Decimal
    items: list[str]


@dataclass
class Suggestion:
    coupon: dict
    kind: str
    evidence: str
    weight: int


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", stripped.lower()).strip()


def read_receipt_lines(pdf: Path) -> list[str]:
    text = "\n".join(page.extract_text() for page in PdfReader(pdf).pages)
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_receipt(lines: list[str]) -> tuple[list[Line], Decimal | None]:
    start = next((i for i, line in enumerate(lines) if HEADER.match(line)), None)
    if start is None:
        return [], None

    parsed = []
    for line in lines[start + 1:]:
        if found := TOTAL.match(line):
            return parsed, Decimal(found["total"])
        if item := ITEM.match(line):
            parsed.append(Line(item["name"], Decimal(item["total"]), False))
        elif adjustment := ADJUSTMENT.match(line):
            parsed.append(Line(adjustment["name"], Decimal(adjustment["total"]), True))
    return parsed, None


def purchase_format(purchase: dict) -> str:
    location = purchase.get("location") or {}
    format_id = location.get("specificFormatId") or location.get("formatId") or ""
    return FORMAT_ALIASES.get(format_id, format_id)


def load_receipts(
    purchases: list[dict], tickets_dir: Path
) -> tuple[list[Receipt], int, int]:
    receipts, missing, unreadable = [], 0, 0
    for purchase in purchases:
        amount = (purchase.get("total") or {}).get("amount")
        if purchase.get("online") or not isinstance(amount, int):
            continue
        path = tickets_dir / tickets.receipt_filename(purchase, "receipt")
        if not path.exists():
            missing += 1
            continue

        lines, total = parse_receipt(read_receipt_lines(path))
        if total is None or sum(line.total for line in lines) != total:
            unreadable += 1
        receipts.append(
            Receipt(
                name=path.name,
                format_id=purchase_format(purchase),
                total=Decimal(amount) / 100,
                items=[line.name for line in lines if not line.adjustment],
            )
        )
    return receipts, missing, unreadable


def brand_phrases(description: str) -> list[list[str]]:
    phrases, current = [], []
    for token in WORD.findall(description):
        words = [word for word in normalize(token).split() if word not in STOPWORDS]
        if token[0].isupper() and words and not set(words) <= GENERIC_NAMES:
            current.extend(words)
            continue
        if current:
            phrases.append(current)
            current = []
    if current:
        phrases.append(current)
    return [phrase for phrase in phrases if any(len(word) >= 3 for word in phrase)]


def product_stems(description: str, phrases: list[list[str]]) -> set[str]:
    brand_words = {word for phrase in phrases for word in phrase}
    return {
        word[:5]
        for word in normalize(description).split()
        if len(word) >= 4
        and not any(c.isdigit() for c in word)
        and word not in STOPWORDS
        and word not in brand_words
    }


def phrase_matches(phrase: list[str], words: set[str]) -> bool:
    if "".join(phrase) in words:
        return True
    significant = [word for word in phrase if len(word) >= 3]
    found = sum(word in words for word in significant)
    return found >= min(2, len(significant))


def basket_threshold(coupon: dict) -> Decimal | None:
    for text in (coupon.get("textDescription"), coupon.get("textConditionShort")):
        found = THRESHOLD.search(text or "")
        if found:
            return Decimal(found.group(1).replace(",", "."))
    return None


def describe_items(counts: Counter) -> str:
    names = [name for name, _ in counts.most_common(EVIDENCE_SAMPLE)]
    more = ", …" if len(counts) > EVIDENCE_SAMPLE else ""
    return f"bought {sum(counts.values())}x: {', '.join(names)}{more}"


def match_coupon(coupon: dict, receipts: list[Receipt]) -> Suggestion | None:
    description = coupon.get("textDescription") or ""
    normalized = normalize(description)
    formats = {FORMAT_ALIASES.get(f, f) for f in coupon.get("formatIds") or []}
    phrases = brand_phrases(description)
    threshold = basket_threshold(coupon)

    if threshold is not None or (not phrases and WHOLE_BASKET.search(normalized)):
        baskets = [r for r in receipts if r.format_id in formats]
        reached = [r for r in baskets if r.total >= (threshold or 0)]
        if not reached:
            return None
        if threshold is None:
            evidence = f"applies to {len(baskets)} of your purchases"
        else:
            evidence = f"{len(reached)} of {len(baskets)} purchases reached CHF {threshold}"
        return Suggestion(coupon, "basket", evidence, len(reached))

    stems = product_stems(description, phrases)
    strong, weak = Counter(), Counter()
    for receipt in receipts:
        for item in receipt.items:
            words = set(normalize(item).split())
            brand = any(phrase_matches(phrase, words) for phrase in phrases)
            product = sum(any(w.startswith(stem) for w in words) for stem in stems)
            if phrases and brand and (product or not stems):
                strong[item] += 1
            elif phrases and brand:
                weak[item] += 1
            elif not phrases and product >= min(2, len(stems)) > 0:
                strong[item] += 1
            elif not phrases and product:
                weak[item] += 1

    if strong:
        return Suggestion(coupon, "product", describe_items(strong), sum(strong.values()))
    if weak:
        return Suggestion(coupon, "similar", describe_items(weak), sum(weak.values()))
    return None


def is_offered(coupon: dict) -> bool:
    return (
        coupon.get("displayStatus") == "VISIBLE"
        and coupon.get("status") in OFFERED_STATUSES
        and coupon.get("campType") != "ZDCT"
    )


def suggest(coupons: list[dict], receipts: list[Receipt], online: bool) -> list[Suggestion]:
    shopped = {receipt.format_id for receipt in receipts}
    order = {"product": 0, "basket": 1, "similar": 2}
    suggestions = []
    for coupon in coupons:
        formats = {FORMAT_ALIASES.get(f, f) for f in coupon.get("formatIds") or []}
        if not formats & shopped:
            continue
        if coupon.get("channel") == "ONLINE_ONLY" and not online:
            continue
        suggestion = match_coupon(coupon, receipts)
        if suggestion:
            suggestions.append(suggestion)
    return sorted(suggestions, key=lambda s: (order[s.kind], -s.weight))


def coupon_title(coupon: dict) -> str:
    amount = " ".join(
        part.strip()
        for part in (coupon.get("textDiscountAmount"), coupon.get("textDiscountUnit"))
        if part and part.strip()
    )
    description = re.sub(r"\s+", " ", coupon.get("textDescription") or "").strip()
    until = (coupon.get("endDate") or "")[:10]
    return f"{amount} {description} (until {until})"


def activation_codes(coupon: dict) -> list[str]:
    children = (coupon.get("group") or {}).get("children") or []
    codes = [child["code"] for child in children if child.get("status") != "COMPLETE"]
    return codes or [coupon["code"]]


SECTIONS = [
    ("product", "Coupons for things you buy:"),
    ("basket", "Coupons for your usual shopping:"),
    ("similar", "Same brand or similar product, check before activating:"),
]


def print_suggestions(suggestions: list[Suggestion]) -> list[Suggestion]:
    offered = []
    for kind, heading in SECTIONS:
        section = [s for s in suggestions if s.kind == kind and s.coupon["status"] == "OPEN"]
        if not section:
            continue
        print(f"\n{heading}")
        for suggestion in section:
            offered.append(suggestion)
            print(f"{len(offered):>3}. {coupon_title(suggestion.coupon)}")
            print(f"     {suggestion.evidence}")

    active = [s for s in suggestions if s.coupon["status"] == "ACTIVE"]
    if active:
        print("\nAlready active:")
        for suggestion in active:
            print(f"   - {coupon_title(suggestion.coupon)}")
    return offered


def parse_selection(answer: str, count: int) -> list[int]:
    chosen = []
    for part in filter(None, (p.strip() for p in answer.split(","))):
        low, _, high = part.partition("-")
        if not low.strip().isdigit() or (high and not high.strip().isdigit()):
            raise ValueError(f"Not a number or range: {part}")
        first, last = int(low), int(high or low)
        if not 1 <= first <= last <= count:
            raise ValueError(f"Out of range 1-{count}: {part}")
        chosen.extend(n for n in range(first, last + 1) if n not in chosen)
    return chosen


async def ask_selection(count: int, room: int) -> list[int]:
    prompt = (
        f"\nActivate which? Numbers and ranges like 1,3-5, Enter for none "
        f"({room} more can be active): "
    )
    while True:
        try:
            answer = await asyncio.to_thread(input, prompt)
        except EOFError:
            return []
        try:
            chosen = parse_selection(answer, count)
        except ValueError as e:
            print(e)
            continue
        if len(chosen) > room:
            print(f"Only {room} more coupon(s) can be active at once.")
            continue
        return chosen


COUPONS_JS = r"""
(async () => {
  const config = await fetch(%(config)s, {credentials: 'include'}).then(r => r.json());
  if (!config.jwtToken) return JSON.stringify({status: 401, body: ''});
  const body = %(body)s;
  const r = await fetch(config.gatewayBaseUrl.replace(/\/?$/, '/') + %(path)s, {
    method: %(method)s,
    headers: Object.assign({
      'X-Client-ID': config.xClientId,
      'X-Correlation-ID': crypto.randomUUID(),
      'Authorization': 'Bearer ' + config.jwtToken
    }, body ? {'Content-Type': 'application/json'} : {}),
    body: body
  });
  return JSON.stringify({status: r.status, body: await r.text()});
})()
"""


async def call_coupons(tab, method: str, path: str, payload: dict | None = None) -> dict:
    script = COUPONS_JS % {
        "config": json.dumps(CONFIG_API),
        "path": json.dumps(path),
        "method": json.dumps(method),
        "body": json.dumps(json.dumps(payload)) if payload is not None else "null",
    }
    result = json.loads(await tab.evaluate(script, await_promise=True))
    if result["status"] in tickets.SESSION_REFUSED_STATUSES:
        raise SystemExit(
            "supercard.ch did not hand out a coupon token for this session. "
            f"Log in to {tickets.ORIGIN} in your browser, close it, then re-run."
        )
    if not 200 <= result["status"] < 300:
        raise SystemExit(f"The coupon service answered HTTP {result['status']} to {method} {path}.")
    return json.loads(result["body"]) if result["body"].strip() else {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Suggest Supercard digital coupons that match what your receipts "
            "show you buy, and activate the ones you pick."
        )
    )
    parser.add_argument(
        "--from", dest="date_from", type=dt.date.fromisoformat,
        default=dt.date.today() - dt.timedelta(days=365), metavar="YYYY-MM-DD",
        help="oldest purchase to learn from (default: one year ago)",
    )
    parser.add_argument(
        "--tickets", dest="tickets_dir", type=Path, default=Path("tickets"),
        help="directory download-tickets.py saved the receipts in (default: ./tickets)",
    )
    parser.add_argument(
        "--language", choices=LANGUAGES, default="fr",
        help="language of the coupon texts; use the one your receipts are in (default: fr)",
    )
    tickets.add_browser_arguments(parser)
    return parser.parse_args()


async def run(args: argparse.Namespace) -> None:
    today = dt.date.today()
    async with tickets.supercard_session(args, args.date_from, today) as (tab, purchases):
        receipts, missing, unreadable = load_receipts(purchases, args.tickets_dir)
        if missing:
            print(
                f"{missing} purchase(s) have no receipt in {args.tickets_dir}. Run "
                f"download-tickets.py --from {args.date_from} to learn from them too."
            )
        if unreadable:
            print(f"{unreadable} receipt(s) could not be read in full; some of their items may be missing.")
        if not receipts:
            raise SystemExit(
                f"No receipts to learn from in {args.tickets_dir.resolve()}. "
                "Run download-tickets.py first."
            )

        listing_path = f"{COUPONS_API}?pageSize=9999&language={args.language}"
        listing = await call_coupons(tab, "GET", listing_path)
        coupons = [c for c in listing.get("dc") or [] if is_offered(c)]
        online = any(p.get("online") for p in purchases)
        suggestions = suggest(coupons, receipts, online)
        print(
            f"Matched {len(coupons)} coupon(s) against {len(receipts)} receipt(s): "
            f"{len(suggestions)} fit."
        )
        offered = print_suggestions(suggestions)
        if not offered:
            return

        counts = listing.get("counts") or {}
        room = max(0, listing.get("activeCountMax", 0) - counts.get("active", 0))
        chosen = await ask_selection(len(offered), room)
        if not chosen:
            print("Nothing activated.")
            return

        picked = [offered[n - 1].coupon for n in chosen]
        codes = [code for coupon in picked for code in activation_codes(coupon)]
        await call_coupons(
            tab, "PUT", f"{COUPONS_API}/action/activate?language={args.language}",
            {"codes": codes},
        )

        refreshed = await call_coupons(tab, "GET", listing_path)
        status = {c["code"]: c.get("status") for c in refreshed.get("dc") or []}
        for coupon in picked:
            outcome = "activated" if status.get(coupon["code"]) == "ACTIVE" else (
                f"not active (status {status.get(coupon['code'], 'unknown')})"
            )
            print(f"   {outcome}: {coupon_title(coupon)}")


if __name__ == "__main__":
    asyncio.run(run(parse_args()))
