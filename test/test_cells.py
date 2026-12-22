# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

import unittest
import warnings
from copy import deepcopy
from unittest.mock import patch
import numpy as np
import pandas as pd
import steer_opencell_design as ocd
from steer_core.Mixins.Serializer import SerializerMixin
from steer_core.Constants.Units import UM_TO_CM, G_TO_mG, M_TO_MM


def _build_tesla_like_nmc_cell():
    """Build a compact Tesla-4680-like NMC cylindrical cell for regression tests."""
    current_collector_material = ocd.CurrentCollectorMaterial.from_database("Aluminum")
    conductive_additive = ocd.ConductiveAdditive.from_database("Super P")
    binder = ocd.Binder.from_database("PVDF")
    insulation_material = ocd.InsulationMaterial.from_database("Aluminium Oxide, 95%")
    separator_material = ocd.SeparatorMaterial.from_database("Polypropylene")
    tape_material = ocd.TapeMaterial.from_database("Kapton")

    cathode_current_collector = ocd.TablessCurrentCollector(
        material=current_collector_material,
        width=76,
        length=3267,
        coated_width=75,
        insulation_width=3,
        thickness=13,
    )
    cathode_active_material = ocd.CathodeMaterial.from_database("NMC811")
    cathode_formulation = ocd.CathodeFormulation(
        active_materials={cathode_active_material: 95},
        binders={binder: 2.5},
        conductive_additives={conductive_additive: 2.5},
    )
    cathode = ocd.Cathode(
        formulation=cathode_formulation,
        current_collector=cathode_current_collector,
        calender_density=3.28,
        mass_loading=26.6,
        insulation_material=insulation_material,
        insulation_thickness=3,
    )

    anode_current_collector_material = ocd.CurrentCollectorMaterial.from_database("Copper")
    anode_current_collector = ocd.TablessCurrentCollector(
        material=anode_current_collector_material,
        width=79,
        length=3403,
        coated_width=73,
        insulation_width=3,
        thickness=6.5,
    )
    anode_active_material = ocd.AnodeMaterial.from_database("Synthetic Graphite")
    anode_formulation = ocd.AnodeFormulation(
        active_materials={anode_active_material: 93},
        binders={binder: 3.5},
        conductive_additives={conductive_additive: 3.5},
    )
    anode = ocd.Anode(
        formulation=anode_formulation,
        current_collector=anode_current_collector,
        calender_density=1.53,
        mass_loading=19.6,
        insulation_material=insulation_material,
        insulation_thickness=3,
    )

    layup = ocd.Laminate(
        anode=anode,
        cathode=cathode,
        top_separator=ocd.Separator(
            material=separator_material,
            width=71,
            length=3600,
            thickness=11,
        ),
        bottom_separator=ocd.Separator(
            material=separator_material,
            width=71,
            length=3645,
            thickness=11,
        ),
    )

    jellyroll = ocd.WoundJellyRoll(
        laminate=layup,
        mandrel=ocd.RoundMandrel(diameter=2.5, length=130),
        tape=ocd.Tape(material=tape_material, thickness=30),
        additional_tape_wraps=4,
    )

    aluminum = ocd.PrismaticContainerMaterial.from_database("Aluminum")
    steel = ocd.PrismaticContainerMaterial.from_database("Steel")
    encapsulation = ocd.CylindricalEncapsulation(
        cathode_terminal_connector=ocd.CylindricalTerminalConnector(
            material=aluminum,
            thickness=0.5,
            radius=46 / 2,
            fill_factor=0.6,
        ),
        anode_terminal_connector=ocd.CylindricalTerminalConnector(
            material=aluminum,
            thickness=0.5,
            radius=46 / 2,
            fill_factor=0.6,
        ),
        lid_assembly=ocd.CylindricalLidAssembly(
            material=steel,
            thickness=2,
            radius=46 / 2,
            fill_factor=0.7,
        ),
        canister=ocd.CylindricalCanister(
            material=steel,
            outer_radius=46 / 2,
            height=80,
            wall_thickness=0.3,
        ),
    )

    electrolyte = ocd.Electrolyte(
        name="Electrolyte",
        density=1.18,
        specific_cost=2.5,
        color="#FFBE55",
    )

    return ocd.CylindricalCell(
        reference_electrode_assembly=jellyroll,
        encapsulation=encapsulation,
        electrolyte=electrolyte,
        operating_voltage_window=(2.5, 4.25),
        electrolyte_overfill=20,
        name="TESLA 4680 regression",
    )


class TestCylindricalCell(unittest.TestCase):

    def setUp(self):

        ########################
        # make a basic cathode
        ########################

        material = ocd.CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = ocd.CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = ocd.CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

        current_collector = ocd.NotchedCurrentCollector(
            material=current_collector_material,
            length=4500,
            width=300,
            thickness=8,
            tab_width=60,
            tab_spacing=200,
            tab_height=18,
            insulation_width=6,
            coated_tab_height=2,
        )

        insulation = ocd.InsulationMaterial.from_database("Aluminium Oxide, 99.5%")

        cathode = ocd.Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        material = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = ocd.AnodeFormulation(
            active_materials={material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        current_collector = ocd.NotchedCurrentCollector(
            material=current_collector_material,
            length=4500,
            width=306,
            thickness=8,
            tab_width=60,
            tab_spacing=100,
            tab_height=18,
            insulation_width=6,
            coated_tab_height=2,
            bare_lengths_a_side=(200, 300),
            bare_lengths_b_side=(150, 250),
        )

        anode = ocd.Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=current_collector,
            calender_density=1.1,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=5000
        )

        bottom_separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=7000
        )

        layup = ocd.Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = ocd.RoundMandrel(
            diameter=5,
            length=350,
        )

        tape_material = ocd.TapeMaterial.from_database("Kapton")
        tape_material.density = 1.42
        tape_material.specific_cost = 70

        tape = ocd.Tape(material=tape_material, thickness=30)

        my_jellyroll = ocd.WoundJellyRoll(
            laminate=layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=5,
        )

        aluminum = ocd.PrismaticContainerMaterial.from_database("Aluminum")
        copper = ocd.PrismaticContainerMaterial.from_database("Copper")

        cathode_connector = ocd.CylindricalTerminalConnector(
            material=aluminum, thickness=2, fill_factor=0.8
        )

        anode_connector = ocd.CylindricalTerminalConnector(
            material=copper, thickness=3, fill_factor=0.7  # μm
        )

        lid = ocd.CylindricalLidAssembly(
            material=aluminum, thickness=4.0, fill_factor=0.9  # mm
        )

        canister = ocd.CylindricalCanister(
            material=aluminum,
            outer_radius=21.4,  # mm
            height=330,  # mm
            wall_thickness=0.5,
        )

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=15.0,
            color="#00FF00",
        )

        # Create encapsulation
        encapsulation = ocd.CylindricalEncapsulation(
            cathode_terminal_connector=cathode_connector,
            anode_terminal_connector=anode_connector,
            lid_assembly=lid,
            canister=canister,
        )

        self.cell = ocd.CylindricalCell(
            reference_electrode_assembly=my_jellyroll,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
        )

        # Store components for tests
        self.jellyroll = my_jellyroll
        self.cathode_connector = cathode_connector
        self.anode_connector = anode_connector
        self.lid = lid
        self.canister = canister

    def test_basics(self):
        self.assertIsInstance(self.cell, ocd.CylindricalCell)
        # 124.09 Wh before 1.2.1, when the anode's a and b sides (different bare
        # lengths) were paired with the wrong cathode sides: 1.1% short.
        self.assertAlmostEqual(self.cell.energy, 125.48, places=2)
        self.assertAlmostEqual(self.cell.mass, 970.34, places=2)
        self.assertAlmostEqual(self.cell.specific_energy, 129.32, places=2)
        self.assertAlmostEqual(self.cell.volumetric_energy, 264.30, places=2)
        self.assertAlmostEqual(self.cell.cost_per_energy, 64.6, places=1)

    def test_going_anode_free(self):
        old_cost = self.cell.cost
        old_mass = self.cell.mass
        fig11 = self.cell.plot_cross_section()
        fig12 = self.cell.reference_electrode_assembly.layup.plot_top_down_view()
        old_anode_insulation_thickness = self.cell.reference_electrode_assembly.layup.anode.insulation_thickness
        old_anode_insulation_material = self.cell.reference_electrode_assembly.layup.anode.insulation_material

        self.cell.reference_electrode_assembly.layup.anode.formulation = None
        self.cell.reference_electrode_assembly.layup.anode.propagate_changes()

        new_cost = self.cell.cost
        new_mass = self.cell.mass
        fig21 = self.cell.plot_cross_section()
        fig22 = self.cell.reference_electrode_assembly.layup.plot_top_down_view()
        fig23 = self.cell.reference_electrode_assembly.layup.anode.plot_cross_section(
            set_z_zero=True,
            title="Anode Cross Section",
        )
        new_anode_insulation_thickness = self.cell.reference_electrode_assembly.layup.anode.insulation_thickness
        new_anode_insulation_material = self.cell.reference_electrode_assembly.layup.anode.insulation_material

        self.assertLess(new_cost, old_cost)
        self.assertLess(new_mass, old_mass)
        self.assertLess(new_anode_insulation_thickness, old_anode_insulation_thickness)
        self.assertEqual(new_anode_insulation_thickness, 0.0)
        self.assertEqual(new_anode_insulation_material, None)
        self.assertIsNotNone(fig21)
        self.assertIsNotNone(fig22)
        self.assertIsNotNone(fig23)
        self.assertEqual(fig23.layout.title.text, "Anode Cross Section")

        # fig11.show()
        # fig12.show()
        # fig21.show()
        # fig22.show()
        # fig2.show()

    def test_formulation_voltage(self):

        self.cell.maximum_operating_voltage = 3.8

        fig1 = self.cell.reference_electrode_assembly.layup.cathode.formulation.plot_specific_capacity_curve(
            add_materials=True
        )
        original_formulation_voltage_cutoff = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation.voltage_cutoff
        )
        original_cathode_active_material_voltage_cutoff = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.voltage_cutoff
        )

        self.cell.reference_electrode_assembly.layup.cathode.mass_loading = 10
        self.cell.reference_electrode_assembly.layup.cathode.propagate_changes()

        fig2 = self.cell.reference_electrode_assembly.layup.cathode.formulation.plot_specific_capacity_curve(
            add_materials=True
        )
        new_formulation_voltage_cutoff = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation.voltage_cutoff
        )
        new_cathode_active_material_voltage_cutoff = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.voltage_cutoff
        )

        self.assertEqual(
            original_formulation_voltage_cutoff, new_formulation_voltage_cutoff
        )
        self.assertEqual(
            original_cathode_active_material_voltage_cutoff,
            new_cathode_active_material_voltage_cutoff,
        )

        # fig1.show()
        # fig2.show()

    def test_plots(self):

        fig1 = self.cell.plot_mass_breakdown()
        fig2 = self.cell.plot_cost_breakdown()
        fig3 = self.cell.plot_capacity_curve()
        fig4 = self.cell.plot_top_down_view()
        fig5 = self.cell.plot_cross_section()

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        self.assertIsNotNone(fig3)
        self.assertIsNotNone(fig4)
        self.assertIsNotNone(fig5)

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()
        # fig5.show()

    def test_operating_voltage_window_setter(self):
        """Test setting operating voltage window updates both min and max voltages."""

        original_energy = self.cell.energy

        # Set new voltage window
        new_window = (2.6, 3.7)
        self.cell.operating_voltage_window = new_window

        # Check both values updated
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2.6, 2)
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 3.7, 2)
        ovw = self.cell.operating_voltage_window
        self.assertAlmostEqual(ovw[0], new_window[0], places=5)
        self.assertAlmostEqual(ovw[1], new_window[1], places=5)

        # Check that properties recalculated
        self.assertIsNotNone(self.cell.capacity_curve)
        self.assertIsNotNone(self.cell.reversible_capacity)

        # Check that energy changed
        self.assertLess(self.cell.energy, original_energy)

        fig1 = self.cell.plot_capacity_curve()

        new_window = (2.3, 5.0)
        self.cell.operating_voltage_window = new_window
        ovw = self.cell.operating_voltage_window
        self.assertAlmostEqual(ovw[0], 2.3, places=5)
        self.assertAlmostEqual(ovw[1], 4.03, places=2)

        # check that energy changed
        # self.assertLess(self.cell.energy, original_energy)

        fig2 = self.cell.plot_capacity_curve()

        # fig1.show()
        # fig2.show()

    def test_minimum_operating_voltage_setter(self):
        """Test setting minimum operating voltage within valid range."""
        original_min = self.cell.minimum_operating_voltage

        # Set to a valid value within range
        new_min = original_min + 0.1
        self.cell.minimum_operating_voltage = new_min

        self.assertAlmostEqual(self.cell.minimum_operating_voltage, new_min, 2)

        # Check that capacity curve updated
        discharge_curve = self.cell.capacity_curve.query("direction == 'discharge'")
        min_voltage_in_curve = discharge_curve["Voltage (V)"].min()
        self.assertAlmostEqual(min_voltage_in_curve, new_min, 1)

        fig1 = self.cell.plot_capacity_curve()
        # fig1.show()

    def test_maximum_operating_voltage_setter(self):
        """Test setting maximum operating voltage within valid range."""
        original_max = self.cell.maximum_operating_voltage

        # Set to a valid value within range
        new_max = original_max - 0.1
        self.cell.maximum_operating_voltage = new_max

        self.assertAlmostEqual(self.cell.maximum_operating_voltage, new_max, 2)

        # Check that energy properties updated
        self.assertIsNotNone(self.cell.energy)
        self.assertIsNotNone(self.cell.specific_energy)

        fig1 = self.cell.plot_capacity_curve()
        # fig1.show()

    def test_nmc_active_material_capacity_matches_formulation_curve_after_construction(self):
        cell = _build_tesla_like_nmc_cell()
        formulation = cell.reference_electrode_assembly.layup.cathode.formulation
        active_material = formulation.active_material_1
        weight_fraction = formulation.active_material_1_weight / 100

        active_material_curve_max = active_material.specific_capacity_curve[
            "Specific Capacity (mAh/g)"
        ].max()
        formulation_unweighted_max = (
            formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].max()
            / weight_fraction
        )

        self.assertGreater(active_material_curve_max, 200)
        self.assertAlmostEqual(
            active_material.irreversible_specific_capacity,
            active_material_curve_max,
            places=5,
        )
        self.assertAlmostEqual(
            active_material.irreversible_specific_capacity,
            formulation_unweighted_max,
            places=5,
        )

    def test_minimum_operating_voltage_clamping(self):
        """Test that minimum voltage is clamped to valid range."""
        min_range, max_range = self.cell.minimum_operating_voltage_range

        # Try setting below minimum - should clamp to minimum
        self.cell.minimum_operating_voltage = min_range - 1.0
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, min_range, 2)

        # Try setting above maximum - should clamp to maximum
        self.cell.minimum_operating_voltage = max_range + 1.0
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, max_range, 2)

    def test_maximum_operating_voltage_clamping(self):
        """Test that maximum voltage is clamped to valid range."""
        min_range, max_range = self.cell.maximum_operating_voltage_range

        # Try setting below minimum - should clamp to minimum
        self.cell.maximum_operating_voltage = min_range - 1.0
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, min_range, 2)

        # Try setting above maximum - should clamp to maximum
        self.cell.maximum_operating_voltage = max_range + 1.0
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, max_range, 2)

    def test_encapsulation_setter(self):
        """Test setting encapsulation triggers recalculation."""
        # Create new encapsulation with different dimensions
        new_canister = deepcopy(self.canister)
        new_canister._length = 72  # Longer canister

        new_encapsulation = ocd.CylindricalEncapsulation(
            cathode_terminal_connector=self.cathode_connector,
            anode_terminal_connector=self.anode_connector,
            lid_assembly=self.lid,
            canister=new_canister,
        )

        original_mass = self.cell.mass

        # Set new encapsulation
        self.cell.encapsulation = new_encapsulation

        # Check that mass changed (different canister mass)
        self.assertIsNotNone(self.cell.mass)

        # Verify encapsulation was updated
        self.assertEqual(self.cell.encapsulation, new_encapsulation)

    def test_electrolyte_setter(self):
        """Test setting electrolyte updates cell properties."""
        # Create new electrolyte with different properties
        new_electrolyte = ocd.Electrolyte(
            name="New Electrolyte",
            specific_cost=25,  # More expensive
            density=1.3,
            color="#00FFFF",
        )

        original_cost = self.cell.cost

        # Set new electrolyte
        self.cell.electrolyte = new_electrolyte

        # Check that cost changed
        new_cost = self.cell.cost
        self.assertNotEqual(new_cost, original_cost)

        # Verify electrolyte was updated
        self.assertEqual(self.cell.electrolyte, new_electrolyte)

    def test_electrolyte_overfill_setter(self):
        """Test setting electrolyte overfill updates electrolyte mass."""
        original_overfill = self.cell.electrolyte_overfill
        original_mass = self.cell.mass

        # Increase overfill
        new_overfill = 50
        self.cell.electrolyte_overfill = new_overfill

        # Check that mass increased (more electrolyte)
        new_mass = self.cell.mass
        self.assertGreater(new_mass, original_mass)

        # Verify overfill was updated
        self.assertEqual(self.cell.electrolyte_overfill, new_overfill)

    def test_name_setter(self):
        """Test setting cell name."""
        new_name = "Test Cell 2024"
        self.cell.name = new_name

        self.assertEqual(self.cell.name, new_name)

    def test_setter_chain_consistency(self):
        """Test that multiple setter calls maintain consistency."""
        # Change multiple properties
        self.cell.operating_voltage_window = (2.69, 3.9)
        self.cell.electrolyte_overfill = 30
        self.cell.name = "Modified Cell"

        # Verify all properties are consistent
        ovw = self.cell.operating_voltage_window
        self.assertAlmostEqual(ovw[0], 2.69, places=5)
        self.assertAlmostEqual(ovw[1], 3.9, places=5)
        self.assertEqual(self.cell.electrolyte_overfill, 30)
        self.assertEqual(self.cell.name, "Modified Cell")

        # Verify calculated properties are still valid
        self.assertIsNotNone(self.cell.energy)
        self.assertIsNotNone(self.cell.mass)
        self.assertIsNotNone(self.cell.cost)
        self.assertGreater(self.cell.reversible_capacity, 0)

    def _assert_voltage_window(self, actual, expected, places=5):
        self.assertAlmostEqual(actual[0], expected[0], places=places)
        self.assertAlmostEqual(actual[1], expected[1], places=places)

    def test_operating_voltage_window_consistency(self):

        new_window = (2.69, 3.6)
        self.cell.operating_voltage_window = new_window
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)

        original_layup_window = (
            self.cell.reference_electrode_assembly.layup.operating_voltage_window
        )
        self._assert_voltage_window(original_layup_window, new_window)

        # now change a material
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.density = (
            5
        )
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )

        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1 = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1
        )
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )

        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )

        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )

        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly
        self._assert_voltage_window(self.cell.operating_voltage_window, new_window)
        self._assert_voltage_window(
            self.cell.reference_electrode_assembly.layup.operating_voltage_window,
            new_window,
        )

    def test_setter_type_validation(self):
        """Test that setters validate input types."""
        # Test invalid type for reference_electrode_assembly
        with self.assertRaises((TypeError, AttributeError)):
            self.cell.reference_electrode_assembly = "not a jellyroll"

        # Test invalid type for encapsulation
        with self.assertRaises((TypeError, AttributeError)):
            self.cell.encapsulation = 123

        # Test invalid type for electrolyte
        with self.assertRaises((TypeError, AttributeError)):
            self.cell.electrolyte = []

    def test_voltage_setter_with_none_values(self):
        """Test voltage setters handle None values correctly."""
        # Set to None should use default behavior
        self.cell.minimum_operating_voltage = None
        self.assertIsNotNone(self.cell.minimum_operating_voltage)

        self.cell.maximum_operating_voltage = None
        self.assertIsNotNone(self.cell.maximum_operating_voltage)

    def test_cathode_formulation_setter(self):

        original_layup_length_range = (
            self.cell.reference_electrode_assembly.layup.length_range
        )

        material = ocd.CathodeMaterial.from_database("NMC811")
        material.specific_cost = 25
        material.density = 4.8

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = ocd.CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        self.cell._reference_electrode_assembly._layup._cathode.formulation = (
            formulation
        )
        self.cell._reference_electrode_assembly._layup._cathode.mass_loading = 10
        self.cell._reference_electrode_assembly._layup.cathode = (
            self.cell._reference_electrode_assembly._layup._cathode
        )
        self.cell._reference_electrode_assembly.layup = (
            self.cell._reference_electrode_assembly._layup
        )
        self.cell.reference_electrode_assembly = self.cell._reference_electrode_assembly

        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.length_range[0],
            original_layup_length_range[0],
        )

        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.length_range[1],
            original_layup_length_range[1],
        )

        fig1 = self.cell.plot_capacity_curve()
        # fig1.show()

    def test_anode_formulation_setter(self):

        original_layup_length_range = (
            self.cell.reference_electrode_assembly.layup.length_range
        )

        material = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = ocd.AnodeFormulation(
            active_materials={material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        self.cell._reference_electrode_assembly._layup._anode.formulation = formulation
        self.cell._reference_electrode_assembly._layup._anode.mass_loading = 10
        self.cell._reference_electrode_assembly._layup.anode = (
            self.cell._reference_electrode_assembly._layup._anode
        )
        self.cell._reference_electrode_assembly.layup = (
            self.cell._reference_electrode_assembly._layup
        )
        self.cell.reference_electrode_assembly.radius = 20.9
        self.cell.reference_electrode_assembly = self.cell._reference_electrode_assembly

        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.length_range[0],
            original_layup_length_range[0],
        )

        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.length_range[1],
            original_layup_length_range[1],
        )

        fig1 = self.cell.plot_capacity_curve()
        # fig1.show()

    def test_voltage_operating_range_after_active_material_removal(self):
        warnings.filterwarnings("ignore")

        fig1 = self.cell.plot_capacity_curve()

        # step 1 - set the active material as nmc
        nmc = ocd.CathodeMaterial.from_database("NMC811")
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1 = (
            nmc
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self.cell.reference_electrode_assembly.layup.cathode.calender_density = 3.6
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly
        self.cell.maximum_operating_voltage = 4.2
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 4.2, places=5)
        self.assertAlmostEqual(
            self.cell.maximum_operating_voltage_range[1], 4.22, places=1
        )

        fig2 = self.cell.plot_capacity_curve()

        # step 2 - add lfp
        lfp = ocd.CathodeMaterial.from_database("LFP")
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_2 = (
            lfp
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_2_weight = (
            20
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1_weight = (
            75
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 4.04, places=2)
        self.assertAlmostEqual(
            self.cell.maximum_operating_voltage_range[1], 4.04, places=2
        )

        fig3 = self.cell.plot_capacity_curve()

        # step 3 - remove the lfp
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_2 = (
            None
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1_weight = (
            95
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 4.04, places=2)
        self.assertAlmostEqual(
            self.cell.maximum_operating_voltage_range[1], 4.22, places=1
        )

        fig4 = self.cell.plot_capacity_curve()

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()

    def test_cathode_blend_energy_change(self):
        warnings.filterwarnings("ignore")

        """Test that cell energy changes when adding and removing a second cathode active material."""

        # Capture baseline energy (cell starts with 95% LFP cathode from setUp)
        baseline_energy = self.cell.energy
        self.assertIsNotNone(baseline_energy)

        fig1 = self.cell.plot_capacity_curve()

        # Load second cathode material
        nmc811 = ocd.CathodeMaterial.from_database("NMC811")
        nmc811.extrapolation_window = 0.5

        # Add second active material at 20%, reduce first material by 20%
        formulation = self.cell.reference_electrode_assembly.layup.cathode.formulation
        formulation.active_material_2 = nmc811
        formulation.active_material_2_weight = 20
        formulation.active_material_1_weight = 75  # 95 - 20 = 75

        # Propagate changes through hierarchy
        self.cell.reference_electrode_assembly.layup.cathode.formulation = formulation
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        # Verify energy changed with blended cathode
        blended_energy = self.cell.energy
        self.assertNotEqual(
            blended_energy,
            baseline_energy,
            "Energy should change when adding second active material",
        )

        fig2 = self.cell.plot_capacity_curve()

        # Remove second material by setting it to None
        formulation.active_material_2 = None
        formulation.active_material_1_weight = 95  # Restore original weight

        # Propagate changes through hierarchy again
        self.cell.reference_electrode_assembly.layup.cathode.formulation = formulation
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        # Verify energy changed back (differs from blended state)
        restored_energy = self.cell.energy
        self.assertNotEqual(
            restored_energy,
            blended_energy,
            "Energy should change when removing second active material",
        )

        # Verify energy approximately returns to baseline
        self.assertAlmostEqual(
            restored_energy,
            baseline_energy,
            places=1,
            msg="Energy should return close to baseline after removing second material",
        )

        fig3 = self.cell.plot_capacity_curve()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_get_materials(self):
        """Test that get_materials returns a dict of materials with paths."""
        from steer_materials.Base import _Material

        materials = self.cell.get_materials()

        # Should return a dictionary
        self.assertIsInstance(materials, dict)

        # All keys should be _Material instances
        for mat in materials.keys():
            self.assertIsInstance(mat, _Material)

        # All values should be lists of strings
        for paths in materials.values():
            self.assertIsInstance(paths, list)
            for path in paths:
                self.assertIsInstance(path, str)

        # Should contain electrolyte
        electrolyte_found = any(
            "electrolyte" in path for paths in materials.values() for path in paths
        )
        self.assertTrue(electrolyte_found, "Electrolyte should be found in materials")

        # Should contain cathode active material
        cathode_am_found = any(
            "cathode" in path and "active_materials" in path
            for paths in materials.values()
            for path in paths
        )
        self.assertTrue(cathode_am_found, "Cathode active material should be found")

        # Should contain anode active material
        anode_am_found = any(
            "anode" in path and "active_materials" in path
            for paths in materials.values()
            for path in paths
        )
        self.assertTrue(anode_am_found, "Anode active material should be found")

        # Should contain separator material
        separator_found = any(
            "separator" in path for paths in materials.values() for path in paths
        )
        self.assertTrue(separator_found, "Separator material should be found")

        # Should contain current collector material
        cc_found = any(
            "current_collector" in path and "material" in path
            for paths in materials.values()
            for path in paths
        )
        self.assertTrue(cc_found, "Current collector material should be found")

    def test_serialization_preserves_propagation_capability(self):
        """Test that propagation works correctly after serialization/deserialization.

        This tests that:
        1. A cell can be serialized and deserialized
        2. After reassigning components through setters at each level, parent refs are established
        3. propagate_changes() works through the full hierarchy

        Note: Deserialization bypasses setters, so parent references are not automatically
        established. Users must reassign components through setters at each level to
        establish the parent chain for full propagation capability.
        """
        warnings.filterwarnings("ignore")

        # get some original properties
        original_radius = self.cell.reference_electrode_assembly.radius
        original_layup_length = self.cell.reference_electrode_assembly.layup.length

        # change the layup length
        self.cell.reference_electrode_assembly.layup.length = (
            original_layup_length + 2000
        )

        # propagate the changes
        self.cell.reference_electrode_assembly.layup.propagate_changes()

        # test that the layup length is updated
        self.assertAlmostEqual(
            self.cell.reference_electrode_assembly.layup.length,
            original_layup_length + 2000,
        )

        # test that the radius increased
        self.assertGreater(
            self.cell.reference_electrode_assembly.radius, original_radius
        )

        # reset the layup length
        self.cell.reference_electrode_assembly.layup.length = original_layup_length
        self.cell.reference_electrode_assembly.layup.propagate_changes()

        # test that the layup length is updated
        self.assertAlmostEqual(
            self.cell.reference_electrode_assembly.layup.length, original_layup_length
        )
        self.assertAlmostEqual(
            self.cell.reference_electrode_assembly.radius, original_radius
        )

        # now serialize the cell
        serialized = self.cell.serialize()

        # deserialize to a new object
        deserialized_cell = ocd.CylindricalCell.deserialize(serialized)

        # test that the deserialized cell has the same properties
        self.assertAlmostEqual(
            deserialized_cell.reference_electrode_assembly.radius,
            original_radius,
            places=5,
        )
        self.assertAlmostEqual(
            deserialized_cell.reference_electrode_assembly.layup.length,
            original_layup_length,
            places=5,
        )

        # Now change the layup length on the deserialized cell and propagate
        deserialized_cell.reference_electrode_assembly.layup.length = (
            original_layup_length + 3000
        )
        deserialized_cell.reference_electrode_assembly.layup.propagate_changes()

        # test that the layup length is updated
        self.assertAlmostEqual(
            deserialized_cell.reference_electrode_assembly.layup.length,
            original_layup_length + 3000,
        )

        # test that the radius increased
        self.assertGreater(
            deserialized_cell.reference_electrode_assembly.radius, original_radius
        )

    def test_material_specific_cost_change(self):

        original_cell_cost = self.cell.cost
        original_energy = self.cell.energy

        fig1 = self.cell.plot_capacity_curve()

        # modify cathode formulation active material cost
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.specific_cost *= (
            10  # increase the cost
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.propagate_changes()

        new_cell_cost = self.cell.cost

        self.assertNotEqual(
            new_cell_cost,
            original_cell_cost,
            "Cell cost should change when active material cost changes",
        )

        # modify the cathode irreversible specific capacity to change the energy
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.irreversible_specific_capacity /= (
            10  # increase irreversible capacity
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.propagate_changes()

        new_energy = self.cell.energy

        self.assertNotEqual(
            new_energy,
            original_energy,
            "Cell energy should change when active material irreversible specific capacity changes",
        )

        fig2 = self.cell.plot_capacity_curve()

        # serialize and check that changes persist
        serialized = self.cell.serialize()
        deserialized_cell = ocd.CylindricalCell.deserialize(serialized)

        self.assertAlmostEqual(
            deserialized_cell.cost,
            new_cell_cost,
            places=3,
            msg="Deserialized cell should have the updated cost",
        )
        self.assertAlmostEqual(
            deserialized_cell.energy,
            new_energy,
            places=3,
            msg="Deserialized cell should have the updated energy",
        )

        # modify the specific cost back down and check that it updates again
        deserialized_cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.specific_cost /= (
            10  # revert cost change
        )
        deserialized_cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.propagate_changes()

        reverted_cost = deserialized_cell.cost
        self.assertAlmostEqual(
            reverted_cost,
            original_cell_cost,
            places=3,
            msg="Reverted cell cost should match original cost",
        )

        # modify the irreversible specific capacity back and check that energy updates again
        deserialized_cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.irreversible_specific_capacity *= (
            10
        )
        deserialized_cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1.propagate_changes()

        fig3 = deserialized_cell.plot_capacity_curve()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_separator_material_specific_cost_change(self):

        original_cell_cost = self.cell._cost

        # modify separator material cost
        self.cell.reference_electrode_assembly.layup.top_separator.material.specific_cost *= (
            3  # triple the cost
        )
        self.cell.reference_electrode_assembly.layup.top_separator.material.propagate_changes()

        new_cell_cost = self.cell._cost

        self.assertGreater(
            new_cell_cost,
            original_cell_cost,
            "Cell cost should change when separator material cost changes",
        )

        # serialize and check that changes persist
        serialized = self.cell.serialize()
        deserialized_cell = ocd.CylindricalCell.deserialize(serialized)

        self.assertAlmostEqual(
            deserialized_cell._cost,
            new_cell_cost,
            places=3,
            msg="Deserialized cell should have the updated cost",
        )

        # modify the specific cost back down and check that it updates again
        deserialized_cell.reference_electrode_assembly.layup.top_separator.material.specific_cost /= (
            3  # revert cost change
        )
        deserialized_cell.reference_electrode_assembly.layup.top_separator.material.propagate_changes()

        reverted_cost = deserialized_cell._cost
        self.assertAlmostEqual(
            reverted_cost,
            original_cell_cost,
            places=10,
            msg="Reverted cell cost should match original cost",
        )

    def test_tape_material_specific_cost_change(self):
        """Test that changing tape material specific cost updates cell cost via canonical tape."""
        original_cost = self.cell.cost

        # Increase tape material cost via canonical tape and use propagate_changes to update
        self.cell.reference_electrode_assembly.tape.material.specific_cost += (
            10  # Increase cost by $10/kg
        )
        self.cell.reference_electrode_assembly.tape.material.propagate_changes()  # Should update cell cost without needing to reassign each level

        # new cost
        new_cost = self.cell.cost

        # Check that cell cost increased
        self.assertGreater(new_cost, original_cost)

    def test_cathode_voltage_cutoff_change(self):

        current_cell_voltage = self.cell.maximum_operating_voltage
        current_cathode_voltage = self.cell.reference_electrode_assembly.layup.cathode.formulation.voltage_cutoff

        # Change the cathode voltage cutoff
        new_cathode_voltage = current_cathode_voltage - 0.1
        self.cell.reference_electrode_assembly.layup.cathode.formulation.voltage_cutoff = new_cathode_voltage
        self.cell.reference_electrode_assembly.layup.cathode.formulation.propagate_changes()

        # Check that the cell's maximum operating voltage has updated
        updated_cell_voltage = self.cell.maximum_operating_voltage
        self.assertNotEqual(current_cell_voltage, updated_cell_voltage)
        self.assertEqual(new_cathode_voltage, self.cell.reference_electrode_assembly.layup.cathode.formulation.voltage_cutoff)


class TestCylindricalCellAchievableDimensions(unittest.TestCase):
    """The cell's radius and height ranges are what its setters can build.

    The setters move the jelly roll and the can by the same amount as the cell,
    so the cell's range is each part's achievable range shifted by its offset
    from the cell. On a Tesla 4680 the old range claimed 6.66 mm, below what the
    roll can wind, and typing it failed inside Brent's method.
    """

    @classmethod
    def setUpClass(cls):
        cls.cell = _build_tesla_like_nmc_cell()

    def test_radius_range_includes_the_gap_to_the_jelly_roll(self):
        roll = self.cell.reference_electrode_assembly
        gap = self.cell.radius - roll.radius
        self.assertGreater(gap, 0.0)
        self.assertAlmostEqual(self.cell.radius_range[0], roll.radius_range[0] + gap, 9)

    def test_radius_and_height_reach_both_ends_of_their_ranges(self):
        for dimension in ("radius", "height"):
            for target in getattr(self.cell, f"{dimension}_range"):
                cell = deepcopy(self.cell)
                setattr(cell, dimension, target)
                self.assertAlmostEqual(getattr(cell, dimension), target, 2, msg=dimension)

    def test_hard_ranges_are_the_achievable_ranges(self):
        self.assertEqual(self.cell.radius_hard_range, self.cell.radius_range)
        self.assertEqual(self.cell.height_hard_range, self.cell.height_range)
        low, high = self.cell.radius_range
        self.assertEqual(self.cell.diameter_hard_range, (low * 2, high * 2))


class TestCylindricalCellTabbed(unittest.TestCase):

    def setUp(self):

        ########################
        # make a basic cathode
        ########################

        material = ocd.CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = ocd.CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = ocd.CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

        tab = ocd.WeldTab(
            material=current_collector_material, width=20, length=120, thickness=12
        )

        current_collector = ocd.TabWeldedCurrentCollector(
            material=current_collector_material,
            weld_tab=tab,
            length=4500,
            width=300,
            thickness=8,
            skip_coat_width=30,
            tab_overhang=20,
            weld_tab_positions=[500, 1500, 2500, 3500],
        )

        cathode = ocd.Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=current_collector,
            calender_density=2.60,
        )

        material = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = ocd.AnodeFormulation(
            active_materials={material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        current_collector = ocd.TabWeldedCurrentCollector(
            material=current_collector_material,
            weld_tab=tab,
            length=4500,
            width=300,
            thickness=8,
            skip_coat_width=30,
            tab_overhang=20,
            weld_tab_positions=[1000, 2000, 3000, 4000],
        )

        anode = ocd.Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=current_collector,
            calender_density=1.1,
        )

        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=5000
        )

        bottom_separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=7000
        )

        layup = ocd.Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = ocd.RoundMandrel(
            diameter=5,
            length=350,
        )

        tape_material = ocd.TapeMaterial.from_database("Kapton")
        tape_material.density = 1.42
        tape_material.specific_cost = 70

        tape = ocd.Tape(material=tape_material, thickness=30)

        my_jellyroll = ocd.WoundJellyRoll(
            laminate=layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=5,
            collector_tab_crumple_factor=70,
        )

        aluminum = ocd.PrismaticContainerMaterial.from_database("Aluminum")
        copper = ocd.PrismaticContainerMaterial.from_database("Copper")

        cathode_connector = ocd.CylindricalTerminalConnector(
            material=aluminum, thickness=2, fill_factor=0.8
        )

        anode_connector = ocd.CylindricalTerminalConnector(
            material=copper, thickness=3, fill_factor=0.7  # μm
        )

        lid = ocd.CylindricalLidAssembly(
            material=aluminum, thickness=4.0, fill_factor=0.9  # mm
        )

        canister = ocd.CylindricalCanister(
            material=aluminum,
            outer_radius=21.4,  # mm
            height=322,  # mm
            wall_thickness=0.5,
        )

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=15.0,
            color="#00FF00",
        )

        # Create encapsulation
        encapsulation = ocd.CylindricalEncapsulation(
            cathode_terminal_connector=cathode_connector,
            anode_terminal_connector=anode_connector,
            lid_assembly=lid,
            canister=canister,
        )

        self.cell = ocd.CylindricalCell(
            reference_electrode_assembly=my_jellyroll,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
        )

        # Store components for tests
        self.jellyroll = my_jellyroll
        self.cathode_connector = cathode_connector
        self.anode_connector = anode_connector
        self.lid = lid
        self.canister = canister

    def test_plots(self):

        fig1 = self.cell.plot_top_down_view()
        fig2 = self.cell.plot_cross_section()
        fig3 = self.cell._reference_electrode_assembly._layup.plot_top_down_view()
        fig4 = self.cell._reference_electrode_assembly.plot_top_down_view()

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        self.assertIsNotNone(fig3)
        self.assertIsNotNone(fig4)

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()

    def test_basics(self):
        self.assertIsInstance(self.cell, ocd.CylindricalCell)
        # the weld-tab gaps now pair with the turn actually over them (1.2.1)
        self.assertAlmostEqual(self.cell.energy, 132.274, places=2)
        self.assertAlmostEqual(self.cell.mass, 981.22, places=2)
        # ``places=1`` (~7e-3 % of 135) accommodates the Phase-3 segmented
        # analytic spiral integrator's drift relative to the legacy
        # adaptive-RK baseline that originally pinned this value.
        self.assertAlmostEqual(self.cell.specific_energy, 134.84, places=1)
        self.assertAlmostEqual(self.cell.volumetric_energy, 285.52, places=1)
        self.assertAlmostEqual(self.cell.cost_per_energy, 59.499, places=2)

    def test_set_nmc(self):

        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 4.03, places=2)
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2.27, places=2)
        self.assertAlmostEqual(self.cell.reversible_capacity, 41.453, places=2)
        self.assertAlmostEqual(self.cell.irreversible_capacity, 45.483, places=2)

        fig1 = self.cell.plot_capacity_curve()
        self.assertIsNotNone(fig1)

        # new material
        new_material = ocd.CathodeMaterial.from_database("NMC811")
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_material_1 = (
            new_material
        )
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        fig2 = self.cell.plot_capacity_curve()
        self.assertIsNotNone(fig2)

        # fig1.show()
        # fig2.show()


