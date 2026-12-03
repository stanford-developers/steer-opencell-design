# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for steer_opencell_design.Utils.Sweep.

Numerical equivalence to a hand-evaluated case uses rtol=1e-9, atol=1e-12;
repeated runs on one machine are required to be bit-identical.
"""

import concurrent.futures
import copy
import hashlib
import json
import math
import multiprocessing
import os
import tempfile
import time
import unittest
import warnings as warnings_module
from unittest import mock

import numpy as np

import steer_opencell_design as ocd
from steer_opencell_design.Utils import Sweep
from steer_opencell_design.Utils.Sweep import (
    SweepAxis,
    SweepReadout,
    SweepSpec,
    run_sweep,
)
from steer_opencell_design.Utils.Validation import (
    DerivedCopyEditError,
    capacity_diagnostic,
)

RTOL = 1e-9
ATOL = 1e-12

CATHODE = "reference_electrode_assembly.layup.cathode"
MASS_LOADING = f"{CATHODE}.mass_loading"
CALENDER_DENSITY = f"{CATHODE}.calender_density"
COATING_THICKNESS = f"{CATHODE}.coating_thickness"


def _load_cell():
    return ocd.PrismaticCell.from_database(
        "LFP Flat Wound Prismatic Cell", table_name="cell_references"
    )


def _allow_workers(minimum=4):
    """Let a test start ``minimum`` workers even on a machine with fewer CPUs.

    ``run_sweep`` refuses more workers than usable CPUs (tested in
    ``TestExecutionOptions``). The parallel tests check results and failure
    handling, not speed, so on a small CI runner they oversubscribe instead of
    failing or being skipped.
    """
    return mock.patch.object(
        Sweep, "_usable_cpus", return_value=max(Sweep._usable_cpus(), minimum)
    )


def _parity_values(count):
    """``count`` cathode mass loadings: ``count - 1`` spread over 14-18.4 mg/cm²
    (where the jelly rolls still fit the can), then one out of range."""
    return [14.0 + 4.4 * i / (count - 2) for i in range(count - 1)] + [60.0]


# Replacements for ``Sweep._worker_run`` / ``Sweep._worker_init`` that inject
# faults into real worker processes. They are top-level, so a spawned worker
# imports them from this module by name.
def _crash_on_case_3(index, case_id, parameters):
    if index == 3:
        os._exit(13)
    return Sweep._worker_run(index, case_id, parameters)


def _raise_on_case_2(index, case_id, parameters):
    if index == 2:
        raise ValueError("injected worker fault")
    return Sweep._worker_run(index, case_id, parameters)


def _finish_in_reverse(index, case_id, parameters):
    time.sleep(0.05 * (8 - index))
    return Sweep._worker_run(index, case_id, parameters)


def _answer_for_another_case(index, case_id, parameters):
    result = Sweep._worker_run(index, case_id, parameters)
    return Sweep.CaseResult.from_dict(dict(result.to_dict(), case_index=index + 100))


def _failing_init(path, sha256, spec, sweep_id):
    raise RuntimeError("injected initializer fault")


def _evaluate_by_hand(parameters, metrics):
    """Apply a case the documented way (set, then propagate) to a cell loaded
    straight from the database, so the reference skips the extra
    ``serialize(compress=False)`` / ``deserialize`` round trip that the sweep
    rebuilds each case's cell with."""
    fresh = _load_cell()
    for path, value in parameters:
        *parents, name = path.split(".")
        owner = fresh
        for segment in parents:
            owner = getattr(owner, segment)
        setattr(owner, name, value)
        if owner is not fresh:
            owner.propagate_changes()
    return {name: float(getattr(fresh, name)) for name in metrics}


class TestSweepAxis(unittest.TestCase):
    def test_values_are_canonicalized_in_order(self):
        axis = SweepAxis(MASS_LOADING, [np.float64(17.5), np.int64(16), -0.0, 18])
        self.assertEqual(axis.values, (17.5, 16, 0.0, 18))
        self.assertEqual([type(v) for v in axis.values], [float, int, float, int])
        self.assertEqual(math.copysign(1.0, axis.values[2]), 1.0)

    def test_default_and_explicit_units(self):
        self.assertEqual(SweepAxis(MASS_LOADING, (1.0,)).unit, "mg/cm²")
        self.assertEqual(SweepAxis(CALENDER_DENSITY, (1.0,)).unit, "g/cm³")
        self.assertIsNone(SweepAxis("n_electrode_assembly", (1,)).unit)
        self.assertEqual(SweepAxis("n_electrode_assembly", (1,), unit="-").unit, "-")
        with self.assertRaises(Sweep.SweepSpecificationError):
            SweepAxis(MASS_LOADING, (1.0,), unit=3)

    def test_invalid_values_are_rejected(self):
        for values in (
            (),
            (True,),
            ("17",),
            (None,),
            (float("nan"),),
            (float("inf"),),
            (1 + 2j,),
            (17.0, 17),
            "17",
            17.0,
        ):
            with (
                self.subTest(values=values),
                self.assertRaises(Sweep.SweepSpecificationError),
            ):
                SweepAxis(MASS_LOADING, values)

    def test_invalid_paths_are_rejected(self):
        for path in (
            "",
            None,
            3,
            "_mass_loading",
            f"{CATHODE}._mass_loading",
            "__class__",
            "a..b",
            "Cathode",
            "electrode_assemblies[0]",
            "a.b()",
            "a;b",
            " mass_loading",
        ):
            with (
                self.subTest(path=path),
                self.assertRaises(Sweep.SweepSpecificationError),
            ):
                SweepAxis(path, (1.0,))

    def test_round_trip(self):
        axis = SweepAxis(MASS_LOADING, (16.0, 17.0))
        self.assertEqual(SweepAxis.from_dict(axis.to_dict()), axis)
        with self.assertRaises(Sweep.SweepSpecificationError):
            SweepAxis.from_dict({"path": MASS_LOADING, "values": [1.0], "extra": 1})


class TestSweepSpec(unittest.TestCase):
    def test_counts_and_order(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(MASS_LOADING, (1.0, 2.0, 3.0)),
                SweepAxis(CALENDER_DENSITY, (4.0, 5.0)),
            )
        )
        self.assertEqual(spec.case_count, 6)
        self.assertEqual(spec.parameter_order, (MASS_LOADING, CALENDER_DENSITY))
        self.assertEqual(spec.metrics, Sweep.DEFAULT_METRICS)
        self.assertEqual(spec.max_cases, Sweep.DEFAULT_MAX_CASES)

    def test_invalid_specifications_are_rejected(self):
        axis = SweepAxis(MASS_LOADING, (1.0,))
        cases = {
            "no axes": dict(axes=()),
            "axes not a sequence": dict(axes="abc"),
            "not an axis": dict(axes=({"path": MASS_LOADING, "values": [1.0]},)),
            "duplicate axis": dict(axes=(axis, SweepAxis(MASS_LOADING, (2.0,)))),
            "unknown metric": dict(axes=(axis,), metrics=("energy", "colour")),
            "unhashable metric": dict(axes=(axis,), metrics=(["energy"],)),
            "metric string": dict(axes=(axis,), metrics="energy"),
            "no metrics": dict(axes=(axis,), metrics=()),
            "duplicate metric": dict(axes=(axis,), metrics=("energy", "energy")),
            "zero max": dict(axes=(axis,), max_cases=0),
            "bool max": dict(axes=(axis,), max_cases=True),
            "float max": dict(axes=(axis,), max_cases=10.0),
            "schema": dict(axes=(axis,), schema_version=Sweep.SWEEP_SCHEMA_VERSION + 1),
            "bool schema": dict(axes=(axis,), schema_version=True),
        }
        for label, kwargs in cases.items():
            with self.subTest(label), self.assertRaises(Sweep.SweepSpecificationError):
                SweepSpec(**kwargs)

    def test_case_count_is_bounded_unless_raised_explicitly(self):
        axes = (
            SweepAxis(MASS_LOADING, tuple(range(1, 41))),
            SweepAxis(CALENDER_DENSITY, tuple(range(1, 31))),
        )
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "1200 cases"):
            SweepSpec(axes=axes)
        self.assertEqual(SweepSpec(axes=axes, max_cases=1200).case_count, 1200)

    def test_round_trip(self):
        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0, 17.0)),),
            metrics=("energy", "mass"),
            max_cases=5,
        )
        self.assertEqual(
            SweepSpec.from_dict(json.loads(json.dumps(spec.to_dict()))), spec
        )
        for bad in ({}, {"axes": "x"}, {"axes": [], "other": 1}, []):
            with (
                self.subTest(bad=bad),
                self.assertRaises(Sweep.SweepSpecificationError),
            ):
                SweepSpec.from_dict(bad)


