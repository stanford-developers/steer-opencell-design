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
from steer_opencell_design.Constructions.ElectrodeAssemblies.JellyRolls import FlatWoundJellyRoll
from steer_opencell_design.Constructions.ElectrodeAssemblies.Winding import wind

# Rounded values for the tests; the reference data carries the cited ones
EXPANSION = {"NMC811": 2.0, "LFP": -6.8, "Synthetic Graphite": 13.0, "Si (Vendor A)": 280.0,
             "NFM111 (Vendor B)": -1.0, "Hard Carbon (Vendor D)": 5.0}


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


def sulfur_foil(foil, base=("NMC811 Stacked Pouch Cell",)):
    """A stored cell edited into a sulfur cathode on ``foil`` µm of lithium (0: none)."""
    cell = load(*base)
    layup = cell.reference_electrode_assembly.layup
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # no lithium until the foil is in
        layup.cathode.formulation.active_material_1 = sulfur()
        layup.cathode.formulation.propagate_changes()
        if foil:
            anode = layup.anode
            anode.formulation = ocd.AnodeFormulation(active_materials={lithium_foil(): 100})
            anode.porosity, anode.mass_loading = 0, foil * 0.0534
            if anode.insulation_material is not None:
                anode.insulation_thickness = 0
            anode.propagate_changes()
        else:
            collector = deepcopy(layup.anode.current_collector)
            layup.anode = ocd.Anode(formulation=None, current_collector=collector)
            layup.propagate_changes()
        cell.minimum_operating_voltage = cell.minimum_operating_voltage_range[0]
    return cell


def anode_free(name, table="cell_references", interlayer=None):
    """A stored roll without its anode's coating, or with ``interlayer`` in its place."""
    cell = load(name, table)
    anode = electrodes(cell)[1]
    anode.formulation = None
    anode.interlayer = interlayer
    anode.propagate_changes()
    return cell


