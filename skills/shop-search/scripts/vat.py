"""Net-of-VAT and landed-cost calculator for a PDV-paying company buyer.

The buyer reclaims PDV, so compare shops on NET price plus NET shipping, never on the sticker.
Shop sticker prices in Croatia are gross at 25 percent. An EU shop selling business-to-business
to a valid VAT ID invoices 0 percent (reverse charge): the buyer self-assesses Croatian PDV and
deducts it, so the cost is the seller-country NET price. The seller's own rate (DE 19, AT 20, IT 22,
FR 20, ES 21 ...) only matters to strip it from a gross sticker price.

    python vat.py 210.30 --vat 25 --shipping 5.00 --qty 2
    python vat.py 197.11 --vat 20 --shipping 14.90 --shipping-net --qty 2 --route eu_b2b

Prints per-unit net, total net landed and the gross total a consumer would pay. Whether a shop
really invoices 0 percent to a Croatian company, and how it treats the VAT on shipping, is a
per-shop fact to confirm (shops.md): this tool only does the arithmetic.

Routes:
  domestic  seller charges Croatian PDV (default). Net = gross / (1 + vat).
  eu_b2b    seller outside Croatia, valid VAT ID, 0 percent invoice. Net = gross / (1 + seller vat).
  non_eu    outside the EU: import PDV is deductible, duty is not. Add --duty PCT; verify with the accountant.
"""

from __future__ import annotations

import argparse

CROATIA_VAT = 25.0


def net_of(gross: float, vat_pct: float) -> float:
    return gross / (1 + vat_pct / 100)


def gross_of(net: float, vat_pct: float) -> float:
    return net * (1 + vat_pct / 100)


def landed(price: float, *, price_is_gross: bool = True, vat_pct: float = CROATIA_VAT, qty: int = 1,
           shipping: float = 0.0, shipping_is_gross: bool = True, route: str = "domestic",
           duty_pct: float = 0.0) -> dict:
    """Net landed cost. `vat_pct` is the rate baked into the sticker price (the seller's country)."""
    if route not in ("domestic", "eu_b2b", "non_eu"):
        raise ValueError(f"unknown route {route!r}")
    unit_net = net_of(price, vat_pct) if price_is_gross else price
    ship_net = net_of(shipping, vat_pct) if shipping_is_gross else shipping
    goods = unit_net * qty
    duty = (goods + ship_net) * duty_pct / 100 if route == "non_eu" else 0.0
    total_net = goods + ship_net + duty
    notes = []
    if route == "eu_b2b":
        notes.append("needs a company account with a valid VAT ID; buyer self-assesses 25% PDV and deducts it")
        if shipping and shipping_is_gross:
            notes.append("shipping VAT assumed removable too: UNVERIFIED per shop, compare with --shipping-net")
    if route == "non_eu":
        notes.append("duty and import handling are estimates: confirm with the accountant")
    return {"unit_net": round(unit_net, 2), "goods_net": round(goods, 2), "shipping_net": round(ship_net, 2),
            "duty": round(duty, 2), "total_net": round(total_net, 2),
            "consumer_gross": round(gross_of(total_net, CROATIA_VAT), 2), "notes": notes}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("price", type=float, help="unit sticker price in EUR")
    ap.add_argument("--net", action="store_true", help="the price is already net (default: gross)")
    ap.add_argument("--vat", type=float, default=None,
                    help="VAT percent inside the sticker price: default 25 for domestic, required for eu_b2b and non_eu "
                         "(unless --net), because the seller's rate is not Croatia's")
    ap.add_argument("--qty", type=int, default=1)
    ap.add_argument("--shipping", type=float, default=0.0)
    ap.add_argument("--shipping-net", action="store_true", help="the shipping figure is already net (default: gross)")
    ap.add_argument("--route", default="domestic", choices=["domestic", "eu_b2b", "non_eu"])
    ap.add_argument("--duty", type=float, default=0.0, help="duty percent for non_eu")
    a = ap.parse_args()
    if a.vat is None:
        if a.route != "domestic" and not (a.net and (a.shipping_net or not a.shipping)):
            ap.error(f"--vat is required for route {a.route} (the seller's own rate, e.g. 19 DE, 20 AT), "
                     "unless price and shipping are both already net")
        a.vat = CROATIA_VAT
    r = landed(a.price, price_is_gross=not a.net, vat_pct=a.vat, qty=a.qty, shipping=a.shipping,
               shipping_is_gross=not a.shipping_net, route=a.route, duty_pct=a.duty)
    print(f"unit net      {r['unit_net']:>10.2f}\ngoods net     {r['goods_net']:>10.2f}\n"
          f"shipping net  {r['shipping_net']:>10.2f}\nduty          {r['duty']:>10.2f}\n"
          f"TOTAL NET     {r['total_net']:>10.2f}\nconsumer gross{r['consumer_gross']:>10.2f}")
    for n in r["notes"]:
        print(f"note: {n}")


if __name__ == "__main__":
    main()