class TestLFPFlatWoundSweep(unittest.TestCase):
    """A realistic sweep of the LFP flat-wound prismatic reference cell."""

    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.baseline_bytes = cls.cell.serialize(compress=False)
        cls.baseline_mass_loading = (
            cls.cell.reference_electrode_assembly.layup.cathode.mass_loading
        )
        cls.spec = SweepSpec(
            axes=(
                SweepAxis(MASS_LOADING, (16.0, 17.0, 19.5)),
                SweepAxis(CALENDER_DENSITY, (2.5, 2.6)),
            )
        )
        cls.result = run_sweep(cls.cell, cls.spec)

    def test_baseline_is_unchanged(self):
        self.assertEqual(self.cell.serialize(compress=False), self.baseline_bytes)
        self.assertEqual(
            self.result.manifest["baseline"]["sha256"],
            hashlib.sha256(self.baseline_bytes).hexdigest(),
        )

    def test_full_factorial_enumeration(self):
        self.assertEqual(len(self.result.results), 6)
        self.assertEqual([r.case_index for r in self.result.results], list(range(6)))
        expected = [
            ((MASS_LOADING, m), (CALENDER_DENSITY, d))
            for m in (16.0, 17.0, 19.5)
            for d in (2.5, 2.6)
        ]
        self.assertEqual([r.parameters for r in self.result.results], expected)
        self.assertEqual(len({r.case_id for r in self.result.results}), 6)
        self.assertTrue(all(r.ok for r in self.result.results))

    def test_identical_specifications_give_identical_ids(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(_load_cell())
        twin = SweepSpec.from_dict(self.spec.to_dict())
        self.assertEqual(
            [c.case_id for c in Sweep.generate_cases(self.spec, snapshot)],
            [c.case_id for c in Sweep.generate_cases(twin, snapshot)],
        )
        self.assertEqual(
            [c.case_id for c in Sweep.generate_cases(twin, snapshot)],
            [r.case_id for r in self.result.results],
        )
        self.assertEqual(run_sweep(snapshot, twin).sweep_id, self.result.sweep_id)

    def test_case_ids_do_not_depend_on_the_rest_of_the_sweep(self):
        single = run_sweep(
            self.cell,
            SweepSpec(
                axes=(
                    SweepAxis(MASS_LOADING, (19.5,)),
                    SweepAxis(CALENDER_DENSITY, (2.6,)),
                )
            ),
        )
        self.assertEqual(single.results[0].case_id, self.result.results[5].case_id)
        self.assertNotEqual(single.sweep_id, self.result.sweep_id)
        self.assertEqual(single.results[0].metrics, self.result.results[5].metrics)

    def test_sweep_id_is_the_hash_of_the_canonical_identity(self):
        canonical = self.result.manifest["canonical"]
        text = json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        self.assertEqual(
            self.result.sweep_id, hashlib.sha256(text.encode()).hexdigest()
        )
        self.assertNotIn("environment", canonical)
        self.assertEqual(canonical["parameter_order"], [MASS_LOADING, CALENDER_DENSITY])
        self.assertEqual(canonical["case_count"], 6)
        fewer_metrics = SweepSpec(axes=self.spec.axes, metrics=("energy",))
        self.assertNotEqual(
            run_sweep(self.cell, fewer_metrics).sweep_id, self.result.sweep_id
        )

    def test_manifest_records_provenance(self):
        manifest = self.result.manifest
        self.assertEqual(manifest["schema_version"], Sweep.SWEEP_SCHEMA_VERSION)
        self.assertEqual(
            manifest["canonical"]["cell_class"],
            "steer_opencell_design.Constructions.Cells.PrismaticCell.PrismaticCell",
        )
        self.assertEqual(manifest["specification"], self.spec.to_dict())
        self.assertEqual(
            manifest["canonical"]["metrics"],
            [{"name": n, "unit": Sweep.METRIC_UNITS[n]} for n in Sweep.DEFAULT_METRICS],
        )
        environment = manifest["environment"]
        self.assertEqual(environment["package_version"], ocd.__version__)
        for name in ("steer-core", "steer-materials", "numpy", "numba"):
            self.assertIsInstance(environment["dependencies"][name], str)
        self.assertIn("python", environment)
        self.assertIn("git", environment)

    def test_repeated_runs_are_identical(self):
        again = run_sweep(self.cell, self.spec)
        self.assertEqual(again.matches(self.result), [])
        for first, second in zip(self.result.results, again.results):
            self.assertEqual(first.metrics, second.metrics)  # bit-identical
            self.assertEqual(first.realized_parameters, second.realized_parameters)

    def test_matches_each_case_evaluated_by_hand(self):
        for result in self.result.results:
            expected = _evaluate_by_hand(result.parameters, Sweep.DEFAULT_METRICS)
            for name, value in expected.items():
                with self.subTest(case=result.case_index, metric=name):
                    self.assertTrue(
                        math.isclose(
                            result.metrics[name], value, rel_tol=RTOL, abs_tol=ATOL
                        ),
                        f"{result.metrics[name]!r} != {value!r}",
                    )

    def test_changes_reach_the_cell_metrics(self):
        baseline = self.result.manifest["baseline"]["metrics"]
        low, high = self.result.results[0], self.result.results[5]
        self.assertLess(low.metrics["energy"], baseline["energy"])
        self.assertGreater(high.metrics["energy"], baseline["energy"])
        self.assertGreater(high.metrics["mass"], low.metrics["mass"])
        self.assertGreater(
            high.metrics["reversible_capacity"], low.metrics["reversible_capacity"]
        )
        # read back through mg/cm² -> kg/m² -> mg/cm²: equal within the tolerance
        realized = high.realized_parameters[MASS_LOADING]
        self.assertTrue(
            math.isclose(realized, 19.5, rel_tol=RTOL, abs_tol=ATOL), realized
        )
        self.assertEqual(high.parameter_units[MASS_LOADING], "mg/cm²")
        self.assertEqual(high.metric_units["energy"], "Wh")

    def test_every_assembly_copy_receives_the_change(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(self.cell)
        cell = snapshot.new_cell()
        Sweep._apply(cell, self.spec, ((MASS_LOADING, 19.5),))
        for assembly in cell.electrode_assemblies:
            self.assertAlmostEqual(assembly.layup.cathode.mass_loading, 19.5, places=12)

    def test_cells_are_independent(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(self.cell)
        first, second = snapshot.new_cell(), snapshot.new_cell()
        for path in (
            (),
            ("reference_electrode_assembly",),
            ("reference_electrode_assembly", "layup"),
            ("reference_electrode_assembly", "layup", "cathode"),
            ("reference_electrode_assembly", "layup", "cathode", "formulation"),
            ("reference_electrode_assembly", "layup", "cathode", "current_collector"),
            ("encapsulation",),
            ("electrolyte",),
        ):
            a, b, original = first, second, self.cell
            for name in path:
                a, b, original = (
                    getattr(a, name),
                    getattr(b, name),
                    getattr(original, name),
                )
            with self.subTest(path=path):
                self.assertIsNot(a, b)
                self.assertIsNot(a, original)
        Sweep._apply(first, self.spec, ((MASS_LOADING, 19.5),))
        self.assertEqual(second.serialize(compress=False), snapshot.payload)

    def test_cases_cannot_affect_one_another(self):
        reversed_spec = SweepSpec(
            axes=(
                SweepAxis(MASS_LOADING, (19.5, 17.0, 16.0)),
                SweepAxis(CALENDER_DENSITY, (2.6, 2.5)),
            )
        )
        reversed_result = run_sweep(self.cell, reversed_spec)
        by_id = {r.case_id: r for r in reversed_result.results}
        for result in self.result.results:
            self.assertEqual(by_id[result.case_id].metrics, result.metrics)

    def test_a_cell_level_parameter(self):
        result = run_sweep(
            self.cell,
            SweepSpec(
                axes=(SweepAxis("electrolyte_overfill", (10.0, 30.0)),),
                metrics=("mass", "energy"),
            ),
        )
        low, high = result.results
        self.assertTrue(low.ok and high.ok)
        self.assertEqual(low.parameter_units["electrolyte_overfill"], "%")
        self.assertGreater(high.metrics["mass"], low.metrics["mass"])
        self.assertEqual(high.metrics["energy"], low.metrics["energy"])

    def test_paths_that_do_not_apply_are_rejected_before_running(self):
        for path in (
            f"{CATHODE}.no_such_property",
            "energy",  # read-only
            "name",  # not a number
            f"{CATHODE}.serialize",  # a method
            "electrode_assemblies.layup",  # a list, not a component
            "operating_voltage_window.minimum",  # a tuple
            f"{CATHODE}.mass_loading.real",  # past a number
        ):
            with self.subTest(path=path):
                spec = SweepSpec(axes=(SweepAxis(path, (1.0,)),))
                with mock.patch.object(Sweep, "_evaluate") as evaluate:
                    with self.assertRaises(Sweep.SweepSpecificationError):
                        run_sweep(self.cell, spec)
                evaluate.assert_not_called()
        with self.assertRaises(Sweep.SweepSpecificationError):
            run_sweep(self.cell, {"axes": []})

    def test_missing_parent_references_are_detected(self):
        cell = Sweep.BaselineSnapshot.from_cell(self.cell).new_cell()
        cell.reference_electrode_assembly.layup.cathode._set_parent(None)
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "not parented"):
            Sweep._resolve(cell, MASS_LOADING)

    def test_failing_cases_do_not_halt_later_ones(self):
        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (60.0, 19.5)),), metrics=("energy", "mass")
        )
        failed, passed = run_sweep(self.cell, spec).results
        self.assertEqual(failed.status, "failed")
        self.assertEqual(failed.error_category, "constraint_violation")
        self.assertIn("outside its allowed range", failed.error_message)
        self.assertEqual(failed.metrics, {})
        self.assertEqual(failed.realized_parameters, {})
        self.assertTrue(passed.ok)
        expected = _evaluate_by_hand(((MASS_LOADING, 19.5),), ("energy", "mass"))
        self.assertEqual(passed.metrics, expected)

    def test_a_setter_error_is_reported_per_case(self):
        wide = property(lambda self: (-1e9, 1e9))
        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (-1.0, 19.5)),), metrics=("energy",)
        )
        with mock.patch.object(ocd.Cathode, "mass_loading_range", wide):
            failed, passed = run_sweep(self.cell, spec).results
        self.assertEqual(failed.error_category, "setter_error")
        self.assertIn("positive", failed.error_message)
        self.assertTrue(passed.ok)

    def test_a_propagation_error_is_reported_per_case(self):
        spec = SweepSpec(axes=(SweepAxis(MASS_LOADING, (19.5,)),), metrics=("energy",))
        with mock.patch.object(
            ocd.Cathode, "propagate_changes", side_effect=RuntimeError("boom")
        ):
            (result,) = run_sweep(self.cell, spec).results
        self.assertEqual(result.error_category, "propagation_error")
        self.assertIn("boom", result.error_message)

    def test_a_value_changed_by_a_later_axis_fails_its_case(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(MASS_LOADING, (19.5,)),
                SweepAxis(COATING_THICKNESS, (60.0,)),
            ),
            metrics=("energy",),
        )
        (result,) = run_sweep(self.cell, spec).results
        self.assertEqual(result.error_category, "value_not_realized")
        self.assertIn(MASS_LOADING, result.error_message)

    def test_metric_errors_are_reported_and_never_substituted(self):
        cls = type(self.cell)
        threshold = self.baseline_mass_loading + 1.0

        def energy(cell):
            if cell.reference_electrode_assembly.layup.cathode.mass_loading > threshold:
                return float("nan")
            return cell._energy

        def broken(cell):
            if cell.reference_electrode_assembly.layup.cathode.mass_loading > threshold:
                raise RuntimeError("unreadable")
            return cell._mass

        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (19.5, 16.0)),), metrics=("energy", "mass")
        )
        with mock.patch.object(cls, "energy", property(energy)):
            nan_case, fine = run_sweep(self.cell, spec).results
        self.assertEqual(nan_case.error_category, "non_finite_metric")
        self.assertEqual(nan_case.metrics, {})
        self.assertTrue(fine.ok)
        with mock.patch.object(cls, "mass", property(broken)):
            raised, fine = run_sweep(self.cell, spec).results
        self.assertEqual(raised.error_category, "metric_error")
        self.assertIn("unreadable", raised.error_message)
        self.assertTrue(fine.ok)

    def test_an_unreadable_baseline_metric_stops_the_sweep(self):
        spec = SweepSpec(axes=(SweepAxis(MASS_LOADING, (19.5,)),), metrics=("energy",))
        with mock.patch.object(
            type(self.cell), "energy", property(lambda cell: float("nan"))
        ):
            with self.assertRaises(Sweep.BaselineSnapshotError):
                run_sweep(self.cell, spec)

    def test_a_reconstruction_error_is_reported_per_case(self):
        cls = type(self.cell)
        real = cls.deserialize
        calls = []

        def flaky(payload):
            calls.append(1)
            if len(calls) == 3:  # snapshot check, probe, then the first case
                raise RuntimeError("corrupt")
            return real(payload)

        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0, 19.5)),), metrics=("energy",)
        )
        with mock.patch.object(cls, "deserialize", side_effect=flaky):
            first, second = run_sweep(self.cell, spec).results
        self.assertEqual(first.error_category, "reconstruction_error")
        self.assertTrue(second.ok)

    def test_unreadable_ranges_and_paths_are_reported_per_case(self):
        spec = SweepSpec(axes=(SweepAxis(MASS_LOADING, (19.5,)),), metrics=("energy",))

        def unreadable(cathode):
            raise RuntimeError("no range")

        with mock.patch.object(ocd.Cathode, "mass_loading_range", property(unreadable)):
            (result,) = run_sweep(self.cell, spec).results
        self.assertEqual(result.error_category, "constraint_error")
        self.assertIn("no range", result.error_message)

        real = Sweep._resolve
        calls = []

        def resolve_once(cell, path):
            calls.append(path)
            if len(calls) > 1:  # the probe resolves; the case cell does not
                raise Sweep.SweepSpecificationError("gone")
            return real(cell, path)

        with mock.patch.object(Sweep, "_resolve", side_effect=resolve_once):
            (result,) = run_sweep(self.cell, spec).results
        self.assertEqual(result.error_category, "resolution_error")

    def test_a_metric_the_cell_lacks_is_rejected_before_running(self):
        with mock.patch.dict(Sweep.METRIC_UNITS, {"bogus": "x"}):
            spec = SweepSpec(
                axes=(SweepAxis(MASS_LOADING, (19.5,)),), metrics=("bogus",)
            )
            with self.assertRaisesRegex(Sweep.SweepSpecificationError, "no metric"):
                run_sweep(self.cell, spec)

    def test_json_round_trip(self):
        text = self.result.to_json()
        self.assertEqual(Sweep.SweepResult.from_dict(json.loads(text)), self.result)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sweep.json")
            self.result.to_json(path)
            self.assertEqual(Sweep.SweepResult.from_json(path), self.result)
        self.assertEqual(
            Sweep.CaseResult.from_dict(self.result.results[0].to_dict()),
            self.result.results[0],
        )

    def test_csv_round_trip(self):
        spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (60.0, 19.5)),), metrics=("energy", "cost")
        )
        result = run_sweep(self.cell, spec)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "sweep.csv")
            text = result.to_csv(path)
            rows = Sweep.SweepResult.read_csv(path)
        self.assertEqual(rows, result.to_rows())
        header = text.splitlines()[0]
        self.assertIn(f"param:{MASS_LOADING}[mg/cm²]", header)
        self.assertIn("metric:energy[Wh]", header)
        self.assertIn("metric:cost[$]", header)
        self.assertIsNone(rows[0]["metric:energy[Wh]"])
        self.assertEqual(
            rows[1]["metric:energy[Wh]"], result.results[1].metrics["energy"]
        )
        self.assertEqual(
            Sweep.SweepResult(manifest=result.manifest, results=()).to_csv(), "\n"
        )

    def test_replay_from_saved_files(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(self.cell)
        with tempfile.TemporaryDirectory() as folder:
            baseline_path = os.path.join(folder, "baseline.bin")
            result_path = os.path.join(folder, "sweep.json")
            snapshot.save(baseline_path)
            self.result.to_json(result_path)

            saved = Sweep.SweepResult.from_json(result_path)
            loaded = Sweep.BaselineSnapshot.load(
                baseline_path, expected_sha256=saved.manifest["baseline"]["sha256"]
            )
            replayed = run_sweep(
                loaded, SweepSpec.from_dict(saved.manifest["specification"])
            )
            self.assertEqual(replayed.matches(saved), [])
            with self.assertRaisesRegex(Sweep.BaselineSnapshotError, "expected"):
                Sweep.BaselineSnapshot.load(baseline_path, expected_sha256="0" * 64)

    def test_matches_reports_differences(self):
        other = Sweep.SweepResult.from_dict(json.loads(self.result.to_json()))
        tweaked = other.results[0].to_dict()
        tweaked["metrics"]["energy"] *= 1 + 1e-6
        tweaked["status"] = "failed"
        tweaked["realized_parameters"] = {}
        other = Sweep.SweepResult(
            manifest=dict(other.manifest, sweep_id="x"),
            results=(Sweep.CaseResult.from_dict(tweaked),),
        )
        problems = self.result.matches(other)
        self.assertTrue(any("sweep_id" in p for p in problems))
        self.assertTrue(any("cases" in p for p in problems))
        self.assertTrue(any("energy" in p for p in problems))
        self.assertTrue(any("status" in p for p in problems))
        self.assertTrue(any("keys differ" in p for p in problems))

    def test_matches_checks_baseline_and_units(self):
        other = Sweep.SweepResult.from_dict(json.loads(self.result.to_json()))
        renamed = other.results[0].to_dict()
        renamed["metric_units"] = dict(renamed["metric_units"], energy="kWh")
        baseline = dict(other.manifest["baseline"], sha256="0" * 64)
        other = Sweep.SweepResult(
            manifest=dict(other.manifest, baseline=baseline),
            results=(Sweep.CaseResult.from_dict(renamed),) + other.results[1:],
        )
        problems = self.result.matches(other)
        self.assertTrue(any("baseline sha256" in p for p in problems))
        self.assertTrue(any("metric_units" in p for p in problems))
        self.assertEqual(len(problems), 2)

    def test_succeeded_and_failed(self):
        self.assertEqual(len(self.result.succeeded), 6)
        self.assertEqual(self.result.failed, ())


class TestBaselineSnapshot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()

    def test_snapshot_is_canonical_and_fingerprinted(self):
        first = Sweep.BaselineSnapshot.from_cell(self.cell)
        second = Sweep.BaselineSnapshot.from_cell(self.cell)
        self.assertEqual(first.payload, second.payload)
        self.assertEqual(first.sha256, hashlib.sha256(first.payload).hexdigest())
        self.assertEqual(
            Sweep.BaselineSnapshot.from_bytes(first.payload, first.sha256), first
        )
        self.assertIs(type(first.new_cell()), ocd.PrismaticCell)

    def test_rejects_what_is_not_a_reproducible_cell(self):
        with self.assertRaises(Sweep.BaselineSnapshotError):
            Sweep.BaselineSnapshot.from_cell(self.cell.reference_electrode_assembly)
        with self.assertRaises(Sweep.BaselineSnapshotError):
            Sweep.BaselineSnapshot.from_bytes("not bytes")
        cathode = self.cell.reference_electrode_assembly.layup.cathode
        with self.assertRaises(Sweep.BaselineSnapshotError):
            Sweep.BaselineSnapshot.from_bytes(cathode.serialize(compress=False))
        # compressed bytes do not re-serialize to themselves
        with self.assertRaisesRegex(Sweep.BaselineSnapshotError, "reproducibly"):
            Sweep.BaselineSnapshot.from_bytes(self.cell.serialize(compress=True))

    def test_rejects_a_payload_of_another_class(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(self.cell)
        with mock.patch.object(ocd.PrismaticCell, "deserialize", return_value=object()):
            with self.assertRaises(Sweep.BaselineSnapshotError):
                snapshot.new_cell()
            with self.assertRaises(Sweep.BaselineSnapshotError):
                Sweep.BaselineSnapshot.from_cell(self.cell)


class TestEnvironment(unittest.TestCase):
    def test_git_state_is_optional(self):
        with mock.patch.object(Sweep.subprocess, "run", side_effect=OSError("no git")):
            self.assertIsNone(Sweep._git_state())
        with mock.patch.object(Sweep.Path, "exists", return_value=False):
            self.assertIsNone(Sweep._git_state())

    def test_missing_dependencies_are_recorded_as_none(self):
        with mock.patch.object(
            Sweep.metadata, "version", side_effect=Sweep.metadata.PackageNotFoundError
        ):
            versions = Sweep._environment()["dependencies"]
        self.assertTrue(all(value is None for value in versions.values()))

    def test_open_ended_ranges(self):
        class Owner:
            value = property(lambda self: 1.0, lambda self, v: None)
            value_range = property(lambda self: (None, 2.0))

        self.assertEqual(Sweep._allowed_range(Owner(), "value"), (-math.inf, 2.0))
        self.assertIsNone(Sweep._allowed_range(Owner(), "other"))


class TestExecutionOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0, 17.0)),), metrics=("energy",)
        )

    def test_invalid_worker_counts_are_rejected(self):
        too_many = Sweep._usable_cpus() + 1
        for workers in (0, -1, True, 2.5, "2", None, too_many):
            with self.subTest(workers=workers):
                with self.assertRaisesRegex(Sweep.SweepSpecificationError, "workers"):
                    run_sweep(self.cell, self.spec, workers=workers)

    def test_invalid_start_methods_are_rejected(self):
        for method in ("fork", "thread", 1):
            with self.subTest(method=method):
                with (
                    _allow_workers(2),
                    self.assertRaisesRegex(
                        Sweep.SweepSpecificationError, "start_method"
                    ),
                ):
                    run_sweep(self.cell, self.spec, workers=2, start_method=method)
        with (
            _allow_workers(2),
            mock.patch.object(
                Sweep.multiprocessing, "get_all_start_methods", return_value=["spawn"]
            ),
        ):
            with self.assertRaisesRegex(Sweep.SweepSpecificationError, "platform"):
                run_sweep(self.cell, self.spec, workers=2, start_method="forkserver")

    def test_usable_cpus(self):
        with mock.patch.object(
            Sweep.os, "sched_getaffinity", create=True, return_value={0, 1, 2}
        ):
            self.assertEqual(Sweep._usable_cpus(), 3)
        with (
            mock.patch.object(
                Sweep.os, "sched_getaffinity", create=True, side_effect=AttributeError
            ),
            mock.patch.object(Sweep.os, "cpu_count", return_value=None),
        ):
            self.assertEqual(Sweep._usable_cpus(), 1)

    def test_one_worker_starts_no_process(self):
        with (
            _allow_workers(2),
            mock.patch.object(
                concurrent.futures, "ProcessPoolExecutor", side_effect=AssertionError
            ),
        ):
            result = run_sweep(self.cell, self.spec)
            single = run_sweep(
                self.cell,
                SweepSpec(axes=(SweepAxis(MASS_LOADING, (16.0,)),)),
                workers=2,
            )
        self.assertEqual(
            result.manifest["execution"],
            {"mode": "sequential", "workers": 1, "processes": 0, "start_method": None},
        )
        self.assertEqual(single.manifest["execution"]["mode"], "sequential")
        self.assertEqual(single.manifest["execution"]["workers"], 2)


