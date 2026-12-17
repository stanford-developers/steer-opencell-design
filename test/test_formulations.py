# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

import unittest
import warnings
from copy import deepcopy

import numpy as np

from steer_opencell_design.Materials.Formulations import CathodeFormulation, AnodeFormulation
from steer_opencell_design.Materials.ActiveMaterials import CathodeMaterial, AnodeMaterial
from steer_opencell_design.Materials.Binders import Binder
from steer_opencell_design.Materials.ConductiveAdditives import ConductiveAdditive
from steer_opencell_design.Materials.Electrolytes import SolidElectrolyte
from steer_core.Mixins.Serializer import SerializerMixin
from steer_core.Mixins.Serializer import SchemaVersionError
from unittest.mock import patch


class TestSimpleCathodeFormulation(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.cathode_active_material1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.cathode_active_material1.density = 4
        self.cathode_active_material1.specific_cost = 11.26

        cathode_conductive_additive1 = ConductiveAdditive.from_database("Super P")
        cathode_conductive_additive1.specific_cost = 9
        cathode_conductive_additive1.density = 1.9

        cathode_conductive_additive2 = ConductiveAdditive.from_database("Graphite")
        cathode_conductive_additive2.specific_cost = 12
        cathode_conductive_additive2.density = 1.0

        cathode_binder1 = Binder.from_database("PVDF")
        cathode_binder1.specific_cost = 15
        cathode_binder1.density = 1.7

        cathode_binder2 = Binder.from_database("CMC")
        cathode_binder2.specific_cost = 10
        cathode_binder2.density = 1.5

        self.cathode_formulation = CathodeFormulation(
            active_materials={
                self.cathode_active_material1: 90,
            },
            binders={cathode_binder1: 3, cathode_binder2: 2},
            conductive_additives={
                cathode_conductive_additive1: 3,
                cathode_conductive_additive2: 2,
            },
        )

    def test_formulation(self):
        self.assertTrue(isinstance(self.cathode_formulation, CathodeFormulation))
        self.assertEqual(len(self.cathode_formulation._active_materials), 1)
        self.assertEqual(len(self.cathode_formulation._binders), 2)
        self.assertEqual(len(self.cathode_formulation._conductive_additives), 2)
        self.assertEqual(self.cathode_formulation._name, "Cathode Formulation")
        self.assertEqual(self.cathode_formulation.name, "Cathode Formulation")
        self.assertAlmostEqual(self.cathode_formulation.density, 3.43, places=2)
        self.assertAlmostEqual(self.cathode_formulation.specific_cost, 11.29, places=2)

    def test_serialization(self):
        serialized = self.cathode_formulation.serialize()
        deserialized = CathodeFormulation.deserialize(serialized)
        condition = self.cathode_formulation == deserialized
        self.assertTrue(condition)

    def test_mass_setter(self):

        self.cathode_formulation.mass = 0.45

        self.assertAlmostEqual(self.cathode_formulation.mass, 0.45, places=10)
        self.assertAlmostEqual(self.cathode_formulation.cost, 0.01, places=2)
        self.assertAlmostEqual(self.cathode_formulation.volume, 0.13, places=2)

        material_masses = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_masses += material._mass
        for material in self.cathode_formulation.binders.keys():
            material_masses += material._mass
        for material in self.cathode_formulation.conductive_additives.keys():
            material_masses += material._mass
        self.assertAlmostEqual(material_masses, self.cathode_formulation._mass, 10)

        material_costs = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_costs += material._cost
        for material in self.cathode_formulation.binders.keys():
            material_costs += material._cost
        for material in self.cathode_formulation.conductive_additives.keys():
            material_costs += material._cost
        self.assertAlmostEqual(material_costs, self.cathode_formulation._cost, 10)

        material_volumes = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_volumes += material._volume
        for material in self.cathode_formulation.binders.keys():
            material_volumes += material._volume
        for material in self.cathode_formulation.conductive_additives.keys():
            material_volumes += material._volume
        self.assertAlmostEqual(material_volumes, self.cathode_formulation._volume, 10)

        self.assertEqual(
            {k: round(v, 2) for k, v in self.cathode_formulation.mass_breakdown.items()},
            {
                "NaNiMn P2-O3 Composite": 0.41,
                "PVDF": 0.01,
                "CMC": 0.01,
                "Super P": 0.01,
                "Graphite": 0.01,
            },
        )

        self.assertEqual(
            {k: round(v, 2) for k, v in self.cathode_formulation.cost_breakdown.items()},
            {
                "NaNiMn P2-O3 Composite": 0.0,
                "PVDF": 0.0,
                "CMC": 0.0,
                "Super P": 0.0,
                "Graphite": 0.0,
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

        self.assertAlmostEqual(self.cathode_formulation._cost, sum_nested_dict(self.cathode_formulation._cost_breakdown), 5)
        self.assertAlmostEqual(self.cathode_formulation._mass, sum_nested_dict(self.cathode_formulation._mass_breakdown), 5)

    def test_volume_setter(self):

        self.cathode_formulation.volume = 0.2

        self.assertAlmostEqual(self.cathode_formulation.volume, 0.2, places=10)
        self.assertAlmostEqual(self.cathode_formulation.mass, 0.69, places=2)
        self.assertAlmostEqual(self.cathode_formulation.cost, 0.01, places=2)

        material_masses = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_masses += material._mass
        for material in self.cathode_formulation.binders.keys():
            material_masses += material._mass
        for material in self.cathode_formulation.conductive_additives.keys():
            material_masses += material._mass
        self.assertAlmostEqual(material_masses, self.cathode_formulation._mass, 10)

        material_costs = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_costs += material._cost
        for material in self.cathode_formulation.binders.keys():
            material_costs += material._cost
        for material in self.cathode_formulation.conductive_additives.keys():
            material_costs += material._cost
        self.assertAlmostEqual(material_costs, self.cathode_formulation._cost, 10)

        material_volumes = 0
        for material in self.cathode_formulation.active_materials.keys():
            material_volumes += material._volume
        for material in self.cathode_formulation.binders.keys():
            material_volumes += material._volume
        for material in self.cathode_formulation.conductive_additives.keys():
            material_volumes += material._volume
        self.assertAlmostEqual(material_volumes, self.cathode_formulation._volume, 10)

    def test_voltage_cutoff(self):
        self.cathode_formulation.voltage_cutoff = 4.2
        figure = self.cathode_formulation.plot_specific_capacity_curve(add_materials=True)

        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[10],
            12.8,
        )
        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[20],
            25.7,
        )
        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[80],
            102.8,
        )

        # figure.show()

    def test_set_voltage_cutoff_edge_case(self):
        lower_voltage = self.cathode_formulation.voltage_cutoff_range[0]
        self.cathode_formulation.voltage_cutoff = lower_voltage

        upper_voltage = self.cathode_formulation.voltage_cutoff_range[1]
        self.cathode_formulation.voltage_cutoff = upper_voltage

        self.assertEqual(self.cathode_formulation.voltage_cutoff, upper_voltage)
        self.assertEqual(
            self.cathode_formulation.voltage_cutoff_hard_range,
            (lower_voltage, upper_voltage),
        )

    def test_active_material_setter(self):
        old_cutoff_voltage = self.cathode_formulation.voltage_cutoff
        new_active_material = CathodeMaterial.from_database("NMC811")
        self.cathode_formulation.active_materials = {new_active_material: 90}
        new_cutoff_voltage = self.cathode_formulation.voltage_cutoff

        self.assertNotEqual(old_cutoff_voltage, new_cutoff_voltage)

    def test_voltage_cutoff_stays_synced_after_recalculation(self):
        """Regression: material voltage cutoffs must stay in sync with formulation
        after _calculate_all_properties is triggered (e.g. by a cell geometry change)."""
        formulation = self.cathode_formulation
        material = self.cathode_active_material1

        original_cutoff = formulation.voltage_cutoff

        new_cutoff = original_cutoff - 0.1
        formulation.voltage_cutoff = new_cutoff

        self.assertAlmostEqual(formulation._voltage_cutoff, material._voltage_cutoff, places=6)

        fig_before = formulation.plot_specific_capacity_curve(add_materials=True)
        formulation_max_v_before = max(fig_before.data[0].y)
        material_max_v_before = max(fig_before.data[1].y)
        self.assertAlmostEqual(formulation_max_v_before, material_max_v_before, places=3)

        formulation._calculate_all_properties()

        self.assertAlmostEqual(formulation._voltage_cutoff, material._voltage_cutoff, places=6,
                               msg="Material voltage cutoff drifted after _calculate_all_properties")

        fig_after = formulation.plot_specific_capacity_curve(add_materials=True)
        formulation_max_v_after = max(fig_after.data[0].y)
        material_max_v_after = max(fig_after.data[1].y)
        self.assertAlmostEqual(formulation_max_v_after, material_max_v_after, places=3,
                               msg="Material curve voltage range differs from formulation after recalculation")

        material_curve_capacity = material.specific_capacity_curve[
            "Specific Capacity (mAh/g)"
        ].max()
        self.assertAlmostEqual(
            material.irreversible_specific_capacity,
            material_curve_capacity,
            places=5,
            msg="Material scalar capacity differs from its current curve",
        )

        self.assertAlmostEqual(formulation_max_v_before, formulation_max_v_after, places=3,
                               msg="Formulation curve changed unexpectedly after recalculation")

    def test_voltage_cutoff_stays_synced_with_mass_change(self):
        """Regression: changing formulation mass (as happens when cell geometry changes)
        must not desync material voltage cutoffs."""
        formulation = self.cathode_formulation
        material = self.cathode_active_material1

        formulation.voltage_cutoff = formulation.voltage_cutoff - 0.15

        self.assertAlmostEqual(formulation._voltage_cutoff, material._voltage_cutoff, places=6)

        formulation.mass = 0.5

        self.assertAlmostEqual(formulation._voltage_cutoff, material._voltage_cutoff, places=6)

        formulation.mass = 0.8

        self.assertAlmostEqual(formulation._voltage_cutoff, material._voltage_cutoff, places=6,
                               msg="Material voltage cutoff drifted after mass change")

        fig = formulation.plot_specific_capacity_curve(add_materials=True)
        formulation_max_v = max(fig.data[0].y)
        material_max_v = max(fig.data[1].y)
        self.assertAlmostEqual(formulation_max_v, material_max_v, places=3,
                               msg="Material curve voltage range differs from formulation after mass change")


