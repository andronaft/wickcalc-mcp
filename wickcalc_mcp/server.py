"""WickCalc MCP: candle making math as a read-only MCP server (Python MCP SDK 2.x).

    pip install -r requirements.txt && python server.py      # http://127.0.0.1:8000/mcp
    python server.py --stdio                                 # for Claude Desktop, Cursor and other local clients
The Dre Dev MCP host imports this package next to the other apps' servers and mounts build_app() at /wickcalc.

Pure arithmetic on the user's numbers: nothing is stored, nothing is logged with the inputs, nothing is sent anywhere.
"""
import os
import sys
from dataclasses import replace
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import core as c
from .links import AppLinks, WEBSITE_URL, app_links

MAX_WEIGHT = 1e6  # in the chosen unit: far above any batch, low enough that no call can strain the server
MAX_LENGTH = 1e4  # jar size in the chosen length unit
MAX_COUNT = 100_000
MAX_MONEY = 1e9
MAX_BURNS = 30
MAX_ADDITIONS = 10
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _ro(title: str) -> ToolAnnotations:
    """READ_ONLY with the tool's title: directories (Claude's) read annotations.title."""
    return READ_ONLY.model_copy(update={"title": title})
WeightUnit = Literal["g", "oz", "lb", "kg"]
LengthUnit = Literal["in", "cm", "mm"]
Currency = Literal["$", "€", "£", "A$", "C$", "R$", "₴", "¥", "₩", "₺", "zł", "元"]
FRAGRANCE_HIGH = ("Most waxes hold 6–12% fragrance. Check your wax's maximum load on the supplier's spec sheet: oil "
                  "the wax can't hold can seep out and won't make the candle stronger.")
SAFETY = ("Never leave a burning candle unattended, trim the wick to ¼ in (6 mm) before each burn, and stop test "
          "burns at 4 hours: longer can overheat the jar.")

server = MCPServer(
    name="wickcalc",
    title="WickCalc: Candle Making Calculator",
    version="0.1.0",
    website_url=WEBSITE_URL,
    instructions=(
        "Candle making math from the WickCalc app: how much wax and fragrance oil a jar or a batch needs (from the "
        "water weight, the jar's inside size or the fill weight), fragrance load in % of wax, % of the candle and oz "
        "per pound, cost per candle, the Etsy, craft fair and wholesale price that keeps a profit margin after fees, "
        "and the next wick size step from burn test results. If the user gives no jar size, ask for the water weight "
        "to the fill line or the inside diameter and fill height; if they give no fragrance load, ask for it and "
        "whether it is a % of the wax or of the whole candle. Wax amounts use an average wax-to-water factor (0.86) "
        "that a test pour should confirm; this server names no wick size for a diameter: that comes from the wick "
        "supplier's chart and a burn test. Etsy fees are the published rates checked on 2026-11-11 and may change."
    ),
)


def _r(x: float, unit: str = "g") -> float:
    """Grams whole-ish, ounces to a hundredth, like the app shows them."""
    if unit in ("oz", "lb", "kg"):
        return round(x, 3 if unit != "oz" else 2)
    return round(x, 1)


def _money(x: float) -> float:
    return round(x, 2)


# ---------------------------------------------------------------- wax

class WaxResult(BaseModel):
    unit: str
    jar_volume_ml: float | None = Field(description="Jar volume to the fill line, when the size was given that way")
    jar_volume_fl_oz: float | None
    water_weight: float | None = Field(description="Water to the fill line, in unit (1 ml of water weighs 1 g)")
    wax_factor: float
    fill_per_candle: float = Field(description="Wax + fragrance in one candle")
    wax_per_candle: float
    fragrance_per_candle: float
    candle_count: int
    extra_percent: float
    total_wax: float = Field(description="For the batch, spill extra included")
    total_fragrance: float
    total_fill: float
    load_percent_of_wax: float
    load_percent_of_candle: float
    candles_from_wax_on_hand: int | None = Field(description="Whole candles the wax on hand fills, extra kept aside")
    full_melt_pool_hours: float | None = Field(description="About 1 hour per inch of jar diameter")
    warnings: list[str]
    method: str
    more: AppLinks


