import csv, datetime as dt, json, shutil, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import weekly_report as wr

D = dt.date


class Weeks(unittest.TestCase):
    def test_week_is_complete_once_friday_is_in(self):
        self.assertEqual(wr.last_complete_week(D(2026, 11, 27)), D(2026, 11, 23))
        self.assertEqual(wr.last_complete_week(D(2026, 11, 30)), D(2026, 11, 23))

    def test_year_earlier_uses_the_iso_week(self):
        self.assertEqual(wr.year_earlier(D(2026, 11, 23)), D(2025, 11, 24))
        self.assertEqual(wr.year_earlier(D(2026, 12, 28)), D(2025, 12, 22))


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        for name in wr.SCHEMA:
            shutil.copy(ROOT / "data" / name, self.tmp / name)

    def test_total_matches_an_independent_sum(self):
        target, _ = wr.run(self.tmp, self.tmp / "out")
        summary = json.loads((target / "summary.json").read_text())
        with (self.tmp / "fact_sales.csv").open() as handle:
            expected = sum(float(r["line_revenue"]) for r in csv.DictReader(handle)
                           if "2026-11-23" <= r["order_date"] <= "2026-11-29")
        self.assertAlmostEqual(summary["total"]["revenue"], expected, places=2)

    def test_second_run_does_nothing(self):
        self.assertTrue(wr.run(self.tmp, self.tmp / "out")[1])
        self.assertFalse(wr.run(self.tmp, self.tmp / "out")[1])

    def test_wrong_line_total_is_rejected(self):
        with (self.tmp / "fact_sales.csv").open("a", newline="") as handle:
            csv.writer(handle).writerow(["SO-x", "2026-11-24", 1, 1, "r", 1, 2, 10, 0, 5, 999, 10])
        self.assertIn("does not equal", wr.load(self.tmp)[4][0]["reason"])

    def test_empty_week_is_an_error(self):
        with self.assertRaises(wr.InputError):
            wr.run(self.tmp, self.tmp / "out", week=D(2030, 1, 7))

    def test_missing_file_stops_the_run(self):
        (self.tmp / "dim_product.csv").unlink()
        with self.assertRaises(wr.InputError):
            wr.load(self.tmp)


if __name__ == "__main__":
    unittest.main()