class TestParallelSweep(unittest.TestCase):
    """Process-pool execution of the LFP flat-wound prismatic reference cell."""

    @classmethod
    def setUpClass(cls):
        cls.usable_cpus = Sweep._usable_cpus()
        patcher = _allow_workers(4)
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        cls.cell = _load_cell()
        cls.baseline_bytes = cls.cell.serialize(compress=False)
        cls.small = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, _parity_values(8)),),
            metrics=("energy", "mass", "specific_energy"),
        )
        cls.small_reference = run_sweep(cls.cell, cls.small)

    def tearDown(self):
        self.assertEqual(multiprocessing.active_children(), [])

    def _assert_parity(self, reference, result):
        self.assertEqual(result.sweep_id, reference.sweep_id)
        self.assertEqual(
            result.manifest["baseline"]["sha256"],
            reference.manifest["baseline"]["sha256"],
        )
        self.assertEqual(
            [(r.case_index, r.case_id) for r in result.results],
            [(r.case_index, r.case_id) for r in reference.results],
        )
        for mine, theirs in zip(result.results, reference.results):
            self.assertEqual(mine.parameters, theirs.parameters)
            self.assertEqual(mine.status, theirs.status)
            self.assertEqual(mine.error_category, theirs.error_category)
            self.assertEqual(mine.error_message, theirs.error_message)
            self.assertEqual(mine.metric_units, theirs.metric_units)
            self.assertEqual(set(mine.metrics), set(theirs.metrics))
            for name, value in theirs.metrics.items():
                self.assertTrue(
                    math.isclose(mine.metrics[name], value, rel_tol=RTOL, abs_tol=ATOL),
                    f"case {mine.case_index} {name}: {mine.metrics[name]!r} != {value!r}",
                )
        self.assertEqual(result.matches(reference), [])

    def test_parity_with_sequential_execution(self):
        # 2 and 4 workers always (oversubscribed on a smaller machine); 8 only
        # where there are 8 CPUs, to keep the suite's run time bounded.
        worker_counts = [2, 4] + ([8] if self.usable_cpus >= 8 else [])
        for count in (10, 50, 100):
            spec = SweepSpec(
                axes=(SweepAxis(MASS_LOADING, _parity_values(count)),),
                metrics=Sweep.DEFAULT_METRICS,
            )
            reference = run_sweep(self.cell, spec)
            self.assertEqual(len(reference.results), count)
            self.assertEqual(len(reference.succeeded), count - 1)
            self.assertEqual(
                [r.error_category for r in reference.failed], ["constraint_violation"]
            )
            for workers in worker_counts:
                with self.subTest(cases=count, workers=workers):
                    result = run_sweep(self.cell, spec, workers=workers)
                    self.assertEqual(
                        result.manifest["execution"],
                        {
                            "mode": "process_pool",
                            "workers": workers,
                            "processes": workers,
                            "start_method": "spawn",
                        },
                    )
                    self._assert_parity(reference, result)
        self.assertEqual(self.cell.serialize(compress=False), self.baseline_bytes)

    def test_model_failures_are_isolated_in_workers(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(MASS_LOADING, (16.0, 19.5)),
                SweepAxis(COATING_THICKNESS, (60.0, 0.0)),
            ),
            metrics=("energy",),
        )
        reference = run_sweep(self.cell, spec)
        self.assertEqual(len(reference.failed), 4)
        result = run_sweep(self.cell, spec, workers=2)
        self._assert_parity(reference, result)

    def test_forkserver_start_method(self):
        if "forkserver" not in multiprocessing.get_all_start_methods():
            self.skipTest("forkserver is not available on this platform")
        result = run_sweep(self.cell, self.small, workers=2, start_method="forkserver")
        self.assertEqual(result.manifest["execution"]["start_method"], "forkserver")
        self._assert_parity(self.small_reference, result)

    def test_completion_order_does_not_change_the_result(self):
        with mock.patch.object(Sweep, "_worker_run", _finish_in_reverse):
            result = run_sweep(self.cell, self.small, workers=4)
        self._assert_parity(self.small_reference, result)

    def test_replay_from_a_stored_manifest(self):
        reference = run_sweep(self.cell, self.small, workers=2)
        with tempfile.TemporaryDirectory() as folder:
            baseline_path = os.path.join(folder, "baseline.bin")
            result_path = os.path.join(folder, "sweep.json")
            Sweep.BaselineSnapshot.from_cell(self.cell).save(baseline_path)
            reference.to_json(result_path)

            saved = Sweep.SweepResult.from_json(result_path)
            baseline = Sweep.BaselineSnapshot.load(
                baseline_path, expected_sha256=saved.manifest["baseline"]["sha256"]
            )
            spec = SweepSpec.from_dict(saved.manifest["specification"])
            for workers in (1, 2):
                with self.subTest(workers=workers):
                    replayed = run_sweep(baseline, spec, workers=workers)
                    self.assertEqual(
                        replayed.manifest["canonical"], saved.manifest["canonical"]
                    )
                    self._assert_parity(saved, replayed)

    def test_a_worker_that_dies_is_an_execution_error(self):
        with mock.patch.object(Sweep, "_worker_run", _crash_on_case_3):
            with self.assertRaisesRegex(
                Sweep.SweepExecutionError, "pool broke"
            ) as caught:
                run_sweep(self.cell, self.small, workers=2)
        error = caught.exception
        self.assertIsInstance(
            error.__cause__, concurrent.futures.process.BrokenProcessPool
        )
        crashed = self.small_reference.results[3].case_id
        self.assertIn(crashed, error.unfinished_case_ids)
        self.assertIn(crashed, error.in_flight_case_ids)
        finished = [r.case_id for r in error.partial.results]
        self.assertNotIn(crashed, finished)
        self.assertEqual(
            set(error.unfinished_case_ids) | set(finished),
            {r.case_id for r in self.small_reference.results},
        )
        by_id = {r.case_id: r for r in self.small_reference.results}
        for result in error.partial.results:
            self.assertEqual(result.metrics, by_id[result.case_id].metrics)
        indices = [r.case_index for r in error.partial.results]
        self.assertEqual(indices, sorted(indices))

    def test_an_exception_escaping_a_worker_is_an_execution_error(self):
        with mock.patch.object(Sweep, "_worker_run", _raise_on_case_2):
            with self.assertRaisesRegex(
                Sweep.SweepExecutionError, r"Case 2 .* raised in its worker"
            ) as caught:
                run_sweep(self.cell, self.small, workers=2)
        error = caught.exception
        self.assertIsInstance(error.__cause__, ValueError)
        self.assertIn("injected worker fault", str(error))
        case_2 = self.small_reference.results[2].case_id
        self.assertIn(case_2, error.in_flight_case_ids)
        self.assertIn(case_2, error.unfinished_case_ids)
        self.assertNotIn(case_2, [r.case_id for r in error.partial.results])

    def test_a_worker_answering_for_another_case_is_an_execution_error(self):
        with mock.patch.object(Sweep, "_worker_run", _answer_for_another_case):
            with self.assertRaisesRegex(Sweep.SweepExecutionError, "returned case"):
                run_sweep(self.cell, self.small, workers=2)

    def test_a_pool_that_cannot_start_is_an_execution_error(self):
        with mock.patch.object(Sweep, "_worker_init", _failing_init):
            with self.assertRaisesRegex(
                Sweep.SweepExecutionError, "pool broke"
            ) as caught:
                run_sweep(self.cell, self.small, workers=2)
        error = caught.exception
        self.assertEqual(error.partial.results, ())
        self.assertEqual(
            error.unfinished_case_ids,
            tuple(r.case_id for r in self.small_reference.results),
        )

    def test_a_pool_that_rejects_cases_is_an_execution_error(self):
        pool = mock.MagicMock()
        pool.submit.side_effect = RuntimeError("cannot schedule new futures")
        with mock.patch.object(
            concurrent.futures, "ProcessPoolExecutor", return_value=pool
        ):
            with self.assertRaisesRegex(
                Sweep.SweepExecutionError, "cannot accept cases"
            ):
                run_sweep(self.cell, self.small, workers=2)
        pool.shutdown.assert_called_once_with(wait=True, cancel_futures=True)

    def test_workers_and_baseline_file_are_cleaned_up(self):
        folders = []
        real = tempfile.TemporaryDirectory

        def spy(*args, **kwargs):
            folder = real(*args, **kwargs)
            folders.append(folder.name)
            return folder

        with mock.patch.object(Sweep.tempfile, "TemporaryDirectory", spy):
            run_sweep(self.cell, self.small, workers=2)
            with mock.patch.object(
                concurrent.futures, "wait", side_effect=KeyboardInterrupt
            ):
                with self.assertRaises(KeyboardInterrupt):
                    run_sweep(self.cell, self.small, workers=2)
        self.assertEqual(len(folders), 2)
        for folder in folders:
            self.assertFalse(os.path.exists(folder))

    def test_baseline_is_unchanged(self):
        run_sweep(self.cell, self.small, workers=2)
        self.assertEqual(self.cell.serialize(compress=False), self.baseline_bytes)