class TestCathodeVoltageCutoffPreservedThroughCellConstruction(unittest.TestCase):
    """Building a cell must not silently rewrite the cathode voltage cutoff.

    ``_Cell.__init__`` assigns ``operating_voltage_window`` with its
    ``(None, None)`` default. That used to resolve the upper limit to
    ``max(layup._maximum_operating_voltage_range)`` -- the full-cell voltage at the
    cathode's *highest achievable* cutoff -- and then write it down into the layup,
    whose ``maximum_operating_voltage`` setter brentq-solves for the cathode cutoff
    that produces it. Because the layup holds the cathode by reference, a user's
    explicit cutoff (and therefore the N/P ratio they had just dialled in) was
    silently overwritten by cell construction.
    """

    def setUp(self):
        binder = ocd.Binder(name="PVDF", specific_cost=10, density=1.5, color="#FFFFFF")
        additive = ocd.ConductiveAdditive(
            name="Super P", specific_cost=15, density=2.0, color="#000000"
        )

        cathode_cc_material = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )
        anode_cc_material = ocd.CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=8.9, color="#FFAE00"
        )

        self.cathode = ocd.Cathode(
            formulation=ocd.CathodeFormulation(
                active_materials={ocd.CathodeMaterial.from_database("NMC811"): 95},
                binders={binder: 2.5},
                conductive_additives={additive: 2.5},
            ),
            current_collector=ocd.PunchedCurrentCollector(
                material=cathode_cc_material,
                width=300, height=280, thickness=10,
                tab_width=80, tab_height=30, tab_position=70,
            ),
            calender_density=3.4,
            mass_loading=14,
        )

        anode = ocd.Anode(
            formulation=ocd.AnodeFormulation(
                active_materials={ocd.AnodeMaterial.from_database("Synthetic Graphite"): 95},
                binders={binder: 2.5},
                conductive_additives={additive: 2.5},
            ),
            current_collector=ocd.PunchedCurrentCollector(
                material=anode_cc_material,
                width=300, height=280, thickness=10,
                tab_width=80, tab_height=30, tab_position=230,
            ),
            calender_density=1.4,
            mass_loading=10,
        )

        separator = ocd.Separator(
            material=ocd.SeparatorMaterial(
                name="Polyethylene", specific_cost=2, density=0.94,
                color="#FDFDB7", porosity=45,
            ),
            thickness=12, width=280, length=300,
        )

        # The user-facing sequence: pick a cathode cutoff, then dial in the N/P ratio.
        self.target_voltage_cutoff = 4.1
        self.target_np_ratio = 1.1

        self.cathode.voltage_cutoff = self.target_voltage_cutoff
        self.layup = ocd.ZFoldMonoLayer(
            cathode=self.cathode, anode=anode, separator=separator
        )
        self.layup.np_ratio = self.target_np_ratio
        self.stack = ocd.ZFoldStack(
            layup=self.layup, n_layers=40, additional_separator_wraps=3
        )

        self.encapsulation = ocd.PouchEncapsulation(
            top_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=80),
            bottom_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=80),
            cathode_terminal=ocd.PouchTerminal(
                material=cathode_cc_material, width=50, length=10, thickness=1
            ),
            anode_terminal=ocd.PouchTerminal(
                material=anode_cc_material, width=50, length=10, thickness=1
            ),
        )
        self.electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)", density=1.2, specific_cost=2.5
        )

    def _build_cell(self, **kwargs):
        return ocd.PouchCell(
            reference_electrode_assembly=self.stack,
            electrolyte=self.electrolyte,
            electrolyte_overfill=10,
            encapsulation=self.encapsulation,
            n_electrode_assembly=1,
            clipped_tab_length=10,
            **kwargs,
        )

    def test_layup_state_is_intact_before_the_cell_is_built(self):
        """Guard the premise: the layup and stack stages are already correct."""
        self.assertAlmostEqual(
            self.layup.cathode.voltage_cutoff, self.target_voltage_cutoff, places=6
        )
        self.assertAlmostEqual(self.layup.np_ratio, self.target_np_ratio, places=4)

    def test_default_window_preserves_cutoff_and_np_ratio(self):
        cell = self._build_cell()
        layup = cell.reference_electrode_assembly.layup

        self.assertAlmostEqual(
            layup.cathode.voltage_cutoff, self.target_voltage_cutoff, places=4
        )
        self.assertAlmostEqual(layup.np_ratio, self.target_np_ratio, places=3)

        # The cathode is held by reference, so the caller's object must be intact too.
        self.assertIs(layup.cathode, self.cathode)
        self.assertAlmostEqual(
            self.cathode.voltage_cutoff, self.target_voltage_cutoff, places=4
        )

    def test_default_window_maximum_is_derived_not_maximised(self):
        """With a cutoff below its ceiling, the cell must not report the ceiling."""
        cell = self._build_cell()
        layup = cell.reference_electrode_assembly.layup

        self.assertLess(
            cell.maximum_operating_voltage, max(cell.maximum_operating_voltage_range)
        )
        self.assertAlmostEqual(
            cell.maximum_operating_voltage, layup._maximum_operating_voltage, places=6
        )

    def test_explicit_window_still_drives_the_cathode_cutoff(self):
        """An explicit request is honoured: full-cell voltage back-solves the cutoff.

        This coupling is intended -- the cell window is a full-cell quantity while
        the cutoff is half-cell versus Li -- so the resolved cutoff sits slightly
        above the requested cell voltage by the anode's potential at top of charge.
        """
        cell = self._build_cell()
        layup = cell.reference_electrode_assembly.layup

        requested_maximum = 3.9
        cell.maximum_operating_voltage = requested_maximum

        self.assertAlmostEqual(cell.maximum_operating_voltage, requested_maximum, places=4)
        self.assertGreater(layup.cathode.voltage_cutoff, requested_maximum)
        self.assertNotAlmostEqual(
            layup.cathode.voltage_cutoff, self.target_voltage_cutoff, places=2
        )

    def test_setting_maximum_operating_voltage_to_none_is_a_no_op(self):
        """``None`` means "keep the current maximum", not "jump to the ceiling"."""
        cell = self._build_cell()
        layup = cell.reference_electrode_assembly.layup

        maximum_before = cell.maximum_operating_voltage
        cutoff_before = layup.cathode.voltage_cutoff

        cell.maximum_operating_voltage = None

        self.assertAlmostEqual(cell.maximum_operating_voltage, maximum_before, places=6)
        self.assertAlmostEqual(layup.cathode.voltage_cutoff, cutoff_before, places=6)

    def test_serialization_round_trip_preserves_cutoff_and_np_ratio(self):
        cell = self._build_cell()
        round_tripped = ocd.PouchCell.deserialize(cell.serialize())
        layup = round_tripped.reference_electrode_assembly.layup

        self.assertAlmostEqual(
            layup.cathode.voltage_cutoff, self.target_voltage_cutoff, places=4
        )
        self.assertAlmostEqual(layup.np_ratio, self.target_np_ratio, places=3)
        self.assertAlmostEqual(round_tripped.energy, cell.energy, places=6)


