"""Domain catalogues: vocabulary, metric definitions and plausible value ranges.

Pure data, no randomness. ``generator`` draws from these tables with seeded streams.
Concepts used by the generator:

* ``Dim``: a list of entities (lines, stores, lanes ...) a metric can be broken down by.
* ``Pair``: an additive primary metric A (shown as KPI, table column, bar chart) and a smaller
  additive metric B (scrap, returns, delays) whose ratio to A is the "rate" column.
* ``ExtraKpi``: independent KPI cards that are not part of any redundancy group.
* ``TableExtra``: an optional extra additive table column.
* ``StatusMetric``: a thresholded metric for the status panel.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Dim:
    noun: str
    names: tuple[str, ...]
    status_ok: bool = True  # may be used as the item list of a status panel
    weights: tuple[float, ...] = ()  # typical relative share of each name (series dims only)


@dataclass(frozen=True)
class Pair:
    a_id: str
    a_name: str  # KPI title / metric name
    a_short: str  # used in panel titles ("Output by line")
    a_unit: str
    a_col: str  # table column header
    b_id: str
    b_name: str
    b_short: str  # lower case, used in titles ("Output and scrap by ...")
    b_unit: str
    b_col: str
    rate_col: str
    rate_lo: float  # base rate range in percent (B / A * 100)
    rate_hi: float
    a_lo: int  # range of the dashboard-wide total of A
    a_hi: int
    exclude_dims: tuple[str, ...] = ()  # dimension nouns that make no sense for A


@dataclass(frozen=True)
class ExtraKpi:
    id: str
    name: str
    unit: str
    lo: float
    hi: float
    dec: int
    caption: str


@dataclass(frozen=True)
class TableExtra:
    id: str
    col: str
    lo: int  # per-row value range
    hi: int


@dataclass(frozen=True)
class StatusMetric:
    id: str
    name: str  # lower case, used in panel title ("Line defect rate status")
    unit: str
    suffix: str  # as printed in the rule text: "%", " h", " days"
    higher_is_worse: bool
    warn: float
    alert: float
    ok: tuple[float, float]  # value ranges strictly inside each state band
    warn_band: tuple[float, float]
    alert_band: tuple[float, float]
    clash: tuple[str, ...] = ()  # pair / extra-KPI ids describing the same concept (never co-occur)


@dataclass(frozen=True)
class Domain:
    key: str
    sites: tuple[str, ...]
    dash_titles: tuple[str, ...]
    entity_dims: tuple[Dim, ...]
    series_dims: tuple[Dim, ...]
    pairs: tuple[Pair, ...]
    extra_kpis: tuple[ExtraKpi, ...]
    table_extras: tuple[TableExtra, ...]
    status_metrics: tuple[StatusMetric, ...]


MANUFACTURING = Domain(
    key="manufacturing",
    sites=("Northfield Plant", "Riverside Works", "Eastgate Factory", "Lakeview Assembly",
           "Ironbridge Plant", "Westfield Works", "Harbor Foundry", "Summit Plant", "Oakridge Mill"),
    dash_titles=("Plant Operations Overview", "Production Performance", "Shop Floor Dashboard",
                 "Factory Control Room"),
    entity_dims=(
        Dim("line", tuple(f"Line {c}" for c in "ABCDEFGH")),
        Dim("machine", ("Press 1", "Press 2", "Lathe 1", "Lathe 2", "Mill 1", "Mill 2", "Welder 1",
                        "Welder 2")),
        Dim("department", ("Stamping", "Welding", "Assembly", "Painting", "Packaging", "Machining",
                           "Molding", "Finishing")),
        Dim("product family", ("Gearboxes", "Brackets", "Housings", "Valves", "Pumps", "Shafts",
                               "Fasteners", "Connectors"), status_ok=False),
    ),
    series_dims=(
        Dim("shift", ("Day shift", "Evening shift", "Night shift", "Weekend shift"), weights=(1.0, 0.8, 0.55, 0.35)),
        Dim("hall", ("North hall", "South hall", "East hall", "West hall")),
    ),
    pairs=(
        Pair("production", "Total production", "Output", "units", "Output (units)",
             "scrap", "Scrap units", "scrap", "units", "Scrap (units)", "Scrap rate (%)",
             1.2, 4.2, 6_000, 220_000),
        Pair("units_produced", "Units produced", "Production", "units", "Produced (units)",
             "defects", "Defective units", "defects", "units", "Defects (units)", "Defect rate (%)",
             1.0, 5.0, 8_000, 260_000),
        Pair("run_hours", "Machine run time", "Run time", "h", "Run time (h)",
             "downtime_h", "Unplanned downtime", "downtime", "h", "Downtime (h)", "Downtime rate (%)",
             3.0, 11.0, 1_800, 60_000, ("product family",)),
    ),
    extra_kpis=(
        ExtraKpi("oee", "OEE", "%", 62, 91, 1, "Period average"),
        ExtraKpi("fpy", "First-pass yield", "%", 92, 99, 1, "Period average"),
        ExtraKpi("operators", "Active operators", "people", 40, 420, 0, "Latest reading"),
        ExtraKpi("cycle_time", "Avg cycle time", "s", 28, 96, 1, "Period average"),
        ExtraKpi("energy_unit", "Energy per unit", "kWh", 0.8, 4.5, 2, "Period average"),
        ExtraKpi("open_wo", "Open work orders", "orders", 14, 160, 0, "Latest reading"),
    ),
    table_extras=(
        TableExtra("headcount", "Headcount", 12, 180),
        TableExtra("changeovers", "Changeovers", 4, 60),
        TableExtra("quality_checks", "Quality checks", 50, 900),
    ),
    status_metrics=(
        StatusMetric("defect_rate", "defect rate", "%", "%", True, 3.0, 5.0,
                     (0.8, 2.6), (3.2, 4.7), (5.3, 8.5), ("production", "units_produced", "fpy")),
        StatusMetric("oee_status", "OEE", "%", "%", False, 75.0, 65.0,
                     (78.0, 92.0), (66.0, 74.0), (48.0, 64.0), ("oee",)),
        StatusMetric("downtime_share", "downtime", "%", "%", True, 6.0, 10.0,
                     (1.5, 5.2), (6.4, 9.4), (10.6, 16.0), ("run_hours",)),
    ),
)

RETAIL = Domain(
    key="retail",
    sites=("Metro Region", "Coastal Region", "Central Region", "Northern Region", "Capital District",
           "Valley Stores", "Lakeshore Region", "Southern Region"),
    dash_titles=("Retail Performance Overview", "Store Operations Dashboard",
                 "Sales and Inventory Monitor", "Merchandising Dashboard"),
    entity_dims=(
        Dim("store", ("Downtown", "Riverside", "Airport", "Harbor Mall", "Westfield", "Old Town",
                      "Lakeside", "Hilltop")),
        Dim("category", ("Grocery", "Apparel", "Electronics", "Home & Garden", "Beauty", "Toys",
                         "Sports", "Footwear")),
        Dim("region", ("North", "South", "East", "West", "Central", "Coastal", "Metro", "Highlands")),
    ),
    series_dims=(
        Dim("channel", ("In-store", "Online", "Click & collect", "Marketplace"), weights=(1.0, 0.7, 0.35, 0.3)),
        Dim("daypart", ("Morning", "Afternoon", "Evening", "Late night"), weights=(0.8, 1.0, 0.9, 0.25)),
    ),
    pairs=(
        Pair("units_sold", "Units sold", "Units sold", "units", "Units sold",
             "returns", "Returned units", "returns", "units", "Returns (units)", "Return rate (%)",
             2.0, 9.0, 8_000, 400_000),
        Pair("net_sales", "Net sales", "Net sales", "USD", "Net sales (USD)",
             "markdown_sales", "Markdown sales", "markdowns", "USD", "Markdowns (USD)",
             "Markdown share (%)", 6.0, 22.0, 60_000, 2_400_000),
        Pair("orders", "Orders placed", "Orders", "orders", "Orders",
             "cancelled", "Cancelled orders", "cancellations", "orders", "Cancelled", "Cancel rate (%)",
             1.5, 7.0, 5_000, 250_000),
    ),
    extra_kpis=(
        ExtraKpi("conversion", "Conversion rate", "%", 1.8, 6.5, 1, "Period average"),
        ExtraKpi("basket", "Average basket", "USD", 28, 96, 2, "Period average"),
        ExtraKpi("stock_cover", "Stock cover", "days", 12, 45, 0, "Latest reading"),
        ExtraKpi("margin", "Gross margin", "%", 22, 48, 1, "Period average"),
        ExtraKpi("promos", "Active promotions", "promos", 4, 40, 0, "Latest reading"),
        ExtraKpi("items_basket", "Items per basket", "items", 2.1, 4.8, 1, "Period average"),
    ),
    table_extras=(
        TableExtra("staff_hours", "Staff hours", 120, 900),
        TableExtra("promo_items", "Promo items", 20, 300),
        TableExtra("signups", "Loyalty signups", 30, 500),
    ),
    status_metrics=(
        StatusMetric("stock_cover_status", "stock cover", "days", " days", False, 14.0, 7.0,
                     (16.0, 40.0), (8.0, 13.0), (2.0, 6.0), ("stock_cover",)),
        StatusMetric("return_rate", "return rate", "%", "%", True, 6.0, 9.0,
                     (1.5, 5.2), (6.3, 8.6), (9.4, 14.0), ("units_sold",)),
        StatusMetric("sell_through", "sell-through", "%", "%", False, 55.0, 40.0,
                     (58.0, 85.0), (42.0, 53.0), (20.0, 38.0)),
    ),
)

LOGISTICS = Domain(
    key="logistics",
    sites=("Central Hub Network", "Gulf Coast Network", "Midwest Network", "Pacific Network",
           "Eastern Corridor", "Southern Network", "Mountain Network"),
    dash_titles=("Logistics Control Tower", "Shipment Performance Overview",
                 "Distribution Network Monitor", "Fulfilment Operations Dashboard"),
    entity_dims=(
        Dim("warehouse", ("Memphis Hub", "Dallas DC", "Chicago Hub", "Atlanta DC", "Denver DC",
                          "Phoenix DC", "Seattle DC", "Newark Hub")),
        Dim("lane", ("Chicago-Dallas", "Atlanta-Newark", "Denver-Phoenix", "Seattle-Denver",
                     "Memphis-Atlanta", "Dallas-Phoenix", "Newark-Chicago", "Memphis-Dallas")),
        Dim("carrier", ("Apex Freight", "BlueLine", "Cargo One", "Delta Haul", "Eagle Express",
                        "Falcon Cargo", "Globe Ship", "Harbor Lines")),
    ),
    series_dims=(
        Dim("mode", ("Road", "Rail", "Air", "Sea"), weights=(1.0, 0.5, 0.3, 0.35)),
        Dim("service level", ("Standard", "Express", "Economy", "Same-day"), weights=(1.0, 0.6, 0.8, 0.25)),
    ),
    pairs=(
        Pair("shipments", "Total shipments", "Shipments", "shipments", "Shipments",
             "delayed", "Delayed shipments", "delays", "shipments", "Delayed", "Delay rate (%)",
             3.0, 12.0, 4_000, 180_000),
        Pair("parcels", "Parcels handled", "Parcels", "parcels", "Parcels",
             "damaged", "Damaged parcels", "damage", "parcels", "Damaged", "Damage rate (%)",
             0.4, 2.6, 20_000, 600_000),
        Pair("pallets", "Pallets received", "Pallets", "pallets", "Pallets",
             "held_pallets", "Pallets on hold", "holds", "pallets", "On hold", "Hold rate (%)",
             2.0, 9.0, 3_000, 120_000),
    ),
    extra_kpis=(
        ExtraKpi("otd", "On-time delivery", "%", 88, 98.5, 1, "Period average"),
        ExtraKpi("dwell", "Avg dwell time", "h", 2.5, 8.5, 1, "Period average"),
        ExtraKpi("backlog", "Orders in backlog", "orders", 150, 1_900, 0, "Latest reading"),
        ExtraKpi("cost_ship", "Cost per shipment", "USD", 9, 48, 2, "Period average"),
        ExtraKpi("fill_rate", "Fill rate", "%", 92, 99.5, 1, "Period average"),
        ExtraKpi("dock_util", "Dock utilisation", "%", 54, 93, 1, "Latest reading"),
    ),
    table_extras=(
        TableExtra("dock_appts", "Dock appointments", 20, 400),
        TableExtra("trucks", "Trucks", 15, 320),
        TableExtra("staffed_shifts", "Staffed shifts", 10, 80),
    ),
    status_metrics=(
        StatusMetric("on_time_rate", "on-time rate", "%", "%", False, 92.0, 85.0,
                     (93.0, 99.0), (86.0, 91.0), (70.0, 84.0), ("otd", "shipments")),
        StatusMetric("dwell_status", "dwell time", "h", " h", True, 6.0, 9.0,
                     (2.0, 5.2), (6.4, 8.6), (9.5, 15.0), ("dwell",)),
        StatusMetric("damage_status", "damage rate", "%", "%", True, 1.0, 2.0,
                     (0.2, 0.8), (1.2, 1.8), (2.2, 3.5), ("parcels",)),
    ),
)

CATALOGUE: dict[str, Domain] = {d.key: d for d in (MANUFACTURING, RETAIL, LOGISTICS)}