@server.tool(title="Wax and fragrance oil for a candle jar or batch", annotations=_ro("Wax and fragrance oil for a candle jar or batch"))
def calculate_candle_wax(
    size_from: Literal["water_weight", "volume", "round_jar", "square_jar", "fill_weight"] = Field(
        "water_weight", description="How one candle's size is given: weight of water to the fill line, jar volume "
                                    "(ml or fl oz), a round or square jar's inside size, or the fill weight of wax + "
                                    "fragrance printed on the label"),
    water_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                       description="Water to the fill line, in unit (size_from=water_weight)"),
    volume: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False, description="size_from=volume"),
    volume_unit: Literal["ml", "fl_oz"] = "fl_oz",
    inside_diameter: float | None = Field(None, gt=0, le=MAX_LENGTH, allow_inf_nan=False,
                                          description="size_from=round_jar"),
    inside_width: float | None = Field(None, gt=0, le=MAX_LENGTH, allow_inf_nan=False,
                                       description="size_from=square_jar"),
    inside_depth: float | None = Field(None, gt=0, le=MAX_LENGTH, allow_inf_nan=False,
                                       description="size_from=square_jar"),
    fill_height: float | None = Field(None, gt=0, le=MAX_LENGTH, allow_inf_nan=False,
                                      description="Height the wax fills inside the jar, not the jar's height"),
    length_unit: LengthUnit = "in",
    fill_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                      description="Wax + fragrance per candle, in unit (size_from=fill_weight)"),
    wax_factor: float = Field(c.DEFAULT_WAX_FACTOR, ge=c.MIN_WAX_FACTOR, le=c.MAX_WAX_FACTOR, allow_inf_nan=False,
                              description="Wax weight ÷ water weight of the same volume; 0.86 is the usual start, "
                                          "most waxes are 0.82–0.95"),
    fragrance_percent: float = Field(8, ge=0, le=50, allow_inf_nan=False),
    fragrance_basis: Literal["wax", "total"] = Field(
        "wax", description="wax = % of the wax weight (US suppliers, '1 oz per pound' = 6.25 %); total = % of the "
                           "whole candle"),
    candle_count: int = Field(1, ge=1, le=MAX_COUNT),
    extra_percent: float = Field(0, ge=0, le=100, allow_inf_nan=False,
                                 description="Added to the batch totals so the last jar isn't short"),
    wax_on_hand: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                      description="Wax you have, in unit: how many candles it fills"),
    unit: WeightUnit = Field("oz", description="Weight unit, in and out"),
) -> WaxResult:
    """How much candle wax and fragrance oil one jar and a whole batch need. Fill = water weight to the fill line ×
    wax factor (0.86: soy, paraffin and coconut waxes weigh 82–95 % of the same volume of water); jar volume from
    the inside diameter (π r² h) or width × depth × height. Wax = fill ÷ (1 + load) for a fragrance load in % of the
    wax, or fill × (1 − load) for a load in % of the candle. Example: 8 fl oz of water ≈ 6.88 oz of wax."""
    g = c.GRAMS_PER[unit]
    mm = c.MM_PER[length_unit]
    ml = None
    water_g = None
    diameter_mm = None
    if size_from == "water_weight":
        if water_weight is None:
            raise ToolError("Give water_weight: the weight of water the jar holds to the fill line.")
        water_g = water_weight * g
    elif size_from == "volume":
        if volume is None:
            raise ToolError("Give volume (the jar's volume to the fill line) and volume_unit.")
        ml = volume * (c.ML_PER_FL_OZ if volume_unit == "fl_oz" else 1)
    elif size_from == "round_jar":
        if inside_diameter is None or fill_height is None:
            raise ToolError("Give inside_diameter and fill_height for a round jar.")
        diameter_mm = inside_diameter * mm
        ml = c.round_jar_ml(diameter_mm, fill_height * mm)
    elif size_from == "square_jar":
        if None in (inside_width, inside_depth, fill_height):
            raise ToolError("Give inside_width, inside_depth and fill_height for a square jar.")
        ml = c.square_jar_ml(inside_width * mm, inside_depth * mm, fill_height * mm)
    else:
        if fill_weight is None:
            raise ToolError("Give fill_weight: the wax + fragrance weight of one candle.")
    if ml is not None:
        water_g = ml  # a millilitre of water weighs a gram
    if inside_diameter is not None and diameter_mm is None:
        diameter_mm = inside_diameter * mm
    fill_g = fill_weight * g if size_from == "fill_weight" else c.fill_from_water(water_g, wax_factor)
    b = c.batch(fill_g, candle_count, fragrance_percent, fragrance_basis, extra_percent)
    warnings = []
    if c.fragrance_over_typical_max(fragrance_percent, fragrance_basis):
        warnings.append(FRAGRANCE_HIGH)
    if size_from in ("round_jar", "square_jar"):
        warnings.append("Tapered or curved jars hold less than the straight-sided math says. Weighing a water fill "
                        "is the most accurate.")
    on_hand = c.candles_from_wax(wax_on_hand * g, b.wax_per_candle, extra_percent) if wax_on_hand else None
    return WaxResult(
        unit=unit,
        jar_volume_ml=round(ml, 1) if ml is not None else None,
        jar_volume_fl_oz=round(ml / c.ML_PER_FL_OZ, 2) if ml is not None else None,
        water_weight=_r(water_g / g, unit) if water_g is not None else None,
        wax_factor=wax_factor if size_from != "fill_weight" else 0,
        fill_per_candle=_r(b.fill_per_candle / g, unit), wax_per_candle=_r(b.wax_per_candle / g, unit),
        fragrance_per_candle=_r(b.fragrance_per_candle / g, unit), candle_count=b.count, extra_percent=extra_percent,
        total_wax=_r(b.total_wax / g, unit), total_fragrance=_r(b.total_fragrance / g, unit),
        total_fill=_r(b.total_fill / g, unit),
        load_percent_of_wax=round(c.load_pct(b.fragrance_per_candle, b.wax_per_candle, "wax"), 2),
        load_percent_of_candle=round(c.load_pct(b.fragrance_per_candle, b.wax_per_candle, "total"), 2),
        candles_from_wax_on_hand=on_hand,
        full_melt_pool_hours=c.full_pool_hours(diameter_mm) if diameter_mm else None,
        warnings=warnings,
        method="Fill = water to the fill line × wax factor (Armatage Candle Co., Veda Oils, Makers Math). Weigh the "
               "wax of your first test jar and adjust the factor. Fragrance weighed, not counted in drops.",
        more=app_links("wax"),
    )