class TestStackedPouchCell(unittest.TestCase):

    def setUp(self):

        # Replicate MonoLayer setup similar to TestSimpleMonoLayer in test_layups
        cathode_active = ocd.CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = ocd.CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = ocd.PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = ocd.Cathode(
            formulation=cathode_formulation,
            mass_loading=28.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        anode_active = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        anode_active.specific_cost = 4
        anode_active.density = 2.2

        anode_formulation = ocd.AnodeFormulation(
            active_materials={anode_active: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = ocd.PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = ocd.Anode(
            formulation=anode_formulation,
            mass_loading=20.68,
            current_collector=anode_cc,
            calender_density=1.1,
            insulation_thickness=10,
        )

        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        monolayer = ocd.MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
            electrode_orientation="transverse",
        )

        # default stack for reuse in tests
        stack = ocd.PunchedStack(layup=monolayer, n_layers=20)

        top_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        bottom_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        cathode_terminal = ocd.PouchTerminal(
            material=cc_material,
            thickness=2,
            width=50,
            length=40,
        )

        anode_terminal = ocd.PouchTerminal(
            material=cc_material,
            thickness=2,
            width=50,
            length=40,
        )

        encapsulation = ocd.PouchEncapsulation(
            top_laminate=top_laminate_sheet,
            bottom_laminate=bottom_laminate_sheet,
            cathode_terminal=cathode_terminal,
            anode_terminal=anode_terminal,
            width=320,
            height=340,
        )

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=5.0,
            color="#00FF00",
        )

        self.cell = ocd.PouchCell(
            reference_electrode_assembly=stack,
            n_electrode_assembly=2,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
            clipped_tab_length=10,
        )

    def test_basics(self):
        self.assertIsInstance(self.cell, ocd.PouchCell)
        self.assertAlmostEqual(self.cell.energy, 2282.76, 1)
        self.assertAlmostEqual(self.cell.mass, 133260.16, 0)
        self.assertAlmostEqual(self.cell.cost, 80.1, 1)

    def test_cathode_reversible_areal_capacity_survives_build(self):
        """The capacity-range probe must not leave the cached span stale."""
        cathode = self.cell.reference_electrode_assembly.layup.cathode

        curve = cathode.areal_capacity_curve
        discharge = curve[curve["Direction"] == "discharge"]["Areal Capacity (mAh/cm²)"]
        expected = discharge.max() - discharge.min()

        self.assertAlmostEqual(cathode.reversible_areal_capacity, expected, places=10)

        ratio = cathode.reversible_areal_capacity / cathode.mass_loading
        self.assertAlmostEqual(
            cathode.reversible_areal_capacity_range[1],
            cathode.coating_thickness_range[1] * cathode.calender_density * UM_TO_CM * G_TO_mG * ratio,
            places=10,
        )

    def test_legacy_cathode_reversible_areal_capacity_survives_recompute(self):
        """A cathode from a blob that predates the cached span has none to
        snapshot before the probe; the probe must not leave its own span behind."""
        cathode = self.cell.reference_electrode_assembly.layup.cathode
        expected = cathode.reversible_areal_capacity
        del cathode._reversible_areal_capacity
        del cathode._reversible_areal_capacity_range

        self.cell._calculate_all_properties()

        self.assertTrue(hasattr(cathode, "_reversible_areal_capacity"))
        self.assertAlmostEqual(cathode.reversible_areal_capacity, expected, places=10)

    def test_serialization(self):
        serialized = self.cell.serialize()
        deserialized = ocd.PouchCell.deserialize(serialized)

        original_encapsulation = self.cell.electrode_assemblies[0]
        new_encapsulation = deserialized.electrode_assemblies[0]

        test_case = original_encapsulation == new_encapsulation
        self.assertTrue(test_case)

        # test_case = self.cell == deserialized
        # self.assertTrue(test_case)

    def test_plots(self):

        fig1 = self.cell.plot_mass_breakdown()
        fig2 = self.cell.plot_cost_breakdown()
        fig3 = self.cell.plot_capacity_curve()
        fig4 = self.cell.plot_side_view()
        fig5 = self.cell.plot_top_down_view(opacity=0.6)

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        self.assertIsNotNone(fig3)
        self.assertIsNotNone(fig4)
        self.assertIsNotNone(fig5)

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()
        # fig5.show()

    def test_narrowing_fits_each_tab_on_its_own_edge(self):
        """Transverse: the tabs leave opposite edges, so each is fitted on its own."""
        self.cell.width = self.cell.width * 0.4
        layup = self.cell.reference_electrode_assembly.layup
        for electrode in (layup.cathode, layup.anode):
            cc = electrode.current_collector
            self.assertGreaterEqual(cc.tab_position - cc.tab_width / 2, 1 - 1e-9)
            self.assertLessEqual(cc.tab_position + cc.tab_width / 2, cc.width - 1 + 1e-9)

    def test_electrode_orientation_setter(self):

        fig1 = self.cell.plot_side_view()
        fig2 = self.cell.plot_top_down_view()

        # Change electrode orientation
        self.cell.reference_electrode_assembly.layup.electrode_orientation = (
            "longitudinal"
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        fig3 = self.cell.plot_side_view()
        fig4 = self.cell.plot_top_down_view()

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        self.assertIsNotNone(fig3)
        self.assertIsNotNone(fig4)

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()

    def test_seal_thickness_setters(self):
        """Test setting seal thicknesses triggers recalculation."""
        original_width = self.cell.encapsulation.width
        original_height = self.cell.encapsulation.height

        # Change side seal thickness
        self.cell.side_seal_thickness = 20  # from 15mm default
        new_width = self.cell.encapsulation.width
        self.assertGreater(new_width, original_width)
        self.assertAlmostEqual(self.cell.side_seal_thickness, 20, places=5)

        # Change top seal thickness
        self.cell.top_seal_thickness = 20
        new_height = self.cell.encapsulation.height
        self.assertGreater(new_height, original_height)
        self.assertAlmostEqual(self.cell.top_seal_thickness, 20, places=5)

        # Change bottom seal thickness
        self.cell.bottom_seal_thickness = 20
        self.assertAlmostEqual(self.cell.bottom_seal_thickness, 20, places=5)

    def test_the_two_seals_render_independently(self):
        """Each margin must come out at its own thickness, not their mean.

        The pouch is as tall as the assembly plus both seals and the cavity is
        centered on the assembly, so a centered film split the leftover evenly:
        1 mm and 5 mm both drew 3 mm, 1 mm and 9 mm both drew 5 mm. The stored
        numbers were right and the picture was wrong, which made the two look
        welded together.
        """
        import numpy as np

        def rendered_margins():
            laminate = self.cell.encapsulation._top_laminate
            film_y = np.asarray(laminate._top_down_coordinates, dtype=float)[:, 1]
            cavity_y = np.asarray(laminate._cavity_coordinates, dtype=float)[:, 1]
            return (
                (film_y.max() - cavity_y.max()) * M_TO_MM,
                (cavity_y.min() - film_y.min()) * M_TO_MM,
            )

        for top, bottom in ((5.0, 5.0), (1.0, 5.0), (1.0, 9.0), (7.0, 2.0)):
            with self.subTest(top=top, bottom=bottom):
                self.cell.top_seal_thickness = top
                self.cell.bottom_seal_thickness = bottom

                rendered_top, rendered_bottom = rendered_margins()
                self.assertAlmostEqual(rendered_top, top, places=6)
                self.assertAlmostEqual(rendered_bottom, bottom, places=6)

    def test_clipped_tab_length_setter(self):
        """Test clipped tab length validation and setting."""
        # Get valid range
        min_length, max_length = self.cell.clipped_tab_length_range

        # Set to valid value
        mid_length = (min_length + max_length) / 2
        self.cell.clipped_tab_length = mid_length
        self.assertAlmostEqual(self.cell.clipped_tab_length, mid_length, 2)

        # Test invalid values
        with self.assertRaises(ValueError):
            self.cell.clipped_tab_length = max_length + 10

        with self.assertRaises(ValueError):
            self.cell.clipped_tab_length = -1

    def test_clipped_tab_length_range_property(self):
        """Test that clipped tab length range is correctly calculated."""
        min_length, max_length = self.cell.clipped_tab_length_range

        # Min should be 0
        self.assertEqual(min_length, 0.0)

        # Max should be positive and less than total tab height
        self.assertGreater(max_length, 0)
        self.assertLess(max_length, 100)  # Reasonable upper bound

    def test_operating_voltage_window_setter(self):
        """Test setting operating voltage window updates energy calculations."""
        original_energy = self.cell.energy

        # Set new voltage window
        new_window = (2.6, 3.7)
        self.cell.operating_voltage_window = new_window

        # Check both values updated
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2.6, 2)
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 3.7, 2)
        self.assertEqual(self.cell.operating_voltage_window, new_window)

        # Check that energy changed
        self.assertNotEqual(self.cell.energy, original_energy)

    def test_reference_electrode_assembly_setter(self):
        """Test setting reference electrode assembly triggers recalculation."""
        # Create a new stack with different properties
        new_stack = deepcopy(self.cell.reference_electrode_assembly)
        new_stack._n_layers = 25  # More layers
        new_stack._calculate_all_properties()

        original_energy = self.cell.energy

        # Set new assembly
        self.cell.reference_electrode_assembly = new_stack

        # Check that cell properties changed
        self.assertNotEqual(self.cell.energy, original_energy)
        self.assertEqual(self.cell.reference_electrode_assembly, new_stack)

    def test_encapsulation_setter(self):
        """Test setting encapsulation updates cell properties."""
        # Create new encapsulation with different dimensions
        new_encapsulation = deepcopy(self.cell.encapsulation)
        new_encapsulation.top_laminate.thickness = 200  # Thicker top laminate
        new_encapsulation.bottom_laminate.thickness = 200  # Thicker bottom laminate

        original_mass = self.cell.mass

        # Set new encapsulation
        self.cell.encapsulation = new_encapsulation

        # Check that mass changed
        self.assertNotEqual(self.cell.mass, original_mass)
        self.assertEqual(self.cell.encapsulation, new_encapsulation)

    def test_electrolyte_setter(self):
        """Test setting electrolyte updates cell properties."""
        new_electrolyte = ocd.Electrolyte(
            name="New Electrolyte", specific_cost=10, density=1.3, color="#00FFFF"
        )

        original_cost = self.cell.cost

        # Set new electrolyte
        self.cell.electrolyte = new_electrolyte

        # Check that cost changed
        self.assertNotEqual(self.cell.cost, original_cost)
        self.assertEqual(self.cell.electrolyte, new_electrolyte)

    def test_electrolyte_overfill_setter(self):
        """Test setting electrolyte overfill updates electrolyte mass."""
        original_mass = self.cell.mass

        # Increase overfill
        self.cell.electrolyte_overfill = 50

        # Check that mass increased
        self.assertGreater(self.cell.mass, original_mass)
        self.assertEqual(self.cell.electrolyte_overfill, 50)

    def test_n_electrode_assembly_setter(self):
        """Test setting number of electrode assemblies."""
        original_energy = self.cell.energy

        # Increase number of assemblies
        self.cell.n_electrode_assembly = 3

        # Energy should increase (more assemblies = more capacity)
        self.assertGreater(self.cell.energy, original_energy)
        self.assertEqual(self.cell.n_electrode_assembly, 3)

    def test_side_view_legend_only_first_assembly(self):
        """Test that side view only shows legend for first assembly."""
        fig = self.cell.plot_side_view()

        # Count traces with showlegend=True
        legend_traces = [trace for trace in fig.data if trace.showlegend]

        # Should have some legend entries, but not duplicated for each assembly
        self.assertGreater(len(legend_traces), 0)

        # Get all trace names
        trace_names = [trace.name for trace in fig.data if trace.name]

        # Check for duplicates - there should be some traces with same name but showlegend=False
        self.assertEqual(self.cell.n_electrode_assembly, 2)

    def test_top_down_view_opacity(self):
        """Test that top-down view applies opacity correctly."""
        # Get view with different opacity values
        fig1 = self.cell.plot_top_down_view(opacity=0.3)
        fig2 = self.cell.plot_top_down_view(opacity=0.8)

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)

        # Both should have traces
        self.assertGreater(len(fig1.data), 0)
        self.assertGreater(len(fig2.data), 0)

    def test_pouch_to_prismatic_conversion(self):
        """Test converting PouchCell to PrismaticCell by setting prismatic encapsulation."""
        # Record original properties
        original_capacity = self.cell.reversible_capacity
        original_max_voltage = self.cell.maximum_operating_voltage
        original_min_voltage = self.cell.minimum_operating_voltage
        original_energy = self.cell.energy
        original_type = type(self.cell)

        # Verify we start as PouchCell
        self.assertIsInstance(self.cell, ocd.PouchCell)

        # Convert to prismatic encapsulation
        prismatic_enc = ocd.PrismaticEncapsulation.from_pouch(self.cell.encapsulation)
        self.cell.encapsulation = prismatic_enc

        # Verify cell type changed
        self.assertIsInstance(self.cell, ocd.PrismaticCell)
        self.assertNotEqual(type(self.cell), original_type)

        # Verify electrochemical properties preserved
        self.assertAlmostEqual(
            self.cell.reversible_capacity, original_capacity, places=1
        )
        self.assertAlmostEqual(
            self.cell.maximum_operating_voltage, original_max_voltage, places=2
        )
        self.assertAlmostEqual(
            self.cell.minimum_operating_voltage, original_min_voltage, places=2
        )
        self.assertAlmostEqual(self.cell.energy, original_energy, places=0)

        # Verify encapsulation changed
        self.assertIsInstance(self.cell.encapsulation, ocd.PrismaticEncapsulation)

    def test_hot_pressing_geometry(self):
        """Test that hot-pressing creates cavity in laminates."""
        # Check that laminates have been hot-pressed
        top_laminate = self.cell.encapsulation._top_laminate
        bottom_laminate = self.cell.encapsulation._bottom_laminate

        # Both should have cavity properties set
        self.assertIsNotNone(top_laminate._cavity_depth)
        self.assertIsNotNone(bottom_laminate._cavity_depth)

        # Top should be negative (pressed inward), bottom positive (pressed outward)
        self.assertLess(top_laminate._cavity_depth, 0)
        self.assertGreater(bottom_laminate._cavity_depth, 0)

    def test_terminal_positioning(self):
        """Test that terminals are positioned correctly."""
        cathode_terminal = self.cell.encapsulation._cathode_terminal
        anode_terminal = self.cell.encapsulation._anode_terminal

        # Both terminals should have datum set
        self.assertIsNotNone(cathode_terminal._datum)
        self.assertIsNotNone(anode_terminal._datum)

        # Terminals should be positioned at different locations
        self.assertNotEqual(cathode_terminal._datum, anode_terminal._datum)

    def test_setter_chain_consistency(self):
        """Test that multiple setter calls maintain consistency."""
        # Change multiple properties
        self.cell.side_seal_thickness = 18
        self.cell.top_seal_thickness = 18
        self.cell.bottom_seal_thickness = 18
        self.cell.clipped_tab_length = 5
        self.cell.operating_voltage_window = (2.7, 3.8)

        # Verify all properties are consistent
        self.assertAlmostEqual(self.cell.side_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.top_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.bottom_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.clipped_tab_length, 5, places=5)

        # Verify calculated properties are still valid
        self.assertIsNotNone(self.cell.energy)
        self.assertIsNotNone(self.cell.mass)
        self.assertIsNotNone(self.cell.cost)
        self.assertGreater(self.cell.reversible_capacity, 0)

    def test_add_anode_material_adjust_weights_and_serialize(self):
        """
        Test adding a second active material to anode formulation at cell level,
        adjusting weights, and serialization/deserialization.
        """
        warnings.filterwarnings("ignore")

        # Create a second anode active material
        anode_active_2 = ocd.AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        anode_active_2.specific_cost = 8
        anode_active_2.density = 1.5

        # Add second active material to the anode formulation
        self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_2 = (
            anode_active_2
        )

        # Adjust weights: set material 2 to 10%, reduce material 1 by 10%
        self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_2_weight = (
            10
        )
        original_weight = (
            self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_1_weight
        )
        self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_1_weight = (
            original_weight - 10
        )

        # Propagate changes up the hierarchy
        self.cell.reference_electrode_assembly.layup.anode.formulation = (
            self.cell.reference_electrode_assembly.layup.anode.formulation
        )
        self.cell.reference_electrode_assembly.layup.anode = (
            self.cell.reference_electrode_assembly.layup.anode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        # Verify the weights are correct
        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_1_weight,
            80,
        )
        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.anode.formulation.active_material_2_weight,
            10,
        )
        self.assertEqual(
            len(
                self.cell.reference_electrode_assembly.layup.anode.formulation._active_materials
            ),
            2,
        )

        # Serialize the cell
        serialized = self.cell.serialize()

        # Deserialize using SerializerMixin.deserialize()
        deserialized = SerializerMixin.deserialize(serialized)

        # Verify the deserialized cell has correct structure
        self.assertIsInstance(deserialized, ocd.PouchCell)
        self.assertEqual(
            deserialized.reference_electrode_assembly.layup.anode.formulation.active_material_1_weight,
            80,
        )
        self.assertEqual(
            deserialized.reference_electrode_assembly.layup.anode.formulation.active_material_2_weight,
            10,
        )
        self.assertEqual(
            len(
                deserialized.reference_electrode_assembly.layup.anode.formulation._active_materials
            ),
            2,
        )

        # Verify energy and mass are preserved
        self.assertAlmostEqual(deserialized.energy, self.cell.energy, 2)
        self.assertAlmostEqual(deserialized.mass, self.cell.mass, 2)