class TestWorkerFunctions(unittest.TestCase):
    """The worker entry points, run in this process."""

    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.snapshot = Sweep.BaselineSnapshot.from_cell(cls.cell)
        cls.spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0,)),), metrics=("mass",)
        )

    def tearDown(self):
        Sweep._WORKER_STATE = None

    def test_worker_evaluates_like_the_sequential_runner(self):
        (case,) = Sweep.generate_cases(self.spec, self.snapshot)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "baseline.bin")
            self.snapshot.save(path)
            with self.assertRaisesRegex(Sweep.BaselineSnapshotError, "expected"):
                Sweep._worker_init(path, "0" * 64, self.spec, "sweep")
            Sweep._worker_init(path, self.snapshot.sha256, self.spec, "sweep")
        result = Sweep._worker_run(case.index, case.case_id, case.parameters)
        expected = Sweep._evaluate(self.snapshot, self.spec, case, "sweep")
        self.assertEqual(result.metrics, expected.metrics)
        self.assertEqual(result.case_id, case.case_id)
        with self.assertRaisesRegex(RuntimeError, "different case ID"):
            Sweep._worker_run(case.index, "0" * 16, case.parameters)

    def test_an_uninitialized_worker_refuses_cases(self):
        Sweep._WORKER_STATE = None
        with self.assertRaisesRegex(RuntimeError, "not initialized"):
            Sweep._worker_run(0, "0" * 16, ((MASS_LOADING, 16.0),))


class TestSequentialExecutionErrors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0, 17.0, 18.0)),), metrics=("energy",)
        )

    def test_an_exception_escaping_a_case_is_an_execution_error(self):
        real = Sweep._evaluate
        calls = []

        def flaky(*args):
            calls.append(args)
            if len(calls) == 2:
                raise MemoryError("injected")
            return real(*args)

        with mock.patch.object(Sweep, "_evaluate", flaky):
            with self.assertRaisesRegex(
                Sweep.SweepExecutionError, r"Case 1 .* outside case evaluation"
            ) as caught:
                run_sweep(self.cell, self.spec)
        error = caught.exception
        self.assertIsInstance(error.__cause__, MemoryError)
        self.assertEqual([r.case_index for r in error.partial.results], [0])
        self.assertEqual(len(error.unfinished_case_ids), 2)
        self.assertEqual(error.in_flight_case_ids, error.unfinished_case_ids[:1])

    def test_a_parameter_that_cannot_be_read_back_fails_its_case(self):
        real = Sweep._resolve
        calls = []

        def resolve(cell, path):
            calls.append(path)
            if len(calls) == 3:  # the probe, the set, then the read-back
                raise RuntimeError("detached")
            return real(cell, path)

        spec = SweepSpec(axes=(SweepAxis(MASS_LOADING, (16.0,)),), metrics=("energy",))
        with mock.patch.object(Sweep, "_resolve", resolve):
            (result,) = run_sweep(self.cell, spec).results
        self.assertEqual(result.error_category, "resolution_error")
        self.assertIn("cannot be read back", result.error_message)
        self.assertEqual(result.metrics, {})


class TestErrorKinds(unittest.TestCase):
    def test_every_category_has_a_kind(self):
        categories = {
            value
            for name, value in vars(Sweep).items()
            if name.isupper()
            and name.endswith(
                ("_ERROR", "_VIOLATION", "_METRIC", "_REALIZED", "PHYSICALLY_INVALID")
            )
        }
        self.assertEqual(categories, set(Sweep.ERROR_KINDS))
        self.assertEqual(
            set(Sweep.ERROR_KINDS.values()),
            {
                "invalid_parameters",
                "model_evaluation",
                "serialization",
                "physically_invalid",
            },
        )

    def test_error_kind_of_a_result(self):
        fields = dict(
            sweep_id="s",
            case_id="c",
            case_index=0,
            parameters=(),
            parameter_units={},
            realized_parameters={},
            metrics={},
            metric_units={},
            error_message=None,
            elapsed_s=0.0,
        )
        kinds = {
            "setter_error": "model_evaluation",
            "constraint_violation": "invalid_parameters",
            "reconstruction_error": "serialization",
        }
        for category, kind in kinds.items():
            result = Sweep.CaseResult(
                status="failed", error_category=category, **fields
            )
            self.assertEqual(result.error_kind, kind)
        ok = Sweep.CaseResult(status="ok", error_category=None, **fields)
        self.assertIsNone(ok.error_kind)


# ---------------------------------------------------------------------------
# Edited baselines (parent references of the assembly copies)
# ---------------------------------------------------------------------------

ASSEMBLY = "reference_electrode_assembly"
TAB_HEIGHT = f"{CATHODE}.current_collector.tab_height"
FIT_TOLERANCE_MM = 2.0  # DIMENSION_FIT_TOLERANCE_M, in mm


def _edit_mass_loading(cell):
    cathode = cell.reference_electrode_assembly.layup.cathode
    cathode.mass_loading = 17.0
    cathode.propagate_changes()


def _edit_height(cell):
    cell.height = 140.0


def _edit_wall_thickness(cell):
    canister = cell.encapsulation.canister
    canister.wall_thickness = 1.2
    canister.propagate_changes()


def _edit_notches(cell):
    cell.reference_electrode_assembly.convert_to_aligned_notches(tab_width=30.0)


class TestEditedBaselines(unittest.TestCase):
    """A cell edited after loading can be snapshotted and swept.

    Every recalculation rebuilds the assembly copies with ``deepcopy``, which
    used to leave them without the parent reference that deserialization
    restores, so an edited cell did not serialize reproducibly and
    ``BaselineSnapshot`` refused it.
    """

    EDITS = {
        "cathode mass loading": _edit_mass_loading,
        "cell height": _edit_height,
        "can wall thickness": _edit_wall_thickness,
        "aligned notches": _edit_notches,
    }

    def test_an_edited_cell_snapshots_and_rebuilds_identically(self):
        for label, edit in self.EDITS.items():
            with self.subTest(edit=label):
                cell = _load_cell()
                edit(cell)
                snapshot = Sweep.BaselineSnapshot.from_cell(cell)
                rebuilt = snapshot.new_cell()
                for name in ("energy", "mass", "cost", "volume"):
                    self.assertEqual(getattr(rebuilt, name), getattr(cell, name))

    def test_assembly_copies_are_parented_to_the_cell(self):
        cell = _load_cell()
        _edit_height(cell)
        for assembly in cell.electrode_assemblies:
            self.assertIs(assembly._get_parent(), cell)
            self.assertEqual(assembly._parent_attr_name, "electrode_assemblies")

    def test_a_change_to_a_copy_is_refused_rather_than_lost(self):
        # ``electrode_assemblies`` has no setter: propagating from a copy fails
        # loudly instead of leaving the cell's metrics stale.
        cell = _load_cell()
        _edit_height(cell)
        cathode = cell.electrode_assemblies[0].layup.cathode
        cathode.mass_loading = 19.0
        with self.assertRaisesRegex(
            DerivedCopyEditError, "reference_electrode_assembly"
        ):
            cathode.propagate_changes()

    def test_a_sweep_of_an_edited_cell_matches_hand_evaluation(self):
        cell = _load_cell()
        _edit_wall_thickness(cell)
        result = run_sweep(
            cell, SweepSpec(axes=(SweepAxis(MASS_LOADING, (16.0, 18.0)),))
        )
        for case in result.results:
            expected = _load_cell()
            _edit_wall_thickness(expected)
            cathode = expected.reference_electrode_assembly.layup.cathode
            cathode.mass_loading = dict(case.parameters)[MASS_LOADING]
            cathode.propagate_changes()
            for name in Sweep.DEFAULT_METRICS:
                with self.subTest(case=case.case_index, metric=name):
                    self.assertTrue(
                        math.isclose(
                            case.metrics[name],
                            float(getattr(expected, name)),
                            rel_tol=RTOL,
                            abs_tol=ATOL,
                        )
                    )