# ---------------------------------------------------------------- fragrance load

class LoadResult(BaseModel):
    percent_of_wax: float
    percent_of_candle: float
    oz_per_lb_of_wax: float = Field(description="Ounces of fragrance oil per pound of wax")
    g_per_kg_of_wax: float
    over_typical_max: bool = Field(description="Above 12 % of the wax, the top of what most waxes hold")
    warnings: list[str]
    method: str
    more: AppLinks


@server.tool(title="Convert or check a candle fragrance load", annotations=_ro("Convert or check a candle fragrance load"))
def convert_fragrance_load(
    load_percent: float | None = Field(None, ge=0, le=95, allow_inf_nan=False,
                                       description="A fragrance load to convert"),
    basis: Literal["wax", "total"] = Field("wax", description="What load_percent is a % of: the wax or the whole "
                                                              "candle (wax + fragrance)"),
    fragrance_weight: float | None = Field(None, ge=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                           description="Weighed fragrance oil, instead of load_percent"),
    wax_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                     description="Weighed wax, same unit as fragrance_weight"),
) -> LoadResult:
    """Fragrance load (scent load) of a candle in every form makers quote it: % of the wax weight, % of the whole
    candle, ounces per pound of wax and grams per kilogram. load of wax = fragrance ÷ wax; load of candle =
    fragrance ÷ (wax + fragrance); 10 % of the wax = 9.09 % of the candle; 1 oz per pound = 6.25 %. Flags loads
    above 12 % of the wax, the top of the 6–12 % most waxes hold."""
    if load_percent is not None:
        of_wax = c.load_of_wax(load_percent, basis)
        of_total = load_percent if basis == "total" else c.convert_load(load_percent, "wax")
    elif fragrance_weight is not None and wax_weight is not None:
        of_wax = c.load_pct(fragrance_weight, wax_weight, "wax")
        of_total = c.load_pct(fragrance_weight, wax_weight, "total")
    else:
        raise ToolError("Give load_percent (with basis), or fragrance_weight and wax_weight.")
    over = of_wax > c.TYPICAL_MAX_FRAGRANCE_PCT
    return LoadResult(
        percent_of_wax=round(of_wax, 2), percent_of_candle=round(of_total, 2),
        oz_per_lb_of_wax=round(of_wax / 100 * 16, 3), g_per_kg_of_wax=round(of_wax * 10, 1),
        over_typical_max=over, warnings=[FRAGRANCE_HIGH] if over else [],
        method="Load = fragrance ÷ wax × 100 (Craftybase, NI Candle Supplies); % of the candle = fragrance ÷ "
               "(wax + fragrance). 6–8 % is strong for most oils; more does not always throw better.",
        more=app_links("fragrance"),
    )