class TestMultiCathodeFormulation(unittest.TestCase):

    def setUp(self):
        """
        Set up
        """
        self.cathode_active_material1 = CathodeMaterial.from_database("LFP")
        self.cathode_active_material2 = CathodeMaterial.from_database("NMC811")
        self.cathode_active_material2.extrapolation_window = 0.5

        cathode_conductive_additive1 = ConductiveAdditive.from_database("Super P")
        cathode_conductive_additive2 = ConductiveAdditive.from_database("Graphite")
        cathode_binder1 = Binder.from_database("PVDF")
        cathode_binder2 = Binder.from_database("CMC")

        self.cathode_formulation = CathodeFormulation(
            active_materials={
                self.cathode_active_material1: 80,
                self.cathode_active_material2: 10,
            },
            binders={cathode_binder1: 3, cathode_binder2: 2},
            conductive_additives={
                cathode_conductive_additive1: 3,
                cathode_conductive_additive2: 2,
            },
        )

    def test_formulation(self):

        self.assertTrue(isinstance(self.cathode_formulation, CathodeFormulation))
        self.assertEqual(len(self.cathode_formulation._active_materials), 2)
        self.assertEqual(len(self.cathode_formulation._binders), 2)
        self.assertEqual(len(self.cathode_formulation._conductive_additives), 2)
        self.assertEqual(self.cathode_formulation._name, "Cathode Formulation")
        self.assertEqual(self.cathode_formulation.name, "Cathode Formulation")
        self.assertAlmostEqual(self.cathode_formulation.density, 3.37, places=2)
        self.assertAlmostEqual(self.cathode_formulation.specific_cost, 8.64, places=2)

        figure = self.cathode_formulation.plot_specific_capacity_curve(add_materials=True)

        # figure.show()

    def test_equality(self):
        copy_formulation = deepcopy(self.cathode_formulation)
        condition = self.cathode_formulation == copy_formulation
        self.assertTrue(condition)

    def test_voltage_cutoff(self):

        self.cathode_formulation.voltage_cutoff = 4.09
        
        figure = self.cathode_formulation.plot_specific_capacity_curve(add_materials=True)

        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[10],
            0.2,
        )
        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[20],
            0.2,
        )
        self.assertEqual(
            self.cathode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[80],
            134.4,
        )

        # figure.show()

    def test_change_active_materials(self):
        self.cathode_formulation.active_materials = {self.cathode_active_material1: 90}
        self.cathode_formulation.voltage_cutoff = 4.09

        self.assertAlmostEqual(self.cathode_formulation.density, 3.3, places=1)
        self.assertAlmostEqual(self.cathode_formulation.specific_cost, 7.24, places=2)

        figure = self.cathode_formulation.plot_specific_capacity_curve(add_materials=True)
        # figure.show()


class TestSimpleAnodeFormulation(unittest.TestCase):
    def setUp(self):
        anode_active_material = AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        anode_active_material.density = 1.5
        anode_active_material.specific_cost = 14.27

        anode_binder = Binder.from_database("PVDF")
        anode_binder.specific_cost = 10
        anode_binder.density = 1.7

        anode_conductive_additive = ConductiveAdditive.from_database("Super P")
        anode_conductive_additive.specific_cost = 9
        anode_conductive_additive.density = 1.9

        self.anode_formulation = AnodeFormulation(
            active_materials={anode_active_material: 88},
            binders={anode_binder: 3},
            conductive_additives={anode_conductive_additive: 9},
        )

        self.anode_formulation2 = AnodeFormulation(
            active_materials={anode_active_material: 88},
            binders={anode_binder: 3},
            conductive_additives={anode_conductive_additive: 9},
            voltage_cutoff=0.0,
        )

    def test_formulation(self):
        self.assertTrue(isinstance(self.anode_formulation, AnodeFormulation))
        self.assertEqual(len(self.anode_formulation._active_materials), 1)
        self.assertEqual(len(self.anode_formulation._binders), 1)
        self.assertEqual(len(self.anode_formulation._conductive_additives), 1)
        self.assertEqual(self.anode_formulation._name, "Anode Formulation")
        self.assertEqual(self.anode_formulation.name, "Anode Formulation")
        self.assertAlmostEqual(self.anode_formulation.density, 1.53, places=2)
        self.assertAlmostEqual(self.anode_formulation.specific_cost, 13.67, places=2)

        figure = self.anode_formulation.plot_specific_capacity_curve(add_materials=True)
        # figure.show()

    def test_plot_specific_capacity_curve(self):
        self.anode_formulation.voltage_cutoff = 0.0
        figure = self.anode_formulation.plot_specific_capacity_curve(add_materials=True)

        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[10],
            0,
        )
        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[20],
            1.8,
        )
        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[80],
            262.1,
        )
        # figure.show()

    def test_anode_specific_capacity_curve_set(self):
        figure = self.anode_formulation2.plot_specific_capacity_curve(add_materials=True)
        # figure.show()


class TestDualAnodeFormulation(unittest.TestCase):
    def setUp(self):
        anode_active_material1 = AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        anode_active_material2 = AnodeMaterial.from_database("Hard Carbon (Vendor B)")
        anode_binder = Binder.from_database("PVDF")
        anode_conductive_additive = ConductiveAdditive.from_database("Super P")

        self.anode_formulation = AnodeFormulation(
            active_materials={anode_active_material1: 44, anode_active_material2: 44},
            binders={anode_binder: 3},
            conductive_additives={anode_conductive_additive: 9},
        )

    def test_formulation(self):
        self.assertTrue(isinstance(self.anode_formulation, AnodeFormulation))
        self.assertEqual(len(self.anode_formulation._active_materials), 2)
        self.assertEqual(len(self.anode_formulation._binders), 1)
        self.assertEqual(len(self.anode_formulation._conductive_additives), 1)
        self.assertEqual(self.anode_formulation._name, "Anode Formulation")
        self.assertEqual(self.anode_formulation.name, "Anode Formulation")
        self.assertAlmostEqual(self.anode_formulation.density, 1.54, places=2)
        self.assertAlmostEqual(self.anode_formulation.specific_cost, 5.81, places=2)

    def test_plot_specific_capacity_curve(self):
        figure = self.anode_formulation.plot_specific_capacity_curve(add_materials=True)

        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[10],
            0.4,
        )
        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[20],
            0.5,
        )
        self.assertEqual(
            self.anode_formulation.specific_capacity_curve["Specific Capacity (mAh/g)"].round(1).iloc[80],
            76.3,
        )

        # figure.show()