class TestStackedPrismaticCell(unittest.TestCase):

    def setUp(self):

        # Replicate MonoLayer setup similar to TestSimpleMonoLayer in test_layups
        cathode_active = ocd.CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = ocd.CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = ocd.PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=400,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = ocd.Cathode(
            formulation=cathode_formulation,
            mass_loading=28.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        anode_active = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        anode_active.specific_cost = 4
        anode_active.density = 2.2

        anode_formulation = ocd.AnodeFormulation(
            active_materials={anode_active: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = ocd.PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=402,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = ocd.Anode(
            formulation=anode_formulation,
            mass_loading=20.68,
            current_collector=anode_cc,
            calender_density=1.1,
            insulation_thickness=10,
        )

        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        monolayer = ocd.MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        # default stack for reuse in tests
        stack = ocd.PunchedStack(layup=monolayer, n_layers=20)

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=5.0,
            color="#00FF00",
        )

        prismatic_material = ocd.PrismaticContainerMaterial.from_database("Steel")

        lid = ocd.PrismaticLidAssembly(
            material=prismatic_material, thickness=5, fill_factor=0.8
        )

        canister = ocd.PrismaticCanister(
            material=prismatic_material,
            wall_thickness=1,
            length=85,
            width=320,
            height=415,
        )

        cathode_connector_terminal = ocd.PrismaticTerminalConnector(
            material=prismatic_material,
            thickness=2,
            width=50,
            length=40,
        )

        anode_connector_terminal = ocd.PrismaticTerminalConnector(
            material=prismatic_material,
            thickness=2,
            width=50,
            length=40,
        )

        encapsulation = ocd.PrismaticEncapsulation(
            cathode_terminal_connector=cathode_connector_terminal,
            anode_terminal_connector=anode_connector_terminal,
            lid_assembly=lid,
            canister=canister,
        )

        self.cell = ocd.PrismaticCell(
            reference_electrode_assembly=stack,
            n_electrode_assembly=6,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
            clipped_tab_length=7,
        )

    def test_basics(self):
        self.assertIsInstance(self.cell, ocd.PrismaticCell)
        self.assertAlmostEqual(self.cell.energy, 3424.14, 1)
        self.assertAlmostEqual(self.cell.mass, 24842.46, 0)
        self.assertAlmostEqual(self.cell.cost, 115.76, 1)

    def test_plots(self):

        fig1 = self.cell.plot_mass_breakdown()
        fig2 = self.cell.plot_cost_breakdown()
        fig3 = self.cell.plot_capacity_curve()
        fig4 = self.cell.plot_side_view()
        fig5 = self.cell.plot_top_down_view(opacity=0.6)

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        self.assertIsNotNone(fig3)
        self.assertIsNotNone(fig4)
        self.assertIsNotNone(fig5)

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()
        # fig5.show()

    def test_clipped_tab_length_setter(self):
        """Test clipped tab length validation and setting."""
        # Get valid range
        min_length, max_length = self.cell.clipped_tab_length_range

        # Set to valid value
        mid_length = (min_length + max_length) / 2
        self.cell.clipped_tab_length = mid_length
        self.assertAlmostEqual(self.cell.clipped_tab_length, mid_length, 2)

        # Test invalid values
        with self.assertRaises(ValueError):
            self.cell.clipped_tab_length = max_length + 10

        with self.assertRaises(ValueError):
            self.cell.clipped_tab_length = -1

    def test_clipped_tab_length_range_property(self):
        """Test that clipped tab length range is correctly calculated."""
        min_length, max_length = self.cell.clipped_tab_length_range

        # Min should be 0
        self.assertEqual(min_length, 0.0)

        # Max should be positive and less than total tab height
        self.assertGreater(max_length, 0)
        self.assertLess(max_length, 100)  # Reasonable upper bound

    def test_clipped_tab_length_reaches_the_cell_at_once(self):
        """A new clip changes the cell's mass and cost as a full recompute does."""
        self.cell.clipped_tab_length = 2
        mass, cost = self.cell.mass, self.cell.cost
        self.cell._calculate_all_properties()
        self.assertAlmostEqual(self.cell.mass, mass, places=6)
        self.assertAlmostEqual(self.cell.cost, cost, places=6)

    def test_operating_voltage_window_setter(self):
        """Test setting operating voltage window updates energy calculations."""
        original_energy = self.cell.energy

        # Set new voltage window
        new_window = (2.6, 3.7)
        self.cell.operating_voltage_window = new_window

        # Check both values updated
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2.6, 2)
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 3.7, 2)
        self.assertEqual(self.cell.operating_voltage_window, new_window)

        # Check that energy changed
        self.assertNotEqual(self.cell.energy, original_energy)

    def test_reference_electrode_assembly_setter(self):
        """Test setting reference electrode assembly triggers recalculation."""
        # Create a new stack with different properties
        new_stack = deepcopy(self.cell.reference_electrode_assembly)
        new_stack._n_layers = 25  # More layers
        new_stack._calculate_all_properties()

        original_energy = self.cell.energy

        # Set new assembly
        self.cell.reference_electrode_assembly = new_stack

        # Check that cell properties changed
        self.assertNotEqual(self.cell.energy, original_energy)
        self.assertEqual(self.cell.reference_electrode_assembly, new_stack)

    def test_electrolyte_setter(self):
        """Test setting electrolyte updates cell properties."""
        new_electrolyte = ocd.Electrolyte(
            name="New Electrolyte", specific_cost=10, density=1.3, color="#00FFFF"
        )

        original_cost = self.cell.cost

        # Set new electrolyte
        self.cell.electrolyte = new_electrolyte

        # Check that cost changed
        self.assertNotEqual(self.cell.cost, original_cost)
        self.assertEqual(self.cell.electrolyte, new_electrolyte)

    def test_electrolyte_overfill_setter(self):
        """Test setting electrolyte overfill updates electrolyte mass."""
        original_mass = self.cell.mass

        # Increase overfill
        self.cell.electrolyte_overfill = 50

        # Check that mass increased
        self.assertGreater(self.cell.mass, original_mass)
        self.assertEqual(self.cell.electrolyte_overfill, 50)

    def test_n_electrode_assembly_setter(self):
        """Test setting number of electrode assemblies."""
        original_energy = self.cell.energy

        # Increase number of assemblies
        self.cell.n_electrode_assembly = 10

        # Energy should increase (more assemblies = more capacity)
        self.assertGreater(self.cell.energy, original_energy)
        self.assertEqual(self.cell.n_electrode_assembly, 10)

    def test_side_view_legend_only_first_assembly(self):
        """Test that side view only shows legend for first assembly."""
        fig = self.cell.plot_side_view()

        # Count traces with showlegend=True
        legend_traces = [trace for trace in fig.data if trace.showlegend]

        # Should have some legend entries, but not duplicated for each assembly
        self.assertGreater(len(legend_traces), 0)

        # Get all trace names
        trace_names = [trace.name for trace in fig.data if trace.name]

        # Check for duplicates - there should be some traces with same name but showlegend=False
        self.assertEqual(self.cell.n_electrode_assembly, 6)

    def test_top_down_view_opacity(self):
        """Test that top-down view applies opacity correctly."""
        # Get view with different opacity values
        fig1 = self.cell.plot_top_down_view(opacity=0.3)
        fig2 = self.cell.plot_top_down_view(opacity=0.8)

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)

        # Both should have traces
        self.assertGreater(len(fig1.data), 0)
        self.assertGreater(len(fig2.data), 0)

    def test_setter_chain_consistency(self):
        """Test that multiple setter calls maintain consistency."""
        # Change multiple properties
        self.cell.side_seal_thickness = 18
        self.cell.top_seal_thickness = 18
        self.cell.bottom_seal_thickness = 18
        self.cell.clipped_tab_length = 5
        self.cell.operating_voltage_window = (2.7, 3.8)

        # Verify all properties are consistent
        self.assertAlmostEqual(self.cell.side_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.top_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.bottom_seal_thickness, 18, places=5)
        self.assertAlmostEqual(self.cell.clipped_tab_length, 5, places=5)

        # Verify calculated properties are still valid
        self.assertIsNotNone(self.cell.energy)
        self.assertIsNotNone(self.cell.mass)
        self.assertIsNotNone(self.cell.cost)
        self.assertGreater(self.cell.reversible_capacity, 0)

    def test_encapsulation_parameter_setters(self):

        fig1 = self.cell.plot_side_view()

        self.cell.encapsulation.canister.height = 600
        self.cell.encapsulation.canister = self.cell.encapsulation.canister
        self.cell.encapsulation = self.cell.encapsulation
        fig2 = self.cell.plot_side_view()

        self.cell.encapsulation.canister.length = 160
        self.cell.encapsulation.canister = self.cell.encapsulation.canister
        self.cell.encapsulation = self.cell.encapsulation
        fig3 = self.cell.plot_side_view()

        # fig1.show(renderer="browser")
        # fig2.show(renderer="browser")
        # fig3.show(renderer="browser")

    def test_assembly_orientation_setter(self):

        fig1 = self.cell.plot_top_down_view()

        self.cell.reference_electrode_assembly.layup.electrode_orientation = (
            "transverse"
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        fig2 = self.cell.plot_top_down_view()

        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)

        # fig1.show()
        # fig2.show()

    def test_electrode_orientation_propagation_to_connector_orientation(self):
        """Test that changing electrode_orientation on layup propagates to encapsulation connector_orientation via propagate_changes()."""
        from steer_opencell_design.Constructions.Layups.Base import ElectrodeOrientation
        from steer_opencell_design.Components.Containers.Prismatic import (
            ConnectorOrientation,
        )

        # Verify initial state - should be LONGITUDINAL by default
        self.assertEqual(
            self.cell.reference_electrode_assembly.layup._electrode_orientation,
            ElectrodeOrientation.LONGITUDINAL,
        )
        self.assertEqual(
            self.cell.encapsulation._connector_orientation,
            ConnectorOrientation.LONGITUDINAL,
        )

        # Record original canister dimensions
        original_width = self.cell.encapsulation.canister.width
        original_height = self.cell.encapsulation.canister.height

        # Change electrode orientation on layup and propagate changes
        self.cell.reference_electrode_assembly.layup.electrode_orientation = (
            ElectrodeOrientation.TRANSVERSE
        )
        self.cell.reference_electrode_assembly.layup.propagate_changes()

        # Verify encapsulation connector orientation was updated
        self.assertEqual(
            self.cell.encapsulation._connector_orientation,
            ConnectorOrientation.TRANSVERSE,
        )

        # Verify canister dimensions were swapped
        self.assertAlmostEqual(
            self.cell.encapsulation.canister.width, original_height, places=1
        )
        self.assertAlmostEqual(
            self.cell.encapsulation.canister.height, original_width, places=1
        )

        # Change back to LONGITUDINAL
        self.cell.reference_electrode_assembly.layup.electrode_orientation = (
            ElectrodeOrientation.LONGITUDINAL
        )
        self.cell.reference_electrode_assembly.layup.propagate_changes()

        # Verify it changed back
        self.assertEqual(
            self.cell.encapsulation._connector_orientation,
            ConnectorOrientation.LONGITUDINAL,
        )

    def test_prismatic_to_pouch_conversion(self):
        """Test converting PrismaticCell to PouchCell by setting pouch encapsulation."""
        # Record original properties
        original_capacity = self.cell.reversible_capacity
        original_max_voltage = self.cell.maximum_operating_voltage
        original_min_voltage = self.cell.minimum_operating_voltage
        original_energy = self.cell.energy
        original_type = type(self.cell)

        # Verify we start as PrismaticCell
        self.assertIsInstance(self.cell, ocd.PrismaticCell)

        # Convert to pouch encapsulation
        pouch_enc = ocd.PouchEncapsulation.from_prismatic(self.cell.encapsulation)
        self.cell.encapsulation = pouch_enc

        # Verify cell type changed
        self.assertIsInstance(self.cell, ocd.PouchCell)
        self.assertNotEqual(type(self.cell), original_type)

        # Verify electrochemical properties preserved
        self.assertAlmostEqual(
            self.cell.reversible_capacity, original_capacity, places=1
        )
        self.assertAlmostEqual(
            self.cell.maximum_operating_voltage, original_max_voltage, places=2
        )
        self.assertAlmostEqual(
            self.cell.minimum_operating_voltage, original_min_voltage, places=2
        )
        self.assertAlmostEqual(self.cell.energy, original_energy, places=0)

        # Verify encapsulation changed
        self.assertIsInstance(self.cell.encapsulation, ocd.PouchEncapsulation)