# ---------------------------------------------------------------- cost

class AdditionIn(BaseModel):
    kind: Literal["oil", "additive"] = Field(description="oil = a second fragrance oil in a blend (a share of the "
                                                         "fragrance); additive = dye, stearic acid, UV inhibitor (a "
                                                         "share of the wax)")
    percent: float = Field(gt=0, le=100, allow_inf_nan=False,
                           description="% of the fragrance load for an oil, % of the wax for an additive")
    price_per_unit_weight: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False,
                                         description="Price per one weight_unit (g or oz)")


class CostResult(BaseModel):
    per_candle: float
    materials: float = Field(description="Wax, fragrance, additions, jar, wicks and other parts, per candle")
    packaging: float = Field(description="Label, lid and box, per candle")
    labor: float
    overhead: float
    batch_total: float
    candle_count: int
    wax_per_candle: float
    fragrance_per_candle: float
    weight_unit: str
    warnings: list[str]
    method: str
    more: AppLinks


@server.tool(title="Cost per candle (materials, labor, overhead)", annotations=_ro("Cost per candle (materials, labor, overhead)"))
def estimate_candle_cost(
    fill_per_candle: float = Field(gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                   description="Wax + fragrance in one candle, in weight_unit (calculate_candle_wax)"),
    weight_unit: Literal["g", "oz"] = "oz",
    candle_count: int = Field(12, ge=1, le=MAX_COUNT),
    fragrance_percent: float = Field(8, ge=0, le=50, allow_inf_nan=False),
    fragrance_basis: Literal["wax", "total"] = "wax",
    extra_percent: float = Field(0, ge=0, le=100, allow_inf_nan=False, description="Spill extra on the pour"),
    wax_pack_price: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    wax_pack_weight: float = Field(0, ge=0, le=MAX_WEIGHT, allow_inf_nan=False),
    fragrance_pack_price: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    fragrance_pack_weight: float = Field(0, ge=0, le=MAX_WEIGHT, allow_inf_nan=False),
    pack_unit: WeightUnit = Field("lb", description="Unit of the wax and fragrance pack weights"),
    jar: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False, description="Price of one jar or tin"),
    wick_each: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    wicks_per_candle: int = Field(1, ge=0, le=20),
    label: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    lid: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    packaging: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False, description="Box, wrap, per candle"),
    other: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False, description="Other parts per candle"),
    labor_hours: float = Field(0, ge=0, le=10_000, allow_inf_nan=False, description="For the whole batch"),
    hourly_rate: float = Field(0, ge=0, le=1e6, allow_inf_nan=False),
    overhead_percent: float = Field(0, ge=0, le=1000, allow_inf_nan=False,
                                    description="On materials and packaging: electricity, test candles, breakage"),
    additions: list[AdditionIn] = Field(default_factory=list, max_length=MAX_ADDITIONS,
                                        description="Blended oils and additives, priced by weight"),
) -> CostResult:
    """Cost to make one candle and the whole batch: wax and fragrance oil priced by weight from the pack you buy,
    plus jar, wicks, label, lid, box, your labor spread over the batch and an overhead %. A blended second oil
    takes its share of the fragrance load and an additive (stearic, dye) its share of the wax, so the fill stays
    the same. Money in any one currency; use the result as candle_cost in price_candle_for_profit."""
    g = c.GRAMS_PER[weight_unit]
    pg = c.GRAMS_PER[pack_unit]
    b = c.batch(fill_per_candle * g, candle_count, fragrance_percent, fragrance_basis, extra_percent)
    inputs = c.CostInputs(
        wax_pack_price=wax_pack_price, wax_pack_grams=wax_pack_weight * pg,
        fragrance_pack_price=fragrance_pack_price, fragrance_pack_grams=fragrance_pack_weight * pg,
        vessel=jar, wick_each=wick_each, wicks=wicks_per_candle, label=label, lid=lid, packaging=packaging,
        other=other, labor_hours=labor_hours, hourly_rate=hourly_rate, overhead_pct=overhead_percent,
        additions=[c.Addition(a.kind, a.percent, a.price_per_unit_weight / g) for a in additions],
    )
    r = c.cost(b, inputs)
    warnings = []
    if (wax_pack_price > 0 and wax_pack_weight == 0) or (fragrance_pack_price > 0 and fragrance_pack_weight == 0):
        warnings.append("A pack price without its weight is left out: give the pack weight too.")
    if sum(a.percent for a in additions if a.kind == "oil") > 100:
        warnings.append("The blended oils add up to more than 100% of the load: each is scaled down to fit.")
    if r.per_candle <= 0:
        warnings.append("No costs given yet: add the wax and fragrance packs, the jar and the wick.")
    if c.fragrance_over_typical_max(fragrance_percent, fragrance_basis):
        warnings.append(FRAGRANCE_HIGH)
    return CostResult(
        per_candle=_money(r.per_candle), materials=_money(r.materials), packaging=_money(r.packaging),
        labor=_money(r.labor), overhead=_money(r.overhead), batch_total=_money(r.batch_total),
        candle_count=r.count, wax_per_candle=_r(b.wax_per_candle / g, weight_unit),
        fragrance_per_candle=_r(b.fragrance_per_candle / g, weight_unit), weight_unit=weight_unit,
        warnings=warnings,
        method="Pour = wax and fragrance (spill extra included) at pack price ÷ pack weight, per candle; + jar, "
               "wicks, other parts; + label, lid, box; + labor hours × rate ÷ candles; overhead % on materials and "
               "packaging.",
        more=app_links("cost"),
    )