class TestActiveMaterialPropertiesAndSetters(unittest.TestCase):
    """Test the active_material_1, active_material_2, and active_material_3 properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("LFP")
        self.mat2 = CathodeMaterial.from_database("NMC811")
        self.mat3 = CathodeMaterial.from_database("NFM111 (Vendor B)")
        self.mat4 = CathodeMaterial.from_database("NMC622")

    def test_active_material_1_property_single_material(self):
        """Test active_material_1 property with single material."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIs(f.active_material_1, self.mat1)

    def test_active_material_1_property_multiple_materials(self):
        """Test active_material_1 property with multiple materials."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        self.assertIs(f.active_material_1, self.mat1)

    def test_active_material_1_setter_replaces_first_material(self):
        """Test active_material_1 setter replaces first material while keeping mass fraction."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        original_fraction = f._active_materials[self.mat1]
        
        f.active_material_1 = self.mat3
        
        # Check that mat3 is now the first material with original fraction
        self.assertIs(f.active_material_1, self.mat3)
        self.assertEqual(list(f._active_materials.keys())[0], self.mat3)
        self.assertEqual(f._active_materials[self.mat3], original_fraction)
        # Check that mat2 is still there with same fraction
        self.assertEqual(f._active_materials[self.mat2], 0.4)

    def test_active_material_2_property_returns_none_if_missing(self):
        """Test active_material_2 property returns None when only one material exists."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.active_material_2)

    def test_active_material_2_property_with_two_materials(self):
        """Test active_material_2 property with two materials."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        self.assertIs(f.active_material_2, self.mat2)

    def test_active_material_2_setter_replaces_existing_material(self):
        """Test active_material_2 setter replaces existing second material."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        original_fraction = f._active_materials[self.mat2]
        
        f.active_material_2 = self.mat3
        
        # Check that mat3 is now the second material with original fraction
        self.assertIs(f.active_material_2, self.mat3)
        self.assertEqual(list(f._active_materials.keys())[1], self.mat3)
        self.assertEqual(f._active_materials[self.mat3], original_fraction)
        # Check that mat1 is still first
        self.assertEqual(f._active_materials[self.mat1], 0.6)

    def test_active_material_2_setter_adds_if_missing(self):
        """Test active_material_2 setter adds material with 0 mass fraction if missing."""
        f = CathodeFormulation({self.mat1: 100})
        
        f.active_material_2 = self.mat2
        
        # Check that mat2 was added as second material with 0 mass fraction
        self.assertIs(f.active_material_2, self.mat2)
        self.assertEqual(f._active_materials[self.mat2], 0.0)
        self.assertEqual(list(f._active_materials.keys())[1], self.mat2)
        # Check that mat1 is still first with original fraction
        self.assertEqual(f._active_materials[self.mat1], 1.0)

    def test_active_material_3_property_returns_none_if_missing(self):
        """Test active_material_3 property returns None when fewer than 3 materials exist."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        self.assertIsNone(f.active_material_3)

    def test_active_material_3_property_with_three_materials(self):
        """Test active_material_3 property with three materials."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        self.assertIs(f.active_material_3, self.mat3)

    def test_active_material_3_setter_replaces_existing_material(self):
        """Test active_material_3 setter replaces existing third material."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        original_fraction = f._active_materials[self.mat3]
        
        f.active_material_3 = self.mat4
        
        # Check that mat4 is now the third material with original fraction
        self.assertIs(f.active_material_3, self.mat4)
        self.assertEqual(list(f._active_materials.keys())[2], self.mat4)
        self.assertEqual(f._active_materials[self.mat4], original_fraction)
        # Check that first two materials are unchanged
        self.assertEqual(f._active_materials[self.mat1], 0.6)
        self.assertEqual(f._active_materials[self.mat2], 0.3)

    def test_active_material_3_setter_adds_if_missing(self):
        """Test active_material_3 setter adds material with 0 mass fraction if missing."""
        f = CathodeFormulation({self.mat1: 80, self.mat2: 20})
        
        f.active_material_3 = self.mat3
        
        # Check that mat3 was added as third material with 0 mass fraction
        self.assertIs(f.active_material_3, self.mat3)
        self.assertEqual(f._active_materials[self.mat3], 0.0)
        self.assertEqual(list(f._active_materials.keys())[2], self.mat3)
        # Check that first two materials are unchanged
        self.assertEqual(f._active_materials[self.mat1], 0.8)
        self.assertEqual(f._active_materials[self.mat2], 0.2)

    def test_material_order_preservation(self):
        """Test that material order is preserved correctly in all operations."""
        f = CathodeFormulation({self.mat1: 50, self.mat2: 30, self.mat3: 20})
        
        # Replace second material
        f.active_material_2 = self.mat4
        materials_order = list(f._active_materials.keys())
        self.assertEqual(materials_order, [self.mat1, self.mat4, self.mat3])
        
        # Replace first material
        f.active_material_1 = self.mat2
        materials_order = list(f._active_materials.keys())
        self.assertEqual(materials_order, [self.mat2, self.mat4, self.mat3])

    def test_active_material_1_none_removes_material(self):
        """Test that setting active_material_1 to None removes the first active material."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_1 = None
        
        # Should only have the second material now, which becomes the first
        self.assertEqual(f.active_material_1, self.mat2)
        self.assertIsNone(f.active_material_2)
        self.assertEqual(len(f._active_materials), 1)
        self.assertIn(self.mat2, f._active_materials)
        self.assertNotIn(self.mat1, f._active_materials)

    def test_active_material_2_none_removes_material(self):
        """Test that setting active_material_2 to None removes the second active material."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_2 = None
        
        # Should have first and third materials, third becomes second
        self.assertEqual(f.active_material_1, self.mat1)
        self.assertEqual(f.active_material_2, self.mat3)  # Third material becomes second
        self.assertEqual(len(f._active_materials), 2)
        self.assertIn(self.mat1, f._active_materials)
        self.assertIn(self.mat3, f._active_materials)
        self.assertNotIn(self.mat2, f._active_materials)

    def test_active_material_3_none_removes_material(self):
        """Test that setting active_material_3 to None removes the third active material."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_3 = None
        
        # Should only have first two materials
        self.assertEqual(f.active_material_1, self.mat1)
        self.assertEqual(f.active_material_2, self.mat2)
        self.assertIsNone(f.active_material_3)
        self.assertEqual(len(f._active_materials), 2)
        self.assertIn(self.mat1, f._active_materials)
        self.assertIn(self.mat2, f._active_materials)
        self.assertNotIn(self.mat3, f._active_materials)

    def test_active_material_none_with_no_material(self):
        """Test that setting None when material doesn't exist does nothing."""
        f = CathodeFormulation({self.mat1: 100})
        
        # Setting active_material_2 to None when it doesn't exist should do nothing
        f.active_material_2 = None
        
        self.assertEqual(f.active_material_1, self.mat1)
        self.assertIsNone(f.active_material_2)
        self.assertEqual(len(f._active_materials), 1)

    def test_active_material_1_none_rejected_when_only_one_material(self):
        """Setting ``active_material_1 = None`` must fail when it is the sole material.

        A formulation must always retain at least one active material, so this
        is the one case where ``None`` is rejected by the indexed setters.
        """
        f = CathodeFormulation({self.mat1: 100})

        with self.assertRaises(ValueError) as context:
            f.active_material_1 = None

        self.assertIn("at least one active material", str(context.exception))
        # Formulation must be unchanged.
        self.assertEqual(f.active_material_1, self.mat1)
        self.assertEqual(len(f._active_materials), 1)

    def test_active_material_1_none_allowed_when_other_material_present(self):
        """Setting ``active_material_1 = None`` is allowed if a second material exists."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_1 = None

        self.assertEqual(f.active_material_1, self.mat2)
        self.assertEqual(len(f._active_materials), 1)


class TestActiveMaterialWeightPropertiesAndSetters(unittest.TestCase):
    """Test the active_material_1_weight, active_material_2_weight, and active_material_3_weight properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("LFP")
        self.mat2 = CathodeMaterial.from_database("NMC811")
        self.mat3 = CathodeMaterial.from_database("NFM111 (Vendor B)")

    def test_active_material_1_weight_property(self):
        """Test active_material_1_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        self.assertEqual(f.active_material_1_weight, 60.0)

    def test_active_material_1_weight_setter(self):
        """Test active_material_1_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_1_weight = 70.0
        
        self.assertEqual(f.active_material_1_weight, 70.0)
        self.assertEqual(f._active_materials[self.mat1], 0.7)
        # Other materials unchanged
        self.assertEqual(f._active_materials[self.mat2], 0.4)

    def test_active_material_2_weight_property_with_material(self):
        """Test active_material_2_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        self.assertEqual(f.active_material_2_weight, 40.0)

    def test_active_material_2_weight_property_without_material(self):
        """Test active_material_2_weight property returns None when no second material."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.active_material_2_weight)

    def test_active_material_2_weight_setter(self):
        """Test active_material_2_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_2_weight = 30.0
        
        self.assertEqual(f.active_material_2_weight, 30.0)
        self.assertEqual(f._active_materials[self.mat2], 0.3)
        # Other materials unchanged
        self.assertEqual(f._active_materials[self.mat1], 0.6)

    def test_active_material_2_weight_setter_error_when_missing(self):
        """Test active_material_2_weight setter raises error when no second material."""
        f = CathodeFormulation({self.mat1: 100})
        
        with self.assertRaises(ValueError) as context:
            f.active_material_2_weight = 50.0
        
        self.assertIn("fewer than 2 active materials", str(context.exception))

    def test_active_material_3_weight_property_with_material(self):
        """Test active_material_3_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        self.assertEqual(f.active_material_3_weight, 10.0)

    def test_active_material_3_weight_property_without_material(self):
        """Test active_material_3_weight property returns None when no third material."""
        f = CathodeFormulation({self.mat1: 80, self.mat2: 20})
        self.assertIsNone(f.active_material_3_weight)

    def test_active_material_3_weight_setter(self):
        """Test active_material_3_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_3_weight = 15.0
        
        self.assertEqual(f.active_material_3_weight, 15.0)
        self.assertEqual(f._active_materials[self.mat3], 0.15)
        # Other materials unchanged
        self.assertEqual(f._active_materials[self.mat1], 0.6)
        self.assertEqual(f._active_materials[self.mat2], 0.3)

    def test_active_material_3_weight_setter_error_when_missing(self):
        """Test active_material_3_weight setter raises error when no third material."""
        f = CathodeFormulation({self.mat1: 80, self.mat2: 20})
        
        with self.assertRaises(ValueError) as context:
            f.active_material_3_weight = 10.0
        
        self.assertIn("fewer than 3 active materials", str(context.exception))

    def test_weight_validation_errors(self):
        """Test that weight setters validate percentage values."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 30, self.mat3: 10})
        
        # Test negative values
        with self.assertRaises(ValueError):
            f.active_material_1_weight = -10.0
        
        # Test values over 100
        with self.assertRaises(ValueError):
            f.active_material_1_weight = 110.0

    def test_weight_zero_value(self):
        """Test that weight can be set to zero."""
        f = CathodeFormulation({self.mat1: 60, self.mat2: 40})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.active_material_2_weight = 0.0
        
        self.assertEqual(f.active_material_2_weight, 0.0)
        self.assertEqual(f._active_materials[self.mat2], 0.0)


