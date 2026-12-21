"""
Broiler Batch Tracker - profit, FCR and break-even for a batch of broiler chickens.

For small poultry raisers (e.g. 500-2,000 heads per batch): log daily deaths,
feed sacks used and sample weights, add expenses, and see at any day

  * birds alive and mortality %
  * feed conversion ratio (FCR) vs. a standard broiler curve
  * cost so far and cost per live bird
  * break-even selling price per kilo
  * projected profit at harvest, then the actual profit once sold

Run:   python broiler.py          (Tkinter app)
       python broiler.py --demo   (prints a sample batch report)
Data is saved to broiler_batches.json next to this file.
Standard library only (Python 3.10+).
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

DATA_FILE = Path(__file__).with_name("broiler_batches.json")
SACK_KG = 50

FEEDS = {  # feed stage -> default price per 50 kg sack (PHP)
    "Booster": 1_950.0,
    "Starter": 1_850.0,
    "Finisher": 1_780.0,
}

# Typical broiler (Cobb/Ross-type, Philippine farm conditions) by age in days:
# (day, average live weight kg, cumulative feed per bird kg)
STANDARD = [
    (0, 0.042, 0.0),
    (7, 0.180, 0.150),
    (14, 0.450, 0.520),
    (21, 0.900, 1.150),
    (28, 1.450, 2.050),
    (35, 2.000, 3.100),
    (42, 2.550, 4.300),
]

EXPENSE_TYPES = ["Vitamins & vaccines", "Electricity", "Labor", "Litter / ipa", "Water", "Brooding (LPG/charcoal)", "Transport", "Other"]


def standard_at(day: float) -> tuple[float, float]:
    """Interpolated (weight kg, cumulative feed kg per bird) for an age in days."""
    day = max(0.0, min(day, STANDARD[-1][0]))
    for (d0, w0, f0), (d1, w1, f1) in zip(STANDARD, STANDARD[1:]):
        if d0 <= day <= d1:
            t = (day - d0) / (d1 - d0)
            return w0 + t * (w1 - w0), f0 + t * (f1 - f0)
    return STANDARD[-1][1], STANDARD[-1][2]


def peso(x: float) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}P{abs(x):,.2f}"


# --------------------------------------------------------------------------- model

@dataclass
class DayLog:
    day: int                 # age of the birds (day 1 = first day after arrival)
    deaths: int = 0
    feed: str = "Starter"
    sacks: float = 0.0
    sample_kg: float | None = None   # average weight of a weighed sample, if done
    note: str = ""


@dataclass
class Expense:
    day: int
    kind: str
    amount: float
    note: str = ""


@dataclass
class Harvest:
    heads: int
    total_kg: float
    price_per_kg: float
    buyer: str = ""

    @property
    def revenue(self) -> float:
        return self.total_kg * self.price_per_kg


@dataclass
class Batch:
    name: str
    start: str                    # ISO date chicks arrived
    chicks: int
    chick_price: float = 38.0
    target_day: int = 35
    sell_price: float = 125.0     # expected live-weight price per kg
    feed_prices: dict = field(default_factory=lambda: dict(FEEDS))
    logs: list[DayLog] = field(default_factory=list)
    expenses: list[Expense] = field(default_factory=list)
    harvest: Harvest | None = None

    # ---- validation -------------------------------------------------------
    def __post_init__(self):
        if not self.name.strip():
            raise ValueError("Batch name is required.")
        if self.chicks <= 0:
            raise ValueError("Number of chicks must be above zero.")
        if self.chick_price < 0 or self.sell_price < 0:
            raise ValueError("Prices can't be negative.")
        date.fromisoformat(self.start)  # raises ValueError if bad

    # ---- logging ----------------------------------------------------------
    def add_log(self, log: DayLog) -> None:
        if log.day < 1:
            raise ValueError("Day must be 1 or later.")
        if log.deaths < 0 or log.sacks < 0:
            raise ValueError("Deaths and sacks can't be negative.")
        if log.feed not in self.feed_prices:
            raise ValueError(f"Unknown feed '{log.feed}'.")
        if log.sample_kg is not None and not (0.02 <= log.sample_kg <= 5):
            raise ValueError("Sample weight should be between 0.02 and 5 kg per bird.")
        alive_before = self.alive(upto=log.day) + sum(l.deaths for l in self.logs if l.day == log.day)
        if log.deaths > alive_before:
            raise ValueError(f"Only {alive_before} birds are alive on day {log.day}.")
        self.logs = [l for l in self.logs if l.day != log.day] + [log]   # one entry per day
        self.logs.sort(key=lambda l: l.day)

    def add_expense(self, e: Expense) -> None:
        if e.amount <= 0:
            raise ValueError("Expense amount must be above zero.")
        self.expenses.append(e)

    # ---- numbers ----------------------------------------------------------
    @property
    def age(self) -> int:
        """Latest logged day (0 if nothing logged yet)."""
        return max((l.day for l in self.logs), default=0)

    def date_of(self, day: int) -> date:
        return date.fromisoformat(self.start) + timedelta(days=day)

    def deaths(self, upto: int | None = None) -> int:
        return sum(l.deaths for l in self.logs if upto is None or l.day <= upto)

    def alive(self, upto: int | None = None) -> int:
        return self.chicks - self.deaths(upto)

    def mortality_pct(self) -> float:
        return 100.0 * self.deaths() / self.chicks

    def feed_kg(self) -> float:
        return sum(l.sacks for l in self.logs) * SACK_KG

    def feed_cost(self) -> float:
        return sum(l.sacks * self.feed_prices[l.feed] for l in self.logs)

    def other_cost(self) -> float:
        return sum(e.amount for e in self.expenses)

    def chick_cost(self) -> float:
        return self.chicks * self.chick_price

    def total_cost(self) -> float:
        return self.chick_cost() + self.feed_cost() + self.other_cost()

    def latest_weight(self) -> tuple[int, float] | None:
        """(day, kg) of the most recent sample weighing."""
        for l in sorted(self.logs, key=lambda l: l.day, reverse=True):
            if l.sample_kg:
                return l.day, l.sample_kg
        return None

    def estimated_weight(self, day: int | None = None) -> float:
        """Weight at `day`: the last sample scaled along the standard curve, or the standard itself."""
        day = self.age if day is None else day
        std_w, _ = standard_at(day)
        s = self.latest_weight()
        if not s:
            return std_w
        sd, sw = s
        ratio = sw / standard_at(sd)[0]
        return std_w * ratio

    def fcr(self) -> float | None:
        """Feed used / live weight gained. Lower is better (~1.6 at day 35 is good)."""
        if not self.logs:
            return None
        gained = self.alive() * (self.estimated_weight() - STANDARD[0][1])
        return self.feed_kg() / gained if gained > 0 else None

    def standard_fcr(self, day: int | None = None) -> float:
        day = self.age if day is None else day
        w, f = standard_at(day)
        return f / (w - STANDARD[0][1]) if w > STANDARD[0][1] else 0.0

    def feed_vs_standard(self) -> float | None:
        """Feed used per bird vs. the standard, as a ratio (1.10 = 10% more feed than standard)."""
        if not self.logs:
            return None
        avg_birds = (self.chicks + self.alive()) / 2
        _, std_feed = standard_at(self.age)
        return (self.feed_kg() / avg_birds) / std_feed if std_feed else None

    def break_even_per_kg(self, day: int | None = None) -> float | None:
        """Selling price per live kilo needed to recover all costs so far."""
        kg = self.alive() * self.estimated_weight(day)
        return self.total_cost() / kg if kg > 0 else None

    def projection(self) -> dict:
        """Projected numbers at the target harvest day, assuming the current pace continues."""
        days_left = max(0, self.target_day - self.age)
        daily_mort = (self.deaths() / self.age) if self.age else 0.0
        heads = max(0, round(self.alive() - daily_mort * days_left))
        w = self.estimated_weight(self.target_day)
        # feed still needed per bird from now to target, adjusted by how hungry this batch has been
        _, f_now = standard_at(self.age)
        _, f_end = standard_at(self.target_day)
        pace = self.feed_vs_standard() or 1.0
        feed_more_kg = max(0.0, (f_end - f_now) * heads * pace)
        sacks_more = math.ceil(feed_more_kg / SACK_KG)
        feed_more_cost = sacks_more * self.feed_prices["Finisher"]
        other_per_day = (self.other_cost() / self.age) if self.age else 0.0
        cost = self.total_cost() + feed_more_cost + other_per_day * days_left
        kg = heads * w
        revenue = kg * self.sell_price
        return {
            "days_left": days_left, "heads": heads, "weight": w, "kg": kg,
            "sacks_more": sacks_more, "cost": cost, "revenue": revenue,
            "profit": revenue - cost,
            "break_even": cost / kg if kg else None,
            "profit_per_head": (revenue - cost) / heads if heads else 0.0,
        }

    def actual(self) -> dict | None:
        if not self.harvest:
            return None
        h = self.harvest
        cost = self.total_cost()
        return {
            "heads": h.heads, "kg": h.total_kg, "avg": h.total_kg / h.heads if h.heads else 0,
            "revenue": h.revenue, "cost": cost, "profit": h.revenue - cost,
            "roi": 100 * (h.revenue - cost) / cost if cost else 0,
            "fcr": self.feed_kg() / (h.total_kg - self.chicks * STANDARD[0][1]) if h.total_kg else None,
        }

    def set_harvest(self, h: Harvest) -> None:
        if h.heads <= 0 or h.total_kg <= 0 or h.price_per_kg <= 0:
            raise ValueError("Heads, kilos and price must all be above zero.")
        if h.heads > self.alive():
            raise ValueError(f"Only {self.alive()} birds are alive - you can't sell {h.heads}.")
        avg = h.total_kg / h.heads
        if not (0.5 <= avg <= 4.5):
            raise ValueError(f"That's {avg:.2f} kg per bird - check the total kilos.")
        self.harvest = h

    # ---- persistence ------------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "Batch":
        d = dict(d)
        logs = [DayLog(**l) for l in d.pop("logs", [])]
        exps = [Expense(**e) for e in d.pop("expenses", [])]
        h = d.pop("harvest", None)
        b = Batch(**d)
        b.logs, b.expenses = logs, exps
        b.harvest = Harvest(**h) if h else None
        return b


def load_batches(path: Path = DATA_FILE) -> list[Batch]:
    if not path.exists():
        return []
    try:
        return [Batch.from_dict(x) for x in json.loads(path.read_text(encoding="utf-8"))]
    except (ValueError, TypeError, KeyError) as e:
        backup = path.with_suffix(".broken.json")
        path.replace(backup)
        print(f"Saved data could not be read ({e}). It was moved to {backup.name}.")
        return []


def save_batches(batches: list[Batch], path: Path = DATA_FILE) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([b.to_dict() for b in batches], indent=2), encoding="utf-8")
    tmp.replace(path)


# --------------------------------------------------------------------------- sample

def sample_batch() -> Batch:
    """A 1,000-head batch on day 24 - realistic numbers for Northern Mindanao."""
    b = Batch(name="Batch 7 - Dec", start=(date.today() - timedelta(days=24)).isoformat(),
              chicks=1000, chick_price=38.0, target_day=35, sell_price=125.0)
    deaths = [6, 4, 3, 2, 2, 1, 1, 1, 0, 1, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 2, 0, 1, 0]
    for d in range(1, 25):
        stage = "Booster" if d <= 10 else "Starter" if d <= 21 else "Finisher"
        _, f0 = standard_at(d - 1)
        _, f1 = standard_at(d)
        sacks = round((f1 - f0) * 1000 * 1.04 / SACK_KG * 2) / 2   # 4% over standard, half-sack steps
        sample = {7: 0.175, 14: 0.44, 21: 0.89}.get(d)
        b.add_log(DayLog(day=d, deaths=deaths[d - 1], feed=stage, sacks=sacks, sample_kg=sample))
    for day, kind, amt in [(0, "Brooding (LPG/charcoal)", 1_800), (1, "Vitamins & vaccines", 2_450), (1, "Litter / ipa", 900),
                           (7, "Vitamins & vaccines", 1_200), (10, "Electricity", 1_350), (14, "Vitamins & vaccines", 850),
                           (15, "Labor", 4_000), (20, "Electricity", 1_350)]:
        b.add_expense(Expense(day=day, kind=kind, amount=amt))
    return b


def report(b: Batch) -> str:
    p = b.projection()
    lines = [
        f"{b.name}  |  arrived {b.start}  |  day {b.age} of {b.target_day}",
        "-" * 60,
        f"Birds alive         {b.alive():>8,} of {b.chicks:,}   (mortality {b.mortality_pct():.1f}%)",
        f"Est. avg weight     {b.estimated_weight():>8.2f} kg   (standard {standard_at(b.age)[0]:.2f} kg)",
        f"Feed used           {b.feed_kg():>8,.0f} kg   ({b.feed_kg() / SACK_KG:.1f} sacks)",
        f"FCR                 {b.fcr() or 0:>8.2f}      (standard {b.standard_fcr():.2f})",
        "-" * 60,
        f"Chicks              {peso(b.chick_cost()):>14}",
        f"Feed                {peso(b.feed_cost()):>14}",
        f"Other expenses      {peso(b.other_cost()):>14}",
        f"TOTAL COST SO FAR   {peso(b.total_cost()):>14}",
        f"Break-even today    {peso(b.break_even_per_kg() or 0):>14} per kg live",
        "-" * 60,
        f"PROJECTION AT DAY {b.target_day}  ({p['days_left']} days left)",
        f"  Heads to sell     {p['heads']:>8,}",
        f"  Avg weight        {p['weight']:>8.2f} kg   -> {p['kg']:,.0f} kg live",
        f"  More feed needed  {p['sacks_more']:>8} sacks",
        f"  Total cost        {peso(p['cost']):>14}",
        f"  Revenue @ {peso(b.sell_price)}/kg {peso(p['revenue']):>11}",
        f"  PROFIT            {peso(p['profit']):>14}   ({peso(p['profit_per_head'])} per head)",
        f"  Break-even price  {peso(p['break_even'] or 0):>14} per kg",
    ]
    a = b.actual()
    if a:
        lines += ["-" * 60, "ACTUAL HARVEST",
                  f"  Sold {a['heads']:,} heads, {a['kg']:,.1f} kg (avg {a['avg']:.2f} kg)",
                  f"  Revenue {peso(a['revenue'])}  |  Cost {peso(a['cost'])}",
                  f"  PROFIT {peso(a['profit'])}  |  ROI {a['roi']:.1f}%"]
    return "\n".join(lines)


# --------------------------------------------------------------------------- GUI

def run_gui() -> None:
    import tkinter as tk
    from tkinter import messagebox, ttk

    batches = load_batches()
    if not batches:
        batches = [sample_batch()]
        save_batches(batches)

    INK, MUTED, BG, CARD, ACCENT, GOOD, BAD = "#1f2a1c", "#6b7466", "#f6f3ea", "#ffffff", "#c9761c", "#3d7d3a", "#b8412f"

    root = tk.Tk()
    root.title("Broiler Batch Tracker")
    root.geometry("1180x760")
    root.minsize(1000, 660)
    root.configure(bg=BG)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    base = ("Segoe UI", 10)
    style.configure(".", font=base, background=BG, foreground=INK)
    style.configure("Card.TFrame", background=CARD)
    style.configure("Card.TLabel", background=CARD, foreground=INK)
    style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 9))
    style.configure("Big.TLabel", background=CARD, foreground=INK, font=("Segoe UI", 18, "bold"))
    style.configure("Title.TLabel", background=BG, foreground=INK, font=("Segoe UI", 16, "bold"))
    style.configure("Sub.TLabel", background=BG, foreground=MUTED)
    style.configure("Accent.TButton", background=ACCENT, foreground="white", padding=(14, 6), borderwidth=0)
    style.map("Accent.TButton", background=[("active", "#a8600f")])
    style.configure("TButton", padding=(10, 5))
    style.configure("Treeview", rowheight=24, fieldbackground=CARD, background=CARD)
    style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 6))

    current = {"i": 0}

    def batch() -> Batch:
        return batches[current["i"]]

    def persist():
        try:
            save_batches(batches)
        except OSError as e:
            messagebox.showerror("Couldn't save", f"Your changes were not saved:\n{e}")

    # ----- layout: sidebar + main
    side = ttk.Frame(root, padding=12)
    side.pack(side="left", fill="y")
    ttk.Label(side, text="Batches", style="Title.TLabel").pack(anchor="w")
    batch_list = tk.Listbox(side, width=26, height=14, activestyle="none", relief="flat", highlightthickness=1,
                            highlightbackground="#ddd6c3", selectbackground=ACCENT, font=base)
    batch_list.pack(fill="y", expand=False, pady=(8, 8))
    ttk.Button(side, text="New batch", style="Accent.TButton", command=lambda: new_batch()).pack(fill="x")
    ttk.Button(side, text="Delete batch", command=lambda: delete_batch()).pack(fill="x", pady=(6, 0))

    main = ttk.Frame(root, padding=(4, 12, 12, 12))
    main.pack(side="left", fill="both", expand=True)
    title = ttk.Label(main, style="Title.TLabel")
    title.pack(anchor="w")
    subtitle = ttk.Label(main, style="Sub.TLabel")
    subtitle.pack(anchor="w", pady=(0, 8))

    kpi_row = ttk.Frame(main)
    kpi_row.pack(fill="x")
    kpis = {}
    for i, key in enumerate(["alive", "weight", "fcr", "cost", "breakeven", "profit"]):
        f = ttk.Frame(kpi_row, style="Card.TFrame", padding=(12, 8))
        f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
        kpi_row.columnconfigure(i, weight=1)
        lab = ttk.Label(f, style="Muted.TLabel")
        lab.pack(anchor="w")
        val = ttk.Label(f, style="Big.TLabel")
        val.pack(anchor="w")
        sub = ttk.Label(f, style="Muted.TLabel")
        sub.pack(anchor="w")
        kpis[key] = (lab, val, sub)

    nb = ttk.Notebook(main)
    nb.pack(fill="both", expand=True, pady=(12, 0))

    # ----- tab: daily log
    tab_log = ttk.Frame(nb, padding=10)
    nb.add(tab_log, text="Daily log")
    form = ttk.Frame(tab_log)
    form.pack(fill="x", pady=(0, 8))
    v_day, v_deaths, v_feed, v_sacks, v_sample, v_note = (tk.StringVar() for _ in range(6))
    v_feed.set("Starter")
    for col, (label, w, var) in enumerate([("Day", 5, v_day), ("Deaths", 6, v_deaths), ("Sacks", 6, v_sacks),
                                          ("Sample kg/bird", 9, v_sample), ("Note", 22, v_note)]):
        ttk.Label(form, text=label).grid(row=0, column=col if col < 2 else col + 1, sticky="w", padx=(0, 6))
        ttk.Entry(form, textvariable=var, width=w).grid(row=1, column=col if col < 2 else col + 1, sticky="w", padx=(0, 10))
    ttk.Label(form, text="Feed").grid(row=0, column=2, sticky="w")
    ttk.Combobox(form, textvariable=v_feed, values=list(FEEDS), width=10, state="readonly").grid(row=1, column=2, padx=(0, 10))
    ttk.Button(form, text="Save day", style="Accent.TButton", command=lambda: save_day()).grid(row=1, column=7, padx=(4, 0))
    log_err = ttk.Label(tab_log, foreground=BAD)
    log_err.pack(anchor="w")

    cols = ("day", "date", "deaths", "alive", "feed", "sacks", "sample", "std", "note")
    tree = ttk.Treeview(tab_log, columns=cols, show="headings", height=12)
    for c, t, w, a in [("day", "Day", 50, "center"), ("date", "Date", 95, "center"), ("deaths", "Deaths", 60, "e"),
                       ("alive", "Alive", 70, "e"), ("feed", "Feed", 80, "w"), ("sacks", "Sacks", 60, "e"),
                       ("sample", "Sample kg", 80, "e"), ("std", "Std kg", 70, "e"), ("note", "Note", 200, "w")]:
        tree.heading(c, text=t)
        tree.column(c, width=w, anchor=a, stretch=(c == "note"))
    tree.tag_configure("high", foreground=BAD)
    tree.pack(fill="both", expand=True)

    def on_pick(_e=None):
        sel = tree.selection()
        if not sel:
            return
        day = int(tree.item(sel[0], "values")[0])
        l = next(x for x in batch().logs if x.day == day)
        v_day.set(str(l.day)); v_deaths.set(str(l.deaths)); v_feed.set(l.feed); v_sacks.set(f"{l.sacks:g}")
        v_sample.set("" if l.sample_kg is None else f"{l.sample_kg:g}"); v_note.set(l.note)
    tree.bind("<<TreeviewSelect>>", on_pick)

    # ----- tab: expenses
    tab_exp = ttk.Frame(nb, padding=10)
    nb.add(tab_exp, text="Expenses")
    ef = ttk.Frame(tab_exp)
    ef.pack(fill="x", pady=(0, 8))
    e_day, e_kind, e_amt, e_note = (tk.StringVar() for _ in range(4))
    e_kind.set(EXPENSE_TYPES[0])
    ttk.Label(ef, text="Day").grid(row=0, column=0, sticky="w"); ttk.Entry(ef, textvariable=e_day, width=5).grid(row=1, column=0, padx=(0, 10))
    ttk.Label(ef, text="Type").grid(row=0, column=1, sticky="w"); ttk.Combobox(ef, textvariable=e_kind, values=EXPENSE_TYPES, width=22, state="readonly").grid(row=1, column=1, padx=(0, 10))
    ttk.Label(ef, text="Amount (P)").grid(row=0, column=2, sticky="w"); ttk.Entry(ef, textvariable=e_amt, width=10).grid(row=1, column=2, padx=(0, 10))
    ttk.Label(ef, text="Note").grid(row=0, column=3, sticky="w"); ttk.Entry(ef, textvariable=e_note, width=26).grid(row=1, column=3, padx=(0, 10))
    ttk.Button(ef, text="Add expense", style="Accent.TButton", command=lambda: add_exp()).grid(row=1, column=4)
    exp_err = ttk.Label(tab_exp, foreground=BAD)
    exp_err.pack(anchor="w")
    etree = ttk.Treeview(tab_exp, columns=("day", "kind", "amount", "note"), show="headings", height=12)
    for c, t, w, a in [("day", "Day", 60, "center"), ("kind", "Type", 200, "w"), ("amount", "Amount", 110, "e"), ("note", "Note", 300, "w")]:
        etree.heading(c, text=t); etree.column(c, width=w, anchor=a, stretch=(c == "note"))
    etree.pack(fill="both", expand=True)
    exp_total = ttk.Label(tab_exp, font=("Segoe UI", 10, "bold"))
    exp_total.pack(anchor="e", pady=(6, 0))

    # ----- tab: projection & harvest
    tab_proj = ttk.Frame(nb, padding=10)
    nb.add(tab_proj, text="Projection & harvest")
    proj_text = tk.Text(tab_proj, height=16, font=("Consolas", 10), relief="flat", bg=CARD, padx=12, pady=10, wrap="none")
    proj_text.pack(fill="both", expand=True)
    hf = ttk.Frame(tab_proj)
    hf.pack(fill="x", pady=(10, 0))
    h_heads, h_kg, h_price, h_buyer = (tk.StringVar() for _ in range(4))
    for col, (label, w, var) in enumerate([("Heads sold", 8, h_heads), ("Total live kg", 10, h_kg), ("Price per kg", 8, h_price), ("Buyer", 18, h_buyer)]):
        ttk.Label(hf, text=label).grid(row=0, column=col, sticky="w")
        ttk.Entry(hf, textvariable=var, width=w).grid(row=1, column=col, padx=(0, 10))
    ttk.Button(hf, text="Record harvest", style="Accent.TButton", command=lambda: record_harvest()).grid(row=1, column=4)
    h_err = ttk.Label(tab_proj, foreground=BAD)
    h_err.pack(anchor="w")

    # ----- settings row
    sf = ttk.Frame(main)
    sf.pack(fill="x", pady=(10, 0))
    s_sell, s_target = tk.StringVar(), tk.StringVar()
    ttk.Label(sf, text="Expected price per kg (live)").pack(side="left")
    ttk.Entry(sf, textvariable=s_sell, width=8).pack(side="left", padx=(6, 14))
    ttk.Label(sf, text="Harvest on day").pack(side="left")
    ttk.Entry(sf, textvariable=s_target, width=5).pack(side="left", padx=(6, 14))
    ttk.Button(sf, text="Update projection", command=lambda: update_settings()).pack(side="left")

    # ----- actions
    def num(s: str, what: str, integer=False, allow_blank=False):
        s = s.strip().replace(",", "")
        if not s:
            if allow_blank:
                return None
            raise ValueError(f"Enter {what}.")
        try:
            v = int(s) if integer else float(s)
        except ValueError:
            raise ValueError(f"{what.capitalize()} must be a number.") from None
        return v

    def save_day():
        try:
            log = DayLog(day=num(v_day.get(), "the day", True), deaths=num(v_deaths.get() or "0", "deaths", True),
                         feed=v_feed.get(), sacks=num(v_sacks.get() or "0", "sacks"),
                         sample_kg=num(v_sample.get(), "sample weight", allow_blank=True), note=v_note.get().strip())
            batch().add_log(log)
        except ValueError as e:
            log_err.config(text=str(e)); return
        log_err.config(text="")
        persist()
        v_day.set(str(log.day + 1)); v_deaths.set(""); v_sacks.set(""); v_sample.set(""); v_note.set("")
        refresh()

    def add_exp():
        try:
            batch().add_expense(Expense(day=num(e_day.get() or str(batch().age), "the day", True), kind=e_kind.get(),
                                        amount=num(e_amt.get(), "an amount"), note=e_note.get().strip()))
        except ValueError as e:
            exp_err.config(text=str(e)); return
        exp_err.config(text=""); e_amt.set(""); e_note.set("")
        persist(); refresh()

    def record_harvest():
        try:
            batch().set_harvest(Harvest(heads=num(h_heads.get(), "heads sold", True), total_kg=num(h_kg.get(), "total kilos"),
                                        price_per_kg=num(h_price.get(), "the price"), buyer=h_buyer.get().strip()))
        except ValueError as e:
            h_err.config(text=str(e)); return
        h_err.config(text="")
        persist(); refresh()

    def update_settings():
        try:
            sp = num(s_sell.get(), "a price")
            td = num(s_target.get(), "a day", True)
            if sp <= 0 or not (25 <= td <= 50):
                raise ValueError("Price must be above zero and harvest day between 25 and 50.")
        except ValueError as e:
            messagebox.showwarning("Check the numbers", str(e)); return
        batch().sell_price, batch().target_day = sp, td
        persist(); refresh()

    def new_batch():
        win = tk.Toplevel(root); win.title("New batch"); win.configure(bg=BG); win.transient(root); win.grab_set()
        fields = [("Batch name", f"Batch {len(batches) + 1}"), ("Date chicks arrived (YYYY-MM-DD)", date.today().isoformat()),
                  ("Number of chicks", "1000"), ("Price per chick (P)", "38"), ("Harvest on day", "35"), ("Expected price per kg (P)", "125")]
        vars_ = []
        for r, (lab, default) in enumerate(fields):
            ttk.Label(win, text=lab).grid(row=r, column=0, sticky="w", padx=12, pady=4)
            v = tk.StringVar(value=default); vars_.append(v)
            ttk.Entry(win, textvariable=v, width=18).grid(row=r, column=1, padx=12, pady=4)
        err = ttk.Label(win, foreground=BAD); err.grid(row=len(fields), column=0, columnspan=2, padx=12, sticky="w")

        def create():
            try:
                b = Batch(name=vars_[0].get().strip(), start=vars_[1].get().strip(), chicks=num(vars_[2].get(), "chicks", True),
                          chick_price=num(vars_[3].get(), "chick price"), target_day=num(vars_[4].get(), "harvest day", True),
                          sell_price=num(vars_[5].get(), "price per kg"))
            except (ValueError, TypeError) as e:
                err.config(text=str(e) if "isoformat" not in str(e) else "Use a date like 2026-12-01."); return
            batches.append(b); current["i"] = len(batches) - 1
            persist(); win.destroy(); refresh()
        ttk.Button(win, text="Create batch", style="Accent.TButton", command=create).grid(row=len(fields) + 1, column=1, sticky="e", padx=12, pady=10)

    def delete_batch():
        if len(batches) == 1:
            messagebox.showinfo("Keep one batch", "Create another batch before deleting this one."); return
        if messagebox.askyesno("Delete batch", f"Delete \"{batch().name}\" and all its logs? This can't be undone."):
            batches.pop(current["i"]); current["i"] = 0
            persist(); refresh()

    def on_select(_e=None):
        sel = batch_list.curselection()
        if sel:
            current["i"] = sel[0]
            refresh()
    batch_list.bind("<<ListboxSelect>>", on_select)

    def refresh():
        b = batch()
        batch_list.delete(0, "end")
        for x in batches:
            batch_list.insert("end", f"{x.name}  ({'sold' if x.harvest else f'day {x.age}'})")
        batch_list.selection_set(current["i"])
        title.config(text=b.name)
        subtitle.config(text=f"{b.chicks:,} chicks arrived {b.start}  ·  day {b.age} of {b.target_day}  ·  "
                             f"harvest around {b.date_of(b.target_day).strftime('%b %d')}")
        p = b.projection()
        fcr, sfcr = b.fcr(), b.standard_fcr()
        be = b.break_even_per_kg()
        a = b.actual()
        vals = {
            "alive": ("Birds alive", f"{b.alive():,}", f"Mortality {b.mortality_pct():.1f}%"),
            "weight": ("Est. avg weight", f"{b.estimated_weight():.2f} kg", f"Standard {standard_at(b.age)[0]:.2f} kg"),
            "fcr": ("FCR", f"{fcr:.2f}" if fcr else "-", f"Standard {sfcr:.2f}" if sfcr else "Log feed to compute"),
            "cost": ("Cost so far", peso(b.total_cost()), f"{peso(b.total_cost() / b.alive() if b.alive() else 0)} per bird"),
            "breakeven": ("Break-even today", f"{peso(be)}/kg" if be else "-", f"At day {b.target_day}: {peso(p['break_even'] or 0)}/kg"),
            "profit": ("Actual profit" if a else "Projected profit", peso(a["profit"] if a else p["profit"]),
                       f"ROI {a['roi']:.1f}%" if a else f"{peso(p['profit_per_head'])} per head"),
        }
        for k, (lab, val, sub) in vals.items():
            kpis[k][0].config(text=lab); kpis[k][1].config(text=val); kpis[k][2].config(text=sub)
        kpis["profit"][1].config(foreground=GOOD if (a["profit"] if a else p["profit"]) >= 0 else BAD)
        kpis["fcr"][1].config(foreground=BAD if fcr and sfcr and fcr > sfcr * 1.08 else INK)
        kpis["alive"][2].config(foreground=BAD if b.mortality_pct() > 5 else MUTED)

        tree.delete(*tree.get_children())
        for l in sorted(b.logs, key=lambda l: l.day, reverse=True):
            tree.insert("", "end", values=(l.day, b.date_of(l.day).strftime("%b %d"), l.deaths, f"{b.alive(l.day):,}", l.feed,
                                           f"{l.sacks:g}", f"{l.sample_kg:.2f}" if l.sample_kg else "", f"{standard_at(l.day)[0]:.2f}", l.note),
                        tags=("high",) if l.deaths > max(3, b.chicks * 0.005) else ())
        if not v_day.get():
            v_day.set(str(b.age + 1))
        if b.logs and not v_sacks.get():
            v_feed.set(max(b.logs, key=lambda l: l.day).feed)   # keep feeding what was fed last
        etree.delete(*etree.get_children())
        for e in sorted(b.expenses, key=lambda e: e.day, reverse=True):
            etree.insert("", "end", values=(e.day, e.kind, peso(e.amount), e.note))
        exp_total.config(text=f"Other expenses total: {peso(b.other_cost())}   ·   Feed: {peso(b.feed_cost())}   ·   Chicks: {peso(b.chick_cost())}")
        proj_text.config(state="normal"); proj_text.delete("1.0", "end"); proj_text.insert("1.0", report(b)); proj_text.config(state="disabled")
        s_sell.set(f"{b.sell_price:g}"); s_target.set(str(b.target_day))

    refresh()
    root.mainloop()


if __name__ == "__main__":
    if "--demo" in sys.argv:
        print(report(sample_batch()))
    else:
        run_gui()
