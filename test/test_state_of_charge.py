# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A cell's size at a state of charge (``_Cell.at_state_of_charge``)."""

from copy import deepcopy
import unittest
import warnings

import numpy as np
import pandas as pd

import steer_opencell_design as ocd
from steer_opencell_design.Constructions.Cells.StateOfCharge import (
    FARADAY,
    MAX_PRESSURE,
    _balance_roll,
    _charge_per_material,
    _Layers,
)
from steer_opencell_design.Constructions.ElectrodeAssemblies.Winding import wind

# Rounded values for the tests; the reference data carries the cited ones
EXPANSION = {"NMC811": 2.0, "LFP": -6.8, "Synthetic Graphite": 13.0, "Si (Vendor A)": 280.0}


def load(name, table="cell_references"):
    """A stored cell with an expansion coefficient on every active material."""
    from steer_opencell_design.Constructions.Cells.Base import _Cell

    cell = _Cell.from_database(name, table_name=table)
    for electrode in electrodes(cell):
        if electrode.formulation is not None:
            for material in electrode.formulation.active_materials:
                material.expansion_coefficient = EXPANSION[material.name]
    return cell


def electrodes(cell):
    layup = cell.reference_electrode_assembly.layup
    return layup.cathode, layup.anode


def lithium_foil():
    lithium = ocd.AnodeMaterial(
        name="Lithium",
        specific_capacity_curves=pd.DataFrame({
            "specific_capacity": [0, 3861, 3861, 0],
            "voltage": [0.0, 0.0, 0.0, 0.0],
            "direction": ["charge", "charge", "discharge", "discharge"],
        }),
        density=0.534, specific_cost=100, reference="Li/Li+",
    )
    lithium.made_charged, lithium.expansion_coefficient = True, 100
    return lithium


def sulfur():
    curve = ocd.CathodeMaterial.from_database("Li₂S").specific_capacity_curve
    sulfur = ocd.CathodeMaterial(
        name="Sulfur",
        specific_capacity_curves=pd.DataFrame({
            "specific_capacity": np.where(
                curve["Direction"] == "charge",
                curve["Specific Capacity (mAh/g)"],
                curve["Specific Capacity (mAh/g)"].max() - curve["Specific Capacity (mAh/g)"],
            ) * 45.95 / 32.06,
            "voltage": curve["Voltage (V)"],
            "direction": curve["Direction"],
        }),
        density=2.07, specific_cost=1, reference="Li/Li+",
    )
    sulfur.made_charged, sulfur.expansion_coefficient = True, -79
    return sulfur


def sulfur_foil_pouch(foil):
    """The stored NMC811 pouch edited into a sulfur cathode on ``foil`` µm of lithium."""
    cell = load("NMC811 Stacked Pouch Cell")
    layup = cell.reference_electrode_assembly.layup
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # no lithium until the foil is in
        layup.cathode.formulation.active_material_1 = sulfur()
        layup.cathode.formulation.propagate_changes()
        layup.anode = ocd.Anode(
            formulation=ocd.AnodeFormulation(active_materials={lithium_foil(): 100}),
            current_collector=deepcopy(layup.anode.current_collector),
            mass_loading=foil * 0.0534,
            porosity=0,
        )
        layup.propagate_changes()
        cell.minimum_operating_voltage = cell.minimum_operating_voltage_range[0]
    return cell


def size(cell):
    assembly = cell.reference_electrode_assembly
    return getattr(assembly, "radius", None) or assembly.thickness