class TestBinderPropertiesAndSetters(unittest.TestCase):
    """Test the binder_1 and binder_2 properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.mat1.density = 2.0
        self.mat1.specific_cost = 10.0
        
        self.binder1 = Binder.from_database("PVDF")
        self.binder1.density = 1.5
        self.binder1.specific_cost = 15.0
        
        self.binder2 = Binder.from_database("CMC")
        self.binder2.density = 1.7
        self.binder2.specific_cost = 12.0
        
        self.binder3 = Binder.from_database("SBR")
        self.binder3.density = 1.6
        self.binder3.specific_cost = 18.0

    def test_binder_1_property_with_binders(self):
        """Test binder_1 property returns the first binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        self.assertEqual(f.binder_1, self.binder1)

    def test_binder_1_property_without_binders(self):
        """Test binder_1 property returns None when no binders exist."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.binder_1)

    def test_binder_1_setter_replaces_existing(self):
        """Test binder_1 setter replaces existing first binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        f.binder_1 = self.binder3
        
        self.assertEqual(f.binder_1, self.binder3)
        binders_list = list(f._binders.keys())
        self.assertEqual(binders_list[0], self.binder3)  # First position
        self.assertEqual(f._binders[self.binder3], 0.03)  # Same weight as before

    def test_binder_1_setter_adds_new_when_none_exist(self):
        """Test binder_1 setter adds new binder when none exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        f.binder_1 = self.binder1
        
        self.assertEqual(f.binder_1, self.binder1)
        self.assertEqual(f._binders[self.binder1], 0.0)

    def test_binder_2_property_with_binders(self):
        """Test binder_2 property returns the second binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        self.assertEqual(f.binder_2, self.binder2)

    def test_binder_2_property_with_only_one_binder(self):
        """Test binder_2 property returns None when only one binder exists."""
        f = CathodeFormulation({self.mat1: 97}, binders={self.binder1: 3})
        self.assertIsNone(f.binder_2)

    def test_binder_2_setter_replaces_existing(self):
        """Test binder_2 setter replaces existing second binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        f.binder_2 = self.binder3
        
        self.assertEqual(f.binder_2, self.binder3)
        binders_list = list(f._binders.keys())
        self.assertEqual(binders_list[1], self.binder3)  # Second position
        self.assertEqual(f._binders[self.binder3], 0.02)  # Same weight as before

    def test_binder_2_setter_adds_when_one_exists(self):
        """Test binder_2 setter adds second binder when only one exists."""
        f = CathodeFormulation({self.mat1: 97}, binders={self.binder1: 3})
        
        f.binder_2 = self.binder2
        
        self.assertEqual(f.binder_2, self.binder2)
        self.assertEqual(f._binders[self.binder2], 0.0)

    def test_binder_2_setter_error_when_none_exist(self):
        """Test binder_2 setter raises error when no binders exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        with self.assertRaises(ValueError) as context:
            f.binder_2 = self.binder2
        
        self.assertIn("no binders", str(context.exception))

    def test_binder_order_maintained_after_setter(self):
        """Test that binder order is maintained correctly after using setters."""
        f = CathodeFormulation({self.mat1: 93}, binders={self.binder2: 4, self.binder1: 3})
        
        # binder2 should be first, binder1 should be second originally
        self.assertEqual(f.binder_1, self.binder2)
        self.assertEqual(f.binder_2, self.binder1)
        
        # Change the first binder
        f.binder_1 = self.binder3
        
        # binder3 should now be first, binder1 should still be second
        self.assertEqual(f.binder_1, self.binder3)
        self.assertEqual(f.binder_2, self.binder1)
        
        binders_list = list(f._binders.keys())
        self.assertEqual(binders_list, [self.binder3, self.binder1])

    def test_validation_error_for_invalid_binder_type(self):
        """Test that setters validate binder type."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 5})
        
        with self.assertRaises(TypeError):
            f.binder_1 = "not a binder"
        
        with self.assertRaises(TypeError):
            f.binder_2 = "not a binder"

    def test_binder_1_none_removes_material(self):
        """Test that setting binder_1 to None removes the first binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.binder_1 = None
        
        # Should only have the second binder now, which becomes the first
        self.assertEqual(f.binder_1, self.binder2)
        self.assertIsNone(f.binder_2)
        self.assertEqual(len(f._binders), 1)
        self.assertIn(self.binder2, f._binders)
        self.assertNotIn(self.binder1, f._binders)

    def test_binder_2_none_removes_material(self):
        """Test that setting binder_2 to None removes the second binder."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.binder_2 = None
        
        # Should only have the first binder
        self.assertEqual(f.binder_1, self.binder1)
        self.assertIsNone(f.binder_2)
        self.assertEqual(len(f._binders), 1)
        self.assertIn(self.binder1, f._binders)
        self.assertNotIn(self.binder2, f._binders)

    def test_binder_none_with_no_material(self):
        """Test that setting None when binder doesn't exist does nothing."""
        f = CathodeFormulation({self.mat1: 97}, binders={self.binder1: 3})
        
        # Setting binder_2 to None when it doesn't exist should do nothing
        f.binder_2 = None
        
        self.assertEqual(f.binder_1, self.binder1)
        self.assertIsNone(f.binder_2)
        self.assertEqual(len(f._binders), 1)