# ---------------------------------------------------------------- price

class SaleOut(BaseModel):
    price: float
    fees: float = Field(description="What the channel takes: Etsy's fees, or card fee + booth share")
    vat: float
    payout: float = Field(description="Price + shipping charged − fees")
    profit: float = Field(description="Payout − VAT − shipping cost − candle cost")
    margin_percent: float
    fee_breakdown: dict[str, float]


class ChannelPrice(BaseModel):
    channel: str
    price_for_margin: float | None = Field(description="Exact price that keeps the margin; null when no price can")
    price_rounded_99: float | None = Field(description="Up to the next .99, still keeps the margin")
    at_rounded_price: SaleOut | None
    at_your_price: SaleOut | None = Field(description="The check of your_price, when given")
    note: str


class PriceResult(BaseModel):
    currency: str
    candle_cost: float
    margin_percent: float
    etsy_fees_used: dict[str, float | str]
    channels: list[ChannelPrice]
    shop_shelf_price: float | None = Field(description="What a shop usually charges for your wholesale candle")
    warnings: list[str]
    method: str
    more: AppLinks


def _etsy_out(s: c.Sale, f: c.EtsyFees) -> SaleOut:
    br = c.etsy_breakdown(s.price, s.shipping_charged, f)
    return SaleOut(price=_money(s.price), fees=_money(s.fees), vat=_money(s.vat), payout=_money(s.payout),
                   profit=_money(s.profit), margin_percent=round(s.margin_pct, 1),
                   fee_breakdown={"transaction": _money(br.transaction), "processing": _money(br.processing),
                                  "listing": _money(br.listing), "regulatory": _money(br.regulatory),
                                  "offsite_ads": _money(br.offsite_ads)})


def _plain_out(s: c.Sale, m: c.MarketFees | None) -> SaleOut:
    br = {} if m is None else {"card": _money(s.price * m.card_pct / 100 + m.card_fixed),
                               "booth_share": _money(m.booth_per_candle)}
    return SaleOut(price=_money(s.price), fees=_money(s.fees), vat=_money(s.vat), payout=_money(s.payout),
                   profit=_money(s.profit), margin_percent=round(s.margin_pct, 1), fee_breakdown=br)


ETSY_COUNTRY = {"GB": "uk", "DE": "de", "AT": "de", "NL": "de", "BE": "de", "IE": "de", "PT": "de", "FI": "de",
                "LU": "de", "FR": "fr", "ES": "es", "IT": "it", "CA": "ca", "AU": "au"}