# ---------------------------------------------------------------------------
# Parent references of the separators, and of every edited reference cell
# ---------------------------------------------------------------------------

LAYUP = "reference_electrode_assembly.layup"
ANODE = f"{LAYUP}.anode"
ANODE_MASS_LOADING = f"{ANODE}.mass_loading"
TOP_SEPARATOR_THICKNESS = f"{LAYUP}.top_separator.thickness"

REFERENCE_CELL_CLASSES = {
    "Prismatic Cell": ocd.PrismaticCell,
    "Cylindrical Cell": ocd.CylindricalCell,
    "Pouch Cell": ocd.PouchCell,
    "Flex Frame Cell": ocd.FlexFrameCell,
}


def _reference_cells():
    """(name, cell class) of every shipped reference cell."""
    from steer_opencell_data.DataManager import DataManager

    frame = DataManager().get_data("cell_references")
    return [
        (row["name"], REFERENCE_CELL_CLASSES[row["form_factor"]])
        for _, row in frame.iterrows()
    ]


def _owner(cell, path):
    *parents, name = path.split(".")
    owner = cell
    for segment in parents:
        owner = getattr(owner, segment)
    return owner, name


def _set_by_hand(cell, path, value):
    """Set a parameter the documented way: public setter, then propagate."""
    owner, name = _owner(cell, path)
    setattr(owner, name, value)
    if owner is not cell:
        owner.propagate_changes()


def _value(cell, path):
    owner, name = _owner(cell, path)
    return float(getattr(owner, name))


def _separator_path(cell):
    """Monolayers expose one ``separator``; laminates a top and a bottom one."""
    layup = cell.reference_electrode_assembly.layup
    name = "separator" if hasattr(layup, "_canonical_separator") else "top_separator"
    return f"{LAYUP}.{name}.thickness"


class TestSeparatorParentReferences(unittest.TestCase):
    """Separators resized after an electrode change stay linked to the layup.

    ``_Layup._ensure_separator_coverage`` replaces a separator that no longer
    covers the electrode with a resized ``deepcopy``. The copy used to be stored
    without its parent reference, so every anode edit left both separators
    unlinked: a later separator edit did not reach the cell (its results stayed
    stale), the anode-edited cell could not be snapshotted, and sweeping anode
    and separator parameters together failed.
    """

    ANODE_EDITS = (
        (ANODE_MASS_LOADING, 9.0),
        (f"{ANODE}.porosity", 40.0),
        (f"{ANODE}.current_collector.thickness", 12.0),
    )

    @classmethod
    def setUpClass(cls):
        cls.snapshot = Sweep.BaselineSnapshot.from_cell(_load_cell())

    def test_separators_stay_linked_after_anode_edits(self):
        for path, value in self.ANODE_EDITS:
            with self.subTest(edit=path):
                cell = self.snapshot.new_cell()
                _set_by_hand(cell, path, value)
                layup = cell.reference_electrode_assembly.layup
                for side in ("top", "bottom"):
                    separator = getattr(layup, f"_{side}_separator")
                    self.assertIs(separator._get_parent(), layup)
                    self.assertEqual(separator._parent_attr_name, f"{side}_separator")

    def test_a_separator_edit_after_an_anode_edit_reaches_the_cell(self):
        cell = self.snapshot.new_cell()
        _set_by_hand(cell, ANODE_MASS_LOADING, 9.0)
        anode_only_mass = cell.mass
        _set_by_hand(cell, TOP_SEPARATOR_THICKNESS, 25.0)
        # 12 -> 25 µm on every turn of four jelly rolls: about 35 g heavier
        self.assertGreater(cell.mass, anode_only_mass + 20.0)
        for assembly in cell.electrode_assemblies:
            self.assertAlmostEqual(
                assembly.layup.top_separator.thickness, 25.0, places=9
            )

    def test_an_anode_edited_cell_snapshots_and_rebuilds_identically(self):
        for path, value in self.ANODE_EDITS:
            with self.subTest(edit=path):
                cell = self.snapshot.new_cell()
                _set_by_hand(cell, path, value)
                rebuilt = Sweep.BaselineSnapshot.from_cell(cell).new_cell()
                for name in ("energy", "mass", "cost", "volume"):
                    self.assertEqual(getattr(rebuilt, name), getattr(cell, name))

    def test_anode_and_separator_sweep_in_either_order(self):
        anode = SweepAxis(ANODE_MASS_LOADING, (9.0,))
        separator = SweepAxis(TOP_SEPARATOR_THICKNESS, (25.0,))
        results = [
            run_sweep(self.snapshot, SweepSpec(axes=axes)).results[0]
            for axes in ((anode, separator), (separator, anode))
        ]
        for result in results:
            self.assertEqual(result.status, "ok", result.error_message)
        expected = _evaluate_by_hand(results[0].parameters, Sweep.DEFAULT_METRICS)
        for name, value in expected.items():
            with self.subTest(metric=name):
                self.assertTrue(
                    math.isclose(
                        results[0].metrics[name], value, rel_tol=RTOL, abs_tol=ATOL
                    )
                )

    def test_a_separator_set_in_code_is_linked_under_its_name(self):
        # The constructor stores the separators through these methods. Linked
        # without a name, a layup built in code did not match its own
        # serialize/deserialize round trip, which restores the name.
        from copy import deepcopy

        layup = self.snapshot.new_cell().reference_electrode_assembly.layup
        for side in ("top", "bottom"):
            with self.subTest(side=side):
                separator = deepcopy(getattr(layup, f"_{side}_separator"))
                getattr(layup, f"_set_{side}_separator")(separator)
                self.assertIs(separator._get_parent(), layup)
                self.assertEqual(separator._parent_attr_name, f"{side}_separator")


class TestEditedReferenceCells(unittest.TestCase):
    """Every reference cell, edited, still matches its own round trip.

    An edit that leaves any component without the parent reference that
    deserialization restores makes the cell serialize differently after a
    round trip; ``BaselineSnapshot`` then refuses it and later edits to that
    component may not reach the cell. Each cell gets a 3 % change to each
    electrode's mass loading and porosity, the anode foil and the separator.
    Before separators, weld tabs and stack layers were linked on rebuild,
    47 of these 54 edits failed.
    """

    @classmethod
    def setUpClass(cls):
        cls.snapshots = {
            name: Sweep.BaselineSnapshot.from_cell(
                cell_class.from_database(name, table_name="cell_references")
            )
            for name, cell_class in _reference_cells()
        }

    def _edits(self, cell):
        return (
            f"{LAYUP}.cathode.mass_loading",
            f"{LAYUP}.cathode.porosity",
            ANODE_MASS_LOADING,
            f"{ANODE}.porosity",
            f"{ANODE}.current_collector.thickness",
            _separator_path(cell),
        )

    def test_edited_cells_snapshot_and_rebuild_identically(self):
        self.assertEqual(len(self.snapshots), 9)
        for name, snapshot in sorted(self.snapshots.items()):
            for path in self._edits(snapshot.new_cell()):
                with self.subTest(cell=name, edit=path):
                    cell = snapshot.new_cell()
                    _set_by_hand(cell, path, _value(cell, path) * 1.03)
                    rebuilt = Sweep.BaselineSnapshot.from_cell(cell).new_cell()
                    for metric in ("energy", "mass", "cost", "volume"):
                        self.assertEqual(
                            getattr(rebuilt, metric), getattr(cell, metric)
                        )


class TestDerivedCopiesRefuseDirectEdits(unittest.TestCase):
    """Placed weld tabs and stack layers are copies the model derives.

    They are rebuilt from the collector's ``weld_tab`` / ``tab_*`` settings and
    from the layup. A change made to one copy cannot reach the cell, so
    propagating it must fail loudly, in a freshly loaded cell and in an edited
    one alike. Before, an edited cell dropped such a change silently, and a
    stack layer's change added a stray attribute to the stack.
    """

    def _cells(self, name, cell_class):
        snapshot = Sweep.BaselineSnapshot.from_cell(
            cell_class.from_database(name, table_name="cell_references")
        )
        loaded = snapshot.new_cell()
        edited = snapshot.new_cell()
        path = f"{LAYUP}.cathode.mass_loading"
        _set_by_hand(edited, path, _value(edited, path) * 1.03)
        return {"loaded": loaded, "edited": edited}

    def test_a_placed_weld_tab(self):
        cells = self._cells("NMC811 Cylindrical Tabbed Cell", ocd.CylindricalCell)
        for state, cell in cells.items():
            with self.subTest(state=state):
                collector = (
                    cell.reference_electrode_assembly.layup.cathode.current_collector
                )
                tab = collector.weld_tabs[0]
                self.assertIs(tab._get_parent(), collector)
                self.assertEqual(tab._parent_attr_name, "weld_tabs")
                tab.thickness = tab.thickness * 2
                with self.assertRaisesRegex(DerivedCopyEditError, "weld_tab_positions"):
                    tab.propagate_changes()

    def test_a_stack_layer(self):
        cells = self._cells("NMC811 Stacked Pouch Cell", ocd.PouchCell)
        for state, cell in cells.items():
            with self.subTest(state=state):
                stack = cell.reference_electrode_assembly
                layer = stack.anodes[0]
                self.assertIs(layer._get_parent(), stack)
                attributes = set(vars(stack))
                layer.mass_loading = layer.mass_loading * 2
                with self.assertRaisesRegex(DerivedCopyEditError, "layup"):
                    layer.propagate_changes()
                self.assertEqual(set(vars(stack)), attributes)

    def test_the_error_is_still_an_attribute_error(self):
        # Callers that caught the AttributeError propagation raised before
        # (no setter) still catch it.
        self.assertTrue(issubclass(DerivedCopyEditError, AttributeError))

    def test_a_loaded_stack_groups_its_own_layers(self):
        # Serialization writes a layer once per list holding it; loading
        # regroups ``_anodes`` / ``_cathodes`` / ``_separators`` from ``_stack``
        # so they hold the same objects, as in a stack built in memory.
        stack = self._cells("NMC811 Stacked Pouch Cell", ocd.PouchCell)[
            "loaded"
        ].reference_electrode_assembly
        layers = {id(layer) for layer in stack.stack}
        for group in (stack.anodes, stack.cathodes, stack.separators):
            self.assertTrue(group)
            self.assertTrue(all(id(layer) in layers for layer in group))