class TestStateOfCharge(unittest.TestCase):

    def test_where_the_cell_stands_on_its_curve(self):
        """0 % is the cell as built, 100 % the end of the first charge."""
        cell = load("LFP Cylindrical Tabless Cell")
        self.assertEqual(cell.state_of_charge, 0)
        self.assertEqual(cell.swelling_report, cell.at_state_of_charge(0).swelling_report)
        self.assertEqual(cell.swelling_report["pressure"], 0)
        gap = cell.encapsulation.canister.inner_radius - size(cell)
        self.assertAlmostEqual(cell.swelling_report["gap"], gap)
        self.assertIsNone(cell.state_of_charge_guide_trace)
        full = cell.at_state_of_charge(100)
        self.assertEqual(full.state_of_charge, 100)
        report = full.swelling_report
        self.assertAlmostEqual(report["capacity"], cell.irreversible_capacity)
        self.assertAlmostEqual(report["voltage"], cell.maximum_operating_voltage, places=4)
        half = cell.at_state_of_charge(50).swelling_report
        self.assertAlmostEqual(half["capacity"], cell.irreversible_capacity / 2)

        for bad in (-1, 100.5):
            with self.assertRaises(ValueError):
                cell.at_state_of_charge(bad)
        with self.assertRaises(ValueError):  # its size is not the one it was built with
            full.at_state_of_charge(50)

    def test_the_cell_itself_never_changes(self):
        """The copy at the built state is the cell; every other one leaves it alone, so
        an edit always lands on the cell as built and the state of charge on top."""
        for name in ("LFP Cylindrical Tabless Cell", "NMC811 Anode-Free LLZO Pouch Cell"):
            with self.subTest(cell=name):
                cell, twin = load(name), load(name)
                before = cell.serialize()
                as_built, first = cell.at_state_of_charge(0), cell.at_state_of_charge(80)
                self.assertEqual(cell.serialize(), before)
                self.assertEqual(as_built.reference_electrode_assembly, cell.reference_electrode_assembly)
                self.assertEqual(as_built.volumetric_energy, cell.volumetric_energy)

                for edited in (cell, twin):
                    cathode = edited.reference_electrode_assembly.layup.cathode
                    cathode.mass_loading *= 0.9
                    cathode.propagate_changes()
                again, fresh = cell.at_state_of_charge(80), twin.at_state_of_charge(80)
                self.assertAlmostEqual(size(again), size(fresh), places=12)
                self.assertEqual(again.swelling_report, fresh.swelling_report)
                self.assertLess(size(again), size(first))

    def test_what_stays_as_built(self):
        cell = load("NMC811 Stacked Pouch Cell")
        charged = cell.at_state_of_charge(100)
        for name in ("mass", "cost", "energy", "reversible_capacity", "irreversible_capacity"):
            self.assertEqual(getattr(charged, name), getattr(cell, name))
        self.assertEqual(charged.electrolyte.volume, cell.electrolyte.volume)
        pd.testing.assert_frame_equal(charged.capacity_curve, cell.capacity_curve)
        # the pouch follows its assembly, and the energy density its volume
        grown = size(charged) - size(cell)
        self.assertGreater(grown, 0.1)
        self.assertAlmostEqual(charged.thickness - cell.thickness, grown)
        self.assertAlmostEqual(
            charged.volumetric_energy / cell.volumetric_energy,
            cell.encapsulation.volume / charged.encapsulation.volume,
        )

    def test_a_coating_grows_by_its_solids(self):
        """The pores keep their volume, and the material grows with the charge it took."""
        cell = load("NMC811 Stacked Pouch Cell")
        anode = cell.reference_electrode_assembly.layup.anode
        charged = cell.at_state_of_charge(100).reference_electrode_assembly.layup.anode
        pores = anode.coating_thickness * anode.porosity
        self.assertAlmostEqual(charged.coating_thickness * charged.porosity, pores)
        self.assertAlmostEqual(charged.mass, anode.mass)

        (graphite,) = anode.formulation.active_materials
        stored = cell.irreversible_capacity * 1e3 / cell.reference_electrode_assembly.interfacial_area
        per_gram = stored / (anode.mass_loading * 1e-3 * 0.95)  # 95 % graphite
        (full,) = [c.max() for c in [graphite.specific_capacity_curve["Specific Capacity (mAh/g)"]]]
        solids = anode.mass_loading * 1e-3 / anode.formulation.density * 1e4  # µm
        graphite_share = 0.95 * anode.formulation.density / graphite.density
        expected = 0.13 * per_gram / full * graphite_share * solids
        self.assertAlmostEqual(charged.coating_thickness - anode.coating_thickness, expected, places=2)

    def test_plating_follows_faraday(self):
        """4.85 µm of lithium per mAh/cm², 8.86 µm of sodium, on top of an interlayer."""
        cell = load("NMC811 Anode-Free LLZO Pouch Cell")
        assembly = cell.reference_electrode_assembly
        areal = cell.irreversible_capacity * 1e3 / assembly.interfacial_area  # mAh/cm²
        self.assertEqual(cell.swelling_report["plated_thickness"], 0)
        report = cell.at_state_of_charge(100).swelling_report
        self.assertAlmostEqual(report["plated_thickness"] / areal, 4.853, places=2)
        half = cell.at_state_of_charge(50).swelling_report
        self.assertAlmostEqual(half["plated_thickness"], report["plated_thickness"] / 2)

        material = next(iter(assembly.layup.cathode.formulation.active_materials))
        material._reference = "Na/Na+"
        sodium = cell.at_state_of_charge(100).swelling_report
        self.assertAlmostEqual(sodium["plated_thickness"] / areal, 8.861, places=2)

        cell = load("NMC811 Anode-Free Sulfide Pouch Cell")
        anode = cell.reference_electrode_assembly.layup.anode
        charged = cell.at_state_of_charge(100)
        plated = charged.swelling_report["plated_thickness"]
        thickness = charged.reference_electrode_assembly.layup.anode.coating_thickness
        self.assertAlmostEqual(thickness, anode.interlayer.thickness + plated)
        self.assertEqual(charged.mass, cell.mass)  # the lithium came from the cathode

    def test_a_cell_built_charged(self):
        """Discharging sulfur on a foil uses up the foil and swells the sulfur."""
        cell = sulfur_foil_pouch(30)
        self.assertEqual(cell.state_of_charge, 100)
        cathode, foil = electrodes(cell)
        self.assertLess(cell.reference_electrode_assembly.layup.np_ratio, 1)  # foil-limited

        full, half, empty = (cell.at_state_of_charge(soc) for soc in (100, 50, 0))
        self.assertEqual(size(full), size(cell))
        self.assertAlmostEqual(full.swelling_report["voltage"], cell.maximum_operating_voltage, places=3)
        self.assertAlmostEqual(empty.swelling_report["voltage"], cell.minimum_operating_voltage, places=3)
        self.assertAlmostEqual(electrodes(half)[1].coating_thickness, foil.coating_thickness / 2, places=3)
        self.assertLess(electrodes(empty)[1].coating_thickness, 0.01)

        areal = cell.reversible_capacity * 1e3 / cell.reference_electrode_assembly.interfacial_area
        self.assertAlmostEqual(foil.coating_thickness, areal / (0.534 * 3861) * 1e4, places=2)
        self.assertGreater(electrodes(empty)[0].coating_thickness, cathode.coating_thickness)
        self.assertLess(size(empty), size(cell))
        self.assertGreater(empty.volumetric_energy, cell.volumetric_energy)
        trace = empty.state_of_charge_guide_trace
        self.assertAlmostEqual(trace.x[0], cell.capacity_loss)

    def test_a_lower_maximum_voltage_leaves_the_cell_as_it_was_built(self):
        """100 % is still the cell as built, and 0 % still uses the whole foil up."""
        cell = sulfur_foil_pouch(30)
        capacity = cell.reversible_capacity
        cell.maximum_operating_voltage = 3.0
        self.assertLess(cell.reversible_capacity, capacity)
        self.assertAlmostEqual(cell.swelling_report["capacity"], capacity, places=3)
        self.assertEqual(size(cell.at_state_of_charge(100)), size(cell))
        self.assertLess(electrodes(cell.at_state_of_charge(0))[1].coating_thickness, 0.01)

    def test_a_part_charged_blend(self):
        """Sulfur and Li₂S on a foil: each starts from the charge it was made with, and
        together they take all of the charge moved."""
        cell = sulfur_foil_pouch(30)
        formulation = electrodes(cell)[0].formulation
        li2s = ocd.CathodeMaterial.from_database("Li₂S")
        li2s.expansion_coefficient = -44
        weight = formulation.active_material_1_weight
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            formulation.active_material_2 = li2s
            formulation.active_material_1_weight = 0.8 * weight
            formulation.active_material_2_weight = 0.2 * weight
            formulation.propagate_changes()
        self.assertEqual(cell.built_state_of_charge, 100)
        weights = [x / 100 for x in formulation.active_materials.values()]
        for charge in (-1e6, -2e5):
            share = list(_charge_per_material(electrodes(cell)[0].formulation, charge).values())
            self.assertAlmostEqual(np.dot(share, weights) / charge, 1, places=2)
        empty = cell.at_state_of_charge(0)
        self.assertLess(electrodes(empty)[1].coating_thickness, electrodes(cell)[1].coating_thickness)

    def test_an_unknown_material_keeps_its_size(self):
        cell = load("NMC811 Stacked Pouch Cell")
        cathode, anode = electrodes(cell)
        next(iter(anode.formulation.active_materials)).expansion_coefficient = None
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            charged = cell.at_state_of_charge(100)
        self.assertEqual(charged.swelling_report["unknown_materials"], ["Synthetic Graphite"])
        self.assertTrue(any("no expansion coefficient for Synthetic Graphite" in str(w.message) for w in caught))
        self.assertAlmostEqual(electrodes(charged)[1].coating_thickness, anode.coating_thickness)
        self.assertNotAlmostEqual(electrodes(charged)[0].coating_thickness, cathode.coating_thickness, places=2)

    def test_the_state_of_charge_on_the_capacity_plot(self):
        cell = load("LFP Cylindrical Tabless Cell")
        names = [trace.name for trace in cell.plot_capacity_curve().data]
        charged = cell.at_state_of_charge(50)
        (line,) = [t for t in charged.plot_capacity_curve().data if t.name not in names]
        self.assertRegex(line.name, r"^State of Charge: 50 % \(3\.\d\d V\)$")
        np.testing.assert_allclose(line.x, cell.irreversible_capacity / 2)