@server.tool(title="Candle price for Etsy, craft fairs and wholesale", annotations=_ro("Candle price for Etsy, craft fairs and wholesale"))
def price_candle_for_profit(
    candle_cost: float = Field(ge=0, le=MAX_MONEY, allow_inf_nan=False,
                               description="Cost to make one candle (estimate_candle_cost), in currency"),
    margin_percent: float = Field(40, ge=0, lt=100, allow_inf_nan=False,
                                  description="Profit as a share of the price you want to keep"),
    currency: Currency = "$",
    channels: list[Literal["etsy", "market", "wholesale"]] = Field(
        default_factory=lambda: ["etsy", "market", "wholesale"], min_length=1, max_length=3),
    etsy_shop_country: str = Field("US", min_length=2, max_length=2,
                                   description="ISO code of the shop's country: picks Etsy's fee preset (US, GB, "
                                               "DE, FR, ES, IT, CA, AU; other EU → DE; elsewhere → US)"),
    offsite_ads_percent: Literal[0, 12, 15] = Field(0, description="Etsy Offsite Ads fee: 0 if not in the "
                                                                   "programme, 15, or 12 for $10k+ shops"),
    offsite_ads_share_percent: float = Field(100, ge=0, le=100, allow_inf_nan=False,
                                             description="Share of orders that come from Offsite Ads"),
    shipping_charged: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False,
                                    description="Shipping the Etsy buyer pays, per candle"),
    shipping_cost: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False,
                                 description="Your shipping label, per candle"),
    vat_percent: float | None = Field(None, ge=0, le=50, allow_inf_nan=False,
                                      description="VAT inside your Etsy and fair prices, if registered; or give "
                                                  "vat_country for the standard rate"),
    vat_country: str | None = Field(None, min_length=2, max_length=2,
                                    description="UK or EU ISO code for its standard VAT rate"),
    card_fee_percent: float = Field(2.6, ge=0, le=20, allow_inf_nan=False,
                                    description="Card reader at a fair (Square US in person 2.6 % + 15¢); 0 for cash"),
    card_fee_fixed: float | None = Field(None, ge=0, le=1000, allow_inf_nan=False,
                                         description="Per card payment; default 15¢ in currency"),
    booth_fee: float = Field(0, ge=0, le=MAX_MONEY, allow_inf_nan=False),
    expected_sales: int = Field(20, ge=1, le=MAX_COUNT, description="Candles you expect to sell at the fair"),
    shop_markup: float = Field(c.DEFAULT_SHOP_MARKUP, ge=1, le=10, allow_inf_nan=False,
                               description="Shops usually sell at 2× wholesale (keystone)"),
    your_price: float | None = Field(None, gt=0, le=MAX_MONEY, allow_inf_nan=False,
                                     description="A price to check: fees, profit and margin on each channel"),
) -> PriceResult:
    """What to charge for a candle so every sale keeps a profit margin after fees: on Etsy (6.5 % transaction fee on
    price + shipping, payment processing by shop country such as 3 % + $0.25 in the US or 4 % + £0.20 in the UK,
    $0.20 listing fee per sale, regulatory fee, optional Offsite Ads), at a craft fair (card reader fee and the
    booth fee spread over expected sales) and wholesale (keystone shelf price). price = (cost + shipping cost +
    fixed fees − shipping charged × (1 − fee %)) ÷ (1 − fee % − VAT share − margin). Also checks a given price:
    fees, payout, profit, margin, and a warning before you sell at a loss."""
    code = etsy_shop_country.upper()
    preset = ETSY_COUNTRY.get(code, "us")
    etsy = c.etsy_preset_in(preset, currency)
    etsy = replace(etsy, offsite_ads_pct=offsite_ads_percent, offsite_ads_share_pct=offsite_ads_share_percent)
    warnings = []
    if vat_percent is None and vat_country:
        vat_percent = c.VAT_STANDARD_RATES.get(vat_country.upper())
        if vat_percent is None:
            raise ToolError(f"No standard VAT rate for {vat_country}: give vat_percent (UK and EU only are listed).")
    vat = vat_percent or 0.0
    fixed = card_fee_fixed if card_fee_fixed is not None else c.convert_money(0.15, "$", currency)
    market = c.MarketFees(card_pct=card_fee_percent, card_fixed=fixed, booth_fee=booth_fee,
                          expected_sales=expected_sales)
    if currency != c.PRESET_CURRENCY[preset]:
        warnings.append(f"Etsy's fixed fees for the {preset.upper()} preset were converted to {currency} at a "
                        "rounded rate; check them on Etsy's fee page.")
    out = []
    for ch in dict.fromkeys(channels):
        p = c.price_for_margin(ch, candle_cost, margin_percent, etsy, market, shipping_charged, shipping_cost, vat)

        def sale(price):
            if ch == "etsy":
                return _etsy_out(c.etsy_sale(price, candle_cost, etsy, shipping_charged, shipping_cost, vat), etsy)
            if ch == "market":
                return _plain_out(c.market_sale(price, candle_cost, market, vat), market)
            return _plain_out(c.wholesale_sale(price, candle_cost), None)

        rounded = c.round_up_99(p) if p is not None else None
        mine = sale(your_price) if your_price is not None else None
        note = {"etsy": f"Etsy {preset.upper()} fees, {etsy.pct:g} % + {etsy.fixed:.2f} {currency} per sale.",
                "market": f"Card {card_fee_percent:g} % + {fixed:g} {currency}, booth {booth_fee:g} ÷ "
                          f"{expected_sales} candles.",
                "wholesale": "Wholesale price before VAT: cost ÷ (1 − margin)."}[ch]
        if p is None:
            warnings.append(f"{ch}: fees and this margin together take the whole price. Lower the margin.")
        if mine is not None and mine.profit < 0:
            warnings.append(f"{ch}: at {your_price:g} {currency} you lose money on every sale."
                            + (f" For a {margin_percent:g}% margin, charge {rounded:.2f}." if rounded else ""))
        out.append(ChannelPrice(channel=ch, price_for_margin=_money(p) if p is not None else None,
                                price_rounded_99=rounded, at_rounded_price=sale(rounded) if rounded else None,
                                at_your_price=mine, note=note))
    wholesale = next((o for o in out if o.channel == "wholesale"), None)
    shelf = _money(wholesale.price_for_margin * shop_markup) if wholesale and wholesale.price_for_margin else None
    return PriceResult(
        currency=currency, candle_cost=candle_cost, margin_percent=margin_percent,
        etsy_fees_used={"preset": preset, "transaction_pct": etsy.transaction_pct,
                        "processing_pct": etsy.processing_pct, "processing_fixed": etsy.processing_fixed,
                        "listing_fee": etsy.listing_fee, "regulatory_pct": etsy.regulatory_pct,
                        "offsite_ads_average_pct": etsy.offsite_ads_average_pct, "vat_percent": vat,
                        "checked": c.ETSY_FEES_CHECKED},
        channels=out, shop_shelf_price=shelf, warnings=warnings,
        method="Etsy fees from etsy.com/legal/fees and Etsy's payment processing page (checked 2026-11-11), "
               "cross-checked with Craftybase's 2026 guide. VAT in a VAT-inclusive price is rate ÷ (100 + rate). "
               "Not included: sales tax, currency conversion (2.5 %), Etsy Ads, the $100 Offsite Ads cap.",
        more=app_links("price"),
    )