class TestEquivalenceAcrossFormats(unittest.TestCase):
    """Sweep results equal the documented hand evaluation on three formats.

    Fifteen configurations: five per cell, on a flat-wound prismatic cell, a
    tabbed cylindrical cell and a stacked pouch cell, each axis at ±3 % of the
    stored value. The reference applies the same values in the same order with
    public setters and ``propagate_changes()`` to a cell loaded straight from
    the database.
    """

    CELLS = {
        "LFP Flat Wound Prismatic Cell": ocd.PrismaticCell,
        "NMC811 Cylindrical Tabbed Cell": ocd.CylindricalCell,
        "NMC811 Stacked Pouch Cell": ocd.PouchCell,
    }

    def _configurations(self, cell):
        return (
            (f"{LAYUP}.cathode.mass_loading", ANODE_MASS_LOADING),
            (f"{LAYUP}.cathode.porosity",),
            (f"{ANODE}.porosity", _separator_path(cell)),
            (f"{LAYUP}.cathode.current_collector.thickness",),
            (ANODE_MASS_LOADING, f"{ANODE}.porosity"),
        )

    def test_sweeps_match_hand_evaluation(self):
        configurations = 0
        for name, cell_class in self.CELLS.items():
            baseline = cell_class.from_database(name, table_name="cell_references")
            for paths in self._configurations(baseline):
                configurations += 1
                axes = []
                for path in paths:
                    value = _value(baseline, path)
                    axes.append(
                        SweepAxis(
                            path, (round(value * 0.97, 6), round(value * 1.03, 6))
                        )
                    )
                result = run_sweep(baseline, SweepSpec(axes=tuple(axes)))
                for case in result.results:
                    label = f"{name}: {case.parameters}"
                    self.assertEqual(
                        case.status, "ok", f"{label}: {case.error_message}"
                    )
                    reference = cell_class.from_database(
                        name, table_name="cell_references"
                    )
                    for path, value in case.parameters:
                        _set_by_hand(reference, path, value)
                    for metric in Sweep.DEFAULT_METRICS:
                        expected = float(getattr(reference, metric))
                        with self.subTest(case=label, metric=metric):
                            self.assertTrue(
                                math.isclose(
                                    case.metrics[metric],
                                    expected,
                                    rel_tol=RTOL,
                                    abs_tol=ATOL,
                                ),
                                f"{case.metrics[metric]!r} != {expected!r}",
                            )
        self.assertGreaterEqual(configurations, 10)


# ---------------------------------------------------------------------------
# Warnings and geometry diagnostics
# ---------------------------------------------------------------------------


class TestRecordedWarnings(unittest.TestCase):
    def _message(self, category, text):
        return warnings_module.WarningMessage(text, category, "file.py", 1)

    def test_model_warnings_are_kept_once_in_order(self):
        caught = [
            self._message(UserWarning, "first"),
            self._message(RuntimeWarning, "overflow"),
            self._message(UserWarning, "first"),
            self._message(DeprecationWarning, "path is deprecated"),
            self._message(FutureWarning, "pandas will change"),
        ]
        self.assertEqual(
            Sweep._recorded(caught),
            (
                {"category": "UserWarning", "message": "first"},
                {"category": "RuntimeWarning", "message": "overflow"},
            ),
        )


class TestGeometryDiagnostics(unittest.TestCase):
    """Tab stacks and assemblies against the can, with the 2 mm fit tolerance.

    On the LFP flat-wound prismatic cell the roll is 131.5 mm tall with a 5 mm
    tab, the crumpled tab adds half its height, and the can is 132.32 mm inside:
    a 10.6 mm tab overlaps by 1.98 mm (within tolerance), 10.7 mm by 2.03 mm.
    """

    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.snapshot = Sweep.BaselineSnapshot.from_cell(cls.cell)
        cls.result = run_sweep(
            cls.snapshot,
            SweepSpec(
                axes=(
                    SweepAxis(TAB_HEIGHT, (5.0, 10.6, 10.7, 20.0)),
                    SweepAxis(MASS_LOADING, (16.0, 17.0)),
                ),
                metrics=("energy", "specific_energy"),
            ),
        )

    def _cases(self, tab_height):
        return [
            r
            for r in self.result.results
            if dict(r.parameters)[TAB_HEIGHT] == tab_height
        ]

    def test_the_tolerance_is_two_millimetres(self):
        from steer_opencell_design.Utils.Constants import DIMENSION_FIT_TOLERANCE_M

        self.assertEqual(DIMENSION_FIT_TOLERANCE_M, FIT_TOLERANCE_MM / 1000)

    def test_the_reference_cell_is_clear(self):
        self.assertEqual(self.cell.geometry_diagnostics(), [])
        self.assertEqual(self.cell.geometry_status, "clear")
        self.assertEqual(self.result.manifest["baseline"]["geometry_status"], "clear")

    def test_an_overlap_within_two_millimetres_still_fits(self):
        for case in self._cases(10.6):
            self.assertEqual(case.status, "ok")
            self.assertEqual(case.geometry_status, "clear")
            (diagnostic,) = case.diagnostics
            self.assertEqual(diagnostic["code"], "assembly_height_exceeds_can")
            self.assertEqual(diagnostic["severity"], "within_tolerance")
            self.assertAlmostEqual(
                diagnostic["value"] - diagnostic["limit"], 1.98, places=6
            )
            self.assertEqual(diagnostic["tolerance"], FIT_TOLERANCE_MM)

    def test_an_overlap_beyond_two_millimetres_is_a_conflict_but_still_evaluated(self):
        for tab_height in (10.7, 20.0):
            for case in self._cases(tab_height):
                self.assertEqual(case.status, "ok")
                self.assertTrue(case.metrics)
                self.assertEqual(case.geometry_status, "conflict")
                (diagnostic,) = case.diagnostics
                self.assertEqual(diagnostic["severity"], "conflict")
                self.assertGreater(
                    diagnostic["value"] - diagnostic["limit"], FIT_TOLERANCE_MM
                )
                self.assertIn("fit tolerance 2 mm", diagnostic["message"])

    def test_conflicts_are_kept_out_of_the_clear_set_and_counted(self):
        self.assertEqual(len(self.result.results), 8)
        self.assertEqual(len(self.result.succeeded), 8)
        self.assertEqual(len(self.result.geometry_conflicts), 4)
        self.assertEqual(
            {dict(r.parameters)[TAB_HEIGHT] for r in self.result.geometry_clear},
            {5.0, 10.6},
        )
        summary = self.result.summary()
        self.assertEqual(summary["geometry_status"], {"clear": 4, "conflict": 4})
        self.assertEqual(
            summary["diagnostic_codes"],
            {
                "assembly_height_exceeds_can (conflict)": 4,
                "assembly_height_exceeds_can (within_tolerance)": 2,
            },
        )

    def test_geometry_round_trips_and_is_compared(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "result.json")
            self.result.to_json(path)
            loaded = Sweep.SweepResult.from_json(path)
            self.assertEqual(self.result.matches(loaded), [])
            self.assertEqual(loaded.results, self.result.results)
            csv_path = os.path.join(folder, "result.csv")
            self.result.to_csv(csv_path)
            rows = Sweep.SweepResult.read_csv(csv_path)
        self.assertEqual(
            [row["geometry_status"] for row in rows],
            [r.geometry_status for r in self.result.results],
        )
        self.assertEqual(
            rows[-1]["diagnostics"], "assembly_height_exceeds_can (conflict)"
        )
        altered = Sweep.SweepResult(
            manifest=self.result.manifest,
            results=(
                Sweep.CaseResult.from_dict(
                    dict(self.result.results[0].to_dict(), geometry_status="conflict")
                ),
                *self.result.results[1:],
            ),
        )
        self.assertTrue(
            any(
                "geometry_status" in problem for problem in self.result.matches(altered)
            )
        )

    def test_a_schema_1_result_still_loads(self):
        data = self.result.results[0].to_dict()
        for key in ("warnings", "geometry_status", "diagnostics"):
            data.pop(key)
        old = Sweep.CaseResult.from_dict(data)
        self.assertEqual(
            (old.warnings, old.geometry_status, old.diagnostics), ((), None, ())
        )

    def test_parallel_execution_records_the_same_geometry(self):
        spec = SweepSpec(
            axes=(SweepAxis(TAB_HEIGHT, (5.0, 10.6, 10.7, 20.0)),),
            metrics=("energy",),
        )
        sequential = run_sweep(self.snapshot, spec)
        with _allow_workers(2):
            parallel = run_sweep(self.snapshot, spec, workers=2)
        self.assertEqual(sequential.matches(parallel), [])
        self.assertEqual(
            [
                (r.geometry_status, r.diagnostics, r.warnings)
                for r in sequential.results
            ],
            [(r.geometry_status, r.diagnostics, r.warnings) for r in parallel.results],
        )


class TestPhysicallyInvalidNotches(unittest.TestCase):
    """Aligned notches that no longer fit the flat racetrack section."""

    def test_invalid_cases_fail_with_their_inputs_and_the_rest_continue(self):
        cell = _load_cell()
        _edit_notches(cell)  # also needs an edited cell to snapshot
        result = run_sweep(
            cell,
            SweepSpec(
                axes=(SweepAxis(f"{ASSEMBLY}.mandrel.width", (60.0, 50.0, 40.0)),),
                metrics=("energy",),
            ),
        )
        valid, oversize, invalid = result.results
        self.assertEqual((valid.status, valid.geometry_status), ("ok", "clear"))
        self.assertEqual(
            (oversize.status, oversize.geometry_status), ("ok", "conflict")
        )
        self.assertEqual(oversize.diagnostics[0]["code"], "assembly_stack_exceeds_can")
        self.assertEqual(invalid.status, "failed")
        self.assertEqual(invalid.error_category, "physically_invalid")
        self.assertEqual(invalid.error_kind, "physically_invalid")
        self.assertEqual(invalid.geometry_status, "invalid")
        self.assertIn("GeometryValidityError", invalid.error_message)
        self.assertEqual(dict(invalid.parameters), {f"{ASSEMBLY}.mandrel.width": 40.0})
        self.assertEqual(result.summary()["error_category"], {"physically_invalid": 1})

    def test_the_error_is_still_a_value_error(self):
        from steer_opencell_design.Utils.Validation import GeometryValidityError

        self.assertTrue(issubclass(GeometryValidityError, ValueError))


class TestCylindricalGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cell = ocd.CylindricalCell.from_database(
            "NMC811 Cylindrical Tabbed Cell", table_name="cell_references"
        )
        cls.snapshot = Sweep.BaselineSnapshot.from_cell(cls.cell)

    def test_an_equal_roll_and_can_fit(self):
        # The roll and can are both 134 mm, differing only by rounding.
        self.assertNotEqual(self.cell.geometry_status, "conflict")

    def test_the_models_fit_warning_is_recorded_with_the_conflict(self):
        width = self.cell.reference_electrode_assembly.layup.width
        result = run_sweep(
            self.snapshot,
            SweepSpec(
                axes=(
                    SweepAxis(
                        "reference_electrode_assembly.layup.width", (width + 10,)
                    ),
                ),
                metrics=("energy",),
            ),
        )
        (case,) = result.results
        self.assertEqual((case.status, case.geometry_status), ("ok", "conflict"))
        self.assertTrue(
            any(
                item["category"] == "UserWarning"
                and "exceeds encapsulation internal height" in item["message"]
                for item in case.warnings
            )
        )

    def test_weld_tabs_left_out_of_a_shortened_foil_are_reported(self):
        result = run_sweep(
            self.snapshot,
            SweepSpec(
                axes=(
                    SweepAxis("reference_electrode_assembly.layup.length", (1400.0,)),
                ),
                metrics=("energy",),
            ),
        )
        (case,) = result.results
        self.assertEqual((case.status, case.geometry_status), ("ok", "adjusted"))
        dropped = {
            d["component"].split(".")[2]: (d["value"], d["limit"])
            for d in case.diagnostics
            if d["code"] == "weld_tabs_left_out"
        }
        self.assertEqual(dropped, {"cathode": (1.0, 3.0), "anode": (1.0, 2.0)})


