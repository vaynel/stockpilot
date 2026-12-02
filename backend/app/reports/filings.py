"""What a filing says, for the two kinds whose numbers can be read without guessing: a supply contract and a rights issue.

The other filings keep their title. A number that is not where the form puts it is left out.
"""
import io
import re
import zipfile

from ..market import disclosures

# Filings one report opens. Each is one more call.
LIMIT = 3


def plain(key: str, rcept_no: str) -> str | None:
    """The words of a filing. DART gives a zip of one document, or a small message when it has none."""
    response = disclosures._get("/document.xml", {"crtfc_key": key, "rcept_no": rcept_no})
    try:
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            raw = archive.read(archive.namelist()[0])
    except (zipfile.BadZipFile, IndexError):
        return None
    for encoding in ("utf-8", "euc-kr"):
        try:
            return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw.decode(encoding)))
        except UnicodeDecodeError:
            continue
    return None


def contract(text: str | None) -> dict | None:
    """The amount of a supply contract and its share of last year's sales, as the form names them."""
    found = re.search(r"계약금액(?:\s*총액)?\s*\(원\)\s*([\d,]+)", text or "")
    share = re.search(r"매출액\s*대비\s*\(%\)\s*([\d.,]+)", text or "")
    if not found:
        return None
    return {"kind": "contract", "amount_krw": int(found[1].replace(",", "")), "of_sales_pct": float(share[1].replace(",", "")) if share else None}


def issue(key: str, corp_code: str, rcept_no: str, day: str) -> dict | None:
    """How many new shares a rights issue makes, against the shares before it."""
    data = disclosures._get("/piicDecsn.json", {"crtfc_key": key, "corp_code": corp_code, "bgn_de": day, "end_de": day}).json()
    row = next((r for r in data.get("list") or [] if str(r.get("rcept_no")) == rcept_no), None)
    if not row:
        return None
    number = lambda name: int(re.sub(r"\D", "", str(row.get(name) or "")) or 0)  # noqa: E731
    new, before = number("nstk_ostk_cnt"), number("bfic_tisstk_ostk")
    return {"kind": "rights_issue", "new_shares": new, "of_shares_pct": round(new / before * 100, 1)} if new and before else None


def read(key: str | None, corp_code: str | None, rows: list[dict]) -> None:
    """Puts `detail` on the filings whose numbers can be read. A filing that can not be read keeps its title alone."""
    opened = 0
    for row in rows:
        row["detail"] = None
        name = row["report_nm"].replace(" ", "")
        wanted = "contract" if "공급계약체결" in name and "해지" not in name else "issue" if "유상증자결정" in name else None
        if not key or not corp_code or not wanted or opened >= LIMIT:
            continue
        opened += 1
        try:
            row["detail"] = contract(plain(key, row["rcept_no"])) if wanted == "contract" else issue(key, corp_code, row["rcept_no"], row["date"].strftime("%Y%m%d"))
        except (disclosures.DartError, ValueError):
            continue