def drawn_radius(cell):
    roll = cell.reference_electrode_assembly
    return roll.get_radius_of_points(roll._winding.envelope())[0] * 1e3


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
        # its voltage is its electrodes', also at the steep start of the charge, where the
        # cell's own curve has too few points
        early = cell.at_state_of_charge(1).swelling_report

        def read(curve):
            branch = curve[curve[:, 2] == 1]
            branch = branch[branch[:, 0].argsort()]
            return np.interp(early["capacity"] * 3600, branch[:, 0], branch[:, 1])

        electrodes_apart = read(cell._cathode_capacity_curve) - read(cell._anode_capacity_curve)
        self.assertAlmostEqual(early["voltage"], electrodes_apart, places=6)
        self.assertGreater(abs(read(cell._capacity_curve) - electrodes_apart), 0.01)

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
        self.assertIs(charged._electrode_assemblies[0]._parent, charged)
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
        """4.85 µm of lithium per mAh/cm², 8.86 µm of sodium, on the foil."""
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

    def test_metal_grows_under_an_interlayer(self):
        """Between it and the foil, as it does under a silver-carbon coating."""
        cell = load("NMC811 Anode-Free Sulfide Pouch Cell")
        built = electrodes(cell)[1]
        charged = cell.at_state_of_charge(100)
        anode, plated = electrodes(charged)[1], charged.swelling_report["plated_thickness"]
        self.assertGreater(plated, 20)
        for name in ("thickness", "porosity", "color"):
            self.assertEqual(getattr(anode.interlayer, name), getattr(built.interlayer, name))
        self.assertAlmostEqual((anode._thickness - built._thickness) * 1e6, 2 * plated)
        self.assertEqual(charged.mass, cell.mass)  # the lithium came from the cathode

        figure = anode.plot_cross_section(set_z_zero=True)
        spans = [(trace.name, min(trace.y), max(trace.y)) for trace in figure.data]
        foil = anode.current_collector.thickness / 2
        coating = anode.interlayer.thickness
        for name, low, high in (
            ("Plated Lithium", foil, foil + plated),
            ("Plated Lithium", -foil - plated, -foil),
            ("A Side Coated Area", foil + plated, foil + plated + coating),
            ("B Side Coated Area", -foil - plated - coating, -foil - plated),
        ):
            near = [np.allclose((low, high), span[1:]) for span in spans if span[0] == name]
            self.assertIn(True, near, name)
        listed = [trace.name for trace in figure.data if trace.showlegend is not False]
        self.assertEqual(listed.count("Plated Lithium"), 1)
        side = charged.reference_electrode_assembly.plot_side_view()
        self.assertIn("Plated Lithium", [trace.name for trace in side.data])

    def test_plated_metal_is_seen_from_every_side(self):
        """On a bare foil it is all there is to see of the anode's face. The anode at an end
        of a stack has it on one face alone."""
        shows = lambda figure: any(
            (trace.name or "").startswith("Plated Lithium") for trace in figure.data
        )
        charged = load("NMC811 Anode-Free LLZO Pouch Cell").at_state_of_charge(100)
        stack = charged.reference_electrode_assembly
        for what in (stack.layup.anode, stack.layup, stack, charged):
            self.assertTrue(shows(what.plot_top_down_view()), type(what).__name__)
        for end, bare in ((stack._anodes[0], "b"), (stack._anodes[-1], "a")):
            for plot in (end.plot_cross_section, end.plot_right_left_view):
                self.assertTrue(shows(plot()))
            for side in "ab":
                self.assertEqual(shows(getattr(end, f"plot_{side}_side_view")()), side != bare)
        for bound in stack.layup.anode.thickness_range:  # there is no coating to change
            self.assertAlmostEqual(bound, stack.layup.anode.thickness)

        roll = anode_free("LFP Cylindrical Tabless Cell").at_state_of_charge(100)
        roll = roll.reference_electrode_assembly
        for plot in (roll.plot_spiral, roll.plot_top_down_view, roll.plot_side_view):
            listed = [t.name for t in plot().data if t.showlegend is not False]
            self.assertEqual(listed.count("Plated Lithium"), 1, plot.__name__)

    def test_a_cell_built_charged(self):
        """Discharging sulfur on a foil uses up the foil and swells the sulfur."""
        cell = sulfur_foil(30)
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
        cell = sulfur_foil(30)
        capacity = cell.reversible_capacity
        cell.maximum_operating_voltage = 3.0
        self.assertLess(cell.reversible_capacity, capacity)
        self.assertAlmostEqual(cell.swelling_report["capacity"], capacity, places=3)
        self.assertEqual(size(cell.at_state_of_charge(100)), size(cell))
        self.assertLess(electrodes(cell.at_state_of_charge(0))[1].coating_thickness, 0.01)

    def test_a_higher_minimum_voltage_leaves_some_of_the_foil(self):
        """0 % is where the first discharge stops, not where the foil is used up."""
        cell = sulfur_foil(60)
        whole = electrodes(cell.at_state_of_charge(0))[1].coating_thickness
        cell.minimum_operating_voltage = 2.2
        empty = cell.at_state_of_charge(0)
        self.assertAlmostEqual(empty.swelling_report["voltage"], 2.2, places=2)
        self.assertGreater(electrodes(empty)[1].coating_thickness, whole + 0.5)

    def test_volume_percent_recipes_swell_the_same(self):
        by_mass, by_volume = load("NMC811 Stacked Pouch Cell"), load("NMC811 Stacked Pouch Cell")
        for electrode in electrodes(by_volume):
            electrode.formulation.basis = "volume"
        self.assertAlmostEqual(
            size(by_volume.at_state_of_charge(100)), size(by_mass.at_state_of_charge(100)), places=9
        )

    def test_dense_layers_have_no_pores_to_lose(self):
        cell = load("NMC811 Anode-Free LLZO Pouch Cell")
        cathode = electrodes(cell)[0]
        cathode.porosity = 0
        cathode.propagate_changes()
        self.assertEqual(cell.at_state_of_charge(100).swelling_report["pore_volume_change"], 0)

    def test_a_part_charged_blend(self):
        """Sulfur and Li₂S on a foil: each starts from the charge it was made with, and
        together they take all of the charge moved."""
        cell = sulfur_foil(30)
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

        # on graphite nothing brings the sulfur its lithium: there is no first discharge
        layup = cell.reference_electrode_assembly.layup
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            layup.anode = deepcopy(electrodes(load("NMC811 Stacked Pouch Cell"))[1])
            layup.propagate_changes()
            stays = cell.at_state_of_charge(0)
        self.assertEqual(cell.built_state_of_charge, 100)
        self.assertEqual(stays.swelling_report["capacity"], cell.swelling_report["capacity"])
        self.assertAlmostEqual(size(stays), size(cell))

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


