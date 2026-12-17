# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

from copy import deepcopy
import unittest
import numpy as np
import pandas as pd
import plotly.graph_objects as go

from steer_opencell_design.Materials.Formulations import CathodeFormulation, AnodeFormulation
from steer_opencell_design.Components.Electrodes import Cathode, Anode

from steer_opencell_design.Components.CurrentCollectors.Notched import NotchedCurrentCollector
from steer_opencell_design.Components.CurrentCollectors.Tabbed import TabWeldedCurrentCollector, WeldTab
from steer_opencell_design.Components.CurrentCollectors.Punched import PunchedCurrentCollector
from steer_opencell_design.Components.CurrentCollectors.Tabless import TablessCurrentCollector

from steer_opencell_design.Materials.Other import CurrentCollectorMaterial, InsulationMaterial
from steer_opencell_design.Materials.ActiveMaterials import CathodeMaterial, AnodeMaterial
from steer_opencell_design.Materials.Binders import Binder
from steer_opencell_design.Materials.ConductiveAdditives import ConductiveAdditive
from steer_opencell_design.Materials.Electrolytes import SolidElectrolyte
from steer_opencell_design.Components.Interlayers import Interlayer
from steer_opencell_design.Materials.Other import InterlayerMaterial

from steer_core.Constants.Units import UM_TO_CM, G_TO_mG