class TestContainers(unittest.TestCase):
    """How each kind of assembly takes up the change in its container."""

    def test_a_blend_shares_its_charge(self):
        cell = load("LG M50", "teardowns")  # graphite and silicon
        formulation = electrodes(cell)[1].formulation
        weights = [x / 100 for x in formulation.active_materials.values()]
        full = formulation._specific_capacity_curve[:, 0].max()
        previous = [0.0, 0.0]
        for charge in np.linspace(0.05, 1, 20) * full:
            share = list(_charge_per_material(formulation, charge).values())
            self.assertAlmostEqual(np.dot(share, weights) / charge, 1, places=3)
            self.assertTrue(all(now >= before for now, before in zip(share, previous)))
            previous = share

    def test_a_stack_grows_to_the_wall_and_is_compressed(self):
        cell = load("NMC811 Stacked Prismatic Cell")
        n, room = cell.n_electrode_assembly, cell.encapsulation.internal_length
        early = cell.at_state_of_charge(30)
        report = early.swelling_report
        self.assertAlmostEqual(report["gap"], room - n * size(early))
        self.assertEqual((report["pressure"], report["can_pressure"]), (0, 0))

        full = cell.at_state_of_charge(100)
        report = full.swelling_report
        self.assertAlmostEqual(n * size(full), room, places=6)
        self.assertAlmostEqual(report["gap"], 0, places=6)
        self.assertGreater(report["can_pressure"], 0.1)
        self.assertLess(report["pore_volume_change"], 0)
        self.assertTrue(report["fits"])
        self.assertEqual(full.volume, cell.volume)

        for electrode in electrodes(cell):  # ten times stiffer: ten times the pressure
            electrode.coating_stiffness *= 10
        cell.reference_electrode_assembly.layup.separator.stiffness *= 10
        stiff = cell.at_state_of_charge(100).swelling_report
        self.assertAlmostEqual(stiff["can_pressure"] / report["can_pressure"], 10, delta=0.05)

    def test_a_flex_frame_bulges_once_the_stack_outgrows_it(self):
        from test_cells import TestFlexFrameCell

        case = TestFlexFrameCell("test_basics")
        case.setUp()
        cell = case.cell  # lithium metal, in a frame with room for a little plating
        lithium = next(iter(electrodes(cell)[1].formulation.active_materials))
        lithium.expansion_coefficient, lithium.made_charged = 100, True
        next(iter(electrodes(cell)[0].formulation.active_materials)).expansion_coefficient = 2
        frame = cell.encapsulation.thickness
        self.assertLess(cell.thickness, frame)
        early, full = cell.at_state_of_charge(10), cell.at_state_of_charge(100)
        self.assertGreater(early.thickness, cell.thickness)
        self.assertEqual(early.volumetric_energy, cell.volumetric_energy)
        self.assertGreater(full.thickness, frame)
        self.assertAlmostEqual(full.volume / cell.volume, full.thickness / frame)
        self.assertIsNone(full.swelling_report["gap"])

    def test_an_assembly_that_cannot_fit(self):
        for name in ("NMC811 Stacked Prismatic Cell", "LFP Flat Wound Prismatic Cell", "LFP Cylindrical Tabless Cell"):
            with self.subTest(cell=name):
                cell = load(name)
                next(iter(electrodes(cell)[1].formulation.active_materials)).expansion_coefficient = 400
                report = cell.at_state_of_charge(100).swelling_report
                self.assertFalse(report["fits"])
                self.assertEqual(report["pressure"], MAX_PRESSURE * 1e-6)

    def test_a_flat_roll_closes_its_slot_first(self):
        cell = load("LFP Flat Wound Prismatic Cell")
        next(iter(electrodes(cell)[1].formulation.active_materials)).expansion_coefficient = 60
        room = cell.encapsulation.internal_length / cell.n_electrode_assembly
        slots, pressures = [], []
        for soc in (0, 40, 60, 100):
            charged = cell.at_state_of_charge(soc)
            roll = charged.reference_electrode_assembly
            self.assertLessEqual(roll.thickness, room + 1e-5)
            slots.append(roll._pressed_height)
            pressures.append(charged.swelling_report["pressure"])
        self.assertEqual(slots[0], 8e-4)
        self.assertGreater(slots[1], slots[2])
        self.assertLess(slots[3], 1e-5)
        self.assertEqual(pressures[:3], [0, 0, 0])
        self.assertGreater(pressures[3], 1)

    def test_a_round_roll_is_held_by_its_foils(self):
        """It moves smoothly, less than it would unrestrained, and stops at the can."""
        cell = load("LG M50", "teardowns")
        for material in electrodes(cell)[1].formulation.active_materials:
            material.expansion_coefficient *= 1.5  # so that it meets its can
        built = cell.reference_electrode_assembly
        can = cell.encapsulation.canister.inner_radius
        states = [cell.at_state_of_charge(soc) for soc in range(0, 101, 10)]
        radii = np.array([size(state) for state in states])
        self.assertTrue((np.diff(radii) >= 0).all())
        self.assertAlmostEqual(radii[-1], can)
        self.assertLess(np.abs(np.diff(radii, 2)).max(), 0.02)
        reports = [state.swelling_report for state in states]
        pressures = [report["pressure"] for report in reports]
        self.assertTrue((np.diff(pressures) > 0).all())
        self.assertEqual(reports[1]["can_pressure"], 0)
        self.assertGreater(reports[-1]["can_pressure"], 1)
        self.assertGreater(pressures[-1], reports[-1]["can_pressure"])
        core = states[-1].reference_electrode_assembly.mandrel.radius
        self.assertLess(core, built.mandrel.radius)

        # without the foils' hoop stiffness the layers would push straight out
        for electrode in electrodes(cell):
            electrode.current_collector.material.stiffness = 1e-3
        self.assertGreater(size(cell.at_state_of_charge(20)) - radii[0], 1.2 * (radii[2] - radii[0]))

    def test_a_loose_roll_keeps_its_size(self):
        cell = load("LFP Cylindrical Tabless Cell")
        next(iter(electrodes(cell)[1].formulation.active_materials)).expansion_coefficient = 0
        charged = cell.at_state_of_charge(100)
        self.assertEqual(size(charged), size(cell))
        report = charged.swelling_report
        cathode, now = electrodes(cell)[0], electrodes(charged)[0]
        lost = 2 * (cathode.coating_thickness - now.coating_thickness)
        self.assertAlmostEqual(report["turn_gap"], lost, places=6)
        self.assertEqual(report["pressure"], 0)
        self.assertNotIn("turn_gap", charged.reference_electrode_assembly._extruded_spirals)

    def test_an_oversized_roll_does_not_jump(self):
        """A roll already larger than its can is held at its own size."""
        cell = load("LFP Cylindrical Tabless Cell")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cell.encapsulation.canister.inner_radius = size(cell) - 0.1
            cell.encapsulation.canister.propagate_changes()
        charged = cell.at_state_of_charge(100)
        self.assertAlmostEqual(size(charged), size(cell))
        self.assertGreater(charged.swelling_report["can_pressure"], 0)
        self.assertEqual(charged.swelling_report["gap"], 0)


