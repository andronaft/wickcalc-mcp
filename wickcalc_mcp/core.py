"""Candle math: a Python port of the WickCalc app's calculator (lib/feature/calc.dart, Dart → Python).

    fill per candle = water weight to the fill line × wax factor (0.86 by default)
    wax = fill ÷ (1 + load) for a load in % of the wax;  fragrance = fill × load for a load in % of the candle
    price = (cost + shipping cost + fixed fees − shipping charged × (1 − fee %)) ÷ (1 − fee % − margin)

Methods and figures are the app's (docs/SOURCES.md): Armatage, Veda Oils and Makers Math for the wax factor,
Craftybase for fragrance load and Etsy fees, CandleScience's burn test guide for wick advice. Pure functions, base
units: grams, millilitres, millimetres, money in one currency.
"""
import math
from dataclasses import dataclass, field, replace

GRAMS_PER = {"g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237}
ML_PER_FL_OZ = 29.5735295625
MM_PER = {"mm": 1.0, "cm": 10.0, "in": 25.4}

DEFAULT_WAX_FACTOR = 0.86
MIN_WAX_FACTOR = 0.7
MAX_WAX_FACTOR = 1.0
TYPICAL_MAX_FRAGRANCE_PCT = 12.0
DEFAULT_SHOP_MARKUP = 2.0
BURNS_TO_JUDGE = 4
RECOMMENDED_BURN_HOURS = 4.0




def dart_round(x: float) -> float:
    """Dart's round(): half away from zero (Python's round() goes to the even number)."""
    return math.copysign(math.floor(abs(x) + 0.5), x)


# ---------------------------------------------------------------- wax and fragrance

@dataclass
class Batch:
    fill_per_candle: float
    wax_per_candle: float
    fragrance_per_candle: float
    count: int
    total_wax: float
    total_fragrance: float

    @property
    def total_fill(self) -> float:
        return self.total_wax + self.total_fragrance


def batch(fill_per_candle: float, count: int, fragrance_pct: float, basis: str = "wax", extra_pct: float = 0) -> Batch:
    """Wax and fragrance for count candles of fill_per_candle grams each; extra_pct on top for spills."""
    fill = max(0.0, fill_per_candle)
    f = min(max(fragrance_pct, 0), 100) / 100
    if basis == "wax":
        wax = fill / (1 + f)
        fo = fill - wax
    else:
        fo = fill * f
        wax = fill - fo
    n = max(0, count)
    k = n * (1 + max(0.0, extra_pct) / 100)
    return Batch(fill, wax, fo, n, wax * k, fo * k)


def fill_from_water(water_grams: float, factor: float) -> float:
    """Wax + fragrance a jar holds: the weight of water to the fill line × the wax factor."""
    return max(0.0, water_grams) * factor


def convert_load(pct: float, frm: str) -> float:
    """The same load against the other basis: 10 % of wax = 9.09 % of the candle."""
    f = pct / 100
    if frm == "wax":
        return 100 * f / (1 + f)
    return math.inf if f >= 1 else 100 * f / (1 - f)


def load_of_wax(pct: float, basis: str) -> float:
    return pct if basis == "wax" else convert_load(pct, basis)


def fragrance_over_typical_max(pct: float, basis: str) -> bool:
    return load_of_wax(pct, basis) > TYPICAL_MAX_FRAGRANCE_PCT


def load_pct(fragrance_g: float, wax_g: float, basis: str) -> float:
    base = wax_g if basis == "wax" else wax_g + fragrance_g
    return 0.0 if base <= 0 else 100 * fragrance_g / base


def round_jar_ml(diameter_mm: float, fill_height_mm: float) -> float:
    return math.pi * (max(0.0, diameter_mm) / 2) ** 2 * max(0.0, fill_height_mm) / 1000


def square_jar_ml(width_mm: float, depth_mm: float, fill_height_mm: float) -> float:
    return max(0.0, width_mm) * max(0.0, depth_mm) * max(0.0, fill_height_mm) / 1000


def candles_from_wax(wax_on_hand: float, wax_per_candle: float, extra_pct: float = 0) -> int:
    """Whole candles wax_on_hand grams fill, keeping extra_pct aside for spills like the batch does."""
    per = wax_per_candle * (1 + max(0.0, extra_pct) / 100)
    if wax_on_hand <= 0 or per <= 0:
        return 0
    return math.floor((wax_on_hand + 1e-6) / per)


# ---------------------------------------------------------------- cost

@dataclass
class Addition:
    kind: str  # "oil": a share of the fragrance load; "additive": a share of the wax (dye, stearic…)
    pct: float
    per_gram: float = 0.0


@dataclass
class PourSplit:
    wax: float
    oil: float
    additions: list[float]


def split_pour(wax: float, fragrance: float, adds: list[Addition]) -> PourSplit:
    """A second oil takes its share of the fragrance and an additive its share of the wax; over 100 % scales to fit."""
    def share(k):
        return sum(max(0.0, a.pct) for a in adds if a.kind == k)

    oils, additives = share("oil"), share("additive")
    oil_scale = 100 / oils if oils > 100 else 1.0
    add_scale = 100 / additives if additives > 100 else 1.0
    return PourSplit(
        wax=wax * (1 - min(additives, 100) / 100),
        oil=fragrance * (1 - min(oils, 100) / 100),
        additions=[fragrance * max(0.0, a.pct) * oil_scale / 100 if a.kind == "oil"
                   else wax * max(0.0, a.pct) * add_scale / 100 for a in adds],
    )


@dataclass
class CostInputs:
    wax_pack_price: float = 0
    wax_pack_grams: float = 0
    fragrance_pack_price: float = 0
    fragrance_pack_grams: float = 0
    vessel: float = 0
    wick_each: float = 0
    wicks: int = 1
    label: float = 0
    lid: float = 0
    packaging: float = 0
    other: float = 0
    labor_hours: float = 0
    hourly_rate: float = 0
    overhead_pct: float = 0
    additions: list[Addition] = field(default_factory=list)

    @property
    def wax_per_gram(self) -> float:
        return self.wax_pack_price / self.wax_pack_grams if self.wax_pack_grams > 0 else 0

    @property
    def fragrance_per_gram(self) -> float:
        return self.fragrance_pack_price / self.fragrance_pack_grams if self.fragrance_pack_grams > 0 else 0


@dataclass
class Cost:
    materials: float
    packaging: float
    labor: float
    overhead: float
    count: int

    @property
    def per_candle(self) -> float:
        return self.materials + self.packaging + self.labor + self.overhead

    @property
    def batch_total(self) -> float:
        return self.per_candle * self.count


def cost(b: Batch, c: CostInputs) -> Cost:
    one = b.count == 0  # no count: the cost of one candle, never free
    n = 1 if one else b.count
    split = (split_pour(b.wax_per_candle, b.fragrance_per_candle, c.additions) if one
             else split_pour(b.total_wax, b.total_fragrance, c.additions))
    poured = split.wax * c.wax_per_gram + split.oil * c.fragrance_per_gram
    for i, a in enumerate(c.additions):
        poured += split.additions[i] * a.per_gram
    pour = poured / n
    parts = c.vessel + c.wick_each * max(0, c.wicks) + c.other
    packaging = c.label + c.lid + c.packaging
    labor = c.labor_hours * c.hourly_rate / n
    overhead = (pour + parts + packaging) * max(0.0, c.overhead_pct) / 100
    return Cost(pour + parts, packaging, labor, overhead, b.count)


# ---------------------------------------------------------------- fees and prices

@dataclass(frozen=True)
class EtsyFees:
    id: str = "us"
    transaction_pct: float = 6.5
    processing_pct: float = 3
    processing_fixed: float = 0.25
    listing_fee: float = 0.20
    regulatory_pct: float = 0
    offsite_ads_pct: float = 0
    offsite_ads_share_pct: float = 100

    @property
    def offsite_ads_average_pct(self) -> float:
        return self.offsite_ads_pct * min(max(self.offsite_ads_share_pct, 0), 100) / 100

    @property
    def pct(self) -> float:
        return self.transaction_pct + self.processing_pct + self.regulatory_pct + self.offsite_ads_average_pct

    @property
    def fixed(self) -> float:
        return self.processing_fixed + self.listing_fee


# Seller-country presets, read from Etsy's fee pages (app: EtsyFees.presets, checked 2026-11-11).
ETSY_PRESETS = {
    "us": EtsyFees("us"),
    "uk": EtsyFees("uk", processing_pct=4, processing_fixed=0.20, listing_fee=0.15, regulatory_pct=0.32),
    "de": EtsyFees("de", processing_pct=4, processing_fixed=0.30, listing_fee=0.17),
    "fr": EtsyFees("fr", processing_pct=4, processing_fixed=0.30, listing_fee=0.17, regulatory_pct=0.47),
    "es": EtsyFees("es", processing_pct=4, processing_fixed=0.30, listing_fee=0.17, regulatory_pct=0.72),
    "it": EtsyFees("it", processing_pct=4, processing_fixed=0.30, listing_fee=0.17, regulatory_pct=0.32),
    "ca": EtsyFees("ca", processing_pct=3, processing_fixed=0.25, listing_fee=0.28, regulatory_pct=1.15),
    "au": EtsyFees("au", processing_pct=3, processing_fixed=0.25, listing_fee=0.30),
}
PRESET_CURRENCY = {"us": "$", "uk": "£", "de": "€", "fr": "€", "es": "€", "it": "€", "ca": "C$", "au": "A$"}
ETSY_FEES_CHECKED = "2026-11-11"

# Units of each currency per US dollar, rounded: only for a preset's small fixed fees (app: approxPerUsd).
APPROX_PER_USD = {"$": 1.0, "€": 0.85, "£": 0.75, "C$": 1.4, "A$": 1.5, "R$": 5.3, "₴": 45.5, "¥": 158.0,
                  "₩": 1340.0, "₺": 50.0, "zł": 3.9, "元": 6.7}
NO_DECIMALS = {"¥", "₩"}

# Standard VAT rates, % (GOV.UK and the European Commission's Your Europe page, read 2026-11-19).
VAT_STANDARD_RATES = {
    "GB": 20.0, "AT": 20.0, "BE": 21.0, "BG": 20.0, "CY": 19.0, "CZ": 21.0, "DE": 19.0, "DK": 25.0, "EE": 24.0,
    "GR": 24.0, "ES": 21.0, "FI": 25.5, "FR": 20.0, "HR": 25.0, "HU": 27.0, "IE": 23.0, "IT": 22.0, "LT": 21.0,
    "LU": 17.0, "LV": 21.0, "MT": 18.0, "NL": 21.0, "PL": 23.0, "PT": 23.0, "RO": 21.0, "SE": 25.0, "SI": 22.0,
    "SK": 23.0,
}


def convert_money(amount: float, frm: str, to: str) -> float:
    if frm == to:
        return amount
    a, b = APPROX_PER_USD.get(frm), APPROX_PER_USD.get(to)
    if a is None or b is None:
        return amount
    out = amount / a * b
    return dart_round(out) if to in NO_DECIMALS else dart_round(out * 100) / 100


def etsy_preset_in(preset_id: str, currency: str) -> EtsyFees:
    """The preset with its fixed fees (listing, processing) in currency."""
    p = ETSY_PRESETS.get(preset_id, ETSY_PRESETS["us"])
    frm = PRESET_CURRENCY[p.id]
    if frm == currency:
        return p
    return replace(p, processing_fixed=convert_money(p.processing_fixed, frm, currency),
                   listing_fee=convert_money(p.listing_fee, frm, currency))


@dataclass(frozen=True)
class MarketFees:
    card_pct: float = 2.6  # Square US in-person
    card_fixed: float = 0.15
    booth_fee: float = 0
    expected_sales: int = 20

    @property
    def booth_per_candle(self) -> float:
        return self.booth_fee / max(1, self.expected_sales)


def vat_share(rate_pct: float) -> float:
    """The part of a VAT-inclusive price that is VAT: at 20 % a sixth."""
    return 0.0 if rate_pct <= 0 else rate_pct / (100 + rate_pct)


@dataclass
class EtsyBreakdown:
    transaction: float
    processing: float
    listing: float
    regulatory: float
    offsite_ads: float

    @property
    def total(self) -> float:
        return self.transaction + self.processing + self.listing + self.regulatory + self.offsite_ads


def etsy_breakdown(price: float, shipping_charged: float, f: EtsyFees) -> EtsyBreakdown:
    base = price + shipping_charged
    return EtsyBreakdown(base * f.transaction_pct / 100, base * f.processing_pct / 100 + f.processing_fixed,
                         f.listing_fee, base * f.regulatory_pct / 100, base * f.offsite_ads_average_pct / 100)


@dataclass
class Sale:
    channel: str
    price: float
    fees: float
    candle_cost: float
    shipping_charged: float = 0
    shipping_cost: float = 0
    vat: float = 0

    @property
    def payout(self) -> float:
        return self.price + self.shipping_charged - self.fees

    @property
    def profit(self) -> float:
        return self.payout - self.vat - self.shipping_cost - self.candle_cost

    @property
    def margin_pct(self) -> float:
        return 100 * self.profit / self.price if self.price > 0 else 0


def etsy_sale(price, candle_cost, fees: EtsyFees, shipping_charged=0.0, shipping_cost=0.0, vat_pct=0.0) -> Sale:
    return Sale("etsy", price, etsy_breakdown(price, shipping_charged, fees).total, candle_cost, shipping_charged,
                shipping_cost, (price + shipping_charged) * vat_share(vat_pct))


def market_fees(price: float, m: MarketFees) -> float:
    return price * m.card_pct / 100 + m.card_fixed + m.booth_per_candle


def market_sale(price, candle_cost, fees: MarketFees, vat_pct=0.0) -> Sale:
    return Sale("market", price, market_fees(price, fees), candle_cost, vat=price * vat_share(vat_pct))


def wholesale_sale(price, candle_cost) -> Sale:
    return Sale("wholesale", price, 0.0, candle_cost)


def price_for_margin(channel: str, candle_cost: float, margin_pct: float, etsy: EtsyFees = EtsyFees(),
                     market: MarketFees = MarketFees(), shipping_charged: float = 0, shipping_cost: float = 0,
                     vat_pct: float = 0) -> float | None:
    """The price that leaves margin_pct of it as profit after fees, or None when fees and margin take it all."""
    m = margin_pct / 100
    vat = vat_share(vat_pct)
    if channel == "etsy":
        pct, fixed, ship, ship_cost = etsy.pct / 100 + vat, etsy.fixed, shipping_charged, shipping_cost
    elif channel == "market":
        pct, fixed, ship, ship_cost = market.card_pct / 100 + vat, market.card_fixed + market.booth_per_candle, 0, 0
    else:  # wholesale prices are before VAT
        pct, fixed, ship, ship_cost = 0.0, 0.0, 0.0, 0.0
    denominator = 1 - pct - m
    if denominator <= 0.01:
        return None
    return max(0.0, (candle_cost + ship_cost + fixed - ship * (1 - pct)) / denominator)


def round_up_99(price: float) -> float:
    """Up to the next .99 ($23.40 → $23.99, $23.99 stays)."""
    if price <= 0:
        return 0.0
    cents = dart_round(price * 100)
    up = math.ceil((cents + 1) / 100) * 100 - 1
    return up / 100


# ---------------------------------------------------------------- burn tests

ADVICE = {  # the app's own texts (lib/l10n/app_en.arb)
    "start": "Light it, check every hour and log the burn after up to 4 hours.",
    "keep_burning": "{done} of {total} burns logged. Judge the melt pool after the 4th burn.",
    "wick_down": "Signs of a wick that's too big (tall flame, soot or heavy mushrooming): try one size down.",
    "trim_and_retry": "One burn with a tall flame so far. Trim the wick to ¼ in (6 mm) and burn it again: a tall "
                      "flame in two burns means try one size down.",
    "wick_up": "After 4 burns the melt pool still doesn't reach the edge: try one size up.",
    "looks_right": "Full melt pool and a steady flame after 4 burns: this wick looks right. Keep burning to the last "
                   "¼ inch to be sure.",
}


@dataclass
class Burn:
    hours: float = 4
    pool: str = "short"  # short, almost, full
    flame: str = "good"  # low, good, tall
    issues: frozenset = frozenset()  # soot, mushroom, tunnel, flicker


def wick_advice(sessions: list[Burn]) -> str:
    """CandleScience's burn test rules as the app applies them (calc.dart wickAdvice)."""
    if not sessions:
        return "start"
    tall = sum(1 for s in sessions if s.flame == "tall")

    def count(i):
        return sum(1 for s in sessions if i in s.issues)

    if tall >= 2 or count("soot") >= 2 or count("mushroom") >= 2:
        return "wick_down"
    if tall == 1 and sessions[-1].flame == "tall":
        return "trim_and_retry"
    if len(sessions) < BURNS_TO_JUDGE:
        return "keep_burning"
    last = sessions[-1]
    if last.pool != "full" or "tunnel" in last.issues or last.flame == "low":
        return "wick_up"
    return "looks_right"


def full_pool_hours(diameter_mm: float) -> float:
    """About 1 hour per inch of diameter, to the nearest half hour (the app's wick tip)."""
    return dart_round(diameter_mm / 25.4 * 2) / 2


def burn_rate_per_hour(start_g: float, now_g: float, hours: float) -> float | None:
    """Grams a candle burns an hour, from its weight before the first burn and after hours of burning."""
    return (start_g - now_g) / hours if start_g > 0 and now_g > 0 and now_g < start_g and hours > 0 else None


def burn_time_hours(fill_g: float, rate: float | None) -> float | None:
    """Hours fill_g of wax and oil last at rate: slightly less in a jar (wax is left under the wick tab)."""
    return None if rate is None or rate <= 0 or fill_g <= 0 else fill_g / rate
