"""Functional sweeps need only Verilator, a C/C++ toolchain and synthetic inputs."""
import csv
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from scripts.banks import BankConfig, TRACE_HEADER, main, prefix_uj, simulate, sweep
from scripts.bank_sensor import calibrate, curves, interpolate, safe_mv, MIN_TAP, MAX_TAP, TAP_MV


class BankTests(unittest.TestCase):
    def test_partition(self):
        self.assertEqual(BankConfig.partition(4).caps_uf, (11.75,) * 4)
        cfg = BankConfig.partition(5, 40, .5, 3)
        self.assertEqual(cfg.caps_uf, (20, 5, 5, 5, 5))
        self.assertEqual(cfg.esr_ohm, (3,) * 5)
        for args in [(0,), (9,), (2, 0), (5, 47, .19), (4, 47, 1)]:
            with self.assertRaises(ValueError):
                BankConfig.partition(*args)
        for caps, esr in [([], [2]), ([1], [1, 2]), ([1, 0], [2]),
                          ([1], [float("nan")]), ([float("inf")], [1])]:
            with self.assertRaises(ValueError):
                BankConfig(caps, esr)

    def check_energy(self, row):
        caps = list(map(float, row["caps_uF"].split()))
        self.assertEqual(len(caps), row["banks"])
        stored = charged = 0
        for i, cap in enumerate(caps):
            v, gain = row[f"bank{i}_V"], row[f"bank{i}_charged_uJ"]
            self.assertGreater(gain, 0)
            self.assertTrue(0 <= v <= 3.3)
            stored += cap * v * v / 2
            charged += gain
        terms = ("charged", "path_loss", "backup_gain", "backup_loss")
        self.assertAlmostEqual(row["terminal_uJ"], sum(row[k + "_uJ"] for k in terms), delta=1e-6)
        self.assertLessEqual(row["terminal_uJ"], row["trace_uJ"]/4 + 1e-6)
        self.assertAlmostEqual(stored, row["remaining_uJ"], delta=1e-6)
        self.assertAlmostEqual(charged, row["charged_uJ"], delta=1e-6)
        load = sum(row[k] for k in ("application_uJ", "platform_uJ", "service_uJ", "fram_uJ"))
        self.assertAlmostEqual(charged - stored, load, delta=1e-5)
        self.assertGreater(row["completed"], 0)
        self.assertIn(row["in_flight"], (0, 1))
        self.assertGreaterEqual(row["min_bus_V"], 1.55)
        self.assertGreater(row["min_reserve_uJ"], 0)
        self.assertEqual(row["grants"], row["sessions"])
        self.assertIn(row["admissions"] - row["grants"], (0, 1))
        self.assertAlmostEqual(row["tasks_per_J"] * row["terminal_uJ"] / 1e6,
                               row["completed"])

    def test_ladder(self):
        safe = [safe_mv(c) for c in range(MIN_TAP, MAX_TAP + 1)]
        self.assertTrue(all(0 < x < y for x, y in zip(safe, safe[1:])))
        for c in (MIN_TAP - 1, MAX_TAP + 1):
            with self.assertRaises(ValueError):
                safe_mv(c)
        cfg = BankConfig.partition(4)
        loads = [.1, .5, 1., 4., 8.]
        _, step, codes = calibrate(cfg, loads, curves(), shared=False)
        self.assertEqual(step, TAP_MV)
        self.assertEqual(codes, sorted(codes))
        self.assertLess(codes[0], 14)
        self.assertGreater(codes[-1], 14)
        _, step, codes = calibrate(cfg, loads + [9.], curves())
        self.assertEqual(step, TAP_MV)
        self.assertEqual(codes, [5, 6, 6, 9, 14, 16])
        _, step, codes = calibrate(cfg, [40.], curves())
        self.assertGreater(step, TAP_MV)
        self.assertIn(codes[0], (MAX_TAP - 1, MAX_TAP))

    def test_boundary(self):
        rng = Random(273)
        for cfg in (BankConfig.partition(4), BankConfig.partition(8),
                    BankConfig((2, 4, 6, 8, 27), (2, 4, 7, 11, 19))):
            for load in (.5, 5, 14):
                branches, step, (code,) = calibrate(cfg, [load], curves(), shared=False)
                self.assertTrue(0 < code < 64)
                bound = safe_mv(code) * step / TAP_MV
                for i in range(300):
                    # Include skewed states and voltages below the usable floor.
                    weights = [rng.random() ** 6 for _ in branches]
                    budget = 1.10 * (load + .15) * (1 if i % 2 else rng.random())
                    drop = 0
                    for c, r, w, curve in zip(cfg.caps_uf, cfg.esr_ohm, weights, branches):
                        v2 = (1.56 + r * .0078 / 1.55)**2 + 2 * budget * w / (sum(weights) * c)
                        drop += interpolate(curve, min(3.3**2, v2) if i % 3 else rng.random()*min(3.3**2, v2))
                    self.assertLess(drop, bound)

    def test_shared_peak(self):
        rng = Random(847)
        for cfg in (BankConfig.partition(1), BankConfig.partition(4, esr_ohm=(2, 4.5, 9.5, 18.5)),
                    BankConfig.partition(8), BankConfig((2, 4, 6, 8, 27), (2, 4, 7, 11, 19))):
            loads = [.5, 5, 14]
            branches, step, codes = calibrate(cfg, loads, curves())
            _, old_step, old_codes = calibrate(cfg, loads, curves(), shared=False)
            caps, rs = cfg.caps_uf, cfg.esr_ohm
            loss = max(c*r for c, r in zip(caps, rs)) * .0078
            for load, code, old in zip(loads, codes, old_codes):
                self.assertLessEqual(code * step, old * old_step + 1e-10)
                for i in range(500):
                    # Random, concentrated and nearly balanced bank states.
                    w = [rng.random()**(1 + i % 10) for _ in caps]
                    budget = 1.10 * (load + .15)
                    v2 = [min(3.3**2, 1.56**2 + 2 * (budget + loss) * x * rng.uniform(0, 2)
                              / (c * sum(w))) for c, x in zip(caps, w)]
                    if i % 2:
                        v2[i % len(w)] = rng.random() * 1.56**2
                    signal = sum(interpolate(b, v) for b, v in zip(branches, v2))
                    if signal < safe_mv(code) * step / TAP_MV:
                        continue
                    solo = sum(c * max(0, v - (1.56 + r*.0078/1.55)**2) / 2
                               for c, r, v in zip(caps, rs, v2))
                    pool = sum(c * max(0, v - 1.56**2) / 2 for c, v in zip(caps, v2)) - loss
                    self.assertGreater(max(solo, pool), budget)
                    self.assertGreater(sum(v**.5 * max(0, v**.5 - 1.56) / r
                                           for v, r in zip(v2, rs)), .0078)

    def test_shaped(self):
        row = simulate(BankConfig.partition(4), startup="shaped")
        self.check_energy(row)
        energy = prefix_uj("shaped")
        self.assertLess(energy, prefix_uj("staged"))
        self.assertGreaterEqual(row["startup_uJ"] + 1e-8, row["grants"] * energy)
        self.assertLessEqual(row["startup_uJ"], row["admissions"] * energy + 1e-8)

    def test_settings(self):
        cfg = BankConfig.partition(4)
        for bad in (dict(band=-.01), dict(step_us=0), dict(task="AES"),
                    dict(startup="invalid"), dict(band=float("nan"))):
            with self.assertRaises(ValueError):
                simulate(cfg, **bad)
        row = simulate(cfg, startup="staged", step_us=10)
        self.check_energy(row)
        self.assertAlmostEqual(row["startup_uJ"], .018 * row["grants"], delta=.018001)

    def test_all_widths(self):
        rows = sweep(BankConfig.partition(n) for n in range(1, 9))
        for n, row in enumerate(rows, 1):
            self.assertEqual(n, row["banks"])
            self.check_energy(row)
        self.assertEqual(rows[-1], simulate(BankConfig.partition(8)))

    def test_custom_cli(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.csv"
            main(["--caps-uf", "20", "10", "8", "6", "3", "--esr-ohm",
                  "2", "3", "5", "8", "12", "--output", str(path)])
            with path.open() as f:
                row, = csv.DictReader(f)
            self.assertEqual(row["banks"], "5")
            self.assertEqual(float(row["total_uF"]), 47)
            self.assertEqual(float(row["H"]), 20 / 47)
            self.assertEqual(float(row["esr_ohm"].split()[-1]), 12)
            uniform = simulate(BankConfig((20, 10, 8, 6, 3)))
            self.assertNotEqual(float(row["bank4_V"]), uniform["bank4_V"])

    def test_no_input(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "source trace.csv"
            path.write_text(",".join(TRACE_HEADER) + "\n")
            with self.assertRaises(ValueError):
                simulate(BankConfig.partition(), trace=path)
            with path.open("a") as f:
                for i in range(300):
                    f.write(f"{i*10000},0,0,0,0\n")
            row = simulate(BankConfig.partition(), trace=path)
            self.assertEqual(row["completed"], 0)
            self.assertIsNone(row["first_us"])
            self.assertIsNone(row["min_bus_V"])
            self.assertIsNone(row["tasks_per_J"])

    def test_mixed_pages(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "waves").mkdir()
            with (root / "profiles.csv").open("w") as f:
                f.write("id,name,cycles,energy_uJ,peak_uW\n")
                for i in range(1, 15):
                    f.write(f"{i},job{i},8000,4.25,4000\n")
                    (root / "waves" / f"job{i}.csv").write_text("cycles,uW\n8000,4000\n")
            row = simulate(BankConfig.partition(7), firmware=root)
            self.check_energy(row)
            self.assertEqual(row["rounds"], row["completed"] // 14)
            self.assertGreater(row["page_reads"], 0)
            cfg = BankConfig.partition(4)
            suite = sweep([cfg], firmware=root, task="suite", startup="staged")
            self.assertEqual([r["workload"] for r in suite], [f"job{i}" for i in range(1, 13)])
            self.assertEqual(suite[6], simulate(cfg, firmware=root, task="JOB7", startup="staged"))
            for r in suite:
                self.check_energy(r)
                self.assertEqual(r["fram_uJ"], 0)
                self.assertEqual(r["page_reads"], 0)
            with self.assertRaises(ValueError):
                simulate(cfg, firmware=root, task="missing")
            (root / "waves/job2.csv").write_text("cycles,uW\n8000,7801\n")
            with self.assertRaises(ValueError):
                simulate(cfg, firmware=root, task="job2")