# ---------------------------------------------------------------- wick

class BurnIn(BaseModel):
    hours: float = Field(4, gt=0, le=24, allow_inf_nan=False)
    melt_pool: Literal["short", "almost", "full"] = Field(description="How far the melt pool reached at the end: "
                                                                      "short of the edge, almost (within ¼ in), "
                                                                      "or full to the edge")
    flame: Literal["low", "good", "tall"] = Field("good", description="tall = over about 2 in (5 cm)")
    issues: list[Literal["soot", "mushroom", "tunnel", "flicker"]] = Field(default_factory=list, max_length=4)


class WickAdviceResult(BaseModel):
    advice: Literal["start", "keep_burning", "trim_and_retry", "wick_down", "wick_up", "looks_right"]
    message: str
    burns_logged: int
    full_melt_pool_hours: float | None = Field(description="About 1 hour per inch of diameter")
    burn_rate_per_hour: float | None = Field(description="Wax burned per hour, in weight_unit")
    burn_time_hours: float | None = Field(description="Whole candle's burn time at that rate")
    weight_unit: str
    warnings: list[str]
    safety: str
    method: str
    more: AppLinks


@server.tool(title="Wick size up or down from burn tests", annotations=_ro("Wick size up or down from burn tests"))
def advise_wick_from_burn_tests(
    burns: list[BurnIn] = Field(default_factory=list, max_length=MAX_BURNS,
                                description="Test burns of one candle and wick, oldest first"),
    jar_diameter: float | None = Field(None, gt=0, le=MAX_LENGTH, allow_inf_nan=False),
    length_unit: LengthUnit = "in",
    weight_before: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                        description="Candle's weight before the first burn, for the burn rate"),
    weight_now: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False),
    hours_burned: float | None = Field(None, gt=0, le=10_000, allow_inf_nan=False,
                                       description="Total hours burned between the two weighings"),
    fill_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                      description="Wax + fragrance in the candle, for its burn time"),
    weight_unit: Literal["g", "oz"] = "oz",
) -> WickAdviceResult:
    """Whether to go one wick size up or down, or keep the wick, from a candle's test burns, following
    CandleScience's burn test guide: a tall flame, heavy soot or mushrooming in two burns → one size down (one tall
    flame alone is often an untrimmed wick: trim to ¼ in and burn again); judge from the 4th burn of up to 4 hours;
    a melt pool short of the edge, tunneling or a low flame then → one size up; a full pool and steady flame → keep
    it. Also the hours a full melt pool takes (about 1 hour per inch of diameter) and the measured burn rate and
    burn time. It does not name a wick size for a diameter: start from the wick supplier's chart."""
    sessions = [c.Burn(b.hours, b.melt_pool, b.flame, frozenset(b.issues)) for b in burns]
    a = c.wick_advice(sessions)
    msg = c.ADVICE[a].format(done=len(sessions), total=c.BURNS_TO_JUDGE)
    warnings = []
    if any(b.hours > c.RECOMMENDED_BURN_HOURS for b in burns):
        warnings.append("Longer than 4 hours can overheat the jar. Test burns stop at 4 hours.")
    if any(b.hours < c.RECOMMENDED_BURN_HOURS and b.melt_pool != "full" for b in burns):
        warnings.append("Burns shorter than 4 hours don't show the melt pool a wick can reach.")
    rate = None
    if None not in (weight_before, weight_now, hours_burned):
        rate = c.burn_rate_per_hour(weight_before, weight_now, hours_burned)
        if rate is None:
            raise ToolError("weight_now must be lower than weight_before for a burn rate.")
    btime = c.burn_time_hours(fill_weight, rate) if fill_weight else None
    if not burns and jar_diameter is None and rate is None:
        warnings.append("No burns logged yet. Start from your wick supplier's chart for this wax and diameter, then "
                        "test that size, one up and one down.")
    return WickAdviceResult(
        advice=a, message=msg, burns_logged=len(sessions),
        full_melt_pool_hours=c.full_pool_hours(jar_diameter * c.MM_PER[length_unit]) if jar_diameter else None,
        burn_rate_per_hour=round(rate, 3) if rate is not None else None,
        burn_time_hours=round(btime, 1) if btime is not None else None,
        weight_unit=weight_unit, warnings=warnings, safety=SAFETY,
        method="CandleScience, How to Conduct a Burn Test: burn up to 4 hours, cool at least 5, judge from the 4th "
               "burn; the pool should reach within ¼ in (6 mm) of the edge, ¼–½ in deep. Full pool ≈ 1 hour per "
               "inch of diameter (Wholesale Supplies Plus). Burn time = fill ÷ measured burn rate; a jar leaves a "
               "little wax under the wick tab.",
        more=app_links("wick"),
    )