class TestInterfaces(unittest.TestCase):
    """A coating changes, and metal plates, only where it faces the other electrode."""

    def test_a_stack_ends_in_faces_that_stay_as_built(self):
        for name in (
            "NMC811 Anode-Free Sulfide Pouch Cell",  # a punched stack, its anodes coated
            "NMC811 Anode-Free LLZO Pouch Cell",  # and bare
            "NMC811 Stacked Pouch Cell",  # a Z-fold
            "LFP Stacked Prismatic Cell",  # and one in a can
        ):
            with self.subTest(cell=name):
                cell = load(name)
                built = cell.reference_electrode_assembly
                stack = cell.at_state_of_charge(100).reference_electrode_assembly
                was, now = built._layup._anode, stack._layup._anode
                self.assertGreater(sum(now._side_layers("a")), was._coating_thickness + 1e-6)
                bottom, *inner, top = stack._anodes
                for end, outside, inside in ((bottom, "b", "a"), (top, "a", "b")):
                    self.assertEqual(end._side_layers(outside), (0.0, was._coating_thickness))
                    self.assertEqual(end._side_layers(inside), now._side_layers(inside))
                    self.assertAlmostEqual(end._pore_volume, was._pore_volume)
                for anode in inner:
                    self.assertEqual(anode._side_layers("a"), anode._side_layers("b"))
                # so it grows by as many faces of each electrode as there are interfaces
                thicker = sum(
                    getattr(stack._layup, e)._thickness - getattr(built._layup, e)._thickness
                    for e in ("_cathode", "_anode")
                )
                grown = stack._thickness - built._thickness
                self.assertAlmostEqual(grown, len(built._cathodes) * thicker, places=12)
                # and each layer still lies on the one below
                face = None
                for layer in stack._stack:
                    low = high = layer._thickness / 2
                    if isinstance(layer, (ocd.Anode, ocd.Cathode)):
                        foil = layer._current_collector._thickness / 2
                        low, high = (foil + sum(layer._side_layers(side)) for side in "ba")
                    if face is not None:
                        self.assertAlmostEqual(layer._datum[2] - low, face, places=9)
                    face = layer._datum[2] + high

    def test_a_roll_swells_only_where_its_electrodes_face(self):
        """The ends of the strip, and what lies outside the last turn, stay as built."""
        cell = load("LG M50", "teardowns")
        built = cell.reference_electrode_assembly
        roll = cell.at_state_of_charge(100).reference_electrode_assembly
        profile = roll._layup.get_stack_profile()
        thickness = dict(zip(profile.names, profile.layer_thickness))
        length = lambda layer: sum(end - start for start, end in profile.segments.get(layer, ()))
        cathode = built._layup._cathode._current_collector
        across = cathode._a_side_coated_coordinates[:, 1]
        width = np.nanmax(across) - np.nanmin(across)
        facing = sum(length(f"cathode_{side}_side_coating") for side in "ab")
        self.assertAlmostEqual(facing * width / built._interfacial_area, 1, places=6)
        for side in "ab":
            coating = f"anode_{side}_side_coating"
            idle = length(f"{coating}_idle") / (length(coating) + length(f"{coating}_idle"))
            self.assertTrue(0.03 < idle < 0.08, idle)
            # squeezed as the rest of the roll is, with the solids it had
            anode, (thick, porosity) = built._layup._anode, roll._layup._anode._idle_coating
            self.assertEqual(thickness[f"{coating}_idle"], thick)
            self.assertAlmostEqual(thick * (1 - porosity), anode._coating_thickness * (1 - anode._porosity))
            self.assertLess(thick, anode._coating_thickness)
            self.assertGreater(thickness[coating], anode._coating_thickness)
        # one coating still, from its start to its end, for whoever looks at the roll
        spirals = [r._component_spirals["anode_a_side_coating"] for r in (built, roll)]
        for column in (0, -1):
            np.testing.assert_allclose(spirals[1][column, :2], spirals[0][column, :2], atol=1e-6)

    def test_metal_plates_in_a_roll_as_in_a_stack(self):
        """Under the coating, and nowhere without a cathode opposite."""
        coating = electrodes(load("NMC811 Anode-Free Sulfide Pouch Cell"))[1].interlayer
        cell = anode_free("LFP Cylindrical Tabless Cell", interlayer=coating)
        roll = cell.at_state_of_charge(100).reference_electrode_assembly
        profile = roll._layup.get_stack_profile()
        layers = [n for n in profile.names if n.startswith("anode") and not n.endswith("_idle")]
        self.assertEqual(layers, [
            "anode_b_side_coating", "anode_b_side_plated", "anode_current_collector",
            "anode_a_side_plated", "anode_a_side_coating",
        ])
        for side in "ab":
            coated, plated = (profile.segments[f"anode_{side}_side_{k}"] for k in ("coating", "plated"))
            np.testing.assert_allclose(plated, coated)
            self.assertGreater(len(profile.segments[f"anode_{side}_side_coating_idle"]), 0)
        listed = [trace.name for trace in roll.plot_spiral().data if trace.showlegend is not False]
        self.assertEqual(listed.count("Plated Lithium"), 1)

    def test_which_side_of_the_strip_faces_what(self):
        """A flat roll's cathode starts before the anode has made a turn, so its b side, the
        one toward the core, faces nothing there. Its a side always has the anode over it."""
        cell = load("LFP Flat Wound Prismatic Cell")
        roll = cell.at_state_of_charge(100).reference_electrode_assembly
        segments = roll._layup.get_stack_profile().segments
        length = lambda layer: sum(end - start for start, end in segments.get(layer, ()))
        for part, share in (("cathode_a", 0), ("cathode_b", 0.032), ("anode_a", 0.059), ("anode_b", 0.015)):
            facing, idle = (length(f"{part}_side_coating{k}") for k in ("", "_idle"))
            self.assertAlmostEqual(idle / (facing + idle), share, places=2, msg=part)
        # at its start, by the core
        start, end = segments["cathode_b_side_coating_idle"][0]
        self.assertAlmostEqual(start, segments["cathode_a_side_coating"][0][0], places=3)

    def test_a_roll_can_lie_anywhere(self):
        """Where its strip faces what does not depend on where the roll is."""
        cell, moved = load("LG M50", "teardowns"), load("LG M50", "teardowns")
        moved.reference_electrode_assembly._ensure_winding()  # wound, then moved
        moved.reference_electrode_assembly.layup.datum = (2000, 0, 0)
        reports = [c.at_state_of_charge(100).swelling_report for c in (cell, moved)]
        self.assertAlmostEqual(reports[0]["pressure"], reports[1]["pressure"], places=6)