class TestFlatJellyRollPrismatic(unittest.TestCase):

    def setUp(self):

        import steer_opencell_design as ocd

        conductive_additive = ocd.ConductiveAdditive.from_database("Super P")
        binder = ocd.Binder.from_database("PVDF")
        insulation = ocd.InsulationMaterial.from_database("Aluminium Oxide, 95%")
        current_collector_material = ocd.CurrentCollectorMaterial.from_database(
            "Aluminum"
        )
        separator_material = ocd.SeparatorMaterial.from_database("Polyethylene")
        tape_material = ocd.TapeMaterial.from_database("Kapton")
        prismatic_material = ocd.PrismaticContainerMaterial.from_database("Steel")

        cathode_current_collector = ocd.TablessCurrentCollector(
            material=current_collector_material,
            width=130,
            length=3200,
            coated_width=125,
            insulation_width=2.5,
            thickness=13.5,
        )

        cathode_active_material = ocd.CathodeMaterial.from_database("NFPP")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )

        my_cathode = ocd.Cathode(
            formulation=cathode_formulation,
            current_collector=cathode_current_collector,
            calender_density=2.53,
            mass_loading=20,
            insulation_material=insulation,
            insulation_thickness=3,
        )

        anode_current_collector = ocd.TablessCurrentCollector(
            material=current_collector_material,
            width=133,
            length=3250,
            coated_width=128,
            insulation_width=2.5,
            thickness=13.5,
        )

        anode_active_material = ocd.AnodeMaterial.from_database(
            "Hard Carbon (Vendor A)"
        )

        anode_formulation = ocd.AnodeFormulation(
            active_materials={anode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )

        my_anode = ocd.Anode(
            formulation=anode_formulation,
            current_collector=anode_current_collector,
            calender_density=1.1,
            mass_loading=8,
            insulation_material=insulation,
            insulation_thickness=3,
        )

        top_separator = ocd.Separator(
            material=separator_material, thickness=12, width=127, length=3600
        )

        bottom_serparator = ocd.Separator(
            material=separator_material,
            thickness=12,
            width=127,
            length=3600,
        )

        my_layup = ocd.Laminate(
            anode=my_anode,
            cathode=my_cathode,
            top_separator=top_separator,
            bottom_separator=bottom_serparator,
            name="CBAK-32140NS",
        )

        mandrel = ocd.FlatMandrel(length=500, width=60, height=5)

        tape = ocd.Tape(material=tape_material, thickness=30, width=130)

        jellyroll = ocd.FlatWoundJellyRoll(
            laminate=my_layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=30,
            collector_tab_crumple_factor=50,
        )

        electrolyte = ocd.Electrolyte(
            name="1M NaPF6 in EC:PC:DMC (1:1:1 wt%)",
            density=1.2,
            specific_cost=40,
            color="#FF9D00",
        )

        cathode_terminal_connector = ocd.PrismaticTerminalConnector(
            material=prismatic_material, thickness=2, width=65, length=80
        )

        anode_terminal_connector = ocd.PrismaticTerminalConnector(
            material=prismatic_material, thickness=2, width=65, length=80
        )

        lid_assembly = ocd.PrismaticLidAssembly(
            material=prismatic_material,
            thickness=8,
        )

        canister = ocd.PrismaticCanister(
            material=prismatic_material,
            width=138,
            length=74,
            height=91,
            wall_thickness=1,
        )

        encapsulation = ocd.PrismaticEncapsulation(
            canister=canister,
            cathode_terminal_connector=cathode_terminal_connector,
            anode_terminal_connector=anode_terminal_connector,
            lid_assembly=lid_assembly,
            connector_orientation="transverse",
        )

        self.cell = ocd.PrismaticCell(
            reference_electrode_assembly=jellyroll,
            electrolyte=electrolyte,
            electrolyte_overfill=10,
            encapsulation=encapsulation,
            n_electrode_assembly=4,
            operating_voltage_window=(2, 3.96),
            name="NFM111 Prismatic Cell",
        )

    def test_basics(self):
        self.assertTrue(type(self.cell) is ocd.PrismaticCell)

    def test_plots(self):
        fig1 = self.cell.plot_top_down_view()
        fig2 = self.cell.plot_side_view()
        fig3 = self.cell.plot_capacity_curve()
        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_active_material_cutoff_voltage_setter(self):

        # ``places=1`` (10 mAh) accommodates the Phase-3 segmented analytic
        # spiral integrator's ~0.01% drift relative to the legacy adaptive-RK
        # baseline that originally pinned these values.
        self.assertAlmostEqual(self.cell.irreversible_capacity, 72.65, places=1)
        # 58.82 before 1.8.1, when NFPP's truncated discharge gave back more than
        # its charge put in
        self.assertAlmostEqual(self.cell.reversible_capacity, 58.08, places=1)
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2.0, places=5)
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 3.96, places=5)

        fig1 = self.cell.plot_capacity_curve()
        self.assertIsNotNone(fig1)

        # change the active material
        new_active_material = ocd.CathodeMaterial.from_database("NFM111 (Vendor C)")
        self.cell.reference_electrode_assembly.layup.cathode.formulation.active_materials = {
            new_active_material: 95
        }
        self.cell.reference_electrode_assembly.layup.cathode.formulation = (
            self.cell.reference_electrode_assembly.layup.cathode.formulation
        )
        self.cell.reference_electrode_assembly.layup.cathode = (
            self.cell.reference_electrode_assembly.layup.cathode
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        fig2 = self.cell.plot_capacity_curve()
        self.assertIsNotNone(fig2)

        # ``places=1`` (10 mAh) accommodates the 0.01% drift introduced
        # by the Phase-3 segmented analytic spiral integrator vs the legacy
        # adaptive-RK baseline that originally pinned these capacity values.
        self.assertAlmostEqual(self.cell.irreversible_capacity, 70.24, places=1)
        self.assertAlmostEqual(self.cell.reversible_capacity, 54.98, places=1)
        self.assertAlmostEqual(self.cell.minimum_operating_voltage, 2, places=5)
        self.assertAlmostEqual(self.cell.maximum_operating_voltage, 3.96, places=1)

        # fig1.show()
        # fig2.show()

    def test_separator_material_setter(self):

        new_separator_material = ocd.SeparatorMaterial(
            name="Cellulose",
            specific_cost=1,
            density=0.8,
            color="#FDFDB7",
            porosity=30,
        )

        self.cell.reference_electrode_assembly.layup.top_separator.material = (
            new_separator_material
        )
        self.cell.reference_electrode_assembly.layup.bottom_separator.material = (
            new_separator_material
        )
        self.cell.reference_electrode_assembly.layup = (
            self.cell.reference_electrode_assembly.layup
        )
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        self.assertEqual(
            self.cell.reference_electrode_assembly.layup.top_separator.material.name,
            "Cellulose",
        )

    def test_turn_to_notch_aligned(self):
        """
        Test to turn this from a prismatic with tabless current collectors to one with tabbed with the notches aligned
        """
        figure1 = self.cell.plot_top_down_view()
        self.assertIsNotNone(figure1)

        notched_current_collector = ocd.NotchedCurrentCollector.from_tabless(self.cell.reference_electrode_assembly.layup.cathode.current_collector)
        self.cell.reference_electrode_assembly.layup.cathode.current_collector = notched_current_collector
        self.cell.reference_electrode_assembly.layup.cathode.current_collector.propagate_changes()
        self.cell.reference_electrode_assembly.cathode_notch_alignment_position = 28
        self.cell.reference_electrode_assembly.propagate_changes()

        figure2 = self.cell.plot_top_down_view()
        self.assertIsNotNone(figure2)

        notched_current_collector = ocd.NotchedCurrentCollector.from_tabless(self.cell.reference_electrode_assembly.layup.anode.current_collector)
        self.cell.reference_electrode_assembly.layup.anode.current_collector = notched_current_collector
        self.cell.reference_electrode_assembly.layup.anode.current_collector.propagate_changes()
        self.cell.reference_electrode_assembly.anode_notch_alignment_position = 28
        self.cell.reference_electrode_assembly.propagate_changes()

        figure3 = self.cell.plot_top_down_view()
        self.assertIsNotNone(figure3)

        # figure1.show(renderer="browser")
        # figure2.show(renderer="browser")
        # figure3.show(renderer="browser")

    def test_convert_to_aligned_notches(self):
        """One jelly-roll call replaces both tabless collectors and aligns them."""
        figure1 = self.cell.plot_top_down_view()
        mass_before = self.cell.mass
        cost_before = self.cell.cost

        self.cell.reference_electrode_assembly.convert_to_aligned_notches(position=None, tab_width=None, electrodes=["anode", "cathode"])

        self.assertNotAlmostEqual(self.cell.mass, mass_before, places=6)
        self.assertNotAlmostEqual(self.cell.cost, cost_before, places=6)
        figure2 = self.cell.plot_top_down_view()
        self.assertIsNotNone(figure2)

        # figure1.show(renderer="browser")
        # figure2.show(renderer="browser")

    def test_convert_to_aligned_notches_and_then_longitudinal(self):

        figure1 = self.cell.plot_top_down_view()

        self.cell.reference_electrode_assembly.convert_to_aligned_notches(position=None, tab_width=None, electrodes=["anode", "cathode"])

        figure2 = self.cell.plot_top_down_view()
        self.assertIsNotNone(figure2)

        self.cell.reference_electrode_assembly.layup.electrode_orientation = "longitudinal"
        self.cell.reference_electrode_assembly.layup.propagate_changes()
        figure3 = self.cell.plot_top_down_view()

        # figure1.show(renderer="browser")
        # figure2.show(renderer="browser")
        # figure3.show(renderer="browser")

    def test_connector_orientation_flips_the_electrodes(self):
        """Driving orientation from the encapsulation must move the anode tab.

        Regression: the setter used to assign the layup's private orientation
        enum directly, bypassing the property setter that performs the y-flip,
        so the reported orientation and the built geometry disagreed.
        """
        roll = self.cell.reference_electrode_assembly
        roll.convert_to_aligned_notches()
        self.assertTrue(
            roll._collector_tab_extends_positive_y(
                roll.layup.cathode.current_collector
            )
        )
        self.assertFalse(
            roll._collector_tab_extends_positive_y(
                roll.layup.anode.current_collector
            )
        )

        self.cell.encapsulation.connector_orientation = "longitudinal"
        self.cell.encapsulation = self.cell.encapsulation

        self.assertEqual(
            roll.layup.electrode_orientation.value, "longitudinal"
        )
        # Both tabs now protrude from the same edge -- the geometry, not just
        # the enum, has followed the connector.
        for name in ("cathode", "anode"):
            with self.subTest(electrode=name):
                self.assertTrue(
                    roll._collector_tab_extends_positive_y(
                        getattr(roll.layup, name).current_collector
                    )
                )

    def test_convert_to_aligned_notches_rejects_infeasible_requests(self):
        """A request that cannot be aligned must leave the layup untouched."""
        roll = self.cell.reference_electrode_assembly

        # 61.6 mm of straight section cannot hold an 80 mm tab anywhere.
        with self.assertRaisesRegex(ValueError, "cannot be aligned"):
            roll.convert_to_aligned_notches(tab_width=80.0)

        # from_tabless starts at a 50 mm tab, leaving a 25.00-36.60 mm window.
        with self.assertRaisesRegex(ValueError, "25.00 to 36.60 mm"):
            roll.convert_to_aligned_notches(position=5.0)

        self.assertIsInstance(
            roll.layup.cathode.current_collector, ocd.TablessCurrentCollector
        )
        self.assertIsNone(roll.cathode_notch_alignment_position)


class TestFlatJellyRollPouch(unittest.TestCase):
    """A flat-wound jelly roll with aligned notches inside a pouch.

    The roll is the one from ``TestFlatJellyRollPrismatic``, converted to
    notched collectors whose notches align into a single tab stack, and the
    encapsulation is the laminate-film one from ``TestStackedPouchCell``. A
    pouch is the natural home for that roll: the aligned notches present one
    welded tab stack per electrode, which is exactly what a pouch terminal
    expects, so the combination should build and report geometry like any
    other cell.
    """

    def setUp(self):

        import steer_opencell_design as ocd

        conductive_additive = ocd.ConductiveAdditive.from_database("Super P")
        binder = ocd.Binder.from_database("PVDF")
        insulation = ocd.InsulationMaterial.from_database("Aluminium Oxide, 95%")
        current_collector_material = ocd.CurrentCollectorMaterial.from_database(
            "Aluminum"
        )
        separator_material = ocd.SeparatorMaterial.from_database("Polyethylene")
        tape_material = ocd.TapeMaterial.from_database("Kapton")

        cathode_current_collector = ocd.TablessCurrentCollector(
            material=current_collector_material,
            width=130,
            length=3200,
            coated_width=125,
            insulation_width=2.5,
            thickness=13.5,
        )

        cathode_active_material = ocd.CathodeMaterial.from_database("NFPP")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )

        my_cathode = ocd.Cathode(
            formulation=cathode_formulation,
            current_collector=cathode_current_collector,
            calender_density=2.53,
            mass_loading=20,
            insulation_material=insulation,
            insulation_thickness=3,
        )

        anode_current_collector = ocd.TablessCurrentCollector(
            material=current_collector_material,
            width=133,
            length=3250,
            coated_width=128,
            insulation_width=2.5,
            thickness=13.5,
        )

        anode_active_material = ocd.AnodeMaterial.from_database(
            "Hard Carbon (Vendor A)"
        )

        anode_formulation = ocd.AnodeFormulation(
            active_materials={anode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )

        my_anode = ocd.Anode(
            formulation=anode_formulation,
            current_collector=anode_current_collector,
            calender_density=1.1,
            mass_loading=8,
            insulation_material=insulation,
            insulation_thickness=3,
        )

        top_separator = ocd.Separator(
            material=separator_material, thickness=12, width=127, length=3600
        )

        bottom_separator = ocd.Separator(
            material=separator_material, thickness=12, width=127, length=3600
        )

        my_layup = ocd.Laminate(
            anode=my_anode,
            cathode=my_cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
            name="CBAK-32140NS",
        )

        mandrel = ocd.FlatMandrel(length=500, width=60, height=5)

        tape = ocd.Tape(material=tape_material, thickness=30, width=130)

        jellyroll = ocd.FlatWoundJellyRoll(
            laminate=my_layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=30,
            collector_tab_crumple_factor=50,
        )

        # The point of the fixture: discrete notches, aligned so that every
        # turn's notch lands on the same straight-section position and they
        # stack into one tab per electrode.
        jellyroll.convert_to_aligned_notches(tab_width=30)

        top_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        bottom_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        cathode_terminal = ocd.PouchTerminal(
            material=current_collector_material,
            thickness=2,
            width=50,
            length=40,
        )

        anode_terminal = ocd.PouchTerminal(
            material=current_collector_material,
            thickness=2,
            width=50,
            length=40,
        )

        encapsulation = ocd.PouchEncapsulation(
            top_laminate=top_laminate_sheet,
            bottom_laminate=bottom_laminate_sheet,
            cathode_terminal=cathode_terminal,
            anode_terminal=anode_terminal,
            width=150,
            height=160,
        )

        electrolyte = ocd.Electrolyte(
            name="1M NaPF6 in EC:PC:DMC (1:1:1 wt%)",
            density=1.2,
            specific_cost=40,
            color="#FF9D00",
        )

        self.cell = ocd.PouchCell(
            reference_electrode_assembly=jellyroll,
            n_electrode_assembly=1,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=10,
            clipped_tab_length=2,
            operating_voltage_window=(2, 3.96),
            name="NFPP Flat Wound Pouch Cell",
        )

    def test_basics(self):
        self.assertIsInstance(self.cell, ocd.PouchCell)
        self.assertIsInstance(
            self.cell.reference_electrode_assembly, ocd.FlatWoundJellyRoll
        )

    def test_the_roll_keeps_its_aligned_notches(self):
        roll = self.cell.reference_electrode_assembly

        for electrode_name in ("cathode", "anode"):
            collector = getattr(roll.layup, electrode_name).current_collector
            self.assertIsInstance(collector, ocd.NotchedCurrentCollector)
            self.assertIsNotNone(
                getattr(roll, f"{electrode_name}_notch_alignment_position")
            )
            self.assertGreater(len(collector.tab_center_positions), 1)

    def test_quantities(self):
        self.assertGreater(self.cell.mass, 0)
        self.assertGreater(self.cell.volume, 0)
        self.assertGreater(self.cell.cost, 0)
        self.assertGreater(self.cell.energy, 0)

    def test_plots(self):
        figure1 = self.cell.plot_side_view()
        figure2 = self.cell.plot_top_down_view()
        figure3 = self.cell.plot_capacity_curve()
        figure4 = self.cell.plot_mass_breakdown()
        figure5 = self.cell.plot_cost_breakdown()

        self.assertIsNotNone(figure1)
        self.assertIsNotNone(figure2)
        self.assertIsNotNone(figure3)
        self.assertIsNotNone(figure4)
        self.assertIsNotNone(figure5)

        # figure1.show(renderer="browser")
        # figure2.show(renderer="browser")
        # figure3.show(renderer="browser")
        # figure4.show(renderer="browser")
        # figure5.show(renderer="browser")

    def test_serialization(self):
        serialized = self.cell.serialize()
        deserialized = ocd.PouchCell.deserialize(serialized)
        self.assertIsInstance(
            deserialized.reference_electrode_assembly, ocd.FlatWoundJellyRoll
        )

    def test_the_pouch_is_sized_from_the_roll_not_the_layup_sheet(self):
        """The footprint is the pressed racetrack, not the foil's width.

        For this roll they are nothing alike -- a 125 mm layup sheet winds into
        a 79.83 mm wide racetrack -- so sizing from the wrong one is obvious in
        the numbers rather than a rounding difference.
        """
        roll = self.cell.reference_electrode_assembly
        encapsulation = self.cell.encapsulation

        self.assertAlmostEqual(
            encapsulation.width,
            roll.width + 2 * self.cell.side_seal_thickness,
            places=6,
        )
        self.assertNotAlmostEqual(encapsulation.width, roll.layup.width, places=0)

    def test_terminals_sit_on_the_aligned_notch_stack(self):
        """Each terminal lands on its tab, not off in the unwound foil.

        A notch centre is a distance along the UNWOUND foil (thousands of mm);
        read as a position it puts the terminal far outside the cell and
        inflates the cell volume several times over. Regression for that.
        """
        roll = self.cell.reference_electrode_assembly
        half_width = roll.width / 2

        for electrode_name in ("cathode", "anode"):
            terminal = getattr(self.cell.encapsulation, f"{electrode_name}_terminal")
            terminal_x = terminal.datum[0]

            self.assertAlmostEqual(
                terminal_x, roll.notch_alignment_center_x(electrode_name), places=6
            )
            self.assertLessEqual(abs(terminal_x), half_width)

    def test_terminals_follow_the_electrode_orientation(self):
        """Transverse puts the terminals on opposite edges, longitudinal on one."""

        def terminal_y(electrode_name):
            return getattr(
                self.cell.encapsulation, f"{electrode_name}_terminal"
            ).datum[1]

        # The fixture is transverse: the tabs leave from opposite foil edges.
        self.assertGreater(terminal_y("cathode"), 0)
        self.assertLess(terminal_y("anode"), 0)

        roll = self.cell.reference_electrode_assembly
        roll.layup.electrode_orientation = "longitudinal"
        roll.layup = roll.layup
        self.cell.reference_electrode_assembly = self.cell.reference_electrode_assembly

        self.assertGreater(terminal_y("cathode"), 0)
        self.assertGreater(terminal_y("anode"), 0)

    def test_terminals_meet_the_crumpled_tab_at_any_clip_length(self):
        """Winding crumples the tab, so the terminal has to meet it lower.

        The notch stack stands (1 - crumple_factor) of its cut height off the
        foil edge. Placing the terminal at the CUT height floated it clear of
        the tab by crumple x tab_height -- invisible at the default clip,
        growing every time the clip was lengthened, and leaving the terminal
        apparently unconnected inside the sealed area.
        """
        roll = self.cell.reference_electrode_assembly

        for clip in (0.5, 2.0, 4.0):
            with self.subTest(clipped_tab_length=clip):
                self.cell.clipped_tab_length = clip
                built = self.cell.electrode_assemblies[0]

                for electrode_name in ("cathode", "anode"):
                    terminal = getattr(
                        self.cell.encapsulation, f"{electrode_name}_terminal"
                    )
                    tip = built.tab_tip_y(electrode_name) * M_TO_MM
                    half_terminal = terminal.length / 2
                    near_edge = (
                        terminal.datum[1] - half_terminal
                        if built.tab_extends_positive_y(electrode_name)
                        else terminal.datum[1] + half_terminal
                    )
                    self.assertAlmostEqual(near_edge, tip, places=6)

                # The crumple is real, not a rounding difference: at 50% it
                # halves the tab the terminal has to reach.
                collector = built.layup.cathode.current_collector
                foil_edge = (
                    collector._datum[1] + collector._y_foil_length / 2
                ) * M_TO_MM
                self.assertAlmostEqual(
                    built.tab_tip_y("cathode") * M_TO_MM - foil_edge,
                    clip * (1 - roll.collector_tab_crumple_factor / 100),
                    places=6,
                )

    def test_the_pouch_tracks_the_roll_not_the_unwound_foil(self):
        """Clipping the tabs must not grow the pouch past the roll it holds.

        A roll's collector foil coordinates describe the UNWOUND sheet, whose
        tabs stand at full cut height in a frame the wound cell never occupies.
        Sizing from those grew the pouch 3 mm beyond the roll at a 4 mm clip.
        """
        expected = (
            self.cell.reference_electrode_assembly.height
            + self.cell.top_seal_thickness
            + self.cell.bottom_seal_thickness
        )

        for clip in (0.5, 2.0, 4.0):
            with self.subTest(clipped_tab_length=clip):
                self.cell.clipped_tab_length = clip
                self.assertAlmostEqual(self.cell.encapsulation.height, expected, places=6)

    def test_the_top_down_view_draws_the_roll_not_the_unwound_laminate(self):
        """The figure is of the cell, so it spans the cell.

        Plotting the layup instead draws the 3.2 m unwound sheet with the pouch
        squeezed into the far left of it -- correct for a stack, whose layup IS
        its footprint, and nonsense for a roll.
        """
        import numpy as np

        figure = self.cell.plot_top_down_view()
        xs = [
            float(value)
            for trace in figure.data
            if getattr(trace, "x", None) is not None
            for value in np.asarray(trace.x, dtype=float).ravel()
            if np.isfinite(value)
        ]

        span = max(xs) - min(xs)
        self.assertAlmostEqual(span, self.cell.encapsulation.width, places=3)
        self.assertLess(span, self.cell.reference_electrode_assembly.layup.length / 10)

    def test_clipping_shortens_the_notches(self):
        """A pouch clips its tabs, and a roll's notches are its tabs.

        The clip lands on the built assemblies, not on the reference one --
        ``_make_assemblies`` deep-copies before ``_clip_tabs`` runs, and those
        copies are what the encapsulation is sized and positioned against.
        """
        built = self.cell.electrode_assemblies[0]
        self.assertAlmostEqual(
            built.layup.cathode.current_collector.tab_height,
            self.cell.clipped_tab_length,
            places=6,
        )

        self.cell.clipped_tab_length = 1.0

        built = self.cell.electrode_assemblies[0]
        collector = built.layup.cathode.current_collector
        self.assertAlmostEqual(collector.tab_height, 1.0, places=6)
        # The notches survive the clip rather than being dropped.
        self.assertTrue(built.notches_aligned)
        self.assertGreater(len(collector.tab_center_positions), 1)


class TestFlatJellyRollPouchRequiresAlignedNotches(unittest.TestCase):
    """A pouch needs one tab stack per electrode to weld its terminals to.

    Constructing one directly is an explicit request and is refused when the
    roll cannot satisfy it; converting an existing cell's encapsulation is a
    "make this a pouch" instruction, so it satisfies the requirement instead.
    """

    def setUp(self):
        self.prismatic = TestFlatJellyRollPrismatic("test_basics")
        self.prismatic.setUp()
        self.cell = self.prismatic.cell

    def _pouch_encapsulation(self):
        return ocd.PouchEncapsulation.from_prismatic(self.cell.encapsulation)

    def test_constructing_with_unaligned_notches_is_refused(self):
        roll = self.cell.reference_electrode_assembly
        self.assertFalse(roll.notches_aligned)

        with self.assertRaisesRegex(ValueError, "notches are aligned"):
            ocd.PouchCell(
                reference_electrode_assembly=roll,
                n_electrode_assembly=1,
                encapsulation=self._pouch_encapsulation(),
                electrolyte=self.cell.electrolyte,
            )

    def test_converting_the_encapsulation_aligns_them(self):
        roll = self.cell.reference_electrode_assembly
        self.assertFalse(roll.notches_aligned)

        self.cell.encapsulation = self._pouch_encapsulation()

        self.assertIsInstance(self.cell, ocd.PouchCell)
        roll = self.cell.reference_electrode_assembly
        self.assertTrue(roll.notches_aligned)
        for electrode_name in ("cathode", "anode"):
            self.assertAlmostEqual(
                getattr(roll, f"{electrode_name}_notch_alignment_position"),
                roll.default_notch_alignment_position(electrode_name),
                places=6,
            )
        self.assertGreater(self.cell.energy, 0)


class TestFlexFrameCell(unittest.TestCase):

    def setUp(self):

        from steer_core.Constants.Units import UM_TO_MM

        ####################
        # Parameters Setup #
        ####################

        CELL_WIDTH = 65.4  # mm
        CELL_HEIGHT = 84.5  # mm
        CELL_THICKNESS = 4.6  # mm

        LAMINATE_THICKNESS = 200  # microns

        FLEXFRAME_WIDTH = CELL_WIDTH - (LAMINATE_THICKNESS * UM_TO_MM * 2)  # mm
        FLEXFRAME_HEIGHT = CELL_HEIGHT - (LAMINATE_THICKNESS * UM_TO_MM * 2)  # mm
        FLEXFRAME_THICKNESS = CELL_THICKNESS - (LAMINATE_THICKNESS * UM_TO_MM * 2)  # mm
        FLEXFRAME_BORDER_THICKNESS = 2  # mm
        FLEXFRAME_TOP_BORDER_THICKNESS = 10  # mm
        FLEXFRAME_CUTOUT_HEIGHT = (
            FLEXFRAME_HEIGHT - FLEXFRAME_TOP_BORDER_THICKNESS
        )  # mm

        PEEK_DENSITY = 1.3  # g/cm3
        PEEK_SPECIFIC_COST = 12  # $/kg

        TERMINAL_THICKNESS = 0.5  # mm
        TERMINAL_WIDTH = 10  # mm
        TERMINAL_LENGTH = 10  # mm

        LAMINATE_AREAL_COST = 0.02  # $/cm2
        LAMINATE_DENSITY = 1.4  # g/cm3
        LAMINATE_THICKNESS = 200  # microns

        STACK_WIDTH = FLEXFRAME_WIDTH - 2 * FLEXFRAME_BORDER_THICKNESS  # mm
        STACK_HEIGHT = FLEXFRAME_CUTOUT_HEIGHT  # mm
        ELECTROLYTE_TO_ANODE_OVERHGANG = 1  # mm
        ANODE_TO_CATHODE_OVERHANG = 1  # mm

        ANODE_WIDTH = STACK_WIDTH - 2 * ELECTROLYTE_TO_ANODE_OVERHGANG  # mm
        ANODE_HEIGHT = STACK_HEIGHT - 2 * ELECTROLYTE_TO_ANODE_OVERHGANG  # mm
        CATHODE_WIDTH = ANODE_WIDTH - 2 * ANODE_TO_CATHODE_OVERHANG  # mm
        CATHODE_HEIGHT = ANODE_HEIGHT - 2 * ANODE_TO_CATHODE_OVERHANG  # mm
        STACK_THICKNESS = FLEXFRAME_THICKNESS  # mm
        TAB_HEIGHT = 8  # mm
        CATHODE_TAB_POSITION = CATHODE_WIDTH / 4  # mm
        ANODE_TAB_POSITION = ANODE_WIDTH / 4  # mm
        TAB_WIDTH = 16  # mm

        CATHODE_CURRENT_COLLECTOR_THICKNESS = 12  # mm
        ANODE_CURRENT_COLLECTOR_THICKNESS = 8  # mm

        ACTIVE_MATERIAL_FRACTION = 95
        BINDER_FRACTION = 2.5
        CONDUCTIVE_ADDITIVE_FRACTION = 2.5

        CATHODE_CALENDER_DENSITY = 3.1  # g/cm3
        CATHODE_MASS_LOADING = 30  # mg/cm2
        LITHIUM_MASS_LOADING = 2.1  # mg/cm2

        LLZO_THICKNESS = 50  # microns

        ALUMINUM_DENSITY = 2.7  # g/cm3
        COPPER_DENSITY = 8.96  # g/cm3
        NMC_DENSITY = 4.75 / 1.08  # g/cm3 adjusted for delithiation
        BINDER_DENSITY = 1.78  # g/cm3
        CONDUCTIVE_ADDITIVE_DENSITY = 2.0  # g/cm3
        LITHIUM_DENSITY = 0.534  # g/cm3
        LLZO_DENSITY = 5.1  # g/cm3
        CATHOLYTE_DENSITY = 1.3  # g/cm3

        ALUMINUM_SPECIFIC_COST = 5.0  # $/kg
        COPPER_SPECIFIC_COST = 9.0  # $/kg
        NMC_SPECIFIC_COST = 25.0 * 1.08  # $/kg adjusted for delithiation
        BINDER_SPECIFIC_COST = 10.0  # $/kg
        CONDUCTIVE_ADDITIVE_SPECIFIC_COST = 15.0  # $/kg
        LITHIUM_SPECIFIC_COST = 0  # $/kg
        LLZO_SPECIFIC_COST = 50.0  # $/kg
        CATHOLYTE_SPECIFIC_COST = 20.0  # $/kg

        #####################################
        # Make the flex frame encapsulation #
        #####################################

        material = ocd.FlexFrameMaterial(
            name="PEEK", density=PEEK_DENSITY, specific_cost=PEEK_SPECIFIC_COST
        )

        frame = ocd.FlexFrame(
            material=material,
            width=FLEXFRAME_WIDTH,
            height=FLEXFRAME_HEIGHT,
            border_thickness=FLEXFRAME_BORDER_THICKNESS,
            cutout_height=FLEXFRAME_CUTOUT_HEIGHT,
            thickness=FLEXFRAME_THICKNESS,
        )

        terminal_material = ocd.PrismaticContainerMaterial.from_database("Aluminum")

        cathode_terminal = ocd.PouchTerminal(
            material=terminal_material,
            thickness=TERMINAL_THICKNESS,
            width=TERMINAL_WIDTH,
            length=TERMINAL_LENGTH,
        )

        anode_terminal = ocd.PouchTerminal(
            material=terminal_material,
            thickness=TERMINAL_THICKNESS,
            width=TERMINAL_WIDTH,
            length=TERMINAL_LENGTH,
        )

        laminate = ocd.LaminateSheet(
            areal_cost=LAMINATE_AREAL_COST,
            density=LAMINATE_DENSITY,
            thickness=LAMINATE_THICKNESS,
        )

        encapsulation = ocd.FlexFrameEncapsulation(
            flex_frame=frame,
            cathode_terminal=cathode_terminal,
            anode_terminal=anode_terminal,
            laminate_sheet=laminate,
        )

        ####################
        # Make the cathode #
        ####################

        cathode_current_collector_material = ocd.CurrentCollectorMaterial.from_database(
            "Aluminum"
        )
        cathode_current_collector_material.density = ALUMINUM_DENSITY
        cathode_current_collector_material.specific_cost = ALUMINUM_SPECIFIC_COST

        cathode_current_collector = ocd.PunchedCurrentCollector(
            material=cathode_current_collector_material,
            width=CATHODE_WIDTH,
            height=CATHODE_HEIGHT,
            tab_height=TAB_HEIGHT,
            tab_position=CATHODE_TAB_POSITION,
            tab_width=TAB_WIDTH,
            thickness=CATHODE_CURRENT_COLLECTOR_THICKNESS,
        )

        cathode_active_material = ocd.CathodeMaterial.from_database("NMC811")
        cathode_active_material.density = NMC_DENSITY
        cathode_active_material.specific_cost = NMC_SPECIFIC_COST

        binder = ocd.Binder.from_database("PVDF")
        binder.density = BINDER_DENSITY
        binder.specific_cost = BINDER_SPECIFIC_COST

        conductive_additive = ocd.ConductiveAdditive.from_database("Super P")
        conductive_additive.density = CONDUCTIVE_ADDITIVE_DENSITY
        conductive_additive.specific_cost = CONDUCTIVE_ADDITIVE_SPECIFIC_COST

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active_material: ACTIVE_MATERIAL_FRACTION},
            binders={binder: BINDER_FRACTION},
            conductive_additives={conductive_additive: CONDUCTIVE_ADDITIVE_FRACTION},
        )

        cathode = ocd.Cathode(
            formulation=cathode_formulation,
            current_collector=cathode_current_collector,
            calender_density=CATHODE_CALENDER_DENSITY,
            mass_loading=CATHODE_MASS_LOADING,
        )

        ##################
        # Make the anode #
        ##################

        # create anode active material
        import pandas as pd

        spec_cap = [0, 5000, 5000, 0]
        voltage = [0, 0.001, 0.001, 0]
        direction = ["charge", "charge", "discharge", "discharge"]

        half_cell_curve = pd.DataFrame(
            {"specific_capacity": spec_cap, "voltage": voltage, "direction": direction}
        )

        lithium_metal_anode_material = ocd.AnodeMaterial(
            name="Lithium Metal",
            specific_capacity_curves=half_cell_curve,
            density=LITHIUM_DENSITY,
            specific_cost=LITHIUM_SPECIFIC_COST,
            reference="Li/Li+",
            color="#C9C9C9",
        )

        anode_current_collector_material = ocd.CurrentCollectorMaterial.from_database(
            "Copper"
        )
        anode_current_collector_material.density = COPPER_DENSITY
        anode_current_collector_material.specific_cost = COPPER_SPECIFIC_COST

        anode_current_collector = ocd.PunchedCurrentCollector(
            material=anode_current_collector_material,
            width=ANODE_WIDTH,
            height=ANODE_HEIGHT,
            tab_height=TAB_HEIGHT,
            tab_position=ANODE_TAB_POSITION,
            tab_width=TAB_WIDTH,
            thickness=ANODE_CURRENT_COLLECTOR_THICKNESS,
        )

        anode_formulation = ocd.AnodeFormulation(
            active_materials={lithium_metal_anode_material: 100},
        )

        anode = ocd.Anode(
            formulation=anode_formulation,
            current_collector=anode_current_collector,
            calender_density=LITHIUM_DENSITY,
            mass_loading=LITHIUM_MASS_LOADING,
        )

        ####################################
        # Create the electrolyte/separator #
        ####################################

        separator_material = ocd.SeparatorMaterial(
            porosity=0,
            density=LLZO_DENSITY,
            specific_cost=LLZO_SPECIFIC_COST,
            name="LLZO",
            color="#D8D6D0",
        )

        separator = ocd.Separator(
            material=separator_material,
            thickness=LLZO_THICKNESS,
            width=STACK_WIDTH,
            length=STACK_HEIGHT,
        )

        ####################
        # Create the stack #
        ####################

        layup = ocd.MonoLayer(
            cathode=cathode,
            anode=anode,
            separator=separator,
        )

        stack = ocd.PunchedStack(layup=layup, n_layers=1)

        stack.thickness = STACK_THICKNESS

        ########################
        # Create the catholyte #
        ########################

        catholyte = ocd.Electrolyte(
            name="gel catholyte",
            density=CATHOLYTE_DENSITY,
            specific_cost=CATHOLYTE_SPECIFIC_COST,
            color="#FFBE55",
        )

        #################
        # Make the cell #
        #################

        self.cell = ocd.FlexFrameCell(
            reference_electrode_assembly=stack,
            encapsulation=encapsulation,
            catholyte=catholyte,
            clipped_tab_length=8,
        )

    def test_basics(self):
        self.assertTrue(type(self.cell) is ocd.FlexFrameCell)
        self.assertAlmostEqual(self.cell.cost, 2.05, places=2)
        self.assertAlmostEqual(self.cell.mass, 67.43, places=2)
        self.assertAlmostEqual(self.cell.energy, 17.64, places=2)

    def test_plots(self):
        fig1 = self.cell.plot_top_down_view()
        fig2 = self.cell.reference_electrode_assembly.plot_side_view()
        self.assertIsNotNone(fig1)
        self.assertIsNotNone(fig2)
        # fig1.show()
        # fig2.show()