class TestAnodeNoInsulation(unittest.TestCase):
    
    def setUp(self):
        current_collector_material = CurrentCollectorMaterial.from_database("Aluminum")
        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")

        anode_current_collector = TablessCurrentCollector(
            material=current_collector_material,
            width=132,
            length=2427,
            coated_width=127,
            thickness=13,
        )

        anode_active_material = AnodeMaterial.from_database("Hard Carbon (Vendor A)")

        anode_formulation = AnodeFormulation(
            active_materials={anode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )

        self.anode = Anode(
            formulation=anode_formulation,
            current_collector=anode_current_collector,
            calender_density=1.03,
            mass_loading=8.35,
        )

    def test_porosity_can_go_to_zero(self):
        """A fully dense (monolithic) coating is valid: the hard range starts at 0."""
        import warnings

        from steer_core.Constants.Units import KG_TO_G, M_TO_CM

        # the top end is where the held loading reaches the thickest coating
        self.assertEqual(self.anode.porosity_hard_range[0], 0)
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # no "negative porosity" warning at 0
            self.anode.porosity = 0
        self.assertAlmostEqual(self.anode.porosity, 0.0, places=9)
        theoretical = KG_TO_G / M_TO_CM**3 / self.anode._formulation._specific_volume
        self.assertAlmostEqual(self.anode.calender_density, theoretical, places=9)
        self.assertAlmostEqual(self.anode.calender_density_hard_range[1], theoretical, places=9)

    def test_electrodes(self):
        self.assertTrue(isinstance(self.anode, Anode))

    def test_serialization(self):
        serialized = self.anode.serialize()
        deserialized = Anode.deserialize(serialized)
        test_case = self.anode == deserialized
        self.assertTrue(test_case)

    def test_equality(self):
        temp_electrode = deepcopy(self.anode)
        condition = temp_electrode == self.anode
        self.assertTrue(condition)

    def test_datum_shift_updates_coordinates(self):
        """Changing the electrode datum should translate top-down coating coordinates by the same delta.

        We shift the x component of the datum and verify all x coordinates of the coating trace
        shift accordingly (within floating point tolerance)."""
        # Get initial coordinates
        coating_trace_before = self.anode.top_down_coating_trace
        xs_before = list(coating_trace_before.x)
        old_datum = self.anode.datum
        shift_x = 100.0  # mm

        fig1 = self.anode.plot_top_down_view()

        # Apply datum shift
        self.anode.datum = (old_datum[0] + shift_x, old_datum[1], old_datum[2])

        fig2 = self.anode.plot_top_down_view()

        # Get new coordinates
        coating_trace_after = self.anode.top_down_coating_trace
        xs_after = list(coating_trace_after.x)

        # Sanity checks
        self.assertEqual(len(xs_before), len(xs_after), "Coordinate length should remain constant after shift")
        # Compute per-point shifts
        deltas = [after - before for before, after in zip(xs_before, xs_after)]
        # Assert all deltas approximately equal shift_x
        for d in deltas:
            self.assertAlmostEqual(d, shift_x, places=6, msg=f"Expected x shift {shift_x} mm, got {d} mm")

        # Additionally verify datum updated
        self.assertAlmostEqual(self.anode.datum[0] - old_datum[0], shift_x, places=6)

        # fig1.show()
        # fig2.show()

    def test_datum_shift_updates_coordinates_y(self):
        """Changing the electrode datum y should translate top-down coating coordinates y values by the same delta."""
        coating_trace_before = self.anode.top_down_coating_trace
        ys_before = list(coating_trace_before.y)
        old_datum = self.anode.datum
        shift_y = 75.0  # mm

        fig1 = self.anode.plot_top_down_view()

        # Apply datum shift (y only)
        self.anode.datum = (old_datum[0], old_datum[1] + shift_y, old_datum[2])

        fig2 = self.anode.plot_top_down_view()

        coating_trace_after = self.anode.top_down_coating_trace
        ys_after = list(coating_trace_after.y)

        self.assertEqual(len(ys_before), len(ys_after), "Coordinate length should remain constant after y shift")
        deltas = [after - before for before, after in zip(ys_before, ys_after)]
        for d in deltas:
            self.assertAlmostEqual(d, shift_y, places=6, msg=f"Expected y shift {shift_y} mm, got {d} mm")
        self.assertAlmostEqual(self.anode.datum[1] - old_datum[1], shift_y, places=6)

        # fig1.show()
        # fig2.show()

    def test_serialization_preserves_propagation_capability(self):
        """Test that propagate_changes() works correctly after serialization/deserialization.
        
        Tests that:
        1. Modifying a property low in the hierarchy (current_collector.thickness)
        2. Calling propagate_changes() on that child object
        3. Updates a property at a higher level (electrode.mass)
        
        This should work both before and after serialization.
        """
        # Get original properties
        original_mass = self.anode.mass
        original_cc_thickness = self.anode.current_collector.thickness
        
        # Modify low in hierarchy (current collector thickness)
        self.anode.current_collector.thickness = original_cc_thickness * 2
        
        # Call propagate_changes() to bubble up the change
        self.anode.current_collector.propagate_changes()
        
        # Verify parent property (mass) changed
        self.assertGreater(self.anode.mass, original_mass)
        modified_mass = self.anode.mass
        
        # Reset and verify
        self.anode.current_collector.thickness = original_cc_thickness
        self.anode.current_collector.propagate_changes()
        self.assertAlmostEqual(self.anode.mass, original_mass, places=1)
        
        # Serialize and deserialize
        serialized = self.anode.serialize()
        deserialized_anode = Anode.deserialize(serialized)
        
        # Verify deserialized has same properties
        self.assertAlmostEqual(deserialized_anode.mass, original_mass, places=1)
        self.assertEqual(deserialized_anode.current_collector.thickness, original_cc_thickness)
        
        # Modify low in hierarchy on deserialized object
        deserialized_anode.current_collector.thickness = original_cc_thickness * 2
        
        # Call propagate_changes() on deserialized object
        deserialized_anode.current_collector.propagate_changes()
        
        # Verify parent property changed on deserialized object
        self.assertGreater(deserialized_anode.mass, original_mass)
        self.assertAlmostEqual(deserialized_anode.mass, modified_mass, places=1)

    def test_set_formulation_to_none_makes_anode_free(self):
        """Setting formulation=None on a normal anode should turn it anode-free."""
        # Verify it starts as a normal anode
        self.assertFalse(self.anode._is_anode_free)
        self.assertIsNotNone(self.anode.formulation)
        self.assertIsNotNone(self.anode._areal_capacity_curve)

        # Set formulation to None
        self.anode.formulation = None

        # Verify it became anode-free
        self.assertTrue(self.anode._is_anode_free)
        self.assertIsNone(self.anode.formulation)
        self.assertIsNone(self.anode._areal_capacity_curve)
        self.assertEqual(self.anode.coating_thickness, 0.0)
        self.assertEqual(self.anode.mass_loading, 0.0)
        self.assertEqual(self.anode.calender_density, 0.0)
        self.assertEqual(self.anode.porosity, 0.0)
        self.assertAlmostEqual(self.anode.mass, self.anode.current_collector.mass, places=4)

    def test_set_formulation_back_restores_anode(self):
        """Setting a formulation on an anode-free anode should restore normal behavior."""
        # Save original state
        original_formulation = self.anode.formulation
        original_mass_loading = self.anode.mass_loading
        original_calender_density = self.anode.calender_density
        original_mass = self.anode.mass
        original_thickness = self.anode.thickness
        original_porosity = self.anode.porosity

        # Make it anode-free
        self.anode.formulation = None
        self.assertTrue(self.anode._is_anode_free)

        # Restore formulation and coating parameters
        self.anode.formulation = original_formulation
        self.anode.mass_loading = original_mass_loading
        self.anode.calender_density = original_calender_density

        # Verify it is no longer anode-free and properties are restored
        self.assertFalse(self.anode._is_anode_free)
        self.assertIsNotNone(self.anode.formulation)
        self.assertIsNotNone(self.anode._areal_capacity_curve)
        self.assertAlmostEqual(self.anode.mass, original_mass, places=1)
        self.assertAlmostEqual(self.anode.thickness, original_thickness, places=1)
        self.assertAlmostEqual(self.anode.porosity, original_porosity, places=1)

    def test_coated_anode_requires_coating_inputs(self):
        """A formulation means a coating, so both coating inputs are required."""
        formulation = self.anode.formulation
        current_collector = self.anode.current_collector

        for omitted in ("mass_loading", "calender_density", "both"):
            kwargs = {"mass_loading": 8.35, "calender_density": 1.03}
            if omitted == "both":
                kwargs = {}
            else:
                del kwargs[omitted]

            with self.subTest(omitted=omitted):
                with self.assertRaises(ValueError):
                    Anode(
                        formulation=formulation,
                        current_collector=current_collector,
                        **kwargs,
                    )

    def test_setters_after_deserialization(self):
        """Setters must work on objects rebuilt without __init__ (saved designs)."""
        restored = Anode.deserialize(self.anode.serialize())

        restored.mass_loading = 9.0
        self.assertAlmostEqual(restored.mass_loading, 9.0, places=6)

        restored.calender_density = 1.2
        self.assertAlmostEqual(restored.calender_density, 1.2, places=6)


class TestCathodePunchedCurrentCollector(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        active_material1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        conductive_additive1 = ConductiveAdditive.from_database("Super P")
        conductive_additive2 = ConductiveAdditive.from_database("Graphite")
        binder1 = Binder.from_database("PVDF")
        binder2 = Binder.from_database("CMC")

        formulation = CathodeFormulation(
            active_materials={
                active_material1: 90,
            },
            binders={binder1: 3, binder2: 2},
            conductive_additives={conductive_additive1: 3, conductive_additive2: 2},
        )

        cc_material = CurrentCollectorMaterial.from_database("Aluminum")

        current_collector = PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=280,
            thickness=12,
            tab_width=50,
            tab_height=30,
            tab_position=50,
            coated_tab_height=3,
            insulation_width=10,
        )

        insulation = InsulationMaterial.from_database("Aluminium Oxide, 95%")

        self.cathode = Cathode(
            formulation=formulation,
            mass_loading=10.68,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=25,
        )

    def test_electrodes(self):
        self.assertTrue(isinstance(self.cathode, Cathode))
        self.assertTrue(isinstance(self.cathode.current_collector, PunchedCurrentCollector))
        self.assertTrue(isinstance(self.cathode.formulation, CathodeFormulation))

        def round_nested(d, places=2):
            return {k: round_nested(v, places) if isinstance(v, dict) else round(v, places) for k, v in d.items()}

        self.assertEqual(
            round_nested(self.cathode.mass_breakdown),
            {
                "Coating": {
                    "NaNiMn P2-O3 Composite": 15.74,
                    "PVDF": 0.52,
                    "CMC": 0.35,
                    "Super P": 0.52,
                    "Graphite": 0.35,
                },
                "Current Collector": 2.77,
                "Electrical Insulation": 0.41,
            },
        )

        def sum_nested_dict(data):
            """Recursively sum all numeric values in a nested dictionary"""
            total = 0
            for key, value in data.items():
                if isinstance(value, dict):
                    total += sum_nested_dict(value)  # Recursive call for nested dict
                elif isinstance(value, (int, float)):
                    total += value
            return total

        self.assertAlmostEqual(self.cathode._mass, sum_nested_dict(self.cathode._mass_breakdown), 5)

        self.assertAlmostEqual(self.cathode.calender_density, 2.60, places=2)
        self.assertAlmostEqual(self.cathode.mass_loading, 10.68, places=2)
        self.assertAlmostEqual(self.cathode.insulation_thickness, 25, places=5)
        self.assertAlmostEqual(self.cathode.formulation.mass, 17.49, places=2)
        self.assertAlmostEqual(self.cathode.coating_thickness, 41.08, places=2)
        self.assertAlmostEqual(self.cathode.mass, 20.67, places=2)

    def test_breakdown_plots(self):
        plot_cost = self.cathode.plot_cost_breakdown(title="Cost Breakdown Plot")
        plot_mass = self.cathode.plot_mass_breakdown(title="Mass Breakdown Plot")
        # plot_cost.show()
        # plot_mass.show()

    def test_half_cell_curve(self):
        self.cathode.voltage_cutoff = 4.0
        voltage = self.cathode.formulation._capacity_curve[:, 1].max()
        self.assertAlmostEqual(voltage, 4.0, places=5)
        figure = self.cathode.plot_areal_capacity_curve()
        # figure.show()

    def test_views(self):

        figure0 = self.cathode.plot_top_down_view()
        figure1 = self.cathode.plot_top_down_view()
        figure2 = self.cathode.plot_a_side_view()
        figure3 = self.cathode.plot_b_side_view()
        figure4 = self.cathode.plot_right_left_view()
        figure5 = self.cathode.plot_cross_section()

        # figure0.show()
        # figure1.show()
        # figure2.show()
        # figure3.show()
        # figure4.show()
        # figure5.show()

    def test_flip(self):

        figure1 = self.cathode.plot_top_down_view()
        self.cathode._flip("x")
        figure2 = self.cathode.plot_top_down_view()
        self.cathode._flip("y")
        figure3 = self.cathode.plot_top_down_view()

        # figure1.show()
        # figure2.show()
        # figure3.show()

    def test_datum_setter(self):

        figure1 = self.cathode.plot_top_down_view()

        new_datum = (
            self.cathode._current_collector.x_foil_length,
            self.cathode._current_collector.y_foil_length,
            self.cathode._thickness * 1e3,
        )

        self.cathode.datum = new_datum

        figure2 = self.cathode.plot_top_down_view()

        figure_top = go.Figure(data=figure1.data + figure2.data)

        # figure_top.show()

    def test_flip_and_setter(self):
        fig1 = self.cathode.plot_top_down_view()

        self.cathode._flip("y")
        fig2 = self.cathode.plot_top_down_view()

        current_collector = deepcopy(self.cathode.current_collector)
        current_collector.width = 400
        self.cathode.current_collector = current_collector
        fig3 = self.cathode.plot_top_down_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_datum_shift_updates_coordinates_x(self):
        """Changing the cathode datum x should translate top-down coating coordinates x values by the same delta.

        Uses full top-down figure before and after to validate shift visually (data-level)."""
        fig_before = self.cathode.plot_top_down_view()
        # Extract coating trace x values (trace name contains 'Coating')
        xs_before = None
        for trace in fig_before.data:
            if 'Coating' in trace.name:
                xs_before = list(trace.x)
                break
        self.assertIsNotNone(xs_before, "Could not find coating trace in pre-shift figure")

        old_datum = self.cathode.datum
        shift_x = 42.5  # mm
        self.cathode.datum = (old_datum[0] + shift_x, old_datum[1], old_datum[2])

        fig_after = self.cathode.plot_top_down_view()
        xs_after = None
        for trace in fig_after.data:
            if 'Coating' in trace.name:
                xs_after = list(trace.x)
                break
        self.assertIsNotNone(xs_after, "Could not find coating trace in post-shift figure")

        self.assertEqual(len(xs_before), len(xs_after), "Coordinate length should remain constant after x shift")
        deltas = [after - before for before, after in zip(xs_before, xs_after)]
        for d in deltas:
            self.assertAlmostEqual(d, shift_x, places=6, msg=f"Expected x shift {shift_x} mm, got {d} mm")
        self.assertAlmostEqual(self.cathode.datum[0] - old_datum[0], shift_x, places=6)

        # fig_before.show()
        # fig_after.show()

    def test_datum_shift_updates_coordinates_y(self):
        """Changing the cathode datum y should translate top-down coating coordinates y values by the same delta.

        Uses full top-down figure before and after to validate shift visually (data-level)."""
        fig_before = self.cathode.plot_top_down_view()
        ys_before = None
        for trace in fig_before.data:
            if 'Coating' in trace.name:
                ys_before = list(trace.y)
                break
        self.assertIsNotNone(ys_before, "Could not find coating trace in pre-shift figure")

        old_datum = self.cathode.datum
        shift_y = 33.3  # mm
        self.cathode.datum = (old_datum[0], old_datum[1] + shift_y, old_datum[2])

        fig_after = self.cathode.plot_top_down_view()
        ys_after = None
        for trace in fig_after.data:
            if 'Coating' in trace.name:
                ys_after = list(trace.y)
                break
        self.assertIsNotNone(ys_after, "Could not find coating trace in post-shift figure")

        self.assertEqual(len(ys_before), len(ys_after), "Coordinate length should remain constant after y shift")
        deltas = [after - before for before, after in zip(ys_before, ys_after)]
        for d in deltas:
            self.assertAlmostEqual(d, shift_y, places=6, msg=f"Expected y shift {shift_y} mm, got {d} mm")
        self.assertAlmostEqual(self.cathode.datum[1] - old_datum[1], shift_y, places=6)

        # fig_before.show()
        # fig_after.show()

    def test_cathode_rejects_none_formulation(self):
        """Only an Anode can be formulation-free; a cathode-free cell has no meaning."""
        # the error must name the real problem, not the coating inputs
        with self.assertRaisesRegex(ValueError, "only an Anode"):
            Cathode(
                formulation=None,
                mass_loading=12,
                current_collector=self.cathode.current_collector,
                calender_density=2.6,
            )

        with self.assertRaisesRegex(ValueError, "only an Anode"):
            self.cathode.formulation = None

        # the rejected assignment must leave the cathode intact
        self.assertIsNotNone(self.cathode.formulation)
        self.assertFalse(self.cathode._is_anode_free)


    def test_cathode_porosity_can_go_to_zero(self):
        self.assertEqual(self.cathode.porosity_hard_range[0], 0)
        self.cathode.porosity = 0
        self.assertAlmostEqual(self.cathode.porosity, 0.0, places=9)


class TestCathodeTwoMaterialNotched(unittest.TestCase):
    def setUp(self):
        material1 = CathodeMaterial.from_database("LFP")
        material2 = CathodeMaterial.from_database("NMC811")
        material2.extrapolation_window = 0.5

        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")

        formulation = CathodeFormulation(
            active_materials={material1: 67, material2: 28},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = CurrentCollectorMaterial.from_database("Copper")

        current_collector = NotchedCurrentCollector(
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

        insulation = InsulationMaterial.from_database("Aluminium Oxide, 99.5%")

        self.cathode = Cathode(
            formulation=formulation,
            mass_loading=6.2,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        self.cathode.voltage_cutoff = 4.1

    def test_electrodes(self):
        
        self.assertTrue(isinstance(self.cathode, Cathode))

        self.assertTrue(
            self.cathode.mass_breakdown,
            {
                "Formulation": {
                    "LFP": 110.66,
                    "NMC811": 46.25,
                    "PVDF": 3.3,
                    "Super P": 4.96,
                },
                "Current Collector": 98.51,
                "Electrical Insulation": 1.6,
            },
        )

        self.assertTrue(
            self.cathode.cost_breakdown,
            {
                "Formulation": {
                    "LFP": 0.66,
                    "NMC811": 1.16,
                    "PVDF": 0.04,
                    "Super P": 0.07,
                },
                "Current Collector": 1.78,
                "Electrical Insulation": 0.18,
            },
        )

        def sum_nested_dict(data):
            """Recursively sum all numeric values in a nested dictionary"""
            total = 0
            for key, value in data.items():
                if isinstance(value, dict):
                    total += sum_nested_dict(value)  # Recursive call for nested dict
                elif isinstance(value, (int, float)):
                    total += value
            return total

        self.assertAlmostEqual(self.cathode._cost, sum_nested_dict(self.cathode._cost_breakdown), 5)
        self.assertAlmostEqual(self.cathode._mass, sum_nested_dict(self.cathode._mass_breakdown), 5)

    def test_half_cell_curve(self):
        figure1 = self.cathode.plot_areal_capacity_curve()
        figure2 = self.cathode.plot_areal_capacity_curve()
        # figure1.show()
        # figure2.show()

    def test_views(self):
        figure1 = self.cathode.plot_a_side_view()
        figure2 = self.cathode.plot_b_side_view()
        # figure1.show()
        # figure2.show()


class testAnodeTabWelded(unittest.TestCase):

    def setUp(self):
        active_material = AnodeMaterial.from_database("Synthetic Graphite")
        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("CMC")

        formulation = AnodeFormulation(
            active_materials={active_material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        tab_material = CurrentCollectorMaterial.from_database("Copper")

        tab = WeldTab(material=tab_material, width=10, length=110, thickness=10)

        cc_material = CurrentCollectorMaterial.from_database("Copper")

        current_collector = TabWeldedCurrentCollector(
            material=cc_material,
            length=3000,
            width=160,
            thickness=10,
            weld_tab=tab,
            weld_tab_positions=[40, 400, 2800],
            skip_coat_width=30,
            tab_overhang=30,
            tab_weld_side="a",
        )

        self.anode = Anode(
            formulation=formulation,
            mass_loading=10.68,
            current_collector=current_collector,
            calender_density=1.60,
        )

        self.anode.voltage_cutoff = 0.02

    def test_electrodes(self):
        self.assertTrue(isinstance(self.anode, Anode))
        self.assertTrue(isinstance(self.anode.current_collector, TabWeldedCurrentCollector))
        self.assertTrue(isinstance(self.anode.formulation, AnodeFormulation))

        def round_nested(d, places=2):
            return {k: round_nested(v, places) if isinstance(v, dict) else round(v, places) for k, v in d.items()}

        self.assertEqual(
            round_nested(self.anode.mass_breakdown),
            {
                "Coating": {
                    "Synthetic Graphite": 89.51,
                    "CMC": 4.97,
                    "Super P": 4.97,
                },
                "Current Collector": 43.6,
            },
        )

        def sum_nested_dict(data):
            """Recursively sum all numeric values in a nested dictionary"""
            total = 0
            for key, value in data.items():
                if isinstance(value, dict):
                    total += sum_nested_dict(value)  # Recursive call for nested dict
                elif isinstance(value, (int, float)):
                    total += value
            return total

        self.assertAlmostEqual(self.anode._mass, sum_nested_dict(self.anode._mass_breakdown), 5)

    def test_equality(self):
        temp_electrode = deepcopy(self.anode)
        condition = temp_electrode == self.anode
        self.assertTrue(condition)

    def test_half_cell_curve(self):
        figure1 = self.anode.plot_areal_capacity_curve()
        # figure1.show()

    def test_views(self):
        figure1 = self.anode.plot_a_side_view()
        figure2 = self.anode.plot_b_side_view()
        figure3 = self.anode.plot_top_down_view()

        # figure1.show()
        # figure2.show()
        # figure3.show()


class TestElectrodeControlModes(unittest.TestCase):
    """Test the electrode control mode system."""

    def setUp(self):
        """Set up test fixtures for control mode testing."""
        # Create test materials
        active_material = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")

        self.formulation = CathodeFormulation(
            active_materials={active_material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = CurrentCollectorMaterial.from_database("Aluminum")

        self.current_collector = PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=280,
            thickness=12,
            tab_width=50,
            tab_height=30,
            tab_position=50,
            coated_tab_height=3,
            insulation_width=0,  # No insulation to avoid database dependency
        )

        # Create test electrode with known initial values
        self.cathode = Cathode(
            formulation=self.formulation,
            mass_loading=20.0,  # mg/cm²
            current_collector=self.current_collector,
            calender_density=2.5,  # g/cm³
        )

    def test_default_control_mode(self):
        """Test that default control mode is MAINTAIN_CALENDER_DENSITY."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        self.assertEqual(self.cathode._control_mode, ElectrodeControlMode.MAINTAIN_CALENDER_DENSITY)

        # Test default behavior - coating thickness change should adjust mass loading
        initial_calender_density = self.cathode.calender_density
        initial_coating_thickness = self.cathode.coating_thickness
        initial_mass_loading = self.cathode.mass_loading

        # Change coating thickness
        new_coating_thickness = initial_coating_thickness * 1.2
        self.cathode.coating_thickness = new_coating_thickness

        # Calender density should remain the same (within tolerance)
        self.assertAlmostEqual(self.cathode.calender_density, initial_calender_density, places=6)

        # Mass loading should have changed proportionally
        expected_mass_loading = initial_mass_loading * 1.2
        self.assertAlmostEqual(self.cathode.mass_loading, expected_mass_loading, places=2)

    def test_maintain_mass_loading_mode(self):
        """Test MAINTAIN_MASS_LOADING control mode."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        # Switch to maintain mass loading mode
        self.cathode.control_mode = ElectrodeControlMode.MAINTAIN_MASS_LOADING

        initial_mass_loading = self.cathode.mass_loading
        initial_coating_thickness = self.cathode.coating_thickness
        initial_calender_density = self.cathode.calender_density

        # Test 1: Change coating thickness -> should adjust calender density
        new_coating_thickness = initial_coating_thickness * 1.5
        self.cathode.coating_thickness = new_coating_thickness

        # Mass loading should remain the same
        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=6)

        # Calender density should have changed
        expected_calender_density = initial_calender_density / 1.5
        self.assertAlmostEqual(self.cathode.calender_density, expected_calender_density, places=2)

        # Test 2: Change calender density -> should adjust coating thickness
        current_coating_thickness = self.cathode.coating_thickness
        new_calender_density = self.cathode.calender_density * 1.3
        self.cathode.calender_density = new_calender_density

        # Mass loading should remain the same
        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=6)

        # Coating thickness should have changed
        expected_coating_thickness = current_coating_thickness / 1.3
        self.assertAlmostEqual(self.cathode.coating_thickness, expected_coating_thickness, delta=0.5)

    def test_maintain_coating_thickness_mode(self):
        """Test MAINTAIN_COATING_THICKNESS control mode."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        # Switch to maintain coating thickness mode
        self.cathode.control_mode = ElectrodeControlMode.MAINTAIN_COATING_THICKNESS

        initial_mass_loading = self.cathode.mass_loading
        initial_coating_thickness = self.cathode.coating_thickness
        initial_calender_density = self.cathode.calender_density

        # Test 1: Change mass loading -> should adjust calender density
        new_mass_loading = initial_mass_loading * 1.4
        self.cathode.mass_loading = new_mass_loading

        # Coating thickness should remain the same
        self.assertAlmostEqual(self.cathode.coating_thickness, initial_coating_thickness, places=6)

        # Calender density should have changed
        expected_calender_density = initial_calender_density * 1.4
        self.assertAlmostEqual(self.cathode.calender_density, expected_calender_density, places=4)

        # Test 2: Change calender density -> should adjust mass loading
        current_mass_loading = self.cathode.mass_loading
        new_calender_density = self.cathode.calender_density * 0.8
        self.cathode.calender_density = new_calender_density

        # Coating thickness should remain the same
        self.assertAlmostEqual(self.cathode.coating_thickness, initial_coating_thickness, places=6)

        # Mass loading should have changed
        expected_mass_loading = current_mass_loading * 0.8
        self.assertAlmostEqual(self.cathode.mass_loading, expected_mass_loading, places=2)

    def test_coating_thickness_setter_with_maintain_coating_thickness_mode(self):
        """Test that coating thickness setter works correctly in MAINTAIN_COATING_THICKNESS mode."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        # Set up electrode in MAINTAIN_COATING_THICKNESS mode
        self.cathode.control_mode = ElectrodeControlMode.MAINTAIN_COATING_THICKNESS

        # Get initial values
        initial_coating_thickness = self.cathode.coating_thickness
        initial_mass_loading = self.cathode.mass_loading
        initial_calender_density = self.cathode.calender_density

        # Try to change coating thickness
        new_coating_thickness = initial_coating_thickness * 1.5
        self.cathode.coating_thickness = new_coating_thickness

        # Coating thickness should have changed
        self.assertAlmostEqual(self.cathode.coating_thickness, new_coating_thickness, places=1)

        # In MAINTAIN_COATING_THICKNESS mode, neither mass loading nor calender density
        # should automatically adjust to this change - it should be an independent setting
        # (though the physics relationship may be temporarily broken)

        # At minimum, the coating thickness should actually be set to the new value
        self.assertNotEqual(self.cathode.coating_thickness, initial_coating_thickness)

    def test_coating_thickness_setter_in_other_modes(self):
        """Test that coating thickness setter still works correctly in other control modes."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        # Test MAINTAIN_CALENDER_DENSITY mode (default)
        self.cathode.control_mode = ElectrodeControlMode.MAINTAIN_CALENDER_DENSITY

        initial_coating_thickness = self.cathode.coating_thickness
        initial_calender_density = self.cathode.calender_density

        # Change coating thickness
        new_coating_thickness = initial_coating_thickness * 1.2
        self.cathode.coating_thickness = new_coating_thickness

        # Coating thickness should change
        self.assertAlmostEqual(self.cathode.coating_thickness, new_coating_thickness, places=1)

        # Calender density should remain constant (within tolerance)
        self.assertAlmostEqual(self.cathode.calender_density, initial_calender_density, places=5)

        # Test MAINTAIN_MASS_LOADING mode
        self.cathode.control_mode = ElectrodeControlMode.MAINTAIN_MASS_LOADING

        initial_mass_loading = self.cathode.mass_loading
        initial_coating_thickness = self.cathode.coating_thickness

        # Change coating thickness
        new_coating_thickness_2 = initial_coating_thickness * 1.3
        self.cathode.coating_thickness = new_coating_thickness_2

        # Coating thickness should change
        self.assertAlmostEqual(self.cathode.coating_thickness, new_coating_thickness_2, places=1)

        # Mass loading should remain constant (within tolerance)
        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=5)

    def test_areal_capacity_curve_scales_with_mass_loading(self):
        """Test that areal capacity curve scales proportionally when mass_loading changes."""
        # Get initial areal capacity curve
        initial_mass_loading = self.cathode.mass_loading
        initial_curve = self.cathode.areal_capacity_curve
        initial_max_capacity = initial_curve["Areal Capacity (mAh/cm²)"].max()
        
        # Change mass loading by a known factor
        scaling_factor = 1.5
        new_mass_loading = initial_mass_loading * scaling_factor
        self.cathode.mass_loading = new_mass_loading
        
        # Get new areal capacity curve
        new_curve = self.cathode.areal_capacity_curve
        new_max_capacity = new_curve["Areal Capacity (mAh/cm²)"].max()
        
        # Assert that max capacity scaled proportionally
        expected_max_capacity = initial_max_capacity * scaling_factor
        self.assertAlmostEqual(new_max_capacity, expected_max_capacity, places=2)
        
        # Assert that the number of points in the curve remains the same
        self.assertEqual(len(initial_curve), len(new_curve))
        
        # Assert that voltage values remain unchanged
        self.assertTrue((initial_curve["Voltage (V)"] == new_curve["Voltage (V)"]).all())
        
        # Assert that all capacity values scaled by the same factor
        capacity_ratio = new_curve["Areal Capacity (mAh/cm²)"] / initial_curve["Areal Capacity (mAh/cm²)"]
        self.assertTrue((capacity_ratio - scaling_factor).abs().max() < 0.01)

    def test_reversible_areal_capacity_matches_curve(self):
        """Reversible areal capacity is the span of the discharge branch."""
        curve = self.cathode.areal_capacity_curve
        discharge = curve[curve["Direction"] == "discharge"]["Areal Capacity (mAh/cm²)"]
        expected = discharge.max() - discharge.min()

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity, expected, places=10)

    def test_reversible_areal_capacity_tracks_voltage_cutoff(self):
        """Changing the voltage cutoff re-derives the cached span, not just the curve."""
        self.cathode.voltage_cutoff = 4.0

        curve = self.cathode.areal_capacity_curve
        discharge = curve[curve["Direction"] == "discharge"]["Areal Capacity (mAh/cm²)"]
        expected = discharge.max() - discharge.min()

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity, expected, places=10)

    def test_reversible_areal_capacity_scales_with_mass_loading(self):
        """Doubling mass loading doubles reversible areal capacity."""
        initial = self.cathode.reversible_areal_capacity

        self.cathode.mass_loading = self.cathode.mass_loading * 2

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity, initial * 2, places=6)

    def test_reversible_areal_capacity_setter_round_trip(self):
        """Setting reversible areal capacity solves for the mass loading that achieves it."""
        initial_mass_loading = self.cathode.mass_loading
        target = self.cathode.reversible_areal_capacity * 1.5

        self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity, target, places=6)
        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading * 1.5, places=6)

    def test_reversible_areal_capacity_heals_after_legacy_deserialization(self):
        """Blobs serialized before _reversible_areal_capacity existed must not crash the getter."""
        expected = self.cathode.reversible_areal_capacity

        state = self.cathode._to_dict()
        self.assertIn("_reversible_areal_capacity", state)
        state.pop("_reversible_areal_capacity")   # simulate a pre-feature blob
        legacy = Cathode._from_dict(state)

        self.assertAlmostEqual(legacy.reversible_areal_capacity, expected, places=6)

    def test_reversible_areal_capacity_heals_when_curve_attribute_is_absent(self):
        """A blob old enough to predate _areal_capacity_curve must not raise from the getter."""
        state = self.cathode._to_dict()
        state.pop("_reversible_areal_capacity")
        state.pop("_areal_capacity_curve")   # simulate a blob older still
        legacy = Cathode._from_dict(state)

        self.assertIsNone(legacy.reversible_areal_capacity)

    def test_reversible_areal_capacity_setter_rejects_negative(self):
        """A negative target is rejected rather than silently applied."""
        with self.assertRaises(ValueError):
            self.cathode.reversible_areal_capacity = -1.0

    def test_reversible_areal_capacity_setter_rejects_non_finite(self):
        """NaN and inf targets are rejected rather than committed to mass loading."""
        initial_mass_loading = self.cathode.mass_loading

        for target in (float("nan"), float("inf")):
            with self.subTest(target=target):
                with self.assertRaises(ValueError):
                    self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=10)

    def test_reversible_areal_capacity_setter_rejects_non_finite_cached_span(self):
        """A NaN cached span is refused instead of poisoning mass loading with NaN."""
        initial_mass_loading = self.cathode.mass_loading
        self.cathode._reversible_areal_capacity = float("nan")

        with self.assertRaises(ValueError):
            self.cathode.reversible_areal_capacity = 4.0

        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=10)

    def test_reversible_areal_capacity_setter_rejects_cleared_curve(self):
        """A cleared curve raises a clean ValueError, not an AttributeError from deep in the stack."""
        # the state _ElectrodeAssembly._clear_cached_data leaves behind: the curve
        # nulled directly on the electrode while the cached span survives
        self.cathode._areal_capacity_curve = None
        self.cathode._formulation._clear_cached_data()

        with self.assertRaises(ValueError):
            self.cathode.reversible_areal_capacity = 4.0

    def test_reversible_areal_capacity_setter_refused_in_batch_updates(self):
        """The solve divides by a span that batch_updates freezes, so it is refused outright."""
        initial_mass_loading = self.cathode.mass_loading

        with self.assertRaises(ValueError):
            with self.cathode.batch_updates():
                self.cathode.reversible_areal_capacity = 4.0

        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=10)

    def test_reversible_areal_capacity_is_undefined_for_single_point_discharge_branch(self):
        """A one-row discharge branch has no span, so it reads as undefined, not 0.0."""
        self.cathode._areal_capacity_curve = np.array([
            [0.0, 4.0, 1.0],
            [1.0, 3.0, -1.0],
        ])

        self.cathode._calculate_reversible_areal_capacity()

        self.assertIsNone(self.cathode.reversible_areal_capacity)
        with self.assertRaisesRegex(ValueError, "no usable discharge branch"):
            self.cathode.reversible_areal_capacity = 4.0

    def test_reversible_areal_capacity_setter_distinguishes_zero_width_branch(self):
        """A real but zero-width discharge branch is reported as such, not as undefined."""
        self.cathode._areal_capacity_curve = np.array([
            [1.0, 4.0, -1.0],
            [1.0, 3.0, -1.0],
        ])
        self.cathode._calculate_reversible_areal_capacity()

        self.assertEqual(self.cathode.reversible_areal_capacity, 0.0)
        with self.assertRaisesRegex(ValueError, "zero width"):
            self.cathode.reversible_areal_capacity = 4.0

    def test_reversible_areal_capacity_setter_rejects_unachievable_target(self):
        """A target beyond the coating thickness hard range is refused, not silently applied."""
        initial_mass_loading = self.cathode.mass_loading
        target = self.cathode.reversible_areal_capacity * 25

        with self.assertRaisesRegex(ValueError, "Achievable range"):
            self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=10)

    def test_reversible_areal_capacity_setter_accepts_target_at_range_limit(self):
        """The achievable bound is inclusive: the target that lands exactly on it is allowed."""
        target = self.cathode.reversible_areal_capacity_range[1]

        self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity, target, places=6)

    def test_reversible_areal_capacity_range_is_thickness_range_scaled(self):
        """The range is the coating thickness range at the current calender density."""
        span = self.cathode.reversible_areal_capacity
        ratio = span / self.cathode.mass_loading
        mass_loading_per_thickness = self.cathode.calender_density * UM_TO_CM * G_TO_mG
        expected = tuple(
            bound * mass_loading_per_thickness * ratio
            for bound in self.cathode.coating_thickness_range
        )

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity_range[0], expected[0], places=10)
        self.assertAlmostEqual(self.cathode.reversible_areal_capacity_range[1], expected[1], places=10)
        # the current value sits inside its own range
        self.assertGreater(span, self.cathode.reversible_areal_capacity_range[0])
        self.assertLess(span, self.cathode.reversible_areal_capacity_range[1])

    def test_reversible_areal_capacity_range_tracks_mass_loading(self):
        """Doubling mass loading leaves the range unmoved: calender density is held."""
        initial_range = self.cathode.reversible_areal_capacity_range

        self.cathode.mass_loading = self.cathode.mass_loading * 2

        self.assertAlmostEqual(self.cathode.reversible_areal_capacity_range[0], initial_range[0], places=6)
        self.assertAlmostEqual(self.cathode.reversible_areal_capacity_range[1], initial_range[1], places=6)

    def test_reversible_areal_capacity_range_upper_bound_is_the_thickness_limit(self):
        """The top of the range is exactly the target that fills the thickness range."""
        _, thickness_max = self.cathode.coating_thickness_range

        self.cathode.reversible_areal_capacity = self.cathode.reversible_areal_capacity_range[1]

        self.assertAlmostEqual(self.cathode.coating_thickness, thickness_max, places=6)

    def test_reversible_areal_capacity_setter_accepts_a_bound_reached_by_another_route(self):
        """A target that is mathematically at the bound but differs in the last bits is allowed."""
        _, thickness_max = self.cathode.coating_thickness_range
        # same value as the range maximum, arrived at by scaling instead
        target = self.cathode.reversible_areal_capacity * (
            thickness_max / self.cathode.coating_thickness
        )
        self.assertGreater(target, self.cathode.reversible_areal_capacity_range[1])

        self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.coating_thickness, thickness_max, places=6)

    def test_reversible_areal_capacity_range_is_none_without_a_curve(self):
        """A cleared cache leaves the range undefined rather than stale."""
        self.cathode._clear_cached_data()

        self.assertIsNone(self.cathode.reversible_areal_capacity_range)

    def test_reversible_areal_capacity_range_heals_after_legacy_deserialization(self):
        """Blobs serialized before _reversible_areal_capacity_range existed must not crash."""
        expected = self.cathode.reversible_areal_capacity_range

        state = self.cathode._to_dict()
        self.assertIn("_reversible_areal_capacity_range", state)
        state.pop("_reversible_areal_capacity_range")   # simulate a pre-feature blob
        legacy = Cathode._from_dict(state)

        self.assertAlmostEqual(legacy.reversible_areal_capacity_range[0], expected[0], places=6)
        self.assertAlmostEqual(legacy.reversible_areal_capacity_range[1], expected[1], places=6)

    def test_reversible_areal_capacity_setter_rolls_back_when_target_not_reached(self):
        """If the solve does not land on the target, mass loading is restored and it raises."""
        initial_mass_loading = self.cathode.mass_loading
        target = self.cathode.reversible_areal_capacity * 1.2
        # neutralise the span recompute so the solve cannot reach the target
        self.cathode._calculate_reversible_areal_capacity = lambda: None

        with self.assertRaisesRegex(ValueError, "restored"):
            self.cathode.reversible_areal_capacity = target

        self.assertAlmostEqual(self.cathode.mass_loading, initial_mass_loading, places=10)

    def test_reversible_areal_capacity_setter_holds_calender_density_in_all_modes(self):
        """The solve runs at constant calender density whatever the active mode is."""
        from steer_opencell_design.Components.Electrodes import ElectrodeControlMode

        for mode in ElectrodeControlMode:
            with self.subTest(mode=mode):
                cathode = deepcopy(self.cathode)
                cathode.control_mode = mode
                initial_calender_density = cathode.calender_density
                initial_porosity = cathode.porosity
                initial_coating_thickness = cathode.coating_thickness
                target = cathode.reversible_areal_capacity * 1.8

                cathode.reversible_areal_capacity = target

                self.assertAlmostEqual(cathode.reversible_areal_capacity, target, places=6)
                self.assertAlmostEqual(cathode.calender_density, initial_calender_density, places=10)
                self.assertAlmostEqual(cathode.porosity, initial_porosity, places=10)
                self.assertGreater(cathode.coating_thickness, initial_coating_thickness)
                # the caller's mode is restored, not silently rewritten
                self.assertEqual(cathode.control_mode, mode)

    def test_recalculation_survives_cleared_formulation_cache(self):
        """Recalculating with a cleared formulation cache nulls the curve instead of raising."""
        self.cathode._formulation._clear_cached_data()

        self.cathode.mass_loading = self.cathode.mass_loading * 1.01

        self.assertIsNone(self.cathode.areal_capacity_curve)
        self.assertIsNone(self.cathode.reversible_areal_capacity)

class TestElectrodePropagation(unittest.TestCase):
    """Test update propagation behavior for electrodes."""
    
    def setUp(self):
        current_collector_material = CurrentCollectorMaterial.from_database("Aluminum")
        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")
        
        self.current_collector = TablessCurrentCollector(
            material=current_collector_material,
            width=132,
            length=2427,
            coated_width=127,
            thickness=13,
        )
        
        anode_active_material = AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        
        self.formulation = AnodeFormulation(
            active_materials={anode_active_material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )
        
        self.anode = Anode(
            formulation=self.formulation,
            current_collector=self.current_collector,
            calender_density=1.03,
            mass_loading=8.35,
        )
    
    def test_current_collector_parent_reference(self):
        """Test that current collector has parent reference to electrode after assignment."""
        parent = self.current_collector._get_parent()
        self.assertIsNotNone(parent)
        self.assertIs(parent, self.anode)
    
    def test_formulation_parent_reference(self):
        """Test that formulation has parent reference to electrode after assignment."""
        parent = self.formulation._get_parent()
        self.assertIsNotNone(parent)
        self.assertIs(parent, self.anode)
    
    def test_replace_current_collector_clears_old_parent(self):
        """Test that replacing current collector clears old component's parent."""
        old_cc = self.current_collector
        
        # Create a new current collector
        current_collector_material = CurrentCollectorMaterial.from_database("Aluminum")
        new_cc = TablessCurrentCollector(
            material=current_collector_material,
            width=100,
            length=2000,
            coated_width=95,
            thickness=10,
        )
        
        # Replace current collector
        self.anode.current_collector = new_cc
        
        # Old one should have no parent
        self.assertIsNone(old_cc._get_parent())
        # New one should have parent
        self.assertIs(new_cc._get_parent(), self.anode)
    
    def test_replace_formulation_clears_old_parent(self):
        """Test that replacing formulation clears old component's parent."""
        old_formulation = self.formulation
        
        # Create a new formulation
        conductive_additive = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")
        anode_active_material = AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        
        new_formulation = AnodeFormulation(
            active_materials={anode_active_material: 92},
            binders={binder: 4},
            conductive_additives={conductive_additive: 4},
        )
        
        # Replace formulation
        self.anode.formulation = new_formulation
        
        # Old one should have no parent
        self.assertIsNone(old_formulation._get_parent())
        # New one should have parent
        self.assertIs(new_formulation._get_parent(), self.anode)
    
    def test_update_method_exists(self):
        """Test that update method exists on electrode."""
        self.assertTrue(hasattr(self.anode, 'update'))
        self.assertTrue(callable(self.anode.update))
    
    def test_propagate_changes_method_exists(self):
        """Test that propagate_changes method exists on electrode."""
        self.assertTrue(hasattr(self.anode, 'propagate_changes'))
        self.assertTrue(callable(self.anode.propagate_changes))
    
    def test_update_on_current_collector(self):
        """Test that calling update on current collector works without error."""
        # Should not raise
        self.current_collector.update()
    
    def test_propagate_changes_on_current_collector(self):
        """Test that propagate_changes bubbles up through parent."""
        # Modify a property
        initial_thickness = self.anode.current_collector.thickness
        self.anode.current_collector.thickness = initial_thickness + 1
        
        # Call propagate_changes - should not raise
        self.current_collector.propagate_changes()


class TestAnodeFree(unittest.TestCase):
    """Tests for anode-free electrode design (formulation=None)."""

    def setUp(self):
        """Create an anode-free Anode: bare current collector, no formulation."""
        cc_material = CurrentCollectorMaterial.from_database("Copper")

        self.current_collector = TablessCurrentCollector(
            material=cc_material,
            width=132,
            length=2427,
            coated_width=127,
            thickness=10,
        )

        self.anode = Anode(
            current_collector=self.current_collector,
        )

    # --- basic identity ---

    def test_creation(self):
        """Anode-free electrode should be an Anode and report _is_anode_free=True."""
        self.assertIsInstance(self.anode, Anode)
        self.assertTrue(self.anode._is_anode_free)

    def test_formulation_is_none(self):
        """Formulation should be None."""
        self.assertIsNone(self.anode.formulation)

    # --- coating-related properties should be zero ---

    def test_no_coating_properties(self):
        """Coating thickness, mass loading, calender density, and porosity should all be zero."""
        self.assertEqual(self.anode.coating_thickness, 0.0)
        self.assertEqual(self.anode.mass_loading, 0.0)
        self.assertEqual(self.anode.calender_density, 0.0)
        self.assertEqual(self.anode.porosity, 0.0)

    # --- mass / cost / thickness are CC-only ---

    def test_mass_is_cc_only(self):
        """Total mass should equal the current collector mass."""
        self.assertAlmostEqual(self.anode.mass, self.anode.current_collector.mass, places=4)

    def test_cost_is_cc_only(self):
        """Total cost should equal the current collector cost."""
        self.assertAlmostEqual(self.anode.cost, self.anode.current_collector.cost, places=4)

    def test_thickness_is_cc_only(self):
        """Total thickness should equal the current collector thickness."""
        self.assertAlmostEqual(self.anode.thickness, self.anode.current_collector.thickness, places=4)

    def test_mass_breakdown(self):
        """Mass breakdown should only contain 'Current Collector'."""
        breakdown = self.anode.mass_breakdown
        self.assertIn("Current Collector", breakdown)
        self.assertNotIn("Coating", breakdown)

    def test_cost_breakdown(self):
        """Cost breakdown should only contain 'Current Collector'."""
        breakdown = self.anode.cost_breakdown
        self.assertIn("Current Collector", breakdown)
        self.assertNotIn("Coating", breakdown)

    # --- areal capacity curve should be None ---

    def test_areal_capacity_curve_is_none(self):
        """Areal capacity curve should be None for anode-free (V=0 integration handled in Layup)."""
        self.assertIsNone(self.anode.areal_capacity_curve)
        self.assertIsNone(self.anode._areal_capacity_curve)

    def test_areal_capacity_curve_trace_is_none(self):
        """Areal capacity curve trace should be None for anode-free."""
        self.assertIsNone(self.anode.areal_capacity_curve_trace)

    def test_reversible_areal_capacity_is_none(self):
        """Reversible areal capacity should be None for anode-free."""
        self.assertIsNone(self.anode.reversible_areal_capacity)

    def test_reversible_areal_capacity_setter_is_noop(self):
        """Setting reversible areal capacity should be a no-op for anode-free."""
        self.anode.reversible_areal_capacity = 5.0

        self.assertIsNone(self.anode.reversible_areal_capacity)
        self.assertEqual(self.anode.mass_loading, 0.0)

    # --- visualisation ---

    def test_plot_areal_capacity_curve(self):
        """plot_areal_capacity_curve should return None for anode-free."""
        fig = self.anode.plot_areal_capacity_curve()
        self.assertIsNone(fig)

    def test_top_down_view(self):
        """Top-down view should be a Figure with no coating traces."""
        fig = self.anode.plot_top_down_view()
        self.assertIsInstance(fig, go.Figure)
        for trace in fig.data:
            self.assertNotIn("Coating", trace.name)
        # fig.show()

    def test_right_left_view(self):
        """Right-left view should be a Figure with no coating traces."""
        fig = self.anode.plot_right_left_view()
        self.assertIsInstance(fig, go.Figure)
        for trace in fig.data:
            self.assertNotIn("Coated Area", trace.name)
        # fig.show()

    def test_cross_section(self):
        """Cross-section should return a Figure."""
        fig = self.anode.plot_cross_section()
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    # --- properties dict ---

    def test_properties_dict(self):
        """Properties dict should include 'Anode-free' key."""
        props = self.anode.properties
        self.assertIn("Anode-free", props)
        self.assertEqual(props["Anode-free"], "Yes")
        self.assertNotIn("Coating mass", props)

    def test_voltage_cutoff_is_zero(self):
        """Voltage cutoff should be 0.0 for anode-free."""
        self.assertEqual(self.anode.voltage_cutoff, 0.0)

    # --- setters should silently no-op for anode-free ---

    def test_mass_loading_setter_noop(self):
        """Setting mass_loading on anode-free should silently no-op."""
        self.anode.mass_loading = 5.0
        self.assertEqual(self.anode.mass_loading, 0.0)
        self.assertTrue(self.anode._is_anode_free)

    def test_calender_density_setter_noop(self):
        """Setting calender_density on anode-free should silently no-op."""
        self.anode.calender_density = 2.0
        self.assertEqual(self.anode.calender_density, 0.0)
        self.assertTrue(self.anode._is_anode_free)

    def test_porosity_setter_noop(self):
        """Setting porosity on anode-free should silently no-op."""
        self.anode.porosity = 30.0
        self.assertEqual(self.anode.porosity, 0.0)
        self.assertTrue(self.anode._is_anode_free)

    def test_voltage_cutoff_setter_noop(self):
        """Setting voltage_cutoff on anode-free should silently no-op."""
        self.anode.voltage_cutoff = 0.1
        self.assertEqual(self.anode.voltage_cutoff, 0.0)
        self.assertTrue(self.anode._is_anode_free)

    def test_coating_thickness_setter_noop(self):
        """Setting coating_thickness on anode-free should silently no-op."""
        self.anode.coating_thickness = 50.0
        self.assertEqual(self.anode.coating_thickness, 0.0)
        self.assertTrue(self.anode._is_anode_free)

    # --- insulation enforcement ---

    def test_anode_free_rejects_insulation(self):
        """Anode-free electrode must not have insulation material."""
        cc_material = CurrentCollectorMaterial.from_database("Copper")
        cc = PunchedCurrentCollector(
            material=cc_material,
            width=300,
            height=280,
            thickness=12,
            tab_width=50,
            tab_height=30,
            tab_position=50,
            coated_tab_height=3,
            insulation_width=10,
        )
        insulation = InsulationMaterial.from_database("Aluminium Oxide, 95%")
        with self.assertRaises(ValueError):
            Anode(
                formulation=None,
                current_collector=cc,
                insulation_material=insulation,
                insulation_thickness=10,
            )

    # --- serialization round-trip ---

    def test_serialization(self):
        """Serialize → deserialize should produce an equal anode-free Anode."""
        serialized = self.anode.serialize()
        deserialized = Anode.deserialize(serialized)

        self.assertTrue(deserialized._is_anode_free)
        self.assertIsNone(deserialized.formulation)
        self.assertAlmostEqual(deserialized.mass, self.anode.mass, places=4)
        self.assertAlmostEqual(deserialized.cost, self.anode.cost, places=4)
        self.assertAlmostEqual(deserialized.thickness, self.anode.thickness, places=4)

    def test_anode_free_setters_after_deserialization(self):
        """Setters must stay no-ops on objects rebuilt without __init__ (saved designs)."""
        restored = Anode.deserialize(self.anode.serialize())

        restored.mass_loading = 8.35
        restored.calender_density = 1.03

        self.assertTrue(restored._is_anode_free)
        self.assertEqual(restored.mass_loading, 0.0)
        self.assertEqual(restored.calender_density, 0.0)

    # --- coating inputs are meaningless without a formulation ---

    def test_anode_free_rejects_coating_inputs(self):
        """mass_loading and calender_density describe a coating an anode-free anode lacks."""
        for name, value in (("mass_loading", 8.35), ("calender_density", 1.03)):
            with self.subTest(coating_input=name):
                with self.assertRaises(ValueError):
                    Anode(
                        formulation=None,
                        current_collector=self.current_collector,
                        **{name: value},
                    )


class TestElectrodePorosityInput(unittest.TestCase):
    """``porosity=`` in the constructor: the calender density in another form."""

    def setUp(self):
        nmc = CathodeMaterial.from_database("NMC811")
        self.lpscl = SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50.0)
        carbon = ConductiveAdditive.from_database("Super P")
        binder = Binder.from_database("PVDF")
        self.composite = CathodeFormulation(
            active_materials={nmc: 75},
            solid_electrolytes={self.lpscl: 22},
            conductive_additives={carbon: 2},
            binders={binder: 1},
        )
        self.liquid = CathodeFormulation(
            active_materials={deepcopy(nmc): 95},
            conductive_additives={deepcopy(carbon): 2.5},
            binders={deepcopy(binder): 2.5},
        )
        self.collector = PunchedCurrentCollector(
            material=CurrentCollectorMaterial.from_database("Aluminum"),
            width=50, height=50, tab_height=10, tab_width=15, tab_position=12, thickness=12,
        )

    def _cathode(self, formulation=None, **coating):
        return Cathode(
            formulation=formulation or self.composite,
            current_collector=deepcopy(self.collector),
            mass_loading=30,
            **coating,
        )

    def test_porosity_sets_the_calender_density_it_stands_for(self):
        cathode = self._cathode(porosity=8)
        self.assertAlmostEqual(cathode.porosity, 8, places=10)
        self.assertAlmostEqual(
            cathode.calender_density, 0.92 / self.composite.specific_volume, places=10
        )
        twin = self._cathode(calender_density=cathode.calender_density)
        self.assertAlmostEqual(twin.porosity, 8, places=10)
        self.assertAlmostEqual(twin.coating_thickness, cathode.coating_thickness, places=10)
        self.assertAlmostEqual(twin.mass, cathode.mass, places=12)

    def test_both_inputs_are_refused(self):
        with self.assertRaisesRegex(ValueError, "pass one of them"):
            self._cathode(calender_density=3.0, porosity=8)

    def test_neither_input_is_refused(self):
        with self.assertRaisesRegex(ValueError, "calender_density \\(or porosity\\)"):
            self._cathode()

    def test_anode_free_takes_no_porosity(self):
        collector = PunchedCurrentCollector(
            material=CurrentCollectorMaterial.from_database("Copper"),
            width=52, height=52, tab_height=10, tab_width=15, tab_position=36, thickness=8,
        )
        with self.assertRaisesRegex(ValueError, "porosity cannot be provided"):
            Anode(current_collector=collector, porosity=10)

    def test_anode_takes_porosity(self):
        graphite = AnodeMaterial.from_database("Synthetic Graphite")
        anode = Anode(
            formulation=AnodeFormulation(active_materials={graphite: 100}),
            current_collector=PunchedCurrentCollector(
                material=CurrentCollectorMaterial.from_database("Copper"),
                width=52, height=52, tab_height=10, tab_width=15, tab_position=36, thickness=8,
            ),
            mass_loading=12,
            porosity=35,
        )
        self.assertAlmostEqual(anode.porosity, 35, places=10)

    def test_positional_calender_density_still_works(self):
        cathode = Cathode(self.liquid, 20, deepcopy(self.collector), 3.2)
        self.assertAlmostEqual(cathode.calender_density, 3.2, places=10)

    def test_composite_coating_soft_porosity_range_reaches_dense(self):
        """A densified composite at 8 % sits inside its own soft ranges."""
        composite = self._cathode(porosity=8)
        self.assertEqual(composite.porosity_range[0], 0)
        low, high = composite.calender_density_range
        self.assertLessEqual(low, composite.calender_density)
        self.assertLessEqual(composite.calender_density, high)

        liquid = self._cathode(formulation=self.liquid, porosity=30)
        self.assertEqual(liquid.porosity_range[0], 15)


class TestAnodeInterlayer(unittest.TestCase):
    """An inert interlayer (e.g. Ag-C) on an anode-free anode's collector."""

    def setUp(self):
        self.silver = InterlayerMaterial(name="Silver", density=10.49, specific_cost=900.0)
        self.carbon = ConductiveAdditive(name="Carbon black", density=2.0, specific_cost=5.0)
        self.binder = Binder(name="PVDF", density=1.78, specific_cost=10.0)
        self.interlayer = Interlayer(
            materials={self.silver: 25, self.carbon: 68, self.binder: 7}, thickness=10, porosity=40
        )
        self.collector = PunchedCurrentCollector(
            material=CurrentCollectorMaterial.from_database("Copper"),
            width=52, height=52, tab_height=10, tab_width=15, tab_position=36, thickness=8,
        )
        self.anode = Anode(current_collector=deepcopy(self.collector), interlayer=self.interlayer)
        self.bare = Anode(current_collector=deepcopy(self.collector))

    def test_interlayer_blend(self):
        solids = 1 / (0.25 / 10.49 + 0.68 / 2.0 + 0.07 / 1.78)
        self.assertAlmostEqual(self.interlayer.density, solids, places=10)
        self.assertAlmostEqual(self.interlayer.specific_cost, 0.25 * 900 + 0.68 * 5 + 0.07 * 10, places=10)
        self.assertAlmostEqual(self.interlayer.areal_mass, solids * 0.6 * 10e-4 * 1000, places=10)  # mg/cm²
        self.assertEqual(self.interlayer.color, self.carbon.color)

    def test_anode_stays_anode_free(self):
        self.assertTrue(self.anode._is_anode_free)
        self.assertIsNone(self.anode.formulation)
        self.assertIsNone(self.anode.areal_capacity_curve)
        self.assertIs(self.anode.interlayer, self.interlayer)

    def test_thickness_mass_cost_and_pores(self):
        self.assertAlmostEqual(self.anode.thickness, 8 + 2 * 10, places=10)
        self.assertAlmostEqual(self.anode.coating_thickness, 10, places=10)
        self.assertAlmostEqual(self.anode.porosity, 40, places=10)
        area = self.collector.coated_area  # cm², both faces
        interlayer_mass = self.interlayer.areal_mass * area / 1000
        self.assertAlmostEqual(self.anode.mass, self.bare.mass + interlayer_mass, places=10)
        self.assertAlmostEqual(self.anode.cost, self.bare.cost + interlayer_mass / 1000 * self.interlayer.specific_cost, places=12)
        self.assertAlmostEqual(sum(self.anode.mass_breakdown["Interlayer"].values()), interlayer_mass, places=10)
        self.assertAlmostEqual(self.anode._pore_volume, area * 1e-4 * 10e-6 * 0.4, places=15)
        self.assertEqual(self.bare._pore_volume, 0)

    def test_drawn_as_the_anode_coating(self):
        self.assertIsNotNone(self.anode.a_side_coating_coordinates)
        trace = self.anode.right_left_a_side_coating_trace
        self.assertEqual(trace.fillcolor, self.interlayer.color)
        self.assertIsNotNone(self.anode.top_down_coating_trace)
        self.assertIsNotNone(self.anode.plot_cross_section())
        self.assertIsNone(self.bare.right_left_a_side_coating_trace)

    def test_ranges_hold_the_values(self):
        """The coating setters are no-ops on an anode-free anode: their ranges are the values."""
        self.assertEqual(self.anode.coating_thickness_range, (self.anode.coating_thickness,) * 2)
        self.assertEqual(self.anode.porosity_range, (self.anode.porosity,) * 2)
        self.assertEqual(self.anode.mass_loading_range, (0.0, 0.0))
        self.assertEqual(self.bare.coating_thickness_range, (0.0, 0.0))

    def test_interlayer_edit_propagates(self):
        self.interlayer.thickness = 5
        self.interlayer.propagate_changes()
        self.assertAlmostEqual(self.anode.thickness, 8 + 2 * 5, places=10)

    def test_interlayer_can_be_removed(self):
        self.anode.interlayer = None
        self.assertAlmostEqual(self.anode.thickness, 8, places=10)
        self.assertAlmostEqual(self.anode.mass, self.bare.mass, places=12)
        self.assertNotIn("Interlayer", self.anode.mass_breakdown)

    def test_only_an_anode_free_anode_takes_one(self):
        graphite = AnodeMaterial.from_database("Synthetic Graphite")
        with self.assertRaises(ValueError):
            Anode(
                formulation=AnodeFormulation(active_materials={graphite: 100}),
                current_collector=deepcopy(self.collector),
                mass_loading=10, calender_density=1.5, interlayer=self.interlayer,
            )

    def test_a_formulation_replaces_the_interlayer(self):
        graphite = AnodeMaterial.from_database("Synthetic Graphite")
        self.anode.formulation = AnodeFormulation(active_materials={graphite: 100})
        self.assertIsNone(self.anode.interlayer)
        self.assertFalse(self.anode._is_anode_free)

    def test_serialization_round_trip(self):
        restored = Anode.deserialize(self.anode.serialize())
        self.assertEqual(restored, self.anode)
        self.assertIs(restored.interlayer._get_parent(), restored)
        self.assertEqual(restored.interlayer._parent_attr_name, "interlayer")

    def test_bare_anode_free_anodes_still_compare_equal(self):
        self.assertEqual(deepcopy(self.bare), self.bare)
        self.assertEqual(Anode.deserialize(self.bare.serialize()), self.bare)

    def test_members_are_copied(self):
        """The interlayer takes copies, so a material shared with another component keeps its parent."""
        self.assertIsNone(self.carbon._get_parent())
        self.assertFalse(any(material is self.carbon for material in self.interlayer.materials))

    def test_anode_saved_before_interlayers_loads(self):
        payload = self.bare._to_dict()
        payload.pop("_interlayer", None)
        restored = Anode._from_dict(payload)
        self.assertIsNone(restored.interlayer)
        self.assertAlmostEqual(restored.thickness, 8, places=10)