class TestMechanics(unittest.TestCase):

    def test_layers_close_their_pores(self):
        cell = load("NMC811 Stacked Pouch Cell")
        layers = _Layers(cell.reference_electrode_assembly.layup)
        self.assertEqual(layers.give(0)[0], 0)
        low = 1e3  # Pa: the slope at the start is each layer's stiffness
        expected = (layers.repeats * layers.thickness / layers.stiffness).sum() * low
        self.assertAlmostEqual(layers.give(low)[0] / expected, 1, places=3)
        self.assertAlmostEqual(layers.compliance(0)[0] * low / expected, 1)
        pores = (layers.repeats * layers.thickness * layers.porosity).sum()
        self.assertAlmostEqual(layers.give(1e12)[0], pores)
        self.assertAlmostEqual(layers.give(layers.pressure(pores / 3))[0], pores / 3, places=12)

    def test_the_balance_against_its_closed_form(self):
        """For a small swelling the layers give in proportion to the pressure, and the
        free roll has a closed form: u = A r^k + B r^-k - swelling r / (k² - 1)."""
        inner, outer, swelling, hoop, stiffness = 2e-3, 9e-3, 1e-4, 6.5e9, 150e6
        k = np.sqrt(hoop / stiffness)
        c = swelling * k**2 / (k**2 - 1)
        a, b = np.linalg.solve(
            [[k * r ** (k - 1), -k * r ** (-k - 1)] for r in (inner, outer)], [c, c]
        )
        exact = [a * r**k + b * r**-k - swelling * r / (k**2 - 1) for r in (inner, outer)]
        linear = lambda p: (p / stiffness, np.full_like(p, 1 / stiffness))
        inward, outward, highest, on_can = _balance_roll(inner, outer, np.inf, swelling, hoop, linear)
        np.testing.assert_allclose((inward, outward), exact, rtol=2e-3)
        self.assertEqual(on_can, 0)
        # against a can half as far away
        inward, held, _, on_can = _balance_roll(inner, outer, outward / 2, swelling, hoop, linear)
        self.assertAlmostEqual(held, outward / 2, places=15)
        self.assertGreater(on_can, 0)

    def test_winding_at_held_turns(self):
        """A strip held where it was wound winds to the same roll, at any resolution."""
        roll = load("LG M50", "teardowns").reference_electrode_assembly
        roll._ensure_winding()
        built = roll._winding
        held = (built.template.turns(len(built.s)), built.s)
        same = wind(built.profile, built.template, roll._tape_spec(), held)
        np.testing.assert_allclose(same.s, built.s, rtol=0, atol=1e-12)
        np.testing.assert_allclose(same.a, built.a, rtol=0, atol=1e-12)
        fine = wind(built.profile, roll._winding_template(dtheta=2 * np.pi / 360), roll._tape_spec(), held)
        self.assertGreater(len(fine.s), 3 * len(built.s))
        for winding in (same, fine):
            radius, _ = roll.get_radius_of_points(winding.envelope())
            self.assertAlmostEqual(radius * 1e3, roll.radius, places=2)

    def test_stiffness_settings(self):
        """Defaults until set, and saved only then."""
        cell = load("NMC811 Stacked Pouch Cell")
        layup = cell.reference_electrode_assembly.layup
        for part, name, attribute in (
            (layup.cathode, "coating_stiffness", "_coating_stiffness"),
            (layup.separator, "stiffness", "_stiffness"),
            (layup.cathode.current_collector.material, "stiffness", "_stiffness"),
        ):
            self.assertGreater(getattr(part, name), 0)
            self.assertNotIn(attribute, vars(part))
            setattr(part, name, 42)
            self.assertAlmostEqual(getattr(type(part).deserialize(part.serialize()), name), 42)
            with self.assertRaises(ValueError):
                setattr(part, name, 0)
        copper = layup.anode.current_collector.material
        self.assertEqual((ocd.CurrentCollectorMaterial.from_database("Aluminum").stiffness, copper.stiffness), (70, 110))

    def test_faraday_constant(self):
        self.assertAlmostEqual(FARADAY / 3.6 / 6.94, 3861.8, places=0)  # mAh/g of lithium


if __name__ == "__main__":
    unittest.main()