class TestFromLoadedCell(unittest.TestCase):

    def setUp(self):

        self.lithium_metal_cell = ocd.CylindricalCell.from_database(
            table_name="cell_references", name="LFP Cylindrical Tabless Cell"
        )
        self.sodium_teardown = ocd.CylindricalCell.from_database(
            table_name="teardowns", name="QNAS RL NFM"
        )

    def test_basics(self):
        self.assertTrue(type(self.lithium_metal_cell) is ocd.CylindricalCell)
        self.assertIsNotNone(self.lithium_metal_cell.energy)
        self.assertIsNotNone(self.lithium_metal_cell.mass)
        self.assertIsNotNone(self.lithium_metal_cell.cost)
        self.assertTrue(type(self.sodium_teardown) is ocd.CylindricalCell)
        self.assertIsNotNone(self.sodium_teardown.energy)
        self.assertIsNotNone(self.sodium_teardown.mass)
        self.assertIsNotNone(self.sodium_teardown.cost)

    def test_first_coulombic_efficiency(self):
        """First discharge over first charge in %, inside the voltage window."""
        cell = self.lithium_metal_cell
        fce = cell.first_coulombic_efficiency
        expected = 100 * cell.reversible_capacity / cell.irreversible_capacity
        self.assertAlmostEqual(fce, expected, places=9)
        self.assertTrue(0 < fce <= 100)
        cell.minimum_operating_voltage = cell.minimum_operating_voltage_range[1]
        self.assertLess(cell.first_coulombic_efficiency, fce)
        cell._irreversible_capacity = 0.0  # no first charge
        self.assertIsNone(cell.first_coulombic_efficiency)

    def test_anode_first_coulombic_efficiency(self):
        """A lower anode first Coulombic efficiency lengthens the anode's first charge:
        at fixed loadings the N/P ratio (of first-charge capacities) rises and the
        cell's first Coulombic efficiency falls."""
        cell = self.lithium_metal_cell
        layup = cell.reference_electrode_assembly.layup
        fce, np_ratio = cell.first_coulombic_efficiency, layup.np_ratio
        loadings = (layup.cathode.mass_loading, layup.anode.mass_loading)
        material = layup.anode.formulation.active_material_1
        self.assertGreater(material.first_coulombic_efficiency, 85)  # graphite: 93.6 %
        material.first_coulombic_efficiency = 85
        material.propagate_changes()
        layup = cell.reference_electrode_assembly.layup
        np.testing.assert_allclose(
            (layup.cathode.mass_loading, layup.anode.mass_loading), loadings
        )
        self.assertGreater(layup.np_ratio, np_ratio)
        self.assertLess(cell.first_coulombic_efficiency, fce)

    def test_cell_type_conversions_keep_the_electrolyte_overfill(self):
        """The overfill is a percent: each conversion keeps it, even at 100 %."""
        cell = self.lithium_metal_cell  # 20 %
        flat = ocd.FlatWoundJellyRoll.from_round_jelly_roll
        cell.reference_electrode_assembly = flat(cell.reference_electrode_assembly)
        self.assertAlmostEqual(cell.electrolyte_overfill, 20)
        wound = ocd.WoundJellyRoll.from_flat_jelly_roll
        cell.reference_electrode_assembly = wound(cell.reference_electrode_assembly)
        self.assertAlmostEqual(cell.electrolyte_overfill, 20)
        cell = ocd.PrismaticCell.from_database(
            "NMC811 Stacked Prismatic Cell", table_name="cell_references"
        )
        cell.electrolyte.mass = cell.electrolyte.mass_range[1]  # 100 %, + float noise
        cell.electrolyte.propagate_changes()
        cell.encapsulation = ocd.PouchEncapsulation.from_prismatic(cell.encapsulation)
        self.assertAlmostEqual(cell.electrolyte_overfill, 100)

    def test_radius_setter(self):
        import time

        new_radius = 12.3

        start_time = time.time()
        self.lithium_metal_cell.reference_electrode_assembly.radius = new_radius
        end_time = time.time()
        print(f"Radius setter execution time: {end_time - start_time} seconds")

        self.lithium_metal_cell.reference_electrode_assembly = (
            self.lithium_metal_cell.reference_electrode_assembly
        )
        # places=1 (0.1 mm) matches the underlying Brent's-method xtol/rtol of
        # 1e-3 m on the radius bracket; the spiral integrator uses
        # ``fastmath=True`` which can drift the result by ~0.1 mm.
        self.assertAlmostEqual(
            self.lithium_metal_cell.reference_electrode_assembly.radius,
            new_radius,
            places=1,
        )

    def test_plot(self):
        fig1 = self.lithium_metal_cell.plot_cross_section()
        self.assertIsNotNone(fig1)
        # fig1.show()

    def test_sodium_teardown(self):

        # preserve radius to ensure same cell dimensions and layup geometry
        original_roll_radius = self.sodium_teardown.reference_electrode_assembly.radius

        # Create a deep copy of the original cell to modify
        new_cell = deepcopy(self.sodium_teardown)

        # apply cathode porosity and bubble to the layup
        new_cell.reference_electrode_assembly.layup.cathode.porosity = 25.97
        new_cell.reference_electrode_assembly.layup.cathode.update()

        # apply anode porosity and bubble to the layup
        new_cell.reference_electrode_assembly.layup.anode.porosity = 31.270000000000003
        new_cell.reference_electrode_assembly.layup.anode.update()

        # bubble to the electrode assembly
        new_cell.reference_electrode_assembly.layup.update()

        # After updating the porosities, ensure the roll radius is preserved
        new_cell.reference_electrode_assembly.radius = original_roll_radius

        # Update the cell's overall properties if necessary (e.g., mass, volume) based on the new porosities
        new_cell.reference_electrode_assembly.update()

        self.assertIsNotNone(new_cell.energy)
        self.assertIsNotNone(new_cell.mass)
        self.assertIsNotNone(new_cell.cost)
        # The teardown holds the new winding (a pre-1.1.0 save re-winds as it loads) and
        # the radius it keeps is the new model's (the old winding gave 51.81 Wh;
        # 1.1.0's ramps 51.73 Wh / 415.49 g, 1.1.1's 51.65 Wh / 414.98 g; layers
        # draped taut over steps, 1.2.0, leave less void).
        self.assertAlmostEqual(new_cell.energy, 51.78, delta=0.1)
        self.assertAlmostEqual(new_cell.mass, 415.83, delta=0.5)
        self.assertAlmostEqual(new_cell.cost, 2.8, places=1)

        fig1 = new_cell.plot_cross_section()
        self.assertIsNotNone(fig1)
        # fig1.show()

    def test_radius_setter_after_tap_thickness_change(self):

        old_radius = self.lithium_metal_cell.reference_electrode_assembly.radius
        old_tape_thickness = self.lithium_metal_cell.reference_electrode_assembly.tape.thickness
        old_layup_length = self.lithium_metal_cell.reference_electrode_assembly.layup.length

        new_tape_thickness = 100
        new_radius = old_radius + 5

        self.lithium_metal_cell.reference_electrode_assembly.tape.thickness = new_tape_thickness
        self.lithium_metal_cell.reference_electrode_assembly.tape.propagate_changes()

        new_layup_length = self.lithium_metal_cell.reference_electrode_assembly.layup.length

        self.assertAlmostEqual(
            self.lithium_metal_cell.reference_electrode_assembly.tape.thickness,
            new_tape_thickness,
            2,
        )
        self.assertGreater(
            self.lithium_metal_cell.reference_electrode_assembly.radius, old_radius
        )
        self.assertEqual(new_layup_length, old_layup_length)


class TestCellPropagation(unittest.TestCase):
    """Test update propagation behavior for cells with full hierarchy."""

    def setUp(self):
        # Load a cell from database (full hierarchy)
        # Note: from_database deserializes directly, bypassing setters.
        # Parent references are not automatically established on deserialization.
        self.cell = ocd.CylindricalCell.from_database(
            table_name="cell_references", name="LFP Cylindrical Tabless Cell"
        )

    def test_propagate_changes_from_bottom_to_top(self):
        """Test that propagate_changes from current collector doesn't raise."""
        # Since deserialization bypasses setters, we work with the hierarchy that exists.
        # The propagation should still work even if parent refs are None - it just stops bubbling.
        cc = self.cell.reference_electrode_assembly.layup.cathode.current_collector
        # Should not raise (will just stop at first None parent)
        cc.propagate_changes()

    def test_update_method_exists(self):
        """Test that update method exists on cell."""
        self.assertTrue(hasattr(self.cell, "update"))
        self.assertTrue(callable(self.cell.update))

    def test_modify_deep_property_and_propagate(self):
        """Test modifying a deep property without triggering expensive recalc."""
        # Modify current collector thickness
        cc = self.cell.reference_electrode_assembly.layup.cathode.current_collector
        original_thickness = cc.thickness
        cc.thickness = original_thickness + 1

        # Propagate - should not raise
        cc.propagate_changes()

        # Verify the change persisted
        self.assertAlmostEqual(cc.thickness, original_thickness + 1)

    def test_propagate_changes_from_bottom_to_top(self):
        """Test that propagate_changes from current collector doesn't raise."""
        # Since deserialization bypasses setters, we work with the hierarchy that exists.
        # The propagation should still work even if parent refs are None - it just stops bubbling.
        cc = self.cell.reference_electrode_assembly.layup.cathode.current_collector
        # Should not raise (will just stop at first None parent)
        cc.propagate_changes()

    def test_update_method_exists(self):
        """Test that update method exists on cell."""
        self.assertTrue(hasattr(self.cell, "update"))
        self.assertTrue(callable(self.cell.update))

    def test_modify_deep_property_and_propagate(self):
        """Test modifying a deep property and propagating changes."""
        # Modify current collector thickness
        cc = self.cell.reference_electrode_assembly.layup.cathode.current_collector
        original_thickness = cc.thickness
        cc.thickness = original_thickness + 1

        # Propagate changes - should not raise
        cc.propagate_changes()

        # Verify the change persisted
        self.assertAlmostEqual(cc.thickness, original_thickness + 1)


class TestAnodeFreePouchCell(unittest.TestCase):
    """Tests for a PouchCell built with an anode-free anode (no formulation)."""

    def setUp(self):
        # --- cathode (normal) ---
        cathode_active = ocd.CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = ocd.CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = ocd.PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = ocd.Cathode(
            formulation=cathode_formulation,
            mass_loading=28.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        # --- anode-free anode ---
        cc_material = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = ocd.PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = ocd.Anode(current_collector=anode_cc)

        # --- separator ---
        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )
        separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        monolayer = ocd.MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
            electrode_orientation="transverse",
        )

        stack = ocd.PunchedStack(
            layup=monolayer,
            n_layers=20,
        )

        # --- encapsulation ---
        top_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        bottom_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10,
            thickness=150,
            density=1500,
        )

        cathode_terminal = ocd.PouchTerminal(
            material=cc_material,
            thickness=2,
            width=50,
            length=40,
        )

        anode_terminal = ocd.PouchTerminal(
            material=cc_material,
            thickness=2,
            width=50,
            length=40,
        )

        encapsulation = ocd.PouchEncapsulation(
            top_laminate=top_laminate_sheet,
            bottom_laminate=bottom_laminate_sheet,
            cathode_terminal=cathode_terminal,
            anode_terminal=anode_terminal,
            width=320,
            height=340,
        )

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=5.0,
            color="#00FF00",
        )

        self.cell = ocd.PouchCell(
            reference_electrode_assembly=stack,
            n_electrode_assembly=2,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
            clipped_tab_length=10,
        )

    # --- construction ---

    def test_construction(self):
        """PouchCell with anode-free should construct without error."""
        self.assertIsInstance(self.cell, ocd.PouchCell)
        self.assertTrue(
            self.cell._reference_electrode_assembly._layup._anode._is_anode_free
        )

    def test_basic_properties(self):
        """Basic cell properties should be computable."""
        self.assertGreater(self.cell.energy, 0)
        self.assertGreater(self.cell.mass, 0)
        self.assertGreater(self.cell.cost, 0)

    # --- reference chemistry ---

    def test_reference_chemistry(self):
        """reference_chemistry should return cathode ref without raising for anode-free."""
        ref = self.cell.reference_chemistry
        self.assertIsInstance(ref, str)
        self.assertNotEqual(
            ref, "Anode-free"
        )  # should be cathode's ref (e.g. "Li/Li+")

    # --- capacity ---

    def test_capacity_plot(self):
        """Capacity plot should render (no anode curve)."""
        import plotly.graph_objects as go

        fig = self.cell.plot_capacity_curve()
        self.assertIsInstance(fig, go.Figure)
        self.assertGreater(len(fig.data), 0)
        # Should have no anode trace
        trace_names = [t.name for t in fig.data if t.name]
        has_anode = any("Anode" in n for n in trace_names if "Half-Cell" in n)
        self.assertFalse(
            has_anode, "Anode capacity trace should not appear for anode-free"
        )
        # fig.show()

    def test_capacity_plot_no_guides(self):
        """Capacity plot without guides should render."""
        import plotly.graph_objects as go

        fig = self.cell.plot_capacity_curve(include_guides=False)
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    # --- breakdowns ---

    def test_mass_breakdown(self):
        """Mass breakdown should not include anode coating entries."""
        breakdown = self.cell.mass_breakdown
        self.assertIsInstance(breakdown, dict)

    def test_cost_breakdown(self):
        """Cost breakdown should not include anode coating entries."""
        breakdown = self.cell.cost_breakdown
        self.assertIsInstance(breakdown, dict)

    def test_breakdown_plots(self):
        """Breakdown plots should render."""
        import plotly.graph_objects as go

        fig_mass = self.cell.plot_mass_breakdown()
        fig_cost = self.cell.plot_cost_breakdown()
        self.assertIsInstance(fig_mass, go.Figure)
        self.assertIsInstance(fig_cost, go.Figure)
        # fig_mass.show()
        # fig_cost.show()

    # --- views ---

    def test_side_view(self):
        """Side view should render."""
        import plotly.graph_objects as go

        fig = self.cell.plot_side_view()
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    def test_top_down_view(self):
        """Top-down view should render."""
        import plotly.graph_objects as go

        fig = self.cell.plot_top_down_view(opacity=0.6)
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    # --- serialization ---

    def test_serialization(self):
        """Serialize → deserialize should preserve anode-free state."""
        serialized = self.cell.serialize()
        deserialized = ocd.PouchCell.deserialize(serialized)
        self.assertTrue(
            deserialized._reference_electrode_assembly._layup._anode._is_anode_free
        )


class TestZFoldAssemblyGapBug(unittest.TestCase):
    """Regression tests for gaps appearing between electrode assemblies
    when separator thickness is changed on ZFold stacked cells."""

    def setUp(self):
        cathode_active = ocd.CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ocd.ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = ocd.Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = ocd.CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = ocd.CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )
        cathode_cc = ocd.PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = ocd.Cathode(
            formulation=cathode_formulation,
            mass_loading=28.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        anode_active = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        anode_active.specific_cost = 4
        anode_active.density = 2.2

        anode_formulation = ocd.AnodeFormulation(
            active_materials={anode_active: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )
        anode_cc = ocd.PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=800,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = ocd.Anode(
            formulation=anode_formulation,
            mass_loading=20.68,
            current_collector=anode_cc,
            calender_density=1.1,
            insulation_thickness=10,
        )

        separator_material = ocd.SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )
        separator = ocd.Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        zfold_layup = ocd.ZFoldMonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
            electrode_orientation="transverse",
        )

        stack = ocd.ZFoldStack(layup=zfold_layup, n_layers=5)

        top_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10, thickness=150, density=1500
        )
        bottom_laminate_sheet = ocd.LaminateSheet(
            areal_cost=10, thickness=150, density=1500
        )
        cathode_terminal = ocd.PouchTerminal(
            material=cc_material, thickness=2, width=50, length=40
        )
        anode_terminal = ocd.PouchTerminal(
            material=cc_material, thickness=2, width=50, length=40
        )

        encapsulation = ocd.PouchEncapsulation(
            top_laminate=top_laminate_sheet,
            bottom_laminate=bottom_laminate_sheet,
            cathode_terminal=cathode_terminal,
            anode_terminal=anode_terminal,
            width=320,
            height=340,
        )

        electrolyte = ocd.Electrolyte(
            name="1M LiPF6 in EC:DMC (1:1)",
            density=1.2,
            specific_cost=5.0,
            color="#00FF00",
        )

        self.cell = ocd.PouchCell(
            reference_electrode_assembly=stack,
            n_electrode_assembly=2,
            encapsulation=encapsulation,
            electrolyte=electrolyte,
            electrolyte_overfill=20,
            clipped_tab_length=10,
        )

    def _get_assembly_z_extent(self, assembly):
        """Return (bottom_z, top_z) of an assembly in meters."""
        z_positions = [c._datum[2] for c in assembly._stack]
        half_thicknesses = [c._thickness / 2 for c in assembly._stack]
        bottom = min(z - ht for z, ht in zip(z_positions, half_thicknesses))
        top = max(z + ht for z, ht in zip(z_positions, half_thicknesses))
        return bottom, top

    def _assert_assemblies_touch(self, cell, tolerance=1e-9):
        """Assert that adjacent assemblies touch (no gaps) in z-direction."""
        assemblies = cell._electrode_assemblies
        for i in range(len(assemblies) - 1):
            _, top_i = self._get_assembly_z_extent(assemblies[i])
            bottom_next, _ = self._get_assembly_z_extent(assemblies[i + 1])
            gap = bottom_next - top_i
            self.assertAlmostEqual(
                gap,
                0.0,
                places=9,
                msg=f"Gap of {gap * 1e3:.6f} mm between assembly {i} and {i+1}",
            )

    def test_assemblies_touch_initially(self):
        """Sanity check: assemblies should touch right after construction."""
        self._assert_assemblies_touch(self.cell)

    def test_separator_thickness_change_no_gap(self):
        """Reducing separator thickness via propagate_changes must not introduce gaps."""
        fig1 = self.cell.plot_side_view()
        ref = self.cell.reference_electrode_assembly
        original_thickness = ref._thickness

        # Reduce separator thickness from 25 to 15 um
        self.cell.reference_electrode_assembly.layup.separator.thickness = 1
        self.cell.reference_electrode_assembly.layup.separator.propagate_changes()

        new_thickness = self.cell.reference_electrode_assembly._thickness

        # Thickness must have decreased
        self.assertLess(
            new_thickness,
            original_thickness,
            "Assembly thickness should decrease when separator is thinner",
        )

        # Assemblies must still touch
        self._assert_assemblies_touch(self.cell)

        fig2 = self.cell.plot_side_view()
        # fig1.show()
        # fig2.show()

    def test_separator_thickness_change_after_deserialization(self):
        """Serialize → deserialize → change separator → propagate must not introduce gaps."""
        fig1 = self.cell.plot_side_view()
        serialized = self.cell.serialize()
        deserialized_cell = ocd.PouchCell.deserialize(serialized)

        ref = deserialized_cell.reference_electrode_assembly
        original_thickness = ref._thickness

        # Reduce separator thickness from 25 to 15 um on the deserialized cell
        deserialized_cell.reference_electrode_assembly.layup.separator.thickness = 15
        deserialized_cell.reference_electrode_assembly.layup.separator.propagate_changes()

        new_thickness = deserialized_cell.reference_electrode_assembly._thickness

        self.assertLess(
            new_thickness,
            original_thickness,
            "Assembly thickness should decrease when separator is thinner",
        )

        self._assert_assemblies_touch(deserialized_cell)

        fig2 = deserialized_cell.plot_side_view()
        # fig1.show()
        # fig2.show()

    def test_separator_thickness_matches_reconstruction(self):
        """After propagation, thickness should match a fresh reconstruction."""
        # Change separator thickness via propagation
        self.cell.reference_electrode_assembly.layup.separator.thickness = 15
        self.cell.reference_electrode_assembly.layup.separator.propagate_changes()

        propagated_thickness = self.cell.reference_electrode_assembly._thickness

        # Reconstruct from scratch
        layup = self.cell.reference_electrode_assembly.layup
        monolayer = ocd.MonoLayer.from_zfold_monolayer(layup)
        zfold_layup = ocd.ZFoldMonoLayer.from_monolayer(monolayer)
        fresh_stack = ocd.ZFoldStack(
            layup=zfold_layup,
            n_layers=self.cell.reference_electrode_assembly.n_layers,
            additional_separator_wraps=self.cell.reference_electrode_assembly.additional_separator_wraps,
        )

        reconstructed_thickness = fresh_stack._thickness

        self.assertAlmostEqual(
            propagated_thickness,
            reconstructed_thickness,
            places=9,
            msg=f"Propagated thickness ({propagated_thickness}) != reconstructed ({reconstructed_thickness})",
        )

    def test_punched_stack_separator_change_after_deserialization(self):
        """PunchedStack: serialize → deserialize → change separator → propagate must work."""
        # Convert to PunchedStack for this test
        layup = self.cell.reference_electrode_assembly.layup
        monolayer = ocd.MonoLayer.from_zfold_monolayer(layup)
        punched_stack = ocd.PunchedStack(layup=monolayer, n_layers=5)

        tl = ocd.LaminateSheet(areal_cost=10, thickness=150, density=1500)
        bl = ocd.LaminateSheet(areal_cost=10, thickness=150, density=1500)
        cc_mat = ocd.CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )
        ct = ocd.PouchTerminal(material=cc_mat, thickness=2, width=50, length=40)
        at = ocd.PouchTerminal(material=cc_mat, thickness=2, width=50, length=40)
        enc = ocd.PouchEncapsulation(
            top_laminate=tl,
            bottom_laminate=bl,
            cathode_terminal=ct,
            anode_terminal=at,
            width=320,
            height=340,
        )
        elec = ocd.Electrolyte(
            name="LiPF6", density=1.2, specific_cost=5.0, color="#00FF00"
        )
        ps_cell = ocd.PouchCell(
            reference_electrode_assembly=punched_stack,
            n_electrode_assembly=2,
            encapsulation=enc,
            electrolyte=elec,
            electrolyte_overfill=20,
            clipped_tab_length=10,
        )

        serialized = ps_cell.serialize()
        dc = ocd.PouchCell.deserialize(serialized)

        original_thickness = dc.reference_electrode_assembly._thickness

        dc.reference_electrode_assembly.layup.separator.thickness = 15
        dc.reference_electrode_assembly.layup.separator.propagate_changes()

        new_thickness = dc.reference_electrode_assembly._thickness

        self.assertLess(
            new_thickness,
            original_thickness,
            "PunchedStack assembly thickness should decrease when separator is thinner",
        )
        self._assert_assemblies_touch(dc)