class TestReferenceCellsAreNotFlagged(unittest.TestCase):
    """No reference cell, as shipped, is reported as a geometry conflict."""

    def test_every_reference_cell(self):
        from steer_opencell_data.DataManager import DataManager

        classes = {
            "Prismatic Cell": ocd.PrismaticCell,
            "Cylindrical Cell": ocd.CylindricalCell,
            "Pouch Cell": ocd.PouchCell,
            "Flex Frame Cell": ocd.FlexFrameCell,
        }
        frame = DataManager().get_data("cell_references")
        self.assertGreater(len(frame), 0)
        for _, row in frame.iterrows():
            with self.subTest(cell=row["name"]):
                cell = classes[row["form_factor"]].from_database(
                    row["name"], table_name="cell_references"
                )
                self.assertNotEqual(
                    cell.geometry_status, "conflict", cell.geometry_diagnostics()
                )


# ---------------------------------------------------------------------------
# Linked parameters, readouts, holding the container, material diagnostics
# and a fixed N/P ratio
# ---------------------------------------------------------------------------

CATHODE_FORMULATION = f"{CATHODE}.formulation"
CATHODE_ACTIVE_WEIGHT = f"{CATHODE_FORMULATION}.active_material_1_weight"
CATHODE_BINDER_WEIGHT = f"{CATHODE_FORMULATION}.binder_1_weight"
BOTTOM_SEPARATOR_THICKNESS = f"{LAYUP}.bottom_separator.thickness"
NP_RATIO = f"{LAYUP}.np_ratio"


def _by_hand(cell_class, name, parameters, fit=False):
    """A reference cell with ``parameters`` set by hand, in order, and, with
    ``fit``, its assemblies fitted to the container it was loaded with."""
    cell = cell_class.from_database(name, table_name="cell_references")
    reference = cell._container_reference() if fit else None
    with warnings_module.catch_warnings():
        warnings_module.simplefilter("ignore")
        for path, value in parameters:
            _set_by_hand(cell, path, value)
        if fit:
            cell.fit_assemblies_to_container(reference)
    return cell


class TestLinkedAxes(unittest.TestCase):
    """Parameters that change together: one value of each per case."""

    @classmethod
    def setUpClass(cls):
        cls.wound = _load_cell()
        cls.pouch = ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )

    def test_both_separators_of_a_wound_layup_move_together(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(
                    TOP_SEPARATOR_THICKNESS,
                    (10.0, 16.0),
                    linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (10.0, 16.0)),),
                ),
            )
        )
        self.assertEqual(spec.case_count, 2)
        self.assertEqual(
            spec.parameter_order, (TOP_SEPARATOR_THICKNESS, BOTTOM_SEPARATOR_THICKNESS)
        )
        result = run_sweep(self.wound, spec)
        for case in result.results:
            with self.subTest(parameters=case.parameters):
                self.assertTrue(case.ok, case.error_message)
                self.assertEqual(len(case.parameters), 2)
                cell = _by_hand(
                    ocd.PrismaticCell, "LFP Flat Wound Prismatic Cell", case.parameters
                )
                for metric, value in case.metrics.items():
                    self.assertEqual(value, float(getattr(cell, metric)), metric)
                self.assertEqual(
                    case.realized_parameters[BOTTOM_SEPARATOR_THICKNESS],
                    case.parameters[1][1],
                )

    def test_paired_weights_keep_the_formulation_at_100_percent(self):
        def sweep(linked):
            return run_sweep(
                self.pouch,
                SweepSpec(
                    axes=(
                        SweepAxis(CATHODE_ACTIVE_WEIGHT, (94.0, 93.0), linked=linked),
                    )
                ),
            )

        paired = sweep((SweepAxis(CATHODE_BINDER_WEIGHT, (3.5, 4.5)),))
        # (95 + 4.5 + 2.5 = 102 %, outside the model's 1 % allowance)
        alone = run_sweep(
            self.pouch, SweepSpec(axes=(SweepAxis(CATHODE_BINDER_WEIGHT, (4.5,)),))
        )
        sum_warning = "should sum to 100%"
        for case in paired.results:
            self.assertTrue(case.ok, case.error_message)
            self.assertFalse(
                any(sum_warning in item["message"] for item in case.warnings),
                case.warnings,
            )
            cell = _by_hand(ocd.PouchCell, "NMC811 Stacked Pouch Cell", case.parameters)
            self.assertEqual(case.metrics["energy"], cell.energy)
        # one weight changed on its own: the sum moves, and the model warns
        self.assertTrue(
            all(
                any(sum_warning in item["message"] for item in case.warnings)
                for case in alone.results
            )
        )
        # a pair that still misses 100 % keeps the warning: it is raised again
        # by the last value of the group, which recalculates the model
        # (the model allows 1 %: 92 + 3.5 + 2.5 = 98 % is outside it)
        short = run_sweep(
            self.pouch,
            SweepSpec(
                axes=(
                    SweepAxis(
                        CATHODE_ACTIVE_WEIGHT,
                        (92.0,),
                        linked=(SweepAxis(CATHODE_BINDER_WEIGHT, (3.5,)),),
                    ),
                )
            ),
        ).results[0]
        self.assertTrue(short.ok, short.error_message)
        self.assertEqual(
            [
                item["message"]
                for item in short.warnings
                if sum_warning in item["message"]
            ],
            [
                "The total mass percentages of the formulation should sum to 100%. Current sum: 98.0%"
            ],
        )

    def test_a_linked_value_is_part_of_the_case_identity(self):
        snapshot = Sweep.BaselineSnapshot.from_cell(self.wound)
        plain = Sweep.generate_cases(
            SweepSpec(axes=(SweepAxis(TOP_SEPARATOR_THICKNESS, (10.0,)),)), snapshot
        )
        linked = Sweep.generate_cases(
            SweepSpec(
                axes=(
                    SweepAxis(
                        TOP_SEPARATOR_THICKNESS,
                        (10.0,),
                        linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (10.0,)),),
                    ),
                )
            ),
            snapshot,
        )
        self.assertNotEqual(plain[0].case_id, linked[0].case_id)
        self.assertEqual(
            linked[0].parameters,
            ((TOP_SEPARATOR_THICKNESS, 10.0), (BOTTOM_SEPARATOR_THICKNESS, 10.0)),
        )

    def test_an_axis_without_links_keeps_its_form(self):
        axis = SweepAxis(MASS_LOADING, (16.0, 17.0))
        self.assertNotIn("linked", axis.to_dict())
        spec = SweepSpec(axes=(axis,))
        self.assertEqual(
            set(spec.to_dict()), {"schema_version", "axes", "metrics", "max_cases"}
        )

    def test_round_trip(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(
                    TOP_SEPARATOR_THICKNESS,
                    (10.0, 16.0),
                    linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (11.0, 17.0)),),
                ),
            )
        )
        self.assertEqual(
            SweepSpec.from_dict(json.loads(json.dumps(spec.to_dict()))), spec
        )

    def test_invalid_links_are_refused(self):
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "as many"):
            SweepAxis(
                TOP_SEPARATOR_THICKNESS,
                (10.0, 16.0),
                linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (10.0,)),),
            )
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "links of its own"):
            SweepAxis(
                TOP_SEPARATOR_THICKNESS,
                (10.0,),
                linked=(
                    SweepAxis(
                        BOTTOM_SEPARATOR_THICKNESS,
                        (10.0,),
                        linked=(SweepAxis(MASS_LOADING, (16.0,)),),
                    ),
                ),
            )
        with self.assertRaisesRegex(
            Sweep.SweepSpecificationError, "linked more than once or to itself"
        ):
            SweepAxis(
                TOP_SEPARATOR_THICKNESS,
                (10.0,),
                linked=(SweepAxis(TOP_SEPARATOR_THICKNESS, (11.0,)),),
            )
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "swept twice"):
            SweepSpec(
                axes=(
                    SweepAxis(
                        TOP_SEPARATOR_THICKNESS,
                        (10.0,),
                        linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (10.0,)),),
                    ),
                    SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (12.0,)),
                )
            )
        with self.assertRaises(Sweep.SweepSpecificationError):
            run_sweep(
                self.wound,
                SweepSpec(
                    axes=(
                        SweepAxis(
                            MASS_LOADING,
                            (16.0,),
                            linked=(SweepAxis(f"{LAYUP}.no_such_property", (1.0,)),),
                        ),
                    )
                ),
            )

    def test_linked_columns_in_csv(self):
        spec = SweepSpec(
            axes=(
                SweepAxis(
                    TOP_SEPARATOR_THICKNESS,
                    (10.0,),
                    linked=(SweepAxis(BOTTOM_SEPARATOR_THICKNESS, (10.0,)),),
                ),
            ),
            metrics=("energy",),
        )
        rows = run_sweep(self.wound, spec).to_rows()
        self.assertEqual(rows[0][f"param:{BOTTOM_SEPARATOR_THICKNESS}"], 10.0)
        self.assertEqual(rows[0][f"realized:{BOTTOM_SEPARATOR_THICKNESS}"], 10.0)


class TestReadouts(unittest.TestCase):
    """Any numeric model property, read from every evaluated case."""

    @classmethod
    def setUpClass(cls):
        cls.cell = _load_cell()
        cls.readouts = (
            SweepReadout(f"{ANODE}.thickness", "µm"),
            f"{ANODE}.mass",  # read-only
            NP_RATIO,
        )
        cls.spec = SweepSpec(
            axes=(SweepAxis(MASS_LOADING, (16.0, 19.0)),), readouts=cls.readouts
        )
        cls.result = run_sweep(cls.cell, cls.spec)

    def test_readouts_equal_the_rebuilt_case(self):
        for case in self.result.results:
            self.assertTrue(case.ok, case.error_message)
            cell = _by_hand(
                ocd.PrismaticCell, "LFP Flat Wound Prismatic Cell", case.parameters
            )
            self.assertEqual(
                case.readouts,
                {
                    path: _value(cell, path)
                    for path in (f"{ANODE}.thickness", f"{ANODE}.mass", NP_RATIO)
                },
            )
        self.assertNotEqual(
            self.result.results[0].readouts[NP_RATIO],
            self.result.results[1].readouts[NP_RATIO],
        )

    def test_readouts_are_part_of_the_sweep_identity_and_exports(self):
        canonical = self.result.manifest["canonical"]
        self.assertEqual(
            canonical["readouts"][0], {"path": f"{ANODE}.thickness", "unit": "µm"}
        )
        self.assertEqual(
            self.result.manifest["baseline"]["readouts"][f"{ANODE}.mass"],
            self.cell.reference_electrode_assembly.layup.anode.mass,
        )
        without = run_sweep(
            self.cell, SweepSpec(axes=(SweepAxis(MASS_LOADING, (16.0, 19.0)),))
        )
        self.assertNotEqual(without.sweep_id, self.result.sweep_id)
        self.assertNotIn("readouts", without.manifest["canonical"])
        self.assertEqual(without.results[0].readouts, {})
        row = self.result.to_rows()[1]
        self.assertEqual(
            row[f"readout:{ANODE}.thickness[µm]"],
            self.result.results[1].readouts[f"{ANODE}.thickness"],
        )
        back = Sweep.SweepResult.from_dict(json.loads(self.result.to_json()))
        self.assertEqual(back.matches(self.result), [])
        self.assertEqual(SweepSpec.from_dict(self.spec.to_dict()), self.spec)

    def test_invalid_readouts_are_refused_before_running(self):
        for path, message in (
            (f"{ANODE}.no_such_property", "no public property"),
            (f"{ANODE}.formulation", "not a number"),
        ):
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(Sweep.SweepSpecificationError, message),
            ):
                run_sweep(
                    self.cell,
                    SweepSpec(
                        axes=(SweepAxis(MASS_LOADING, (16.0,)),), readouts=(path,)
                    ),
                )
        with self.assertRaisesRegex(Sweep.SweepSpecificationError, "more than once"):
            SweepSpec(
                axes=(SweepAxis(MASS_LOADING, (16.0,)),), readouts=(NP_RATIO, NP_RATIO)
            )