# Plain-text routes next to /mcp: the OpenAI domain check and a health check for the proxy and uptime monitors.
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@server.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> PlainTextResponse:
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    return PlainTextResponse(token, status_code=200 if token else 404)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def build_app():
    """PUBLIC_HOST (e.g. mcp.zhukovskyi.space) is the Host the proxy passes; other hosts are refused (DNS rebinding
    protection). Without it only localhost works."""
    from mcp.server.transport_security import TransportSecuritySettings

    port = os.environ.get("PORT", "8000")
    hosts = ["127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}"]
    origins = ["https://chatgpt.com", "https://chat.openai.com", "https://platform.openai.com", "https://claude.ai"]
    origins += [o.strip() for o in os.environ.get("EXTRA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("PUBLIC_HOST", "").strip()
    if public:
        hosts.append(public)
        origins.append(f"https://{public}")
    security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                     host=os.environ.get("HOST", "127.0.0.1"),
                                     streamable_http_path=os.environ.get("MCP_PATH", "/mcp"))
    return NoStreamOnGet(app)  # .app is the inner Starlette app; the multi-server host starts its lifespan


class NoStreamOnGet:
    """Stateless JSON server: GET on the MCP path answers 405 at once instead of holding an event stream open."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/").endswith("/mcp"):
            await PlainTextResponse("MCP endpoint: send JSON-RPC with POST.", status_code=405,
                                    headers={"Allow": "POST"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def main():
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        import uvicorn

        uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=True)