class TestPouchTabsFollowTheWidth(unittest.TestCase):
    """Narrowing a stacked pouch cell moves its tabs to scale and, once they no
    longer fit side by side, thins them (and the terminals on them) instead of
    failing; widening it again restores them."""

    @classmethod
    def setUpClass(cls):
        cls.base = ocd.PouchCell.from_database("NMC811 Stacked Pouch Cell", table_name="cell_references")
        # its build script puts the anode tab at 230 mm; the copy saved on 1.3.3
        # holds 259, where that engine's layup construction moved it
        anode = cls.base.reference_electrode_assembly.layup.anode.current_collector
        anode.tab_position = 230
        anode.propagate_changes()

    def _tabs(self, cell):
        layup = cell.reference_electrode_assembly.layup
        return layup.cathode.current_collector, layup.anode.current_collector

    def _check(self, cell):
        cathode, anode = self._tabs(cell)
        for cc in (cathode, anode):
            self.assertGreaterEqual(cc.tab_width, 2 - 1e-9)
            self.assertGreaterEqual(cc.tab_position - cc.tab_width / 2, 1 - 1e-9)
            self.assertLessEqual(cc.tab_position + cc.tab_width / 2, cc.width - 1 + 1e-9)
        low, high = sorted((cathode, anode), key=lambda cc: cc.tab_position)
        gap = (high.tab_position - high.tab_width / 2) - (low.tab_position + low.tab_width / 2)
        self.assertGreaterEqual(gap, 5 - 1e-9)
        terminals = (cell.encapsulation._cathode_terminal, cell.encapsulation._anode_terminal)
        for terminal, cc in zip(terminals, (cathode, anode)):
            self.assertLessEqual(terminal._width, cc._tab_width + 1e-12)
        (c_lo, c_hi), (a_lo, a_hi) = [
            (t._datum[0] - t._width / 2, t._datum[0] + t._width / 2) for t in terminals
        ]
        self.assertTrue(c_hi <= a_lo or a_hi <= c_lo)

    def test_narrowing_never_fails(self):
        cell = deepcopy(self.base)
        for width in (248, 186, 120, 60, 30):
            cell.width = width
            self.assertAlmostEqual(cell.width, width, places=6)
            self._check(cell)

    def test_tabs_keep_their_share_of_the_width(self):
        cell = deepcopy(self.base)
        cell.width = 248  # foil 300 -> ~238 mm: still room for both 80 mm tabs
        cathode, anode = self._tabs(cell)
        self.assertAlmostEqual(cathode.tab_position, 70 / 300 * cathode.width, places=6)
        self.assertAlmostEqual(anode.tab_position, 230 / 300 * anode.width, places=6)
        self.assertAlmostEqual(cathode.tab_width, 80, places=9)
        self.assertAlmostEqual(anode.tab_width, 80, places=9)

    def test_tabs_thin_when_they_no_longer_fit_side_by_side(self):
        cell = deepcopy(self.base)
        cell.width = 60
        cathode, anode = self._tabs(cell)
        self.assertLess(cathode.tab_width, 80)
        self.assertAlmostEqual(cathode.tab_width, anode.tab_width, places=9)

    def test_the_narrowest_cell_and_back(self):
        cell = deepcopy(self.base)
        cell.width = 1  # below what two 2 mm tabs need: clamps to the minimum
        self.assertAlmostEqual(cell.width, cell.width_range[0], places=6)
        self._check(cell)
        cell.width = self.base.width
        cathode, anode = self._tabs(cell)
        self.assertAlmostEqual(cathode.tab_width, 80, places=9)
        self.assertAlmostEqual(cathode.tab_position, 70, places=9)
        self.assertAlmostEqual(anode.tab_position, 230, places=9)
        self.assertAlmostEqual(cell.encapsulation._cathode_terminal._width, 0.05, places=12)
        # against the base put through the same setter path with no change: on
        # CI's Linux a geometry setter's recompute and a full recompute reach
        # voltage limits ~2e-5 apart (also on 1.3.1, independent of the tabs)
        reference = deepcopy(self.base)
        reference.width = self.base.width
        self.assertAlmostEqual(cell.energy, reference.energy, places=9)

    def test_made_stacked_the_tabs_are_fitted_at_once(self):
        """A stacked layup measures the anode tab from the foil's other end, which
        puts it on the cathode's here: the conversion fits the tabs, as the next
        edit would."""
        cell = deepcopy(self.base)
        assembly = cell.reference_electrode_assembly
        assembly.layup = ocd.MonoLayer.from_zfold_monolayer(assembly.layup)
        self._check(cell)


class TestExperimentalCapacityCurve(unittest.TestCase):
    """A measured capacity curve the cell carries for display only."""

    def setUp(self):
        self.cell = ocd.CylindricalCell.from_database(
            table_name="cell_references", name="LFP Cylindrical Tabless Cell"
        )
        # one cycle as a cycler exports it: capacity counts up from 0 each way
        q = np.linspace(0, 20, 11)
        self.curve = pd.DataFrame(
            {
                "Capacity (Ah)": np.concatenate((q, 0.9 * q)),
                "Voltage (V)": np.concatenate(
                    (np.linspace(2.5, 3.6, 11), np.linspace(3.6, 2.5, 11))
                ),
                "Direction": ["charge"] * 11 + ["discharge"] * 11,
            }
        )

    def test_round_trip(self):
        """Stored as numbers in A·s; the getter gives back what was set."""
        cell = self.cell
        cell.experimental_capacity_curve = self.curve.assign(
            Direction=self.curve["Direction"].str.title()  # any case
        )
        stored = cell._experimental_capacity_curve
        self.assertEqual(stored.dtype, np.float64)
        self.assertEqual(stored.shape, (22, 3))
        np.testing.assert_allclose(stored[:, 0], self.curve["Capacity (Ah)"] * 3600)
        np.testing.assert_array_equal(stored[:, 2], [1] * 11 + [-1] * 11)
        pd.testing.assert_frame_equal(cell.experimental_capacity_curve, self.curve)
        cell.experimental_capacity_curve = cell.experimental_capacity_curve
        np.testing.assert_array_equal(cell._experimental_capacity_curve, stored)
        # without a Direction column every row is a discharge
        cell.experimental_capacity_curve = self.curve.drop(columns="Direction")
        directions = cell.experimental_capacity_curve["Direction"]
        self.assertEqual(directions.tolist(), ["discharge"] * 22)

    def test_none_clears_it(self):
        cell = self.cell
        self.assertIsNone(cell.experimental_capacity_curve)  # saved before 1.6.0
        cell.experimental_capacity_curve = self.curve
        cell.experimental_capacity_curve = None
        self.assertIsNone(cell.experimental_capacity_curve)
        self.assertIsNone(cell._experimental_capacity_curve)

    def test_each_invalid_curve_is_refused(self):
        """A refused curve leaves the one already set."""
        cell = self.cell
        cell.experimental_capacity_curve = self.curve
        with self.assertRaises(TypeError):
            cell.experimental_capacity_curve = self.curve.to_dict("list")
        capacity, voltage = self.curve["Capacity (Ah)"], self.curve["Voltage (V)"]
        for case, bad in {
            "no capacity": self.curve.drop(columns="Capacity (Ah)"),
            "no voltage": self.curve.drop(columns="Voltage (V)"),
            "one row": self.curve.iloc[:1],
            "NaN": self.curve.assign(**{"Voltage (V)": np.nan}),
            "infinite": self.curve.assign(**{"Capacity (Ah)": np.inf}),
            "negative capacity": self.curve.assign(**{"Capacity (Ah)": -capacity}),
            "negative voltage": self.curve.assign(**{"Voltage (V)": -voltage}),
            "unknown direction": self.curve.assign(Direction="rest"),
        }.items():
            with self.subTest(case), self.assertRaises(ValueError):
                cell.experimental_capacity_curve = bad
        pd.testing.assert_frame_equal(cell.experimental_capacity_curve, self.curve)

    def test_setting_it_changes_no_computed_result(self):
        """Display data: setting it recomputes nothing and moves no result."""
        cell = self.cell

        def results():
            return [
                cell.mass,
                cell.cost,
                cell.energy,
                cell.reversible_capacity,
                cell.irreversible_capacity,
                cell.capacity_loss,
                cell.operating_voltage_window,
                cell._capacity_curve.tolist(),
                cell._cathode_capacity_curve.tolist(),
                cell._anode_capacity_curve.tolist(),
            ]

        before = results()
        with patch.object(cell, "_calculate_all_properties") as full:
            with patch.object(cell, "_calculate_electrochemical_properties") as echem:
                cell.experimental_capacity_curve = self.curve
        full.assert_not_called()
        echem.assert_not_called()
        self.assertIsNotNone(cell._experimental_capacity_curve)
        self.assertEqual(results(), before)

    def test_save_copy_and_cell_type_conversion_keep_it(self):
        self.cell.experimental_capacity_curve = self.curve
        for kept in (
            ocd.CylindricalCell.deserialize(self.cell.serialize()),
            deepcopy(self.cell),
        ):
            pd.testing.assert_frame_equal(kept.experimental_capacity_curve, self.curve)
        cell = ocd.PrismaticCell.from_database(
            "NMC811 Stacked Prismatic Cell", table_name="cell_references"
        )
        cell.experimental_capacity_curve = self.curve
        cell.encapsulation = ocd.PouchEncapsulation.from_prismatic(cell.encapsulation)
        self.assertIs(type(cell), ocd.PouchCell)
        pd.testing.assert_frame_equal(cell.experimental_capacity_curve, self.curve)

    def test_the_trace_exists_only_with_a_curve(self):
        from steer_opencell_design.Utils.Constants import COLOR_EXPERIMENTAL

        cell = self.cell
        self.assertIsNone(cell.experimental_capacity_curve_trace)
        cell.experimental_capacity_curve = self.curve
        trace = cell.experimental_capacity_curve_trace
        self.assertEqual((trace.name, trace.mode), ("Experimental", "markers"))
        self.assertEqual(trace.marker.color, COLOR_EXPERIMENTAL)
        self.assertIn("Ah", trace.hovertemplate)
        self.assertNotIn("mAh", trace.hovertemplate)
        self.assertIsNone(trace.legendgroup)  # not hidden with the guides
        self.assertEqual(list(trace.customdata), self.curve["Direction"].tolist())
        # the discharge runs back from the measured top of charge: 20 down to 2 Ah
        q = np.linspace(0, 20, 11)
        np.testing.assert_allclose(trace.x, np.concatenate((q, 20 - 0.9 * q)))
        np.testing.assert_allclose(trace.y, self.curve["Voltage (V)"])
        # with no charge, back from the model's top of charge
        discharge = self.curve.iloc[11:]
        cell.experimental_capacity_curve = discharge.drop(columns="Direction")
        x = cell.experimental_capacity_curve_trace.x
        expected = cell.irreversible_capacity - discharge["Capacity (Ah)"]
        np.testing.assert_allclose(x, expected)
        cell.experimental_capacity_curve = None
        self.assertIsNone(cell.experimental_capacity_curve_trace)

    def test_plot_capacity_curve_draws_it_last_only_with_a_curve(self):
        cell = self.cell
        names = [trace.name for trace in cell.plot_capacity_curve().data]
        self.assertEqual(len(names), 8)  # unchanged without a curve
        cell.experimental_capacity_curve = self.curve
        with_curve = [trace.name for trace in cell.plot_capacity_curve().data]
        self.assertEqual(with_curve, names + ["Experimental"])
        self.assertEqual(len(cell.plot_capacity_curve(include_guides=False).data), 5)
        cell.experimental_capacity_curve = None
        without = [trace.name for trace in cell.plot_capacity_curve().data]
        self.assertEqual(without, names)


def _sulfide_anode_free_stack(cathode_solid_electrolyte=True, n_layers=4):
    """A punched stack: composite NMC811 cathode, coated Li6PS5Cl separator, Ag-C anode-free anode."""
    nmc = ocd.CathodeMaterial.from_database("NMC811")
    lpscl = ocd.SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50.0)
    pvdf = ocd.Binder(name="PVDF", density=1.78, specific_cost=10.0)
    formulation = (
        ocd.CathodeFormulation(active_materials={nmc: 75}, solid_electrolytes={lpscl: 23}, binders={pvdf: 2})
        if cathode_solid_electrolyte
        else ocd.CathodeFormulation(active_materials={nmc: 98}, binders={pvdf: 2})
    )
    cathode = ocd.Cathode(
        formulation=formulation,
        current_collector=ocd.PunchedCurrentCollector(
            material=ocd.CurrentCollectorMaterial.from_database("Aluminum"),
            width=50, height=60, tab_height=10, tab_width=15, tab_position=12, thickness=12,
        ),
        mass_loading=25,
        porosity=8,
    )
    anode = ocd.Anode(
        current_collector=ocd.PunchedCurrentCollector(
            material=ocd.CurrentCollectorMaterial.from_database("Copper"),
            width=52, height=62, tab_height=10, tab_width=15, tab_position=38, thickness=8,
        ),
        interlayer=ocd.Interlayer(
            materials={ocd.InterlayerMaterial(name="Silver", density=10.49, specific_cost=900.0): 25,
                       ocd.ConductiveAdditive(name="Carbon black", density=2.0, specific_cost=5.0): 75},
            thickness=10,
            porosity=40,
        ),
    )
    separator = ocd.SolidElectrolyteSeparator(
        solid_electrolytes={lpscl: 100}, thickness=30, deposition="coated_on_cathode", width=50, length=60
    )
    layup = ocd.MonoLayer(cathode=cathode, anode=anode, separator=separator)
    return ocd.PunchedStack(layup=layup, n_layers=n_layers)


def _pouch_encapsulation():
    aluminum = ocd.PrismaticContainerMaterial.from_database("Aluminum")
    return ocd.PouchEncapsulation(
        top_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=150),
        bottom_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=150),
        cathode_terminal=ocd.PouchTerminal(material=aluminum, width=10, length=10, thickness=0.1),
        anode_terminal=ocd.PouchTerminal(material=aluminum, width=10, length=10, thickness=0.1),
    )


def _solid_state_pouch(electrolyte=None, **stack_kwargs):
    return ocd.PouchCell(
        reference_electrode_assembly=_sulfide_anode_free_stack(**stack_kwargs),
        n_electrode_assembly=1,
        encapsulation=_pouch_encapsulation(),
        electrolyte=electrolyte,
        clipped_tab_length=3,
        name="Sulfide anode-free pouch",
    )


def _ionic_warnings(caught):
    return [w for w in caught if issubclass(w.category, ocd.IonicPathwayWarning)]


