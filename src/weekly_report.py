"""Weekly sales and margin report for a fictional distributor (synthetic data).

Validates the sales export, reconciles every total, compares the last complete week
with the week before and the same ISO week a year earlier, and writes one
self-contained HTML report plus CSV summaries. Standard library only.
"""
import argparse, csv, datetime as dt, html, json, logging, sys
from collections import defaultdict
from pathlib import Path

LOG = logging.getLogger("weekly_report")

SCHEMA = {
    "dim_branch.csv": ["branch_id", "branch"],
    "dim_product.csv": ["product_id", "product_name", "category"],
    "dim_customer.csv": ["customer_id", "customer_name", "customer_type"],
    "fact_sales.csv": ["order_id", "order_date", "branch_id", "customer_id", "product_id",
                       "quantity", "unit_price", "discount_pct", "line_revenue", "line_cost"],
}


class InputError(Exception):
    """The run cannot produce trustworthy results."""


def read_table(folder, name):
    path = Path(folder) / name
    if not path.is_file():
        raise InputError(f"missing input file: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in SCHEMA[name] if c not in (reader.fieldnames or [])]
        if missing:
            raise InputError(f"{name}: missing column(s) {', '.join(missing)}")
        rows = list(reader)
    if not rows:
        raise InputError(f"{name}: no data rows")
    return rows


def load(folder, max_reject_share=0.01):
    branches = {r["branch_id"]: r["branch"] for r in read_table(folder, "dim_branch.csv")}
    products = {r["product_id"]: r for r in read_table(folder, "dim_product.csv")}
    customers = {r["customer_id"]: r for r in read_table(folder, "dim_customer.csv")}
    raw = read_table(folder, "fact_sales.csv")
    sales, rejects, repeats, seen = [], [], 0, set()
    for line, r in enumerate(raw, 2):
        try:
            if r["branch_id"] not in branches:
                raise ValueError(f"unknown branch_id {r['branch_id']!r}")
            if r["product_id"] not in products:
                raise ValueError(f"unknown product_id {r['product_id']!r}")
            if r["customer_id"] not in customers:
                raise ValueError(f"unknown customer_id {r['customer_id']!r}")
            row = dict(r, date=dt.date.fromisoformat(r["order_date"]), quantity=int(r["quantity"]),
                       unit_price=float(r["unit_price"]), discount=float(r["discount_pct"]),
                       revenue=float(r["line_revenue"]), cost=float(r["line_cost"]))
            if row["quantity"] <= 0:
                raise ValueError("quantity must be positive")
            if abs(row["quantity"] * row["unit_price"] - row["revenue"]) > 0.02:
                raise ValueError("line_revenue does not equal quantity x unit_price")
        except (ValueError, TypeError) as error:
            rejects.append({"line": line, "reason": str(error)})
            continue
        # An identical line can be genuine, so it is counted and reported, not removed.
        key = tuple(r.values())
        repeats += key in seen
        seen.add(key)
        sales.append(row)
    if len(rejects) > len(raw) * max_reject_share:
        raise InputError(f"{len(rejects)} of {len(raw)} sales rows rejected, above the "
                         f"{max_reject_share:.0%} limit. First: {rejects[0]}")
    if not sales:
        raise InputError("no usable sales rows")
    return branches, products, customers, sales, rejects, repeats


def last_complete_week(latest):
    """Monday of the last week whose Friday is covered by the data (weekday trading)."""
    monday = latest - dt.timedelta(days=latest.weekday())
    return monday if latest >= monday + dt.timedelta(days=4) else monday - dt.timedelta(days=7)


def year_earlier(monday):
    year, week, _ = monday.isocalendar()
    try:
        return dt.date.fromisocalendar(year - 1, week, 1)
    except ValueError:  # week 53 has no counterpart
        return dt.date.fromisocalendar(year - 1, 52, 1)


def totals(rows):
    revenue = sum(r["revenue"] for r in rows)
    margin = revenue - sum(r["cost"] for r in rows)
    return {"revenue": round(revenue, 2), "margin": round(margin, 2),
            "margin_pct": round(100 * margin / revenue, 1) if revenue else None,
            "orders": len({r["order_id"] for r in rows}), "lines": len(rows)}


def group(rows, key):
    buckets = defaultdict(list)
    for r in rows:
        buckets[key(r)].append(r)
    return {name: totals(items) for name, items in buckets.items()}


def build(branches, products, customers, sales, monday):
    def week(start):
        end = start + dt.timedelta(days=7)
        return [r for r in sales if start <= r["date"] < end]

    now, before, last_year = week(monday), week(monday - dt.timedelta(days=7)), week(year_earlier(monday))
    if not now:
        raise InputError(f"no sales in the week starting {monday}")
    report = {"week_start": monday, "total": totals(now), "previous": totals(before),
              "last_year": totals(last_year),
              "trend": [(monday - dt.timedelta(weeks=i), totals(week(monday - dt.timedelta(weeks=i))))
                        for i in range(12, -1, -1)]}
    for label, key in (("branches", lambda r: branches[r["branch_id"]]),
                       ("categories", lambda r: products[r["product_id"]]["category"])):
        current, prior = group(now, key), group(before, key)
        report[label] = sorted(
            ({"name": n, **current.get(n, totals([])),
              "change": round(current.get(n, {}).get("revenue", 0) - prior.get(n, {}).get("revenue", 0), 2)}
             for n in set(current) | set(prior)), key=lambda x: -x["revenue"])
        # Reconcile: the parts must add up to the whole, or nothing is published.
        for field in ("revenue", "margin"):
            gap = abs(sum(x[field] for x in report[label]) - report["total"][field])
            if gap > 0.05:
                raise InputError(f"{label} {field} does not reconcile with the total (gap {gap:.2f})")
    report["losses"] = sorted(
        ({"order": r["order_id"], "product": products[r["product_id"]]["product_name"],
          "customer": customers[r["customer_id"]]["customer_name"],
          "discount_pct": round(100 * r["discount"]), "margin": round(r["revenue"] - r["cost"], 2)}
         for r in now if r["revenue"] < r["cost"]), key=lambda x: x["margin"])
    return report


def change(now, then):
    if not then:
        return "no comparison"
    pct = 100 * (now - then) / then
    return f"{'up' if pct >= 0 else 'down'} {abs(pct):.1f}%"


def trend_svg(trend):
    top = max(t["revenue"] for _, t in trend) or 1
    bars, width = [], 640 / len(trend)
    for i, (monday, t) in enumerate(trend):
        h = 150 * t["revenue"] / top
        last = i == len(trend) - 1
        bars.append(f"<rect x='{i * width + 6:.1f}' y='{170 - h:.1f}' width='{width - 12:.1f}' height='{h:.1f}' "
                    f"fill='{'#0f5c63' if last else '#a9bfc2'}'><title>{monday:%d %b}: EUR {t['revenue']:,.0f}</title></rect>"
                    f"<text x='{i * width + width / 2:.1f}' y='188' text-anchor='middle'>{monday:%d %b}</text>")
        if last or t["revenue"] == top:
            bars.append(f"<text x='{i * width + width / 2:.1f}' y='{164 - h:.1f}' text-anchor='middle'>{t['revenue'] / 1000:.0f}k</text>")
    return ("<svg viewBox='0 0 640 195' role='img' aria-label='Revenue for the last thirteen weeks' "
            "font-size='11' fill='#3d4c54'>" + "".join(bars) + "</svg>")


def render(report, rejects, repeats):
    esc = lambda v: html.escape(str(v))
    t, p, y, monday = report["total"], report["previous"], report["last_year"], report["week_start"]
    points = (lambda a, b: "no comparison" if a is None or b is None else f"{'up' if a >= b else 'down'} {abs(a - b):.1f} points")
    summary = "".join(f"<tr><th scope='row'>{n}</th><td>{v}</td><td>{a}</td><td>{b}</td></tr>" for n, v, a, b in [
        ("Revenue", f"EUR {t['revenue']:,.0f}", change(t["revenue"], p["revenue"]), change(t["revenue"], y["revenue"])),
        ("Gross margin", f"EUR {t['margin']:,.0f}", change(t["margin"], p["margin"]), change(t["margin"], y["margin"])),
        ("Margin rate", f"{t['margin_pct']}%", points(t["margin_pct"], p["margin_pct"]), points(t["margin_pct"], y["margin_pct"])),
        ("Orders", f"{t['orders']:,}", change(t["orders"], p["orders"]), change(t["orders"], y["orders"]))])

    def table(title, rows):
        body = "".join(f"<tr><th scope='row'>{esc(x['name'])}</th><td>{x['revenue']:,.0f}</td><td>{x['change']:+,.0f}</td>"
                       f"<td>{'' if x['margin_pct'] is None else str(x['margin_pct']) + '%'}</td></tr>" for x in rows)
        return (f"<h2>{title}</h2><div class='scroll' tabindex='0' role='region' aria-label='{title} table'><table><thead><tr><th>Name</th><th>Revenue (EUR)</th>"
                f"<th>Change on week</th><th>Margin</th></tr></thead><tbody>{body}</tbody></table></div>")

    losses = "".join(f"<tr><th scope='row'>{esc(x['order'])}</th><td>{esc(x['product'])}</td><td>{esc(x['customer'])}</td>"
                     f"<td>{x['discount_pct']}%</td><td>{x['margin']:,.2f}</td></tr>" for x in report["losses"][:10])
    loss_block = ("<div class='scroll' tabindex='0' role='region' aria-label='Lines sold below cost'><table><thead><tr><th>Order</th><th>Product</th><th>Customer</th><th>Discount</th>"
                  f"<th>Margin (EUR)</th></tr></thead><tbody>{losses}</tbody></table></div>") if losses else "<p>None this week.</p>"
    return f"""<!doctype html><html lang="en-GB"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Weekly report, week of {monday}</title>
<style>body{{font:15px/1.45 system-ui,sans-serif;color:#17242b;margin:2rem auto;max-width:52rem;padding:0 1rem}}
h1{{font-size:1.7rem;margin:0 0 .3rem}}h2{{font-size:1.15rem;margin:2rem 0 .4rem}}.note{{color:#4c5b63}}.scroll{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:.4rem .7rem .4rem 0;border-bottom:1px solid #d5dcdf}}
tbody th{{font-weight:500}}td{{font-variant-numeric:tabular-nums}}svg{{width:100%;height:auto;margin-top:.5rem}}</style></head><body><main>
<h1>Sales and margin, week of {monday:%d %B %Y}</h1>
<p class="note">Northbridge Health Supply is a fictional company. All data is synthetic.</p>
<div class="scroll" tabindex="0" role="region" aria-label="Headline figures"><table><thead><tr><th>Measure</th><th>This week</th><th>Against last week</th><th>Against same week last year</th></tr></thead><tbody>{summary}</tbody></table></div>
<h2>Revenue, last 13 weeks</h2>{trend_svg(report['trend'])}
{table('Branches', report['branches'])}{table('Categories', report['categories'])}
<h2>Lines sold below cost: {len(report['losses'])}</h2>{loss_block}
<h2>Data checks</h2><p>Branch and category totals reconcile with the headline figures. {len(rejects)} input row(s) rejected.
{repeats} line(s) are exact repeats of another line; they are included and should be checked at source.</p>
</main></body></html>"""


def run(data, out, week=None, force=False):
    branches, products, customers, sales, rejects, repeats = load(data)
    monday = week - dt.timedelta(days=week.weekday()) if week else last_complete_week(max(r["date"] for r in sales))
    year, number, _ = monday.isocalendar()
    target = out / f"{year}-W{number:02d}"
    if (target / "report.html").exists() and not force:
        LOG.info("%s already exists, nothing to do (use --force to rebuild)", target.name)
        return target, False
    report = build(branches, products, customers, sales, monday)
    target.mkdir(parents=True, exist_ok=True)
    for name in ("branches", "categories"):
        with (target / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, list(report[name][0]))
            writer.writeheader()
            writer.writerows(report[name])
    (target / "summary.json").write_text(json.dumps(
        {"week_start": monday.isoformat(), "total": report["total"], "previous": report["previous"],
         "last_year": report["last_year"], "loss_lines": len(report["losses"]),
         "rejected_rows": len(rejects), "repeated_lines": repeats}, indent=2), encoding="utf-8")
    # Written last: its presence marks the week as finished.
    (target / "report.html").write_text(render(report, rejects, repeats), encoding="utf-8")
    LOG.info("wrote %s: revenue %.2f, %d rows rejected", target, report["total"]["revenue"], len(rejects))
    return target, True


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=root / "data")
    parser.add_argument("--out", type=Path, default=root / "output")
    parser.add_argument("--week", type=dt.date.fromisoformat, help="any date in the week to report")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        run(args.data, args.out, args.week, args.force)
    except InputError as error:
        LOG.error("%s", error)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
