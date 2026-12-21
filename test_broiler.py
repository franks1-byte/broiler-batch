"""Unit tests for broiler.py - run with: python -m unittest test_broiler.py"""
import tempfile
import unittest
from pathlib import Path

from broiler import (SACK_KG, Batch, DayLog, Expense, Harvest, load_batches,
                     sample_batch, save_batches, standard_at)


def fresh(chicks=1000):
    return Batch(name="Test", start="2026-12-01", chicks=chicks, chick_price=40, target_day=35, sell_price=120)


class StandardCurve(unittest.TestCase):
    def test_exact_points(self):
        self.assertAlmostEqual(standard_at(35)[0], 2.0)
        self.assertAlmostEqual(standard_at(14)[1], 0.52)

    def test_interpolates_between_points(self):
        w, f = standard_at(10.5)  # halfway between day 7 and 14
        self.assertAlmostEqual(w, (0.18 + 0.45) / 2)
        self.assertAlmostEqual(f, (0.15 + 0.52) / 2)

    def test_clamps_outside_range(self):
        self.assertEqual(standard_at(-3), standard_at(0))
        self.assertEqual(standard_at(99), standard_at(42))


class Logging(unittest.TestCase):
    def test_alive_and_mortality(self):
        b = fresh()
        b.add_log(DayLog(day=1, deaths=8, sacks=1))
        b.add_log(DayLog(day=2, deaths=2, sacks=1))
        self.assertEqual(b.alive(), 990)
        self.assertAlmostEqual(b.mortality_pct(), 1.0)
        self.assertEqual(b.alive(upto=1), 992)

    def test_same_day_replaces_entry(self):
        b = fresh()
        b.add_log(DayLog(day=3, deaths=5, sacks=2))
        b.add_log(DayLog(day=3, deaths=1, sacks=2.5))
        self.assertEqual(len(b.logs), 1)
        self.assertEqual(b.deaths(), 1)
        self.assertEqual(b.feed_kg(), 2.5 * SACK_KG)

    def test_rejects_impossible_entries(self):
        b = fresh(chicks=10)
        with self.assertRaises(ValueError):
            b.add_log(DayLog(day=1, deaths=11))
        with self.assertRaises(ValueError):
            b.add_log(DayLog(day=0))
        with self.assertRaises(ValueError):
            b.add_log(DayLog(day=2, sacks=-1))
        with self.assertRaises(ValueError):
            b.add_log(DayLog(day=2, sample_kg=9))
        with self.assertRaises(ValueError):
            b.add_log(DayLog(day=2, feed="Pellets"))

    def test_bad_batch_inputs(self):
        with self.assertRaises(ValueError):
            Batch(name=" ", start="2026-12-01", chicks=10)
        with self.assertRaises(ValueError):
            Batch(name="A", start="12/01/2026", chicks=10)
        with self.assertRaises(ValueError):
            Batch(name="A", start="2026-12-01", chicks=0)


class Money(unittest.TestCase):
    def test_costs_add_up(self):
        b = fresh(chicks=100)
        b.add_log(DayLog(day=1, feed="Booster", sacks=2))     # 2 x 1950
        b.add_log(DayLog(day=2, feed="Starter", sacks=1))     # 1 x 1850
        b.add_expense(Expense(day=1, kind="Electricity", amount=500))
        self.assertEqual(b.chick_cost(), 4000)
        self.assertEqual(b.feed_cost(), 5750)
        self.assertEqual(b.total_cost(), 4000 + 5750 + 500)

    def test_expense_must_be_positive(self):
        with self.assertRaises(ValueError):
            fresh().add_expense(Expense(day=1, kind="Other", amount=0))

    def test_break_even_uses_live_kilos(self):
        b = fresh(chicks=100)
        b.add_log(DayLog(day=14, sacks=1, sample_kg=0.45))   # exactly standard weight
        kg = 100 * 0.45
        self.assertAlmostEqual(b.break_even_per_kg(), b.total_cost() / kg)


class Performance(unittest.TestCase):
    def test_weight_follows_sample_ratio(self):
        b = fresh()
        b.add_log(DayLog(day=14, sample_kg=0.405))          # 10% under standard
        self.assertAlmostEqual(b.estimated_weight(14), 0.405)
        self.assertAlmostEqual(b.estimated_weight(35), 2.0 * 0.9)

    def test_fcr_on_standard_batch_matches_standard(self):
        b = fresh()
        _, f = standard_at(21)
        b.add_log(DayLog(day=21, sacks=f * 1000 / SACK_KG, sample_kg=0.9))
        self.assertAlmostEqual(b.fcr(), b.standard_fcr(), places=3)

    def test_projection_is_sane(self):
        b = sample_batch()
        p = b.projection()
        self.assertEqual(p["days_left"], 11)
        self.assertLessEqual(p["heads"], b.alive())
        self.assertGreater(p["cost"], b.total_cost())
        self.assertTrue(1.7 < p["weight"] < 2.3)
        self.assertAlmostEqual(p["profit"], p["revenue"] - p["cost"])


class HarvestTests(unittest.TestCase):
    def test_actual_profit(self):
        b = fresh(chicks=100)
        b.add_log(DayLog(day=35, deaths=3, sacks=6))
        b.set_harvest(Harvest(heads=97, total_kg=194, price_per_kg=125))
        a = b.actual()
        self.assertAlmostEqual(a["revenue"], 194 * 125)
        self.assertAlmostEqual(a["profit"], 194 * 125 - b.total_cost())
        self.assertAlmostEqual(a["avg"], 2.0)

    def test_harvest_checks(self):
        b = fresh(chicks=100)
        with self.assertRaises(ValueError):
            b.set_harvest(Harvest(heads=101, total_kg=200, price_per_kg=120))   # more than alive
        with self.assertRaises(ValueError):
            b.set_harvest(Harvest(heads=100, total_kg=20, price_per_kg=120))    # 0.2 kg per bird


class Persistence(unittest.TestCase):
    def test_round_trip(self):
        b = sample_batch()
        b.set_harvest(Harvest(heads=960, total_kg=1900, price_per_kg=126, buyer="Dressing plant"))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.json"
            save_batches([b], path)
            back = load_batches(path)[0]
        self.assertEqual(back.alive(), b.alive())
        self.assertAlmostEqual(back.total_cost(), b.total_cost())
        self.assertEqual(back.harvest.buyer, "Dressing plant")

    def test_broken_file_is_moved_aside(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "b.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_batches(path), [])
            self.assertTrue((Path(d) / "b.broken.json").exists())


if __name__ == "__main__":
    unittest.main()