class TestFitToContainer(unittest.TestCase):
    """``fit_to_container`` fills the baseline's container (a pouch: holds its thickness)."""

    CELLS = (
        (ocd.CylindricalCell, "NMC811 Cylindrical Tabbed Cell"),
        (ocd.PrismaticCell, "LFP Flat Wound Prismatic Cell"),
        (ocd.PrismaticCell, "NFM111 Z-Fold Prismatic Cell"),
        (ocd.PouchCell, "NMC811 Stacked Pouch Cell"),
    )
    CONTAINER = {
        ocd.CylindricalCell: (
            "encapsulation.canister.inner_diameter",
            "encapsulation.height",
        ),
        ocd.PrismaticCell: (
            "encapsulation.internal_length",
            "encapsulation.internal_width",
        ),
        ocd.PouchCell: ("thickness",),
    }

    def test_a_given_clearance_keeps_an_unchanged_design(self):
        for cell_class, name in self.CELLS:
            with self.subTest(cell=name):
                cell = cell_class.from_database(name, table_name="cell_references")
                before = {
                    metric: getattr(cell, metric)
                    for metric in ("energy", "mass", "volume")
                }
                if cell_class is ocd.CylindricalCell:
                    reference = {
                        "radius": cell.encapsulation.canister.inner_radius
                        - cell.reference_electrode_assembly.radius
                    }
                elif cell_class is ocd.PrismaticCell:
                    reference = {
                        "length": cell.encapsulation.internal_length
                        - cell._assembly_extent("length"),
                        "width": cell.encapsulation.internal_width
                        - cell._assembly_extent("width"),
                    }
                else:
                    reference = cell._container_reference()
                records = cell.fit_assemblies_to_container(reference)
                self.assertEqual(
                    {metric: getattr(cell, metric) for metric in before}, before
                )
                for record in records:
                    self.assertEqual(record["value"], record["limit"], record)

    def test_the_baseline_is_as_stored_and_cases_fill_the_can(self):
        cell = ocd.CylindricalCell.from_database(
            "NMC811 Cylindrical Tabbed Cell", table_name="cell_references"
        )
        loading = _value(cell, MASS_LOADING)
        result = run_sweep(
            cell,
            SweepSpec(
                axes=(SweepAxis(MASS_LOADING, (loading,)),), fit_to_container=True
            ),
        )
        self.assertEqual(result.manifest["baseline"]["metrics"]["energy"], cell.energy)
        case = result.results[0]
        self.assertGreater(case.metrics["energy"], cell.energy)
        (record,) = case.container_fit
        self.assertEqual(record["limit"], record["cavity"])
        self.assertLess(
            abs(record["value"] - record["limit"]), 0.05
        )  # the radius solver's step

    def test_cases_are_fitted_to_the_baseline_container(self):
        for cell_class, name in self.CELLS:
            with self.subTest(cell=name):
                cell = cell_class.from_database(name, table_name="cell_references")
                loading = _value(cell, MASS_LOADING)
                container = self.CONTAINER[cell_class]
                spec = SweepSpec(
                    axes=(SweepAxis(MASS_LOADING, (loading * 0.9, loading * 1.1)),),
                    readouts=container,
                    fit_to_container=True,
                    metrics=("energy", "mass", "volume"),
                )
                result = run_sweep(cell, spec)
                free = run_sweep(cell, SweepSpec(axes=spec.axes, metrics=spec.metrics))
                for case, unfitted in zip(result.results, free.results):
                    self.assertTrue(case.ok, case.error_message)
                    self.assertEqual(case.geometry_status, "clear", case.diagnostics)
                    # the container is the baseline's (a pouch: no thicker than it)
                    for path in container:
                        if cell_class is ocd.PouchCell:
                            self.assertLessEqual(
                                case.readouts[path], _value(cell, path), path
                            )
                        else:
                            self.assertEqual(
                                case.readouts[path], _value(cell, path), path
                            )
                    # the same as fitting by hand
                    by_hand = _by_hand(cell_class, name, case.parameters, fit=True)
                    for metric, value in case.metrics.items():
                        self.assertEqual(value, float(getattr(by_hand, metric)), metric)
                    self.assertNotEqual(
                        case.metrics["energy"], unfitted.metrics["energy"]
                    )
                    self.assertTrue(case.container_fit)
                    if cell_class is ocd.PouchCell or name.startswith("NFM111 Z-Fold"):
                        # whole layers: within the held extent, and one more would not be
                        for record in case.container_fit:
                            self.assertLessEqual(record["value"], record["limit"])
                self.assertEqual(
                    result.manifest["canonical"]["fit_to_container"], "fill"
                )

    def test_whole_layers_are_the_most_that_fit(self):
        cell = ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )
        thickness = cell.thickness
        _set_by_hand(cell, MASS_LOADING, _value(cell, MASS_LOADING) * 1.1)
        cell.fit_assemblies_to_container(thickness)
        self.assertLessEqual(cell.thickness, thickness)
        stack = cell.reference_electrode_assembly
        stack.n_layers = stack.n_layers + 1
        cell.reference_electrode_assembly = stack
        self.assertGreater(cell.thickness, thickness)

    def test_a_parameter_the_fit_changes_fails_the_case(self):
        result = run_sweep(
            self.pouch_cell(),
            SweepSpec(
                axes=(SweepAxis("reference_electrode_assembly.n_layers", (50,)),),
                fit_to_container=True,
            ),
        )
        case = result.results[0]
        self.assertEqual(case.error_category, "value_not_realized")
        self.assertIn("fitted to the container", case.error_message)

    def pouch_cell(self):
        return ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )

    def test_option_is_off_by_default_and_round_trips(self):
        spec = SweepSpec(axes=(SweepAxis(MASS_LOADING, (16.0,)),))
        self.assertFalse(spec.fit_to_container)
        self.assertNotIn("fit_to_container", spec.to_dict())
        fitted = SweepSpec(axes=spec.axes, fit_to_container=True)
        self.assertEqual(SweepSpec.from_dict(fitted.to_dict()), fitted)
        with self.assertRaises(Sweep.SweepSpecificationError):
            SweepSpec(axes=spec.axes, fit_to_container="yes")

    def test_every_reference_format_supports_it(self):
        for name, cell_class in _reference_cells():
            with self.subTest(cell=name):
                self.assertTrue(
                    Sweep._supports_container_fit(cell_class.__new__(cell_class))
                )
        self.assertFalse(
            Sweep._supports_container_fit(ocd.FlexFrameCell.__new__(ocd.FlexFrameCell))
        )


class TestMaterialDiagnostics(unittest.TestCase):
    """A reversible specific capacity above the irreversible one is reported."""

    def test_capacity_diagnostic(self):
        self.assertIsNone(capacity_diagnostic("x", 150.0, 153.0))
        self.assertIsNone(capacity_diagnostic("x", 153.0, 153.0))
        diagnostic = capacity_diagnostic("x", 160.0, 153.0)
        self.assertEqual(diagnostic["code"], "reversible_exceeds_irreversible_capacity")
        self.assertEqual(diagnostic["severity"], "review")
        self.assertEqual(
            (diagnostic["value"], diagnostic["limit"], diagnostic["unit"]),
            (160.0, 153.0, "mAh/g"),
        )

    def test_a_sweep_case_reports_it_without_failing(self):
        cell = _load_cell()
        path = f"{CATHODE_FORMULATION}.active_material_1.reversible_specific_capacity"
        irreversible = (
            cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.irreversible_specific_capacity
        )
        result = run_sweep(
            cell,
            SweepSpec(
                axes=(SweepAxis(path, (irreversible * 0.95, irreversible * 1.02)),)
            ),
        )
        below, above = result.results
        self.assertTrue(below.ok and above.ok)
        self.assertEqual([d["code"] for d in below.diagnostics], [])
        self.assertEqual(
            [(d["code"], d["severity"], d["component"]) for d in above.diagnostics],
            [
                (
                    "reversible_exceeds_irreversible_capacity",
                    "review",
                    f"{CATHODE_FORMULATION}.active_material_1",
                )
            ],
        )
        self.assertEqual(above.geometry_status, "clear")
        self.assertEqual(
            result.summary()["diagnostic_codes"],
            {"reversible_exceeds_irreversible_capacity (review)": 1},
        )


class TestFixedNPRatio(unittest.TestCase):
    """A fixed N/P ratio with the engine as it is: the layup's
    ``np_ratio_control_mode`` set on the baseline, and N/P as a single-value
    axis applied last."""

    @classmethod
    def setUpClass(cls):
        cls.cell = ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )
        cls.cell.reference_electrode_assembly.layup.np_ratio_control_mode = (
            "fixed_cathode"
        )
        cls.np_ratio = cls.cell.reference_electrode_assembly.layup.np_ratio
        cls.loading = _value(cls.cell, MASS_LOADING)

    def test_the_anode_follows_the_cathode(self):
        result = run_sweep(
            self.cell,
            SweepSpec(
                axes=(
                    SweepAxis(MASS_LOADING, (self.loading * 0.9, self.loading * 1.1)),
                    SweepAxis(NP_RATIO, (self.np_ratio,)),
                ),
                readouts=(ANODE_MASS_LOADING,),
            ),
        )
        anode = []
        for case in result.results:
            self.assertTrue(case.ok, case.error_message)
            self.assertTrue(
                math.isclose(
                    case.realized_parameters[NP_RATIO],
                    self.np_ratio,
                    rel_tol=RTOL,
                    abs_tol=ATOL,
                )
            )
            anode.append(case.readouts[ANODE_MASS_LOADING])
        self.assertLess(anode[0], anode[1])

    def test_a_voltage_axis_needs_the_voltage_held(self):
        voltage = self.cell.maximum_operating_voltage
        spec = SweepSpec(
            axes=(
                SweepAxis(
                    "maximum_operating_voltage",
                    (round(voltage - 0.1, 3), round(voltage - 0.05, 3)),
                ),
                SweepAxis(NP_RATIO, (self.np_ratio,)),
            )
        )
        # default: N/P keeps the cathode cutoff, so the voltage moves
        for case in run_sweep(self.cell, spec).results:
            self.assertEqual(case.error_category, "value_not_realized")
            self.assertIn("maximum_operating_voltage", case.error_message)
        held = copy.deepcopy(self.cell)
        held.reference_electrode_assembly.layup.np_ratio_holds_maximum_voltage = True
        snapshot = Sweep.BaselineSnapshot.from_cell(held)
        self.assertNotEqual(
            snapshot.sha256, Sweep.BaselineSnapshot.from_cell(self.cell).sha256
        )
        self.assertTrue(
            snapshot.new_cell().reference_electrode_assembly.layup.np_ratio_holds_maximum_voltage
        )
        for case in run_sweep(held, spec).results:
            self.assertTrue(case.ok, case.error_message)
            self.assertTrue(
                math.isclose(
                    case.realized_parameters[NP_RATIO],
                    self.np_ratio,
                    rel_tol=RTOL,
                    abs_tol=ATOL,
                )
            )

    def test_the_setting_off_stores_nothing(self):
        cell = copy.deepcopy(self.cell)
        layup = cell.reference_electrode_assembly.layup
        layup.np_ratio_holds_maximum_voltage = True
        layup.np_ratio_holds_maximum_voltage = False
        self.assertEqual(
            Sweep.BaselineSnapshot.from_cell(cell).sha256,
            Sweep.BaselineSnapshot.from_cell(self.cell).sha256,
        )

    def test_n_p_must_be_applied_last(self):
        result = run_sweep(
            self.cell,
            SweepSpec(
                axes=(
                    SweepAxis(NP_RATIO, (self.np_ratio,)),
                    SweepAxis(MASS_LOADING, (self.loading * 1.1,)),
                )
            ),
        )
        self.assertEqual(result.results[0].error_category, "value_not_realized")

    def test_the_control_mode_is_part_of_the_baseline(self):
        default = ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )
        self.assertNotEqual(
            Sweep.BaselineSnapshot.from_cell(default).sha256,
            Sweep.BaselineSnapshot.from_cell(self.cell).sha256,
        )
        rebuilt = Sweep.BaselineSnapshot.from_cell(self.cell).new_cell()
        self.assertEqual(
            rebuilt.reference_electrode_assembly.layup.np_ratio_control_mode.value,
            "fixed_cathode",
        )


if __name__ == "__main__":
    unittest.main()