class TestSolidStateCell(unittest.TestCase):
    """A cell without liquid electrolyte (electrolyte=None) and the ionic pathway check."""

    def setUp(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.cell = _solid_state_pouch()
        self.construction_warnings = _ionic_warnings(caught)
        self.liquid = ocd.Electrolyte(name="1M LiPF6 in EC:DMC", density=1.2, specific_cost=10.0)

    def test_no_electrolyte_in_mass_or_cost(self):
        self.assertIsNone(self.cell.electrolyte)
        self.assertNotIn("Electrolyte", self.cell.mass_breakdown)
        self.assertNotIn("Electrolyte", self.cell.cost_breakdown)
        assemblies = sum(assembly._mass for assembly in self.cell._electrode_assemblies)
        self.assertAlmostEqual(self.cell._mass, assemblies + self.cell._encapsulation._mass, places=15)
        self.assertGreater(self.cell.energy, 0)

    def test_the_pathway_runs_through_solids(self):
        self.assertEqual(self.construction_warnings, [])
        self.assertEqual(self.cell.electrolyte_system, "solid")
        self.assertTrue(self.cell.ionic_pathway_complete)
        self.assertEqual(
            self.cell.ionic_pathway,
            {
                "cathode coating": "solid (Li6PS5Cl)",
                "separator": "solid (Li6PS5Cl)",
                "anode coating": "not required (anode-free)",
            },
        )

    def test_a_cathode_without_a_conductor_warns(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            cell = _solid_state_pouch(cathode_solid_electrolyte=False)
        messages = [str(w.message) for w in _ionic_warnings(caught)]
        self.assertTrue(messages)
        self.assertIn("cathode coating", messages[0])
        self.assertIn("give the cell a liquid electrolyte", messages[0])
        self.assertEqual(cell.ionic_pathway["cathode coating"], "none")
        self.assertFalse(cell.ionic_pathway_complete)

    def test_a_metal_anode_needs_no_conductor(self):
        """An anode coating of active material alone (e.g. lithium foil) conducts through itself."""
        lithium = ocd.AnodeMaterial(
            name="Lithium Metal",
            specific_capacity_curves=pd.DataFrame({
                "specific_capacity": [0, 3000, 3000, 0],
                "voltage": [0, 0.001, 0.001, 0],
                "direction": ["charge", "charge", "discharge", "discharge"],
            }),
            density=0.534, specific_cost=100, reference="Li/Li+",
        )
        layup = self.cell.reference_electrode_assembly.layup
        anode = ocd.Anode(
            formulation=ocd.AnodeFormulation(active_materials={lithium: 100}),
            current_collector=deepcopy(layup.anode.current_collector),
            mass_loading=1.0,
            porosity=1,  # not quite dense: the rule is the composition, not the porosity
        )
        layup.anode = anode
        layup.propagate_changes()
        self.assertEqual(self.cell.ionic_pathway["anode coating"], "not required (active material only)")
        self.assertTrue(self.cell.ionic_pathway_complete)

    def test_a_dense_composite_anode_needs_a_conductor(self):
        graphite = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        layup = self.cell.reference_electrode_assembly.layup
        layup.anode = ocd.Anode(
            formulation=ocd.AnodeFormulation(
                active_materials={graphite: 95}, binders={ocd.Binder(name="PVDF", density=1.78, specific_cost=10.0): 5}
            ),
            current_collector=deepcopy(layup.anode.current_collector),
            mass_loading=10,
            porosity=0,
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            layup.propagate_changes()
        self.assertEqual(self.cell.ionic_pathway["anode coating"], "none")
        self.assertTrue(_ionic_warnings(caught))

    def test_strict_mode_raises(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ocd.IonicPathwayWarning)
            with self.assertRaises(ocd.IonicPathwayWarning):
                _solid_state_pouch(cathode_solid_electrolyte=False)

    def test_a_liquid_added_later_fills_the_pores(self):
        self.cell.electrolyte = self.liquid
        self.assertEqual(self.cell.electrolyte_system, "hybrid")
        self.assertEqual(self.cell.ionic_pathway["cathode coating"], "solid (Li6PS5Cl) + liquid")
        expected = self.cell._pore_volume * 1e6 * (1 + self.cell.electrolyte_overfill / 100)  # cm³
        self.assertAlmostEqual(self.cell.electrolyte.volume, expected, places=10)
        self.assertIn("Electrolyte", self.cell.mass_breakdown)

        self.cell.electrolyte = None
        self.assertEqual(self.cell.electrolyte_system, "solid")
        self.assertNotIn("Electrolyte", self.cell.mass_breakdown)

    def test_a_liquid_set_back_keeps_the_overfill(self):
        """Adding a liquid to a cell without one fills its pores with the cell's overfill,
        whatever volume the liquid object carries from an earlier cell."""
        self.cell.electrolyte = self.liquid
        overfill = self.cell.electrolyte_overfill
        self.cell.electrolyte = None
        cathode = self.cell.reference_electrode_assembly.layup.cathode
        cathode.porosity = 20
        cathode.propagate_changes()
        self.cell.electrolyte = self.liquid
        self.assertAlmostEqual(self.cell.electrolyte_overfill, overfill, places=10)

    def test_a_liquid_with_no_pores_to_fill_conducts_nowhere(self):
        layup = self.cell.reference_electrode_assembly.layup
        layup.cathode.porosity = 0
        layup.cathode.propagate_changes()
        separator = layup.separator
        separator.porosity = 0
        separator.propagate_changes()
        self.cell.electrolyte = self.liquid
        self.assertEqual(self.cell.electrolyte_system, "solid")

    def test_serialization_round_trip(self):
        restored = ocd.PouchCell.deserialize(self.cell.serialize())
        self.assertEqual(restored, self.cell)
        self.assertIsNone(restored.electrolyte)
        self.assertEqual(restored.electrolyte_system, "solid")

    def test_liquid_reference_cells(self):
        pouch = ocd.PouchCell.from_database("NMC811 Stacked Pouch Cell", table_name="cell_references")
        self.assertEqual(pouch.electrolyte_system, "liquid")
        self.assertEqual(set(pouch.ionic_pathway.values()), {"liquid"})
        roll = ocd.CylindricalCell.from_database("NMC811 Cylindrical Tabbed Cell", table_name="cell_references")
        self.assertEqual(
            list(roll.ionic_pathway), ["cathode coating", "bottom separator", "top separator", "anode coating"]
        )
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            pouch._calculate_all_properties()
            roll._calculate_all_properties()
        self.assertEqual(_ionic_warnings(caught), [])


class TestBuiltCharged(unittest.TestCase):
    """Cells whose anode brings the lithium: a sulfur cathode with a lithium foil."""

    FOIL_DENSITY, FOIL_CAPACITY = 0.534, 3861.0  # g/cm³, mAh/g

    def setUp(self):
        self.cell = ocd.PouchCell.from_database(
            "NMC811 Stacked Pouch Cell", table_name="cell_references"
        )

    @property
    def layup(self):
        return self.cell.reference_electrode_assembly.layup

    def sulfur(self, name="Sulfur"):
        sulfur = ocd.CathodeMaterial.from_database("Li₂S")
        sulfur.name, sulfur.density, sulfur.made_charged = name, 2.07, True
        return sulfur

    def use_sulfur(self):
        self.layup.cathode.formulation.active_material_1 = self.sulfur()
        return self.recompute(self.layup.cathode.formulation)

    def lithium(self, voltage=0.0, made_charged=True):
        lithium = ocd.AnodeMaterial(
            name="Lithium",
            specific_capacity_curves=pd.DataFrame({
                "specific_capacity": [0, self.FOIL_CAPACITY, self.FOIL_CAPACITY, 0],
                "voltage": [voltage] * 4,
                "direction": ["charge", "charge", "discharge", "discharge"],
            }),
            density=self.FOIL_DENSITY, specific_cost=100, reference="Li/Li+",
        )
        lithium.made_charged = made_charged
        return lithium

    def use_foil(self, thickness, voltage=0.0, made_charged=True):
        self.layup.anode = ocd.Anode(
            formulation=ocd.AnodeFormulation(
                active_materials={self.lithium(voltage, made_charged): 100}
            ),
            current_collector=deepcopy(self.layup.anode.current_collector),
            mass_loading=thickness * 1e-4 * self.FOIL_DENSITY * 1e3,
            porosity=0,
        )
        return self.recompute(self.layup)

    def recompute(self, component):
        """Propagate an edit and return the inventory warnings it raised."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            component.propagate_changes()
        kind = ocd.LithiumInventoryWarning
        return {str(w.message) for w in caught if issubclass(w.category, kind)}

    def assert_first_discharge_follows_the_sulfur(self):
        """The cell starts at the sulfur's charged end and gives what the sulfur gives
        there, less the foil's 0 V: on its curve and on the half-cells drawn with it."""
        cell = self.cell
        built = cell._capacity_as_built() / 3600
        full = cell.capacity_curve[cell.capacity_curve["direction"] == "discharge"]
        half = cell.cathode_capacity_curve
        half = half[half["direction"] == "discharge"].sort_values("Capacity (Ah)")
        for share in (0.02, 0.3, 0.9):
            capacity = built - share * (built - cell.capacity_loss)
            if capacity > full["Capacity (Ah)"].max():
                continue
            voltages = [
                np.interp(capacity, c["Capacity (Ah)"], c["Voltage (V)"])
                for c in (full.sort_values("Capacity (Ah)"), half)
            ]
            self.assertAlmostEqual(*voltages, places=2)

    def test_the_cathode_decides_the_built_state(self):
        """A stored cell edited into a sulfur | foil one, warning on the way there."""
        self.assertEqual(self.recompute(self.layup), set())
        self.assertEqual(self.cell.built_state_of_charge, 0)
        self.assertEqual(self.cell._capacity_as_built(), 0)
        self.assertIsNotNone(self.cell.first_coulombic_efficiency)

        (message,) = self.use_sulfur()  # still on graphite
        self.assertIn("neither electrode brings the lithium", message)
        self.assertEqual(self.cell.built_state_of_charge, 100)

        self.assertEqual(self.use_foil(60), set())
        self.assertEqual(self.cell.built_state_of_charge, 100)
        self.assertIsNone(self.cell.first_coulombic_efficiency)  # no first charge
        restored = ocd.PouchCell.deserialize(self.cell.serialize())
        self.assertEqual(restored, self.cell)
        self.assertEqual(restored.built_state_of_charge, 100)

        self.layup.anode = ocd.Anode(current_collector=deepcopy(self.layup.anode.current_collector))
        (message,) = self.recompute(self.layup)  # anode-free: no lithium again
        self.assertIn("neither electrode brings the lithium", message)

    def test_the_electrodes_meet_at_their_charged_ends(self):
        self.use_sulfur()
        for foil in (20, 400):  # the foil, then the sulfur, runs out first
            self.use_foil(foil)
            cathode, anode = self.layup.cathode, self.layup.anode
            capacities = [
                electrode.areal_capacity_curve["Areal Capacity (mAh/cm²)"].max()
                for electrode in (cathode, anode)
            ]
            self.assertAlmostEqual(self.layup.np_ratio, capacities[1] / capacities[0])
            full = self.layup.areal_capacity_curve["Areal Capacity (mAh/cm²)"]
            self.assertEqual(full.min(), 0)
            self.assertAlmostEqual(full.max(), min(capacities), places=5)

            # the cell starts at the sulfur's highest voltage, whichever runs out first
            self.cell.minimum_operating_voltage = self.cell.minimum_operating_voltage_range[0]
            top = cathode.formulation.voltage_cutoff
            self.assertAlmostEqual(self.cell.capacity_curve["Voltage (V)"].max(), top, places=6)
            self.assertAlmostEqual(self.cell._capacity_as_built() / 3600, self.cell.irreversible_capacity)
            self.assert_first_discharge_follows_the_sulfur()

            # the half-cells are drawn on the same axis, here and in the cell (whose
            # voltage and capacity ranges are probed at other cutoffs)
            for trace in self.layup.plot_areal_capacity_curve().data:
                self.assertAlmostEqual(max(trace.x), full.max(), places=5)
            curves = ("capacity_curve", "cathode_capacity_curve", "anode_capacity_curve")
            for level in (self.cell, self.cell.reference_electrode_assembly):
                ends = [getattr(level, name)["Capacity (Ah)"].max() for name in curves]
                np.testing.assert_allclose(ends, ends[0], rtol=1e-6)
            # the assembly copies have their curves cleared, and plot without them
            self.cell.electrode_assemblies[0].layup.plot_areal_capacity_curve()

    def test_a_lower_maximum_voltage_leaves_sulfur_uncharged(self):
        """It takes what the sulfur no longer recharges, and brings no lithium in: the
        foil still ends where the sulfur was made."""
        self.use_sulfur()
        for foil in (20, 400):
            with self.subTest(foil=foil):
                self.use_foil(foil)
                self.cell.maximum_operating_voltage = self.cell.maximum_operating_voltage_range[1]
                self.cell.minimum_operating_voltage = self.cell.minimum_operating_voltage_range[0]
                area = self.cell.reference_electrode_assembly._interfacial_area
                sulfur = lambda: self.layup.cathode._areal_capacity_curve[:, 0].max() * area / 3600
                capacity, charged = self.cell.irreversible_capacity, sulfur()
                low, high = self.cell.irreversible_capacity_range
                self.assertLess(low, high)

                self.cell.maximum_operating_voltage = 3.0
                lost = charged - sulfur()
                self.assertGreater(lost, 1)
                self.assertAlmostEqual(self.cell.irreversible_capacity, capacity - lost, places=3)
                self.assertAlmostEqual(self.cell._capacity_as_built() / 3600, capacity, places=3)
                self.assertAlmostEqual(self.cell.capacity_curve["Voltage (V)"].max(), 3.0, places=3)
                self.assert_first_discharge_follows_the_sulfur()
                foil_curve = self.cell.anode_capacity_curve["Capacity (Ah)"]  # drawn as used
                self.assertAlmostEqual(foil_curve.max(), capacity - lost, places=3)
                # the capacity's setter solves for the voltage again
                self.cell.irreversible_capacity = capacity - lost / 2
                self.assertAlmostEqual(self.cell.irreversible_capacity, capacity - lost / 2, places=1)

    def capacity_of(self, electrode):
        """What an electrode holds over the cell's facing area, in Ah."""
        assembly = self.cell.reference_electrode_assembly
        areal = electrode._areal_capacity_curve[:, 0].max()
        return areal * assembly._interfacial_area * self.cell.n_electrode_assembly / 3600

    def test_a_foil_too_small_for_the_cutoff(self):
        """Once the cathode is left with more uncharged than the foil holds, nothing can
        be cycled; and probing the ranges down there leaves the cell as it was."""
        self.use_sulfur()
        self.use_foil(3)
        foil = self.capacity_of(self.layup.anode)
        self.assertAlmostEqual(self.cell._capacity_as_built() / 3600, foil, places=3)
        self.assertAlmostEqual(self.cell.irreversible_capacity, foil, places=3)
        for level in (self.cell, self.cell.reference_electrode_assembly):
            anode, full = level.anode_capacity_curve, level.capacity_curve
            self.assertAlmostEqual(anode["Capacity (Ah)"].max(), foil, places=3)
            self.assertAlmostEqual(anode["Capacity (Ah)"].max(), full["Capacity (Ah)"].max(), places=6)
        low, high = self.cell.irreversible_capacity_range
        self.assertAlmostEqual(low, 0)
        self.assertAlmostEqual(high, foil, places=3)

    def test_a_wound_cell(self):
        """The same pairing in a jelly roll, whose anode is wound in place."""
        self.cell = ocd.CylindricalCell.from_database(
            "NMC811 Cylindrical Tabbed Cell", table_name="cell_references"
        )
        self.use_sulfur()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.layup.anode.formulation.active_material_1 = self.lithium()
            self.layup.anode.formulation.propagate_changes()
            self.layup.anode.mass_loading = 1.0  # less than the sulfur can take
            self.layup.anode.propagate_changes()
        self.cell.minimum_operating_voltage = self.cell.minimum_operating_voltage_range[0]
        self.assertLess(self.layup.np_ratio, 1)
        self.assertAlmostEqual(self.cell.irreversible_capacity, self.capacity_of(self.layup.anode), places=4)
        self.assert_first_discharge_follows_the_sulfur()
        top = self.layup.cathode.formulation.voltage_cutoff  # the sulfur's, less 0 V
        self.assertAlmostEqual(self.cell.capacity_curve["Voltage (V)"].max(), top, places=6)

    def test_several_assemblies_and_back_to_a_plain_cell(self):
        self.use_sulfur()
        self.use_foil(20)
        built = self.cell._capacity_as_built()
        self.cell.n_electrode_assembly = 2
        self.assertAlmostEqual(self.cell._capacity_as_built(), 2 * built)
        self.assertAlmostEqual(self.cell.irreversible_capacity * 3600, 2 * built)

        # unmarked again, the pairing leaves nothing behind
        for electrode in (self.layup.cathode, self.layup.anode):
            electrode.formulation.active_material_1.made_charged = False
            electrode.formulation.active_material_1.propagate_changes()
        self.assertEqual(self.cell._capacity_as_built(), 0)
        for curve in (self.cell.cathode_capacity_curve, self.cell.anode_capacity_curve):
            self.assertAlmostEqual(curve["Capacity (Ah)"].min(), 0, places=4)
        half_cells = self.layup._half_cell_areal_curves()
        self.assertIs(half_cells[0], self.layup.cathode._areal_capacity_curve)
        self.assertIs(half_cells[1], self.layup.anode._areal_capacity_curve)

    def test_a_foil_does_not_limit_a_cathode_with_its_own_lithium(self):
        """What a lithium-rich cathode sends over is plated on top of the foil, at the
        foil's own voltage."""
        self.assertEqual(self.use_foil(50), set())
        capacity, energy = self.cell.reversible_capacity, self.cell.energy
        self.assertGreater(self.layup.np_ratio, 1)
        self.use_foil(5)
        self.assertLess(self.layup.np_ratio, 1)
        self.assertAlmostEqual(self.cell.reversible_capacity, capacity)
        self.assertEqual(self.cell.built_state_of_charge, 0)

        self.use_foil(50, voltage=0.6)  # an alloy, such as Li-In
        alloy = self.cell.energy
        self.assertAlmostEqual(energy - alloy, 0.6 * self.cell.reversible_capacity, delta=0.02 * energy)
        self.use_foil(50, voltage=0.6, made_charged=False)  # big enough not to limit
        self.assertAlmostEqual(self.cell.energy, alloy, places=3)

    def set_blend(self, electrode, material_1, material_2, share_2):
        """Give an electrode's active slots two materials; returns the warnings raised."""
        formulation = electrode.formulation
        total = sum(formulation.active_materials.values())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # 100 % only once every slot is set
            formulation.active_material_1 = material_1
            formulation.active_material_2 = material_2
            formulation.active_material_1_weight = total * (1 - share_2)
            formulation.active_material_2_weight = total * share_2
        return self.recompute(formulation)

    def test_blends_cycle_the_lithium_they_are_made_with(self):
        """What a cathode blend brings of its own adds to the foil's, up to all it can
        take, and the cell can be saved and copied."""
        self.use_sulfur()
        for foil in (5, 400):
            self.use_foil(foil)
            for share in (0, 0.01, 0.3, 0.9):
                with self.subTest(foil=foil, li2s=share):
                    li2s = ocd.CathodeMaterial.from_database("Li₂S")
                    said = self.set_blend(self.layup.cathode, self.sulfur(), li2s, share)
                    cathode, anode = (self.capacity_of(e) for e in (self.layup.cathode, self.layup.anode))
                    expected = min(cathode, anode + share * cathode)
                    self.assertAlmostEqual(self.cell.irreversible_capacity, expected, places=2)
                    built = self.cell._capacity_as_built() / 3600
                    self.assertAlmostEqual(built, expected - share * cathode, places=2)

                    state = "charged" if share < 0.5 else "discharged"
                    self.assertEqual(self.cell.built_state_of_charge, 100 if state == "charged" else 0)
                    if share:  # a material with no share does not count
                        (message,) = said
                        self.assertIn(f"taken to be built {state}, as most", message)
                    else:
                        self.assertEqual(said, set())
        # still a blend: its assembly copies have their curves cleared
        restored = ocd.PouchCell.deserialize(self.cell.serialize())
        self.assertEqual(restored, self.cell)

    def test_an_anode_made_with_some_lithium(self):
        """Silicon made charged in graphite: all a sulfur cathode gets, and on an NMC one
        it makes up for some of the first charge's loss."""
        silicon, graphite = (
            ocd.AnodeMaterial.from_database(name) for name in ("Si (Vendor A)", "Synthetic Graphite")
        )
        plain = self.cell.reversible_capacity
        self.set_blend(self.layup.anode, deepcopy(silicon), graphite, 0.98)
        blend, loading = self.cell.reversible_capacity, self.layup.anode.mass_loading
        silicon.made_charged = True
        self.assertEqual(self.set_blend(self.layup.anode, silicon, graphite, 0.98), set())
        self.assertEqual(self.layup.anode.mass_loading, loading)
        self.assertEqual(self.cell.built_state_of_charge, 0)
        self.assertGreater(self.cell.reversible_capacity, blend)
        self.assertGreater(plain, 0)

        self.assertEqual(self.use_sulfur(), set())
        made = self.layup._made_areal_charges()[1]
        area = self.cell.reference_electrode_assembly._interfacial_area
        self.assertAlmostEqual(self.cell.irreversible_capacity, made * area / 3600, delta=0.1)

    def test_an_older_engine_refuses_the_formulation(self):
        """It would pair the electrodes as if none were made charged. The material alone,
        and every other formulation, stay readable."""
        marker = lambda thing: thing._version_marker().get("__schema_version__", 0)
        formulation = self.layup.cathode.formulation
        self.assertEqual(marker(formulation), 0)
        formulation.basis = "volume"
        self.assertEqual(marker(formulation), 1)
        formulation.active_material_1 = self.sulfur()
        self.assertEqual(marker(formulation), 2)
        self.assertEqual(marker(formulation.active_material_1), 0)
        restored = type(formulation).deserialize(formulation.serialize())
        self.assertTrue(restored.made_charged)
        self.assertEqual(restored.basis, "volume")
        # with no share yet, too: raising it later must not have lost the flag
        self.set_blend(self.layup.cathode, ocd.CathodeMaterial.from_database("Li₂S"), self.sulfur(), 0.0)
        restored = type(self.cell).deserialize(self.cell.serialize())
        materials = restored.reference_electrode_assembly.layup.cathode.formulation.active_materials
        self.assertEqual([m.made_charged for m in materials], [False, True])

    def test_a_cell_an_older_engine_built_is_read_as_it_built_it(self):
        """It took no notice of the flag, so its cell is an ordinary one, and stays so."""
        self.layup.cathode.formulation.active_material_1 = ocd.CathodeMaterial.from_database("Li₂S")
        self.recompute(self.layup.cathode.formulation)
        self.use_foil(40, made_charged=False)
        for electrode in (self.layup.cathode, self.layup.anode):
            electrode.formulation.active_material_1._made_charged = True
        with patch.object(ocd.CathodeFormulation, "_version_marker", lambda self: {}), \
                patch.object(ocd.AnodeFormulation, "_version_marker", lambda self: {}):
            payload = self.cell.serialize()
        restored = ocd.PouchCell.deserialize(payload)
        self.assertEqual(restored.built_state_of_charge, 0)
        capacity = restored.reversible_capacity
        self.assertEqual(capacity, self.cell.reversible_capacity)
        assemblies = restored.n_electrode_assembly
        restored.n_electrode_assembly = assemblies + 1
        self.assertAlmostEqual(restored.reversible_capacity, capacity * (assemblies + 1) / assemblies)

    def test_a_cell_gives_no_more_than_the_lithium_it_has(self):
        """At a low cutoff, and with electrodes made only partly charged."""
        silicon, graphite, li2s = (
            cls.from_database(name) for cls, name in (
                (ocd.AnodeMaterial, "Si (Vendor A)"),
                (ocd.AnodeMaterial, "Synthetic Graphite"),
                (ocd.CathodeMaterial, "Li₂S"),
            )
        )
        # an anode that keeps more than the sulfur has left to send back
        self.use_sulfur()
        silicon.made_charged = True
        self.set_blend(self.layup.anode, graphite, silicon, 0.01)
        self.layup.np_ratio_control_mode = "fixed_cathode"
        self.layup.np_ratio = 1
        self.recompute(self.layup)
        capacities = []
        low, high = self.cell.maximum_operating_voltage_range
        low = max(low, self.cell.minimum_operating_voltage + 0.05)
        for share in (1, 0.5, 0.25, 0):
            self.cell.maximum_operating_voltage = low + share * (high - low)
            capacities.append((self.cell.irreversible_capacity, self.cell.reversible_capacity))
        for in_or_out in zip(*capacities):
            self.assertEqual(list(in_or_out), sorted(in_or_out, reverse=True))

        # an anode made nearly full has no room for an NMC cathode's first charge
        self.setUp()
        full = ocd.AnodeMaterial.from_database("SiGr (Vendor A)")
        full.made_charged = True
        self.set_blend(self.layup.anode, full, graphite, 0.2)
        self.assertEqual(self.cell.reference_electrode_assembly._capacity_curve[:, 0].max(), 0)

        # a little Li2S is all the lithium there is, and a bare collector keeps none of it
        self.setUp()
        self.use_sulfur()
        self.set_blend(self.layup.cathode, self.sulfur(), li2s, 0.9)
        self.layup.anode = ocd.Anode(current_collector=deepcopy(self.layup.anode.current_collector))
        self.recompute(self.layup)
        self.cell.minimum_operating_voltage = self.cell.minimum_operating_voltage_range[0]
        self.assertAlmostEqual(self.cell.reversible_capacity, self.cell.irreversible_capacity, places=3)

    def test_a_full_anode_takes_the_whole_charge_at_any_cutoff(self):
        """What it holds past its own cutoff leaves no less room for plating."""
        graphite = ocd.AnodeMaterial.from_database("Synthetic Graphite")
        graphite.made_charged = True
        formulation = self.layup.anode.formulation
        formulation.active_material_1 = graphite
        self.recompute(formulation)
        capacity = self.cell.irreversible_capacity
        formulation.voltage_cutoff = 0.05
        self.recompute(formulation)
        self.assertAlmostEqual(self.cell.irreversible_capacity, capacity, places=3)

    def test_a_measured_curve_starts_with_the_discharge(self):
        self.use_sulfur()
        self.use_foil(60)
        q = np.linspace(0, 1, 11)
        self.cell.experimental_capacity_curve = pd.DataFrame({
            "Capacity (Ah)": np.concatenate((500 * q, 450 * q)),
            "Voltage (V)": np.concatenate((3 - q, 2 + q)),
            "Direction": ["discharge"] * 11 + ["charge"] * 11,
        })
        trace = self.cell.experimental_capacity_curve_trace
        built = self.cell._capacity_as_built() / 3600
        x = {d: trace.x[trace.customdata == d] for d in ("discharge", "charge")}
        np.testing.assert_allclose(x["discharge"], built - 500 * q)
        np.testing.assert_allclose(x["charge"], built - 500 + 450 * q)


class TestFlexFrameCellElectrolyte(unittest.TestCase):
    """FlexFrameCell takes electrolyte= (None allowed), and catholyte= as its old name."""

    def setUp(self):
        self.stack = _sulfide_anode_free_stack(n_layers=2)
        frame = ocd.FlexFrame(
            material=ocd.FlexFrameMaterial(name="PEEK", density=1.3, specific_cost=12),
            width=70, height=90, border_thickness=2, cutout_height=78, thickness=4,
        )
        terminal = ocd.PouchTerminal(
            material=ocd.PrismaticContainerMaterial.from_database("Aluminum"), thickness=0.1, width=10, length=10
        )
        self.encapsulation = ocd.FlexFrameEncapsulation(
            flex_frame=frame, cathode_terminal=terminal, anode_terminal=terminal,
            laminate_sheet=ocd.LaminateSheet(areal_cost=0.02, density=1.18, thickness=150),
        )
        self.gel = ocd.Electrolyte(name="gel catholyte", density=1.18, specific_cost=20.0)

    def _cell(self, **electrolyte):
        return ocd.FlexFrameCell(
            reference_electrode_assembly=self.stack, encapsulation=self.encapsulation,
            clipped_tab_length=8, **electrolyte,
        )

    def test_without_electrolyte(self):
        cell = self._cell(electrolyte=None)
        self.assertEqual(cell.electrolyte_system, "solid")
        self.assertNotIn("Electrolyte", cell.mass_breakdown)

    def test_catholyte_is_the_old_name(self):
        by_old_name = self._cell(catholyte=self.gel)
        by_new_name = self._cell(electrolyte=deepcopy(self.gel))
        self.assertEqual(by_old_name.electrolyte.name, "gel catholyte")
        self.assertAlmostEqual(by_old_name.mass, by_new_name.mass, places=12)

    def test_electrolyte_defaults_to_none_and_is_given_once(self):
        self.assertIsNone(self._cell().electrolyte)
        with self.assertRaises(TypeError):
            self._cell(electrolyte=deepcopy(self.gel), catholyte=self.gel)


if __name__ == "__main__":
    unittest.main()