class TestContainers(unittest.TestCase):
    """How each kind of assembly takes up the change in its container."""

    def test_a_blend_shares_its_charge(self):
        """All of it from the first ampere-hour on, and none back: for a plateau (LFP), a
        partner that starts later (LMO after LMFP), and curves that fall as they charge."""
        materials = lambda cls, *names: {cls.from_database(name): 50 for name in names}
        for formulation in (
            ocd.CathodeFormulation(active_materials=materials(ocd.CathodeMaterial, "NMC811", "LFP")),
            ocd.CathodeFormulation(active_materials=materials(ocd.CathodeMaterial, "LMFP", "LMO")),
            ocd.AnodeFormulation(active_materials=materials(ocd.AnodeMaterial, "Lead", "Hard Carbon (Vendor A)")),
            electrodes(load("LG M50", "teardowns"))[1].formulation,  # graphite and silicon
        ):
            names = [m.name for m in formulation.active_materials]
            weights = [x / 100 for x in formulation.active_materials.values()]
            full = formulation._specific_capacity_curve[:, 0].max()
            previous = [0.0, 0.0]
            for part in (1e-6, 1e-3, *np.linspace(0.01, 1, 40)):
                with self.subTest(blend=names, charged=part):
                    share = list(_charge_per_material(formulation, part * full).values())
                    self.assertAlmostEqual(np.dot(share, weights) / (part * full), 1, places=9)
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

    def test_a_flat_roll_as_wide_as_its_can(self):
        """Closing its slot would only make it wider: it stays as thick as it was, at the
        least pressure that fits it."""
        cell = load("LG M50", "teardowns")
        round_roll = cell.reference_electrode_assembly
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            cell.reference_electrode_assembly = FlatWoundJellyRoll.from_round_jelly_roll(round_roll)
        roll = cell.reference_electrode_assembly
        previous = 0
        for soc in (25, 50, 100):
            charged = cell.at_state_of_charge(soc)
            now = charged.reference_electrode_assembly
            self.assertAlmostEqual(now.thickness, roll.thickness, delta=0.005)
            self.assertAlmostEqual(now.width, roll.width, delta=0.005)
            self.assertGreater(charged.swelling_report["pressure"], previous)
            previous = charged.swelling_report["pressure"]
        self.assertLess(previous, 8)

        # a can as thick as the roll and a little wider: the end of the strip passes the
        # bend as the slot moves, and the roll still fills the can both ways
        tight = load("LFP Cylindrical Tabless Cell")
        next(iter(electrodes(tight)[1].formulation.active_materials)).expansion_coefficient = 26
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tight.reference_electrode_assembly = FlatWoundJellyRoll.from_round_jelly_roll(
                tight.reference_electrode_assembly
            )
        tight.encapsulation.internal_width += 0.3
        pressures = []
        for soc in (30, 50, 100):
            charged = tight.at_state_of_charge(soc)
            now, can = charged.reference_electrode_assembly, tight.encapsulation
            self.assertAlmostEqual(now.thickness, can.internal_length, places=3)
            self.assertLess(now.width, can.internal_width + 1e-4)
            self.assertGreater(now.width, can.internal_width - 0.05)
            pressures.append(charged.swelling_report["pressure"])
        np.testing.assert_allclose(pressures, (0.038, 0.630, 2.114), atol=0.005)

        # with room for a higher slot, no pressure at all: that makes it less wide
        cell.encapsulation.internal_length += 2
        free = cell.at_state_of_charge(100)
        self.assertEqual(free.swelling_report["pressure"], 0)
        self.assertGreater(free.reference_electrode_assembly._pressed_height, 8e-4)
        self.assertLess(free.reference_electrode_assembly.width, roll.width + 1e-4)
        self.assertGreater(free.reference_electrode_assembly.width, roll.width - 0.05)  # no further

    def test_a_round_roll_in_numbers(self):
        """The LG M50 with the test's coefficients and the default stiffnesses. An
        independent shooting solver gives the same balance to 0.2 %."""
        cell = load("LG M50", "teardowns")
        charged = cell.at_state_of_charge(100)
        core = lambda c: c.reference_electrode_assembly.mandrel.radius
        report = charged.swelling_report
        self.assertAlmostEqual((size(charged) - size(cell)) * 1e3, 68.0, delta=0.3)  # µm
        self.assertAlmostEqual((core(charged) - core(cell)) * 1e3, -14.5, delta=0.1)
        self.assertAlmostEqual(report["pressure"], 6.59, delta=0.05)
        self.assertAlmostEqual(report["pore_volume_change"], -22.5, delta=0.2)
        # as drawn, to within what the strip's end and its tabs move
        self.assertAlmostEqual(drawn_radius(charged), size(charged), delta=0.01)

    def test_a_round_roll_with_room_always_fits(self):
        """Its own foils can squeeze it hard; that is not a question of room."""
        cell = load("LG M50", "teardowns")
        for material in electrodes(cell)[1].formulation.active_materials:
            material.expansion_coefficient = min(material.expansion_coefficient * 12, 1000)
        self.assertFalse(cell.at_state_of_charge(100).swelling_report["fits"])
        cell.encapsulation.diameter += 10
        report = cell.at_state_of_charge(100).swelling_report
        self.assertEqual((report["pressure"], report["can_pressure"]), (100, 0))
        self.assertGreater(report["gap"], 1)
        self.assertTrue(report["fits"])
        for electrode in electrodes(cell):
            for material in electrode.formulation.active_materials:
                material.expansion_coefficient = 1000
        self.assertGreater(cell.at_state_of_charge(100).reference_electrode_assembly.mandrel.radius, 0)

    def test_a_copy_can_be_looked_at_from_every_side(self):
        """The ranges of its dimensions too: they wind strips of other lengths."""
        for name, attributes in (
            ("LFP Cylindrical Tabless Cell", ("diameter_range",)),
            ("LFP Flat Wound Prismatic Cell", ("length_range", "width_range")),
        ):
            cell = load(name)
            charged = cell.at_state_of_charge(50)
            for attribute in attributes:
                with self.subTest(cell=name, range=attribute):
                    np.testing.assert_allclose(getattr(charged, attribute), getattr(cell, attribute), rtol=0.02)
        # a laminate whose coatings are split where they face nothing
        lines = charged.reference_electrode_assembly.layup.calculate_flattened_center_lines()
        self.assertIn("anode_a_side_coating_idle", lines)
        # a sulfur cathode still without its foil plates nothing, and can be drawn
        bare = sulfur_foil(0, ("LFP Cylindrical Tabless Cell",)).at_state_of_charge(20)
        self.assertEqual(bare.swelling_report["plated_thickness"], 0)
        self.assertTrue(bare.reference_electrode_assembly.plot_spiral().data)

    def test_a_copy_keeps_its_winding(self):
        """Every point stays at the angle it was wound to, also where rebuilding the strip
        rounds its length; a strip of another length is wound afresh."""
        cell = load("LFP Flat Wound Prismatic Cell")
        roll = cell.at_state_of_charge(60).reference_electrode_assembly
        turns, places, length = roll._held_turns
        for off, kept in ((0, True), (4e-16, True), (1e-6, False)):
            roll._held_turns = (turns, places, length + off)
            roll._calculate_roll(_objective_mode=True)
            now = roll._winding.s
            same = len(now) == len(places) and np.allclose(now, places, rtol=0, atol=1e-9)
            self.assertEqual(same, kept, off)

    def test_a_loose_roll_is_drawn_as_large_as_it_was(self):
        """Its anode has turns of its own, which lose more than the others."""
        cell = sulfur_foil(60, ("TESLA 4680", "teardowns"))
        charged = cell.at_state_of_charge(0)
        self.assertEqual(size(charged), size(cell))
        self.assertGreater(charged.swelling_report["turn_gap"], 10)
        self.assertAlmostEqual(drawn_radius(charged), drawn_radius(cell), delta=0.002)

        # with a bare foil, whose gaps lie on the metal: the cathode shrinks by more than it
        cell = anode_free("LFP Cylindrical Tabless Cell")
        (lfp,) = electrodes(cell)[0].formulation.active_materials
        lfp.expansion_coefficient = -50
        charged = cell.at_state_of_charge(100)
        self.assertGreater(charged.swelling_report["turn_gap"], 10)
        self.assertAlmostEqual(drawn_radius(charged), drawn_radius(cell), delta=0.002)

    def test_a_round_roll_is_held_by_its_foils(self):
        """It moves smoothly, less than it would unrestrained, and stops at the can."""
        cell = load("LG M50", "teardowns")
        for material in electrodes(cell)[1].formulation.active_materials:
            material.expansion_coefficient *= 3  # so that it meets its can
        built = cell.reference_electrode_assembly
        can = cell.encapsulation.canister.inner_radius
        states = [cell.at_state_of_charge(soc) for soc in range(0, 101, 10)]
        radii = np.array([size(state) for state in states])
        self.assertTrue((np.diff(radii) >= 0).all())
        self.assertAlmostEqual(radii[-1], can)
        free = radii[radii < can - 1e-6]
        self.assertGreater(len(free), 4)
        self.assertLess(np.abs(np.diff(free, 2)).max(), 0.01)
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
        # a little less than a turn lost: the turns with only an anode lost nothing here
        self.assertAlmostEqual(report["turn_gap"] / lost, 0.98, delta=0.02)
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
        # nor does a stack
        cell = load("Vendor F NFM", "teardowns")
        charged = cell.at_state_of_charge(100)
        room = cell.encapsulation.internal_length / cell.n_electrode_assembly
        self.assertGreater(size(cell), room)
        self.assertAlmostEqual(size(charged), size(cell), places=6)
        next(iter(electrodes(cell)[1].formulation.active_materials)).expansion_coefficient = 0
        charged = cell.at_state_of_charge(100)
        self.assertLess(size(charged), size(cell) - 0.01)
        self.assertEqual(charged.swelling_report["pressure"], 0)