class TestBinderWeightPropertiesAndSetters(unittest.TestCase):
    """Test the binder_1_weight and binder_2_weight properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.mat1.density = 2.0
        self.mat1.specific_cost = 10.0
        
        self.binder1 = Binder.from_database("PVDF")
        self.binder1.density = 1.5
        self.binder1.specific_cost = 15.0
        
        self.binder2 = Binder.from_database("CMC")
        self.binder2.density = 1.7
        self.binder2.specific_cost = 12.0

    def test_binder_1_weight_property(self):
        """Test binder_1_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        self.assertEqual(f.binder_1_weight, 3.0)

    def test_binder_1_weight_property_without_binders(self):
        """Test binder_1_weight property returns None when no binders exist."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.binder_1_weight)

    def test_binder_1_weight_setter(self):
        """Test binder_1_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.binder_1_weight = 5.0
        
        self.assertEqual(f.binder_1_weight, 5.0)
        self.assertEqual(f._binders[self.binder1], 0.05)
        # Other materials unchanged
        self.assertEqual(f._binders[self.binder2], 0.02)

    def test_binder_1_weight_setter_error_when_missing(self):
        """Test binder_1_weight setter raises error when no binders exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        with self.assertRaises(ValueError) as context:
            f.binder_1_weight = 5.0
        
        self.assertIn("no binders", str(context.exception))

    def test_binder_2_weight_property_with_binders(self):
        """Test binder_2_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        self.assertEqual(f.binder_2_weight, 2.0)

    def test_binder_2_weight_property_with_one_binder(self):
        """Test binder_2_weight property returns None when only one binder exists."""
        f = CathodeFormulation({self.mat1: 97}, binders={self.binder1: 3})
        self.assertIsNone(f.binder_2_weight)

    def test_binder_2_weight_setter(self):
        """Test binder_2_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.binder_2_weight = 4.0
        
        self.assertEqual(f.binder_2_weight, 4.0)
        self.assertEqual(f._binders[self.binder2], 0.04)
        # Other materials unchanged
        self.assertEqual(f._binders[self.binder1], 0.03)

    def test_binder_2_weight_setter_error_when_missing(self):
        """Test binder_2_weight setter raises error when fewer than 2 binders exist."""
        f = CathodeFormulation({self.mat1: 97}, binders={self.binder1: 3})
        
        with self.assertRaises(ValueError) as context:
            f.binder_2_weight = 2.0
        
        self.assertIn("fewer than 2 binders", str(context.exception))

    def test_binder_weight_validation_errors(self):
        """Test that binder weight setters validate percentage values."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        # Test negative values
        with self.assertRaises(ValueError):
            f.binder_1_weight = -1.0
        
        # Test values over 100
        with self.assertRaises(ValueError):
            f.binder_1_weight = 110.0

    def test_binder_weight_zero_value(self):
        """Test that binder weight can be set to zero."""
        f = CathodeFormulation({self.mat1: 95}, binders={self.binder1: 3, self.binder2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.binder_2_weight = 0.0
        
        self.assertEqual(f.binder_2_weight, 0.0)
        self.assertEqual(f._binders[self.binder2], 0.0)


class TestConductiveAdditivePropertiesAndSetters(unittest.TestCase):
    """Test the conductive_additive_1 and conductive_additive_2 properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.mat1.density = 2.0
        self.mat1.specific_cost = 10.0
        
        self.additive1 = ConductiveAdditive.from_database("Super P")
        self.additive1.density = 1.9
        self.additive1.specific_cost = 9.0
        
        self.additive2 = ConductiveAdditive.from_database("Graphite")
        self.additive2.density = 1.0
        self.additive2.specific_cost = 12.0
        
        self.additive3 = ConductiveAdditive.from_database("Carbon Nanotubes")
        self.additive3.density = 2.1
        self.additive3.specific_cost = 200.0

    def test_conductive_additive_1_property_with_additives(self):
        """Test conductive_additive_1 property returns the first conductive additive."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        self.assertEqual(f.conductive_additive_1, self.additive1)

    def test_conductive_additive_1_property_without_additives(self):
        """Test conductive_additive_1 property returns None when no conductive additives exist."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.conductive_additive_1)

    def test_conductive_additive_1_setter_replaces_existing(self):
        """Test conductive_additive_1 setter replaces existing first conductive additive."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        f.conductive_additive_1 = self.additive3
        
        self.assertEqual(f.conductive_additive_1, self.additive3)
        additives_list = list(f._conductive_additives.keys())
        self.assertEqual(additives_list[0], self.additive3)  # First position
        self.assertEqual(f._conductive_additives[self.additive3], 0.03)  # Same weight as before

    def test_conductive_additive_1_setter_adds_new_when_none_exist(self):
        """Test conductive_additive_1 setter adds new conductive additive when none exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        f.conductive_additive_1 = self.additive1
        
        self.assertEqual(f.conductive_additive_1, self.additive1)
        self.assertEqual(f._conductive_additives[self.additive1], 0.0)

    def test_conductive_additive_2_property_with_additives(self):
        """Test conductive_additive_2 property returns the second conductive additive."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        self.assertEqual(f.conductive_additive_2, self.additive2)

    def test_conductive_additive_2_property_with_only_one_additive(self):
        """Test conductive_additive_2 property returns None when only one conductive additive exists."""
        f = CathodeFormulation({self.mat1: 97}, conductive_additives={self.additive1: 3})
        self.assertIsNone(f.conductive_additive_2)

    def test_conductive_additive_2_setter_replaces_existing(self):
        """Test conductive_additive_2 setter replaces existing second conductive additive."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        f.conductive_additive_2 = self.additive3
        
        self.assertEqual(f.conductive_additive_2, self.additive3)
        additives_list = list(f._conductive_additives.keys())
        self.assertEqual(additives_list[1], self.additive3)  # Second position
        self.assertEqual(f._conductive_additives[self.additive3], 0.02)  # Same weight as before

    def test_conductive_additive_2_setter_adds_when_one_exists(self):
        """Test conductive_additive_2 setter adds second conductive additive when only one exists."""
        f = CathodeFormulation({self.mat1: 97}, conductive_additives={self.additive1: 3})
        
        f.conductive_additive_2 = self.additive2
        
        self.assertEqual(f.conductive_additive_2, self.additive2)
        self.assertEqual(f._conductive_additives[self.additive2], 0.0)

    def test_conductive_additive_2_setter_error_when_none_exist(self):
        """Test conductive_additive_2 setter raises error when no conductive additives exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        with self.assertRaises(ValueError) as context:
            f.conductive_additive_2 = self.additive2
        
        self.assertIn("no conductive additives", str(context.exception))

    def test_conductive_additive_1_none_removes_material(self):
        """Setting ``conductive_additive_1 = None`` removes the first additive."""
        f = CathodeFormulation(
            {self.mat1: 95},
            conductive_additives={self.additive1: 3, self.additive2: 2},
        )

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_1 = None

        self.assertEqual(f.conductive_additive_1, self.additive2)
        self.assertIsNone(f.conductive_additive_2)
        self.assertEqual(len(f._conductive_additives), 1)
        self.assertNotIn(self.additive1, f._conductive_additives)

    def test_conductive_additive_2_none_removes_material(self):
        """Setting ``conductive_additive_2 = None`` removes the second additive."""
        f = CathodeFormulation(
            {self.mat1: 95},
            conductive_additives={self.additive1: 3, self.additive2: 2},
        )

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_2 = None

        self.assertEqual(f.conductive_additive_1, self.additive1)
        self.assertIsNone(f.conductive_additive_2)
        self.assertEqual(len(f._conductive_additives), 1)
        self.assertNotIn(self.additive2, f._conductive_additives)

    def test_conductive_additive_only_one_set_to_none_removes_it(self):
        """Setting ``conductive_additive_1 = None`` is allowed even when it is the only one.

        Conductive additives are optional in a formulation, unlike active
        materials, so removing the last one must succeed.
        """
        f = CathodeFormulation(
            {self.mat1: 97},
            conductive_additives={self.additive1: 3},
        )

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_1 = None

        self.assertIsNone(f.conductive_additive_1)
        self.assertEqual(len(f._conductive_additives), 0)

    def test_conductive_additive_none_with_no_material(self):
        """Setting ``None`` on an empty additive slot is a no-op."""
        f = CathodeFormulation(
            {self.mat1: 97},
            conductive_additives={self.additive1: 3},
        )

        f.conductive_additive_2 = None

        self.assertEqual(f.conductive_additive_1, self.additive1)
        self.assertIsNone(f.conductive_additive_2)
        self.assertEqual(len(f._conductive_additives), 1)

    def test_conductive_additive_order_maintained_after_setter(self):
        """Test that conductive additive order is maintained correctly after using setters."""
        f = CathodeFormulation({self.mat1: 93}, conductive_additives={self.additive2: 4, self.additive1: 3})
        
        # additive2 should be first, additive1 should be second originally
        self.assertEqual(f.conductive_additive_1, self.additive2)
        self.assertEqual(f.conductive_additive_2, self.additive1)
        
        # Change the first conductive additive
        f.conductive_additive_1 = self.additive3
        
        # additive3 should now be first, additive1 should still be second
        self.assertEqual(f.conductive_additive_1, self.additive3)
        self.assertEqual(f.conductive_additive_2, self.additive1)
        
        additives_list = list(f._conductive_additives.keys())
        self.assertEqual(additives_list, [self.additive3, self.additive1])

    def test_validation_error_for_invalid_conductive_additive_type(self):
        """Test that setters validate conductive additive type."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 5})
        
        with self.assertRaises(TypeError):
            f.conductive_additive_1 = "not an additive"
        
        with self.assertRaises(TypeError):
            f.conductive_additive_2 = "not an additive"


class TestConductiveAdditiveWeightPropertiesAndSetters(unittest.TestCase):
    """Test the conductive_additive_1_weight and conductive_additive_2_weight properties and setters."""
    
    def setUp(self):
        """Set up test materials for use in tests."""
        self.mat1 = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.mat1.density = 2.0
        self.mat1.specific_cost = 10.0
        
        self.additive1 = ConductiveAdditive.from_database("Super P")
        self.additive1.density = 1.9
        self.additive1.specific_cost = 9.0
        
        self.additive2 = ConductiveAdditive.from_database("Graphite")
        self.additive2.density = 1.0
        self.additive2.specific_cost = 12.0

    def test_conductive_additive_1_weight_property(self):
        """Test conductive_additive_1_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        self.assertEqual(f.conductive_additive_1_weight, 3.0)

    def test_conductive_additive_1_weight_property_without_additives(self):
        """Test conductive_additive_1_weight property returns None when no conductive additives exist."""
        f = CathodeFormulation({self.mat1: 100})
        self.assertIsNone(f.conductive_additive_1_weight)

    def test_conductive_additive_1_weight_setter(self):
        """Test conductive_additive_1_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_1_weight = 5.0
        
        self.assertEqual(f.conductive_additive_1_weight, 5.0)
        self.assertEqual(f._conductive_additives[self.additive1], 0.05)
        # Other materials unchanged
        self.assertEqual(f._conductive_additives[self.additive2], 0.02)

    def test_conductive_additive_1_weight_setter_error_when_missing(self):
        """Test conductive_additive_1_weight setter raises error when no conductive additives exist."""
        f = CathodeFormulation({self.mat1: 100})
        
        with self.assertRaises(ValueError) as context:
            f.conductive_additive_1_weight = 5.0
        
        self.assertIn("no conductive additives", str(context.exception))

    def test_conductive_additive_2_weight_property_with_additives(self):
        """Test conductive_additive_2_weight property returns correct percentage."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        self.assertEqual(f.conductive_additive_2_weight, 2.0)

    def test_conductive_additive_2_weight_property_with_one_additive(self):
        """Test conductive_additive_2_weight property returns None when only one conductive additive exists."""
        f = CathodeFormulation({self.mat1: 97}, conductive_additives={self.additive1: 3})
        self.assertIsNone(f.conductive_additive_2_weight)

    def test_conductive_additive_2_weight_setter(self):
        """Test conductive_additive_2_weight setter updates the weight percentage."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_2_weight = 4.0
        
        self.assertEqual(f.conductive_additive_2_weight, 4.0)
        self.assertEqual(f._conductive_additives[self.additive2], 0.04)
        # Other materials unchanged
        self.assertEqual(f._conductive_additives[self.additive1], 0.03)

    def test_conductive_additive_2_weight_setter_error_when_missing(self):
        """Test conductive_additive_2_weight setter raises error when fewer than 2 conductive additives exist."""
        f = CathodeFormulation({self.mat1: 97}, conductive_additives={self.additive1: 3})
        
        with self.assertRaises(ValueError) as context:
            f.conductive_additive_2_weight = 2.0
        
        self.assertIn("fewer than 2 conductive additives", str(context.exception))

    def test_conductive_additive_weight_validation_errors(self):
        """Test that conductive additive weight setters validate percentage values."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        # Test negative values
        with self.assertRaises(ValueError):
            f.conductive_additive_1_weight = -1.0
        
        # Test values over 100
        with self.assertRaises(ValueError):
            f.conductive_additive_1_weight = 110.0

    def test_conductive_additive_weight_zero_value(self):
        """Test that conductive additive weight can be set to zero."""
        f = CathodeFormulation({self.mat1: 95}, conductive_additives={self.additive1: 3, self.additive2: 2})
        
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            f.conductive_additive_2_weight = 0.0
        
        self.assertEqual(f.conductive_additive_2_weight, 0.0)
        self.assertEqual(f._conductive_additives[self.additive2], 0.0)


class TestAnodeFormulationAddMaterialAndSerialize(unittest.TestCase):
    def setUp(self):
        """
        Set up an anode formulation with one active material.
        """
        self.anode_active_material1 = AnodeMaterial.from_database("Hard Carbon (Vendor A)")
        self.anode_active_material1.density = 1.5
        self.anode_active_material1.specific_cost = 14.27

        self.anode_active_material2 = AnodeMaterial.from_database("Hard Carbon (Vendor B)")
        self.anode_active_material2.density = 1.6
        self.anode_active_material2.specific_cost = 12.0

        anode_binder = Binder.from_database("PVDF")
        anode_binder.specific_cost = 10
        anode_binder.density = 1.7

        anode_conductive_additive = ConductiveAdditive.from_database("Super P")
        anode_conductive_additive.specific_cost = 9
        anode_conductive_additive.density = 1.9

        self.anode_formulation = AnodeFormulation(
            active_materials={self.anode_active_material1: 88},
            binders={anode_binder: 3},
            conductive_additives={anode_conductive_additive: 9},
        )

    def test_add_material_adjust_weights_and_serialize(self):
        """
        Test adding a second active material, adjusting weights, and serialization.
        """
        warnings.filterwarnings('ignore')
        
        # Add second active material using setter
        self.anode_formulation.active_material_2 = self.anode_active_material2
        
        # Adjust weights
        self.anode_formulation.active_material_2_weight = 10
        original_weight = self.anode_formulation.active_material_1_weight
        self.anode_formulation.active_material_1_weight = original_weight - 10
        
        # Verify the weights are correct
        self.assertEqual(self.anode_formulation.active_material_1_weight, 78)
        self.assertEqual(self.anode_formulation.active_material_2_weight, 10)
        
        # Serialize the formulation
        serialized = self.anode_formulation.serialize()
        
        # Deserialize using SerializerMixin.deserialize()
        deserialized = SerializerMixin.deserialize(serialized)
        
        # Verify the deserialized formulation matches the original
        self.assertEqual(self.anode_formulation, deserialized)
        self.assertEqual(deserialized.active_material_1_weight, 78)
        self.assertEqual(deserialized.active_material_2_weight, 10)
        self.assertEqual(len(deserialized._active_materials), 2)


class TestFormulationMaterialParentReferences(unittest.TestCase):
    """Test that material setters properly establish parent references for propagation."""

    def setUp(self):
        """Set up test fixtures."""
        self.active_material = CathodeMaterial.from_database("NaNiMn P2-O3 Composite")
        self.active_material.density = 4
        self.active_material.specific_cost = 10

        self.binder = Binder.from_database("PVDF")
        self.binder.specific_cost = 15
        self.binder.density = 1.7

        self.conductive_additive = ConductiveAdditive.from_database("Super P")
        self.conductive_additive.specific_cost = 9
        self.conductive_additive.density = 1.9

        self.formulation = CathodeFormulation(
            active_materials={self.active_material: 90},
            binders={self.binder: 5},
            conductive_additives={self.conductive_additive: 5},
        )

    def test_active_material_1_setter_establishes_parent(self):
        """Test that setting active_material_1 establishes parent reference."""
        new_material = CathodeMaterial.from_database("LFP")
        new_material.density = 3.5
        new_material.specific_cost = 8

        # Verify no parent initially
        self.assertIsNone(new_material._get_parent())

        # Set via setter
        self.formulation.active_material_1 = new_material

        # Verify parent is established
        self.assertIs(new_material._get_parent(), self.formulation)

    def test_active_material_propagates_changes_to_formulation(self):
        """Test that changes to active material propagate to formulation."""
        # Record initial specific_cost
        initial_cost = self.formulation.specific_cost

        # Modify active material property
        self.formulation.active_material_1.specific_cost = 20  # was 10

        # Call propagate_changes
        self.formulation.active_material_1.propagate_changes()

        # Verify formulation specific_cost changed
        self.assertNotEqual(self.formulation.specific_cost, initial_cost)
        self.assertGreater(self.formulation.specific_cost, initial_cost)

    def test_binder_1_setter_establishes_parent(self):
        """Test that setting binder_1 establishes parent reference."""
        new_binder = Binder.from_database("CMC")
        new_binder.density = 1.5
        new_binder.specific_cost = 12

        # Verify no parent initially
        self.assertIsNone(new_binder._get_parent())

        # Set via setter
        self.formulation.binder_1 = new_binder

        # Verify parent is established
        self.assertIs(new_binder._get_parent(), self.formulation)

    def test_conductive_additive_1_setter_establishes_parent(self):
        """Test that setting conductive_additive_1 establishes parent reference."""
        new_additive = ConductiveAdditive.from_database("Graphite")
        new_additive.density = 1.0
        new_additive.specific_cost = 12

        # Verify no parent initially
        self.assertIsNone(new_additive._get_parent())

        # Set via setter
        self.formulation.conductive_additive_1 = new_additive

        # Verify parent is established
        self.assertIs(new_additive._get_parent(), self.formulation)

    def test_old_material_parent_cleared_on_replacement(self):
        """Test that old material's parent reference is cleared when replaced."""
        old_material = self.formulation.active_material_1

        # Verify old material has parent
        self.assertIs(old_material._get_parent(), self.formulation)

        # Replace with new material
        new_material = CathodeMaterial.from_database("LFP")
        new_material.density = 3.5
        new_material.specific_cost = 8
        self.formulation.active_material_1 = new_material

        # Verify old material no longer has parent
        self.assertIsNone(old_material._get_parent())

        # Verify new material has parent
        self.assertIs(new_material._get_parent(), self.formulation)


class TestAnodeMaterialSwapReversibility(unittest.TestCase):
    """Swapping an anode material out and back should produce the same curve."""

    def setUp(self):
        import numpy as np
        self.np = np

        self.material_a = AnodeMaterial.from_database("Hard Carbon (Vendor D)")
        self.material_a.density = 1.5
        self.material_a.specific_cost = 14.27

        self.material_b = AnodeMaterial.from_database("Lead")
        self.material_b.density = 11.34
        self.material_b.specific_cost = 2.0

        self.formulation = AnodeFormulation(
            active_materials={self.material_a: 100},
        )

    def test_swap_and_swap_back_produces_same_curve(self):
        """Curve must be identical after A -> B -> A swap."""
        original_curve = self.formulation.specific_capacity_curve.copy()
        numeric_cols = original_curve.select_dtypes(include="number").columns
        original_cutoff = self.formulation._voltage_cutoff

        # Swap to material B
        self.formulation.active_material_1 = self.material_b

        # Swap back to material A
        self.formulation.active_material_1 = self.material_a

        restored_curve = self.formulation.specific_capacity_curve

        self.np.testing.assert_array_almost_equal(
            original_curve[numeric_cols].values,
            restored_curve[numeric_cols].values,
            decimal=10,
            err_msg="Anode curve changed after swapping material out and back",
        )
        self.assertAlmostEqual(
            self.formulation._voltage_cutoff, original_cutoff, places=10,
            msg="Voltage cutoff changed after swapping material out and back",
        )

    def test_explicit_cutoff_preserved_across_swap(self):
        """A user-set voltage cutoff should survive a material swap if still valid for both materials."""
        # Pick a cutoff in the intersection of both materials' valid ranges
        a_window = self.material_a._voltage_operation_window
        b_window = self.material_b._voltage_operation_window
        common_lower = max(min(a_window), min(b_window))
        common_upper = min(max(a_window), max(b_window))
        explicit_cutoff = common_lower  # use lower bound, valid for both

        self.formulation.voltage_cutoff = explicit_cutoff

        # Swap to B and back
        self.formulation.active_material_1 = self.material_b
        self.formulation.active_material_1 = self.material_a

        self.assertAlmostEqual(
            self.formulation._voltage_cutoff, explicit_cutoff, places=10,
            msg="Explicitly set voltage cutoff should be preserved after swap",
        )

    def test_swap_via_active_materials_setter(self):
        """Same reversibility guarantee via the bulk active_materials setter."""
        original_curve = self.formulation.specific_capacity_curve.copy()
        numeric_cols = original_curve.select_dtypes(include="number").columns

        self.formulation.active_materials = {self.material_b: 100}
        self.formulation.active_materials = {self.material_a: 100}

        restored_curve = self.formulation.specific_capacity_curve
        self.np.testing.assert_array_almost_equal(
            original_curve[numeric_cols].values,
            restored_curve[numeric_cols].values,
            decimal=10,
        )


class TestSlotFactoryEdgeCases(unittest.TestCase):
    """Direct exercises for the indexed-slot helpers in Formulations.py.

    Targets:
      * ``_slot_material`` / ``_slot_weight`` (module-level dict accessors).
      * ``_replace_material_slot`` (out-of-range indices, prerequisite gates).
      * ``_remove_material_slot`` (silent no-op on out-of-range).
    """

    def setUp(self):
        from steer_opencell_design.Materials.Formulations import (
            _slot_material,
            _slot_weight,
        )

        self._slot_material = _slot_material
        self._slot_weight = _slot_weight

        self.material = CathodeMaterial.from_database("LFP")
        self.material.density = 3.6
        self.material.specific_cost = 6

        self.binder = Binder.from_database("PVDF")
        self.binder.density = 1.7
        self.binder.specific_cost = 15

        self.additive = ConductiveAdditive.from_database("Super P")
        self.additive.density = 1.9
        self.additive.specific_cost = 9

        self.formulation = CathodeFormulation(
            active_materials={self.material: 95},
            binders={self.binder: 2},
            conductive_additives={self.additive: 3},
        )

    def test_slot_material_returns_first_key(self):
        coll = {self.binder: 0.5, self.additive: 0.5}
        self.assertIs(self._slot_material(coll, 0), self.binder)
        self.assertIs(self._slot_material(coll, 1), self.additive)

    def test_slot_material_out_of_range_returns_none(self):
        self.assertIsNone(self._slot_material({}, 0))
        self.assertIsNone(self._slot_material({self.binder: 0.5}, 7))

    def test_slot_weight_returns_percent(self):
        coll = {self.binder: 0.25}
        # Internal storage is a fraction; helper returns it as a percent.
        self.assertAlmostEqual(self._slot_weight(coll, 0), 25.0, places=10)

    def test_slot_weight_out_of_range_returns_none(self):
        self.assertIsNone(self._slot_weight({}, 0))
        self.assertIsNone(self._slot_weight({self.binder: 0.5}, 7))

    def test_replace_material_slot_appends_when_index_beyond_length(self):
        """Setting ``binder_2`` when only ``binder_1`` exists must append a new slot."""
        self.assertIsNone(self.formulation.binder_2)
        new_binder = Binder.from_database("CMC")
        new_binder.density = 1.5
        new_binder.specific_cost = 10
        self.formulation.binder_2 = new_binder
        self.assertIs(self.formulation.binder_2, new_binder)
        self.assertEqual(len(self.formulation._binders), 2)

    def test_replace_material_slot_preserves_existing_weight(self):
        """Replacing a slot must not touch the existing weight fraction."""
        original_weight_pct = self.formulation.binder_1_weight
        new_binder = Binder.from_database("CMC")
        new_binder.density = 1.5
        new_binder.specific_cost = 10
        self.formulation.binder_1 = new_binder
        self.assertAlmostEqual(
            self.formulation.binder_1_weight, original_weight_pct, places=10
        )

    def test_remove_material_slot_is_silent_when_out_of_range(self):
        """Setting ``binder_2 = None`` when there is no ``binder_2`` is a no-op."""
        before = list(self.formulation._binders.items())
        self.formulation.binder_2 = None
        after = list(self.formulation._binders.items())
        self.assertEqual(before, after)

    def test_remove_material_slot_removes_existing_entry(self):
        """Setting ``binder_1 = None`` must drop that entry from the dict.

        Removing the binder drops the formulation total below 100 %, which
        is expected here, so we suppress the resulting ``UserWarning``.
        """
        self.assertEqual(len(self.formulation._binders), 1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            self.formulation.binder_1 = None
        self.assertEqual(len(self.formulation._binders), 0)
        self.assertIsNone(self.formulation.binder_1)


def _composite_cathode_materials():
    """NMC811, Li6PS5Cl, Super P and PVDF with fixed densities (g/cm³) and costs."""
    nmc = CathodeMaterial.from_database("NMC811")
    nmc.density = 4.8
    nmc.specific_cost = 25.0
    lpscl = SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50.0)
    carbon = ConductiveAdditive.from_database("Super P")
    carbon.density = 2.0
    carbon.specific_cost = 5.0
    binder = Binder.from_database("PVDF")
    binder.density = 1.78
    binder.specific_cost = 10.0
    return nmc, lpscl, carbon, binder


class TestSolidElectrolyteSlot(unittest.TestCase):
    """The ``solid_electrolytes`` collection of a composite (solid-state) formulation."""

    def setUp(self):
        self.nmc, self.lpscl, self.carbon, self.binder = _composite_cathode_materials()
        self.formulation = CathodeFormulation(
            active_materials={self.nmc: 75},
            solid_electrolytes={self.lpscl: 22},
            conductive_additives={self.carbon: 2},
            binders={self.binder: 1},
        )

    def test_collection_and_slots(self):
        self.assertEqual(self.formulation.solid_electrolytes, {self.lpscl: 22})
        self.assertIs(self.formulation.solid_electrolyte_1, self.lpscl)
        self.assertAlmostEqual(self.formulation.solid_electrolyte_1_weight, 22)
        self.assertIsNone(self.formulation.solid_electrolyte_2)
        self.assertIsNone(self.formulation.solid_electrolyte_2_weight)
        self.assertEqual(self.formulation.solid_electrolyte_1_weight_range, (0, 100))

    def test_density_and_cost_count_the_solid_electrolyte(self):
        fractions = [(4.8, 25.0, 0.75), (1.8, 50.0, 0.22), (2.0, 5.0, 0.02), (1.78, 10.0, 0.01)]
        expected_density = 1 / sum(w / rho for rho, _, w in fractions)
        expected_cost = sum(c * w for _, c, w in fractions)
        self.assertAlmostEqual(self.formulation.density, expected_density, places=10)
        self.assertAlmostEqual(self.formulation.specific_cost, expected_cost, places=10)

    def test_solid_electrolyte_dilutes_the_capacity(self):
        """Only the active material stores charge: 75 % of NMC811's capacity."""
        material_max = self.nmc._specific_capacity_curve[:, 0].max()
        formulation_max = self.formulation._specific_capacity_curve[:, 0].max()
        self.assertAlmostEqual(formulation_max, 0.75 * material_max, places=6)

    def test_mass_and_cost_breakdowns_list_the_solid_electrolyte(self):
        self.formulation.mass = 10.0
        self.assertAlmostEqual(self.formulation.mass_breakdown["Li6PS5Cl"], 2.2, places=10)
        self.assertAlmostEqual(self.formulation.cost_breakdown["Li6PS5Cl"], 2.2e-3 * 50.0, places=10)
        self.assertAlmostEqual(sum(self.formulation.mass_breakdown.values()), 10.0, places=10)

    def test_no_sum_warning_when_the_solid_electrolyte_completes_100(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            CathodeFormulation(
                active_materials={self.nmc: 75},
                solid_electrolytes={self.lpscl: 22},
                conductive_additives={self.carbon: 2},
                binders={self.binder: 1},
            )

    def test_slot_setters(self):
        other = SolidElectrolyte(name="Li6PS5Cl0.5Br0.5", density=2.0, specific_cost=60.0)
        self.formulation.solid_electrolyte_1 = other
        self.assertIs(self.formulation.solid_electrolyte_1, other)
        self.assertAlmostEqual(self.formulation.solid_electrolyte_1_weight, 22)
        self.assertIs(other._get_parent(), self.formulation)
        self.assertEqual(other._parent_attr_name, "solid_electrolyte_1")
        self.assertIsNone(self.lpscl._get_parent())

        self.formulation.solid_electrolyte_2 = self.lpscl
        self.assertAlmostEqual(self.formulation.solid_electrolyte_2_weight, 0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # 105 % until the slot is removed
            self.formulation.solid_electrolyte_2_weight = 5
            self.assertAlmostEqual(self.formulation.solid_electrolytes[self.lpscl], 5)
            self.formulation.solid_electrolyte_2 = None
            self.formulation.solid_electrolyte_1 = None
        self.assertEqual(self.formulation.solid_electrolytes, {})

    def test_second_slot_needs_the_first(self):
        formulation = CathodeFormulation(active_materials={self.nmc: 100})
        with self.assertRaises(ValueError):
            formulation.solid_electrolyte_2 = self.lpscl

    def test_only_solid_electrolytes_are_accepted(self):
        with self.assertRaises(TypeError):
            CathodeFormulation(active_materials={self.nmc: 100}, solid_electrolytes={self.binder: 0})
        with self.assertRaises(TypeError):
            self.formulation.solid_electrolyte_1 = self.binder

    def test_density_edit_propagates(self):
        before = self.formulation.density
        self.lpscl.density = 2.2
        self.lpscl.propagate_changes()
        self.assertGreater(self.formulation.density, before)

    def test_duplicate_names_warn(self):
        twin = SolidElectrolyte(name="Li6PS5Cl", density=1.9, specific_cost=40.0)
        with self.assertWarns(UserWarning):
            CathodeFormulation(
                active_materials={self.nmc: 70},
                solid_electrolytes={self.lpscl: 15, twin: 15},
            )

    def test_serialization_round_trip(self):
        restored = CathodeFormulation.deserialize(self.formulation.serialize())
        self.assertEqual(restored, self.formulation)
        restored_lpscl = restored.solid_electrolyte_1
        self.assertIsInstance(restored_lpscl, SolidElectrolyte)
        self.assertIs(restored_lpscl._get_parent(), restored)
        self.assertEqual(restored_lpscl._parent_attr_name, "solid_electrolyte_1")

    def test_formulation_saved_before_solid_electrolytes_loads(self):
        """A payload without the new attributes loads as a mass-based formulation."""
        formulation = CathodeFormulation(
            active_materials={self.nmc: 95}, binders={self.binder: 3}, conductive_additives={self.carbon: 2}
        )
        payload = formulation._to_dict()
        del payload["_solid_electrolytes"], payload["_basis"]
        restored = CathodeFormulation._from_dict(payload)
        self.assertEqual(restored.solid_electrolytes, {})
        self.assertEqual(restored.basis, "mass")
        self.assertAlmostEqual(restored.density, formulation.density, places=12)
        self.assertEqual(restored.mass_fractions, formulation.mass_fractions)

    def test_anode_formulation_takes_solid_electrolytes(self):
        graphite = AnodeMaterial.from_database("Synthetic Graphite")
        formulation = AnodeFormulation(
            active_materials={graphite: 70}, solid_electrolytes={self.lpscl: 30}
        )
        self.assertAlmostEqual(formulation.solid_electrolyte_1_weight, 30)


class TestFormulationBasis(unittest.TestCase):
    """Mass or volume fractions: what a formulation's numbers mean and what is held."""

    def setUp(self):
        self.nmc, self.lpscl, self.carbon, self.binder = _composite_cathode_materials()
        self.by_mass = CathodeFormulation(
            active_materials={self.nmc: 75},
            solid_electrolytes={self.lpscl: 22},
            conductive_additives={self.carbon: 2},
            binders={self.binder: 1},
        )

    def _volume_twin(self):
        nmc, lpscl, carbon, binder = _composite_cathode_materials()
        volume = self.by_mass.volume_fractions
        return CathodeFormulation(
            active_materials={nmc: volume["NMC811"]},
            solid_electrolytes={lpscl: volume["Li6PS5Cl"]},
            conductive_additives={carbon: volume["Super P"]},
            binders={binder: volume["PVDF"]},
            basis="volume",
        )

    def test_default_basis_is_mass(self):
        self.assertEqual(self.by_mass.basis, "mass")
        self.assertEqual(
            self.by_mass.mass_fractions,
            {"NMC811": 75.0, "PVDF": 1.0, "Super P": 2.0, "Li6PS5Cl": 22.0},
        )

    def test_volume_fractions(self):
        shares = {"NMC811": 0.75 / 4.8, "Li6PS5Cl": 0.22 / 1.8, "Super P": 0.02 / 2.0, "PVDF": 0.01 / 1.78}
        total = sum(shares.values())
        for name, share in shares.items():
            self.assertAlmostEqual(self.by_mass.volume_fractions[name], 100 * share / total, places=10)
        self.assertAlmostEqual(sum(self.by_mass.volume_fractions.values()), 100.0, places=10)

    def test_volume_basis_builds_the_same_formulation(self):
        by_volume = self._volume_twin()
        self.assertEqual(by_volume.basis, "volume")
        self.assertAlmostEqual(by_volume.density, self.by_mass.density, places=10)
        self.assertAlmostEqual(by_volume.specific_cost, self.by_mass.specific_cost, places=10)
        for name, fraction in self.by_mass.mass_fractions.items():
            self.assertAlmostEqual(by_volume.mass_fractions[name], fraction, places=10)
        np.testing.assert_allclose(
            by_volume._specific_capacity_curve, self.by_mass._specific_capacity_curve, rtol=1e-12
        )
        by_volume.mass = 10.0
        self.by_mass.mass = 10.0
        for name, mass in self.by_mass.mass_breakdown.items():
            self.assertAlmostEqual(by_volume.mass_breakdown[name], mass, places=10)

    def test_volume_basis_getters_read_volume_percentages(self):
        by_volume = self._volume_twin()
        self.assertAlmostEqual(
            by_volume.solid_electrolyte_1_weight, self.by_mass.volume_fractions["Li6PS5Cl"], places=10
        )
        self.assertAlmostEqual(
            sum(by_volume.active_materials.values()), self.by_mass.volume_fractions["NMC811"], places=10
        )

    def test_setting_the_basis_re_expresses_without_changing(self):
        density = self.by_mass.density
        volume_fractions = self.by_mass.volume_fractions
        self.by_mass.basis = "volume"
        self.assertEqual(self.by_mass.basis, "volume")
        self.assertAlmostEqual(self.by_mass.solid_electrolyte_1_weight, volume_fractions["Li6PS5Cl"], places=10)
        self.assertAlmostEqual(self.by_mass.density, density, places=12)
        self.by_mass.basis = "mass"
        self.assertAlmostEqual(self.by_mass.solid_electrolyte_1_weight, 22.0, places=10)
        self.assertAlmostEqual(self.by_mass.active_material_1_weight, 75.0, places=10)

    def test_density_change_holds_the_volume_fractions(self):
        by_volume = self._volume_twin()
        before = by_volume.volume_fractions
        lpscl = by_volume.solid_electrolyte_1
        lpscl.density = 2.2
        lpscl.propagate_changes()
        for name, fraction in before.items():
            self.assertAlmostEqual(by_volume.volume_fractions[name], fraction, places=10)
        self.assertGreater(by_volume.mass_fractions["Li6PS5Cl"], 22.0)

    def test_density_change_holds_the_mass_fractions(self):
        before = self.by_mass.mass_fractions
        self.lpscl.density = 2.2
        self.lpscl.propagate_changes()
        self.assertEqual(self.by_mass.mass_fractions, before)

    def test_sum_warning_names_the_basis(self):
        nmc, lpscl, _, _ = _composite_cathode_materials()
        with self.assertWarnsRegex(UserWarning, "volume percentages"):
            CathodeFormulation(active_materials={nmc: 50}, solid_electrolytes={lpscl: 40}, basis="volume")

    def test_invalid_basis(self):
        with self.assertRaises(ValueError):
            CathodeFormulation(active_materials={self.nmc: 100}, basis="weight")
        with self.assertRaises(ValueError):
            self.by_mass.basis = "molar"

    def test_serialization_keeps_the_basis(self):
        by_volume = self._volume_twin()
        restored = CathodeFormulation.deserialize(by_volume.serialize())
        self.assertEqual(restored.basis, "volume")
        self.assertEqual(restored, by_volume)


class TestFormulationSlotRemovalAndVersioning(unittest.TestCase):
    """A removed slot re-parents the materials after it; a volume-based save is versioned."""

    def setUp(self):
        self.nmc, self.lpscl, self.carbon, self.binder = _composite_cathode_materials()

    def test_removing_a_slot_keeps_the_survivor_editable(self):
        other = SolidElectrolyte(name="Li6PS5Br", density=2.0, specific_cost=60.0)
        formulation = CathodeFormulation(
            active_materials={self.nmc: 70}, solid_electrolytes={self.lpscl: 10, other: 20}
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)  # 90 % once a slot is gone
            formulation.solid_electrolyte_1 = None
            self.assertEqual(other._parent_attr_name, "solid_electrolyte_1")
            other.density = 2.1
            other.propagate_changes()
        self.assertAlmostEqual(formulation.solid_electrolytes[other], 20, places=10)

    def test_removing_a_binder_keeps_the_survivor_editable(self):
        cmc = Binder(name="CMC", density=1.5, specific_cost=8.0)
        formulation = CathodeFormulation(active_materials={self.nmc: 90}, binders={self.binder: 4, cmc: 6})
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            formulation.binder_1 = None
            cmc.density = 1.6
            cmc.propagate_changes()
        self.assertAlmostEqual(formulation.binders[cmc], 6, places=10)

    def test_only_a_volume_based_formulation_is_versioned(self):
        by_mass = CathodeFormulation(active_materials={self.nmc: 78}, solid_electrolytes={self.lpscl: 22})
        by_volume = CathodeFormulation(
            active_materials={deepcopy(self.nmc): 50}, solid_electrolytes={deepcopy(self.lpscl): 50}, basis="volume"
        )
        self.assertEqual(by_mass._version_marker(), {})
        self.assertEqual(by_volume._version_marker(), {"__schema_version__": 1})

    def test_an_engine_without_the_volume_basis_refuses_a_volume_based_save(self):
        by_volume = CathodeFormulation(
            active_materials={self.nmc: 50}, solid_electrolytes={self.lpscl: 50}, basis="volume"
        )
        blob = by_volume.serialize()
        with patch.object(CathodeFormulation, "_schema_version", 0):
            with self.assertRaises(SchemaVersionError):
                CathodeFormulation.deserialize(blob)

    def test_setting_the_basis_recomputes(self):
        formulation = CathodeFormulation(
            active_materials={self.nmc: 75}, solid_electrolytes={self.lpscl: 22},
            conductive_additives={self.carbon: 2}, binders={self.binder: 1},
        )
        formulation.basis = "volume"
        density = formulation._density
        formulation._calculate_all_properties()
        self.assertEqual(formulation._density, density)


if __name__ == "__main__":
    unittest.main()


