# Broiler Batch Tracker (Python)

A desktop app for small poultry raisers (500–2,000 heads per batch) to know — every day — whether a broiler batch is making money. Log deaths, feed sacks and sample weights; it tracks mortality, FCR against a standard broiler curve, cost per bird, break-even price, and projects the profit at harvest.

## Features

- **Batches** — chicks, chick price, arrival date, target harvest day, expected live-weight price per kg. Keep several batches.
- **Daily log** — deaths, feed stage (Booster / Starter / Finisher) and sacks used, optional sample weight per bird, notes. One entry per day (saving the same day again replaces it). The feed dropdown keeps the last feed used. High-mortality days are shown in red. You can't log more deaths than birds alive.
- **Expenses** — vitamins & vaccines, electricity, labor, litter, brooding, transport and more.
- **Live KPIs** — birds alive and mortality %, estimated average weight vs. standard, **FCR** vs. standard, cost so far and per bird, **break-even price per kg** today and at harvest, projected profit and profit per head.
- **Projection** — heads to sell (using the current mortality pace), harvest weight (latest sample scaled along the standard growth curve), feed sacks still needed (adjusted for how much this batch eats compared with the standard), total cost, revenue and profit.
- **Harvest** — record heads sold, total live kg, price and buyer → actual profit and ROI. Checks for impossible entries (selling more birds than are alive, 0.2 kg per bird, etc.).
- Data saved to `broiler_batches.json` (written safely through a temp file; a damaged file is moved aside instead of crashing).

## Run

Python 3.10+, standard library only (Tkinter).

```bash
python broiler.py          # open the app (a sample 1,000-head batch is created the first time)
python broiler.py --demo   # print a sample batch report in the terminal
python -m unittest test_broiler.py   # 17 tests
```

## Sample output

```
Batch 7 - Dec  |  arrived 2026-11-27  |  day 24 of 35
Birds alive              973 of 1,000   (mortality 2.7%)
Est. avg weight         1.12 kg   (standard 1.14 kg)
FCR                     1.52      (standard 1.40)
TOTAL COST SO FAR      P111,225.00
Break-even today           P101.78 per kg live
PROJECTION AT DAY 35  (11 days left)
  Heads to sell          961
  Avg weight            1.98 kg   -> 1,901 kg live
  More feed needed        32 sacks
  PROFIT                P63,024.72   (P65.58 per head)
  Break-even price          P91.84 per kg
```

The standard curve is a typical commercial broiler profile (about 2.0 kg and 3.1 kg cumulative feed per bird at day 35). Adjust `STANDARD` and `FEEDS` in `broiler.py` to match your strain and feed supplier.

---
Made by John Francis