class TestMechanics(unittest.TestCase):

    def test_layers_close_their_pores(self):
        layup = load("LG M50", "teardowns").reference_electrode_assembly.layup
        layup.top_separator.thickness *= 2
        bottom, top = _Layers(layup).thickness[2:4]
        self.assertAlmostEqual(top, 2 * bottom)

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

    def test_squeezed_layers_keep_what_is_in_them(self):
        """Pores close; solids, and so masses, stay."""
        for name in ("NMC811 Anode-Free Sulfide Pouch Cell", "NMC811 Stacked Pouch Cell"):
            layup = load(name).reference_electrode_assembly.layup
            anode = layup.anode
            if anode.interlayer is not None:
                anode.interlayer.porosity = 40
                anode.propagate_changes()
            anode._idle_coating = (anode._coating_thickness, anode._porosity)

            def idle():  # the pores and the solids of a face that no cathode faces
                thickness, porosity = anode._idle_coating
                return thickness * porosity, thickness * (1 - porosity)

            hollow_was, solid_was = idle()
            layers = _Layers(layup)
            parts = [layup.cathode, layup._bottom_separator, layup._top_separator]
            parts += [anode.interlayer if anode.interlayer is not None else anode]
            depth = lambda p: getattr(p, "_coating_thickness", None) or p._thickness
            hollow = lambda p: p._porosity if hasattr(p, "_porosity") else p._material._porosity
            before = [(p._mass, depth(p) * (1 - hollow(p)), depth(p), hollow(p)) for p in parts]
            layers.compress(20e6)
            for part, (mass, solids, deep, pores) in zip(parts, before):
                with self.subTest(cell=name, part=type(part).__name__):
                    self.assertAlmostEqual(part._mass / mass, 1, places=9)
                    self.assertAlmostEqual(depth(part) * (1 - hollow(part)) / solids, 1, places=9)
                    if pores > 0.01:
                        self.assertLess(depth(part), deep)
                        self.assertLess(hollow(part), pores)
            self.assertAlmostEqual(idle()[1] / solid_was, 1, places=9)
            self.assertLess(idle()[0], hollow_was)
            # a stack's separators are copies of this one
            self.assertEqual(layup.separator._thickness, layup._bottom_separator._thickness)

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
        gap = outward / 2
        inward, held, _, on_can = _balance_roll(inner, outer, gap, swelling, hoop, linear)
        self.assertAlmostEqual(held, gap, places=15)
        a, b = np.linalg.solve(
            [[k * inner ** (k - 1), -k * inner ** (-k - 1)], [outer**k, outer**-k]],
            [c, gap + swelling * outer / (k**2 - 1)],
        )
        slope = a * k * outer ** (k - 1) - b * k * outer ** (-k - 1) - swelling / (k**2 - 1)
        self.assertAlmostEqual(on_can / (stiffness * (swelling - slope)), 1, places=2)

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
        layup = load("NMC811 Anode-Free Sulfide Pouch Cell").reference_electrode_assembly.layup
        plain = load("NMC811 Stacked Pouch Cell").reference_electrode_assembly.layup
        coatings = [electrode.coating_stiffness for electrode in (plain.cathode, plain.anode)]
        separators = [part.separator.stiffness for part in (plain, layup)]
        foils = [e.current_collector.material.stiffness for e in (plain.cathode, plain.anode)]
        np.testing.assert_allclose([*coatings, *separators, *foils], [120, 70, 80, 20e3, 70, 110])

    def test_faraday_constant(self):
        self.assertAlmostEqual(FARADAY / 3.6 / 6.94, 3861.8, places=0)  # mAh/g of lithium


if __name__ == "__main__":
    unittest.main()
