# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

import unittest
from unittest.mock import patch
from pickle import loads, dumps
from base64 import b64decode, b64encode
from copy import deepcopy

from steer_opencell_design.Materials.Other import CurrentCollectorMaterial
from steer_opencell_design.Components.CurrentCollectors.Base import (
    _TabbedCurrentCollector,
    _TapeCurrentCollector,
)
from steer_opencell_design.Components.CurrentCollectors.Punched import PunchedCurrentCollector
from steer_opencell_design.Components.CurrentCollectors.Notched import NotchedCurrentCollector
from steer_opencell_design.Components.CurrentCollectors.Tabbed import TabWeldedCurrentCollector, WeldTab
from steer_opencell_design.Components.CurrentCollectors.Tabless import TablessCurrentCollector

import numpy as np
import plotly.graph_objects as go

import os

os.environ["OPENCELL_ENV"] = "development"


class TestNotchedMROStability(unittest.TestCase):
    """Guard rail for the multiple-inheritance diamond in ``NotchedCurrentCollector``.

    ``NotchedCurrentCollector(_TabbedCurrentCollector, _TapeCurrentCollector)``
    deliberately combines tab and tape behaviour. If either base is rearranged
    or an extra base is slipped in, method-resolution-order surprises can
    silently shadow tabbed behaviour with tape behaviour (or vice versa).

    This test pins the MRO so that such changes show up in code review. The
    expected ordering is: most-specific concrete class first, then tabbed
    branch, then tape branch, then the shared abstract base chain.
    """

    def test_notched_mro_order(self):
        mro_names = [cls.__name__ for cls in NotchedCurrentCollector.__mro__]
        idx_tabbed = mro_names.index("_TabbedCurrentCollector")
        idx_tape = mro_names.index("_TapeCurrentCollector")
        idx_base = mro_names.index("_CurrentCollector")

        self.assertLess(idx_tabbed, idx_tape,
                        "_TabbedCurrentCollector must resolve before "
                        "_TapeCurrentCollector in NotchedCurrentCollector's MRO")
        self.assertLess(idx_tape, idx_base,
                        "_TapeCurrentCollector must resolve before the shared "
                        "_CurrentCollector base")
        self.assertEqual(mro_names[0], "NotchedCurrentCollector")

    def test_notched_inherits_both_branches(self):
        self.assertTrue(issubclass(NotchedCurrentCollector, _TabbedCurrentCollector))
        self.assertTrue(issubclass(NotchedCurrentCollector, _TapeCurrentCollector))

    def test_tabless_inherits_notched_diamond(self):
        """Tabless inherits from Notched, so the diamond propagates unchanged."""
        self.assertTrue(issubclass(TablessCurrentCollector, NotchedCurrentCollector))
        self.assertTrue(issubclass(TablessCurrentCollector, _TabbedCurrentCollector))
        self.assertTrue(issubclass(TablessCurrentCollector, _TapeCurrentCollector))


class TestExplicitNotchPattern(unittest.TestCase):
    def setUp(self):
        material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )
        self.collector = NotchedCurrentCollector(
            material=material,
            length=500,
            width=100,
            thickness=10,
            tab_width=20,
            tab_spacing=100,
            tab_height=10,
            tab_center_positions=[50, 155, 270, 395],
        )

    @staticmethod
    def _centers(collector) -> np.ndarray:
        """Return the calculated tab centers in mm."""
        return np.asarray(collector.tab_positions, dtype=float).mean(axis=1)

    def test_explicit_centers_produce_uneven_spacings_and_gaps(self):
        self.assertEqual(self.collector.tab_center_positions, [50, 155, 270, 395])
        self.assertEqual(self.collector.n_tabs, 4)

        edges = np.asarray(self.collector.tab_positions, dtype=float)
        for actual, expected in zip(np.diff(self._centers(self.collector)), [105, 115, 125]):
            self.assertAlmostEqual(actual, expected)
        for actual, expected in zip(edges[1:, 0] - edges[:-1, 1], [85, 95, 105]):
            self.assertAlmostEqual(actual, expected)

    def test_positions_are_relative_to_leading_edge(self):
        positions_before = self.collector.tab_center_positions
        absolute_before = self._centers(self.collector)

        self.collector.datum = (100, 0, 0)

        self.assertEqual(self.collector.tab_center_positions, positions_before)
        for before, after in zip(absolute_before, self._centers(self.collector)):
            self.assertAlmostEqual(after - before, 100)

    def test_setting_spacing_restores_uniform_mode(self):
        self.collector.tab_spacing = 80

        self.assertIsNone(self.collector.tab_center_positions)
        self.assertIsNone(self.collector.requested_tab_center_positions)
        for spacing in np.diff(self._centers(self.collector)):
            self.assertAlmostEqual(spacing, 80)

    def test_out_of_range_centers_deactivate_and_are_restored(self):
        """Shrinking the foil retains the requested pattern, like weld tabs."""
        self.collector.length = 300

        self.assertEqual(self.collector.tab_center_positions, [50, 155, 270])
        self.assertEqual(
            self.collector.requested_tab_center_positions, [50, 155, 270, 395]
        )

        self.collector.length = 500

        self.assertEqual(self.collector.tab_center_positions, [50, 155, 270, 395])

    def test_widening_the_tab_deactivates_overlapping_centers(self):
        """A width that would overlap drops centers instead of corrupting state."""
        self.collector.tab_center_positions = [50, 100, 300]

        self.collector.tab_width = 80

        self.assertEqual(self.collector.tab_width, 80)
        self.assertEqual(self.collector.tab_center_positions, [50, 300])
        # Geometry and derived pattern stay mutually consistent.
        for start, end in self.collector.tab_positions:
            self.assertAlmostEqual(end - start, 80)
        self.assertEqual(
            self.collector.requested_tab_center_positions, [50, 100, 300]
        )

        self.collector.tab_width = 20

        self.assertEqual(self.collector.tab_center_positions, [50, 100, 300])

    def test_empty_explicit_pattern_is_rejected(self):
        """An empty pattern would leave a notched collector with no current path."""
        with self.assertRaises(ValueError):
            self.collector.tab_center_positions = []

        self.assertEqual(self.collector.tab_center_positions, [50, 155, 270, 395])

    def test_rejected_spacing_leaves_explicit_pattern_unchanged(self):
        original_spacing = self.collector.tab_spacing
        original_gap = self.collector.tab_gap
        original_centers = self.collector.tab_center_positions
        original_positions = self.collector.tab_positions

        with self.assertRaises(ValueError):
            self.collector.tab_spacing = 5

        self.assertEqual(self.collector.tab_spacing, original_spacing)
        self.assertEqual(self.collector.tab_gap, original_gap)
        self.assertEqual(self.collector.tab_center_positions, original_centers)
        self.assertEqual(self.collector.tab_positions, original_positions)

    def test_rejects_overlapping_or_out_of_bounds_tabs(self):
        with self.assertRaises(ValueError):
            self.collector.tab_center_positions = [50, 60]
        with self.assertRaises(ValueError):
            self.collector.tab_center_positions = [5, 100]
        with self.assertRaises(ValueError):
            self.collector.tab_center_positions = [100, 495]

    def test_serialization_preserves_explicit_pattern(self):
        restored = NotchedCurrentCollector.deserialize(self.collector.serialize())

        self.assertEqual(restored.tab_center_positions, [50, 155, 270, 395])
        self.assertEqual(restored.n_tabs, 4)

    def test_n_tabs_counts_clipped_legacy_end_segment(self):
        self.collector.tab_spacing = 90

        self.assertEqual(self.collector.n_tabs, len(self.collector.tab_positions))
        final_start, final_end = self.collector.tab_positions[-1]
        self.assertLess(final_end - final_start, self.collector.tab_width)


class TestPunchedCurrentCollector(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial(
            name="Copper", 
            density=8.96, 
            specific_cost=18.1, 
            color="#B87333"
        )
    
        self.current_collector = PunchedCurrentCollector(
            material=self.material,
            width=160,
            height=108,
            thickness=8,
            tab_width=20,
            tab_height=12,
            tab_position=20,
            coated_tab_height=3,
            insulation_width=5,
        )

    def test_a_narrow_foil_thins_the_tab_and_a_wide_one_restores_it(self):
        cc = self.current_collector
        cc.width = 15  # narrower than the 20 mm tab and its 1 mm edge clearances
        self.assertAlmostEqual(cc.tab_width, 13, places=9)
        self.assertGreaterEqual(cc.tab_position - cc.tab_width / 2, 1 - 1e-9)
        self.assertLessEqual(cc.tab_position + cc.tab_width / 2, 14 + 1e-9)
        cc.width = 160
        self.assertAlmostEqual(cc.tab_width, 20, places=9)
        self.assertAlmostEqual(cc.tab_position, 20, places=9)

    def test_a_width_change_keeps_the_tab_at_its_share(self):
        cc = self.current_collector
        cc.width = 80  # tab at 20 of 160: an eighth of the way across, i.e. 10 mm,
        # but a 20 mm tab keeps 1 mm to the edge, so its centre stops at 11 mm
        self.assertAlmostEqual(cc.tab_width, 20, places=9)
        self.assertAlmostEqual(cc.tab_position, 11, places=9)
        cc.width = 320
        self.assertAlmostEqual(cc.tab_position, 40, places=9)

    def test_the_coated_tab_can_cover_the_whole_tab(self):
        # a 4.5 mm tab (the TESLA 4680's anode) reads back as 4.500000000000001 mm:
        # the top of the hard range must still be accepted
        cc = self.current_collector
        cc.tab_height = 4.5
        cc.coated_tab_height = cc.coated_tab_height_hard_range[1]
        self.assertAlmostEqual(cc.coated_tab_height, 4.5, places=12)
        # and it covers no more than the tab, or a clipped tab's free length goes negative
        self.assertLessEqual(cc._coated_tab_height, cc._tab_height)
        # a tab that reads back an ulp low still takes its own height
        cc.tab_height = 1.956
        cc.coated_tab_height = 1.956
        self.assertLessEqual(cc._coated_tab_height, cc._tab_height)

    def test_a_wider_tab_stays_on_the_foil(self):
        cc = self.current_collector
        cc.tab_width = 60  # centred at 20, it would hang 10 mm off the left edge
        # and it keeps the 1 mm edge clearance its range reports
        self.assertAlmostEqual(cc.tab_position, 31, places=9)

    def test_current_collector(self):
        """
        Test instantiation
        """
        self.assertIsInstance(self.current_collector, PunchedCurrentCollector)
        self.assertEqual(self.current_collector.width, 160)
        self.assertEqual(self.current_collector.height, 108)
        self.assertAlmostEqual(self.current_collector.thickness, 8, places=5)
        self.assertAlmostEqual(self.current_collector.tab_width, 20, places=5)
        self.assertAlmostEqual(self.current_collector.tab_height, 12, places=5)
        self.assertAlmostEqual(self.current_collector.tab_position, 20, places=5)
        self.assertAlmostEqual(self.current_collector.coated_tab_height, 3, places=5)
        self.assertEqual(round(self.current_collector._thickness, 6), 0.000008)
        self.assertEqual(round(self.current_collector._tab_width, 6), 0.02)
        self.assertEqual(round(self.current_collector._tab_height, 6), 0.012)
        self.assertEqual(round(self.current_collector._tab_position, 6), 0.02)
        self.assertEqual(round(self.current_collector._coated_tab_height, 6), 0.003)
        self.assertAlmostEqual(self.current_collector.foil_area, 350.4, places=2)
        self.assertAlmostEqual(self.current_collector.coated_area, 2 * 169.6, places=2)
        self.assertAlmostEqual(self.current_collector.insulation_area, 7.6, places=2)

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_figures_and_datum_setter(self):
        fig_a = self.current_collector.plot_top_down_view()

        self.current_collector.datum = (100, 50, 0)
        fig_b = self.current_collector.plot_top_down_view()

        # fig_a.show()
        # fig_b.show()

        self.assertTrue(True)

    def test_flip_about_y_axis(self):
        self.current_collector.datum = (1000, 1000, 500)
        fig_a = self.current_collector.plot_top_down_view()
        fig_b = self.current_collector._flip("y").plot_top_down_view()

        # fig_a.show()
        # fig_b.show()

        self.assertTrue(True)

    def test_views(self):
        fig_a = self.current_collector.plot_a_side_view()
        fig_b = self.current_collector.plot_b_side_view()

        # fig_a.show()
        # fig_b.show()

        self.assertTrue(True)

    def test_setters(self):
        self.current_collector.width = 200
        self.assertEqual(self.current_collector.width, 200)

    def test_rotate(self):
        figure1 = self.current_collector.plot_top_down_view()
        self.current_collector.rotate_90()
        figure2 = self.current_collector.plot_top_down_view()

        # figure1.show()
        # figure2.show()

    def test_insulation_width_to_zero(self):
        old_coated_area = self.current_collector.coated_area
        old_insulation_area = self.current_collector.insulation_area

        self.current_collector.insulation_width = 0
        self.assertNotEqual(self.current_collector.coated_area, old_coated_area)
        self.assertNotEqual(self.current_collector.insulation_area, old_insulation_area)

    def test_flip_and_setter(self):
        fig1 = self.current_collector.plot_top_down_view()

        self.current_collector._flip("y")
        fig2 = self.current_collector.plot_top_down_view()

        self.current_collector.width = 200
        fig3 = self.current_collector.plot_top_down_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()


class TestNotchedCurrentCollector(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.current_collector = NotchedCurrentCollector(
            material=self.material,
            thickness=15,
            length=3000,
            width=108,
            tab_width=30,
            tab_spacing=50,
            tab_height=7,
            bare_lengths_a_side=(15, 80),
            bare_lengths_b_side=(20, 80),
            coated_tab_height=2,
            insulation_width=4,
        )

    def test_current_collector(self):
        """
        Test instantiation
        """
        self.assertIsInstance(self.current_collector, NotchedCurrentCollector)
        self.assertAlmostEqual(self.current_collector.thickness, 15, places=5)
        self.assertEqual(self.current_collector.length, 3000)
        self.assertEqual(self.current_collector.width, 108)
        self.assertAlmostEqual(self.current_collector.tab_width, 30, places=5)
        self.assertAlmostEqual(self.current_collector.tab_spacing, 50, places=5)
        self.assertAlmostEqual(self.current_collector.tab_height, 7, places=5)
        self.assertEqual(self.current_collector.bare_lengths_a_side, (15, 80))
        self.assertEqual(self.current_collector.bare_lengths_b_side, (20, 80))
        self.assertAlmostEqual(self.current_collector.coated_tab_height, 2, places=5)
        self.assertEqual(round(self.current_collector._thickness, 6), 0.000015)
        self.assertEqual(round(self.current_collector._tab_width, 6), 0.03)
        self.assertEqual(round(self.current_collector._tab_spacing, 6), 0.05)
        self.assertEqual(round(self.current_collector._tab_height, 6), 0.007)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[0], 6), 0.015)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[1], 6), 0.08)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[0], 6), 0.02)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[1], 6), 0.08)
        self.assertEqual(round(self.current_collector._coated_tab_height, 6), 0.002)
        self.assertAlmostEqual(round(self.current_collector.foil_area, 1), 6732, places=0)
        self.assertAlmostEqual(round(self.current_collector.coated_area, 1), 3079.3 + 3074, places=0)
        self.assertAlmostEqual(round(self.current_collector.insulation_area, 1), 185.8, places=0)
        self.assertAlmostEqual(self.current_collector.material.cost, 0.04, places=2)
        self.assertAlmostEqual(self.current_collector.material.mass, 13.63, places=2)

    def test_figures(self):
        fig_b = self.current_collector.plot_top_down_view()
        fig_c = self.current_collector.plot_a_side_view()
        fig_d = self.current_collector.plot_b_side_view()

        # fig_b.show(renderer='browser')
        # fig_c.show(renderer='browser')
        # fig_d.show(renderer='browser')

    def test_setters(self):
        self.current_collector.material = CurrentCollectorMaterial.from_database(name="Copper")
        self.assertEqual(self.current_collector.material.name, "Copper")
        self.assertAlmostEqual(self.current_collector.material.mass, 45.23904, places=5)
        self.assertAlmostEqual(self.current_collector.material.cost, 0.70120512, places=5)

        self.current_collector.thickness = 10
        self.assertEqual(self.current_collector.thickness, 10)
        self.assertAlmostEqual(self.current_collector.material.mass, 30.15936, places=5)
        self.assertAlmostEqual(self.current_collector.material.cost, 0.46747008, places=5)

        self.current_collector.bare_lengths_a_side = (100, 100)
        self.assertAlmostEqual(self.current_collector.material.mass, 30.15936, places=5)
        self.assertAlmostEqual(self.current_collector.material.cost, 0.46747008, places=5)

        fig_a = self.current_collector.plot_a_side_view()
        fig_b = self.current_collector.plot_b_side_view()

        # fig_a.show(renderer='browser')
        # fig_b.show(renderer='browser')

    def test_datum_shifter(self):
        self.current_collector.length = 300
        fig11 = self.current_collector.plot_top_down_view()

        self.current_collector.datum = (200, 150, 50)
        fig21 = self.current_collector.plot_top_down_view()

        figure1 = go.Figure(data=fig11.data + fig21.data)

        # figure1.show()

    def test_to_tabless(self):
        new_current_collector = TablessCurrentCollector.from_notched(self.current_collector)
        self.assertIsInstance(new_current_collector, TablessCurrentCollector)

    def test_flip_and_set_datum(self):
        self.current_collector.length = 300
        fig11 = self.current_collector.plot_top_down_view()
        self.current_collector._flip("y")
        self.current_collector.datum = (200, 150, 50)
        fig21 = self.current_collector.plot_top_down_view()

        figure1 = go.Figure(data=fig11.data + fig21.data)
        # figure1.show()

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_serialization_preserves_property_dependencies(self):
        """Test that property dependencies work correctly after serialization/deserialization.
        
        Tests that changing length affects mass and cost both before
        and after serialization.
        """
        # Get original properties
        original_length = self.current_collector.length
        original_mass = self.current_collector.mass
        original_cost = self.current_collector.cost
        
        # Double the length
        new_length = original_length * 2
        self.current_collector.length = new_length
        
        # Verify mass and cost approximately doubled
        self.assertEqual(self.current_collector.length, new_length)
        self.assertGreater(self.current_collector.mass, original_mass)
        self.assertGreater(self.current_collector.cost, original_cost)
        modified_mass = self.current_collector.mass
        
        # Reset
        self.current_collector.length = original_length
        self.assertEqual(self.current_collector.length, original_length)
        self.assertAlmostEqual(self.current_collector.mass, original_mass, places=2)
        
        # Serialize and deserialize
        serialized = self.current_collector.serialize()
        deserialized_cc = NotchedCurrentCollector.deserialize(serialized)
        
        # Verify deserialized has same properties
        self.assertEqual(deserialized_cc.length, original_length)
        self.assertAlmostEqual(deserialized_cc.mass, original_mass, places=2)
        
        # Double length on deserialized object
        deserialized_cc.length = new_length
        
        # Verify mass increased on deserialized object
        self.assertEqual(deserialized_cc.length, new_length)
        self.assertAlmostEqual(deserialized_cc.mass, modified_mass, places=2)


class TestNotchedCurrentCollector2(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.current_collector = NotchedCurrentCollector(
            material=self.material,
            thickness=15,
            length=3000,
            width=108,
            tab_width=30,
            tab_spacing=50,
            tab_height=7,
            bare_lengths_a_side=(15, 80),
            bare_lengths_b_side=(20, 80),
            coated_tab_height=4,
            insulation_width=2,
        )

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_current_collector(self):
        """
        Test instantiation
        """
        self.assertIsInstance(self.current_collector, NotchedCurrentCollector)
        self.assertAlmostEqual(self.current_collector.thickness, 15, places=5)
        self.assertEqual(self.current_collector.length, 3000)
        self.assertEqual(self.current_collector.width, 108)
        self.assertAlmostEqual(self.current_collector.tab_width, 30, places=5)
        self.assertAlmostEqual(self.current_collector.tab_spacing, 50, places=5)
        self.assertAlmostEqual(self.current_collector.tab_height, 7, places=5)
        self.assertEqual(self.current_collector.bare_lengths_a_side, (15, 80))
        self.assertEqual(self.current_collector.bare_lengths_b_side, (20, 80))
        self.assertAlmostEqual(self.current_collector.coated_tab_height, 4, places=5)
        self.assertEqual(round(self.current_collector._thickness, 6), 0.000015)
        self.assertEqual(round(self.current_collector._tab_width, 6), 0.03)
        self.assertEqual(round(self.current_collector._tab_spacing, 6), 0.05)
        self.assertEqual(round(self.current_collector._tab_height, 6), 0.007)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[0], 6), 0.015)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[1], 6), 0.08)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[0], 6), 0.02)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[1], 6), 0.08)
        self.assertEqual(round(self.current_collector._coated_tab_height, 6), 0.004)
        self.assertAlmostEqual(round(self.current_collector.foil_area, 1), 6732, places=0)
        self.assertAlmostEqual(round(self.current_collector.coated_area, 1), 6339.1, places=0)
        self.assertAlmostEqual(round(self.current_collector.insulation_area, 1), 69.7, places=0)

    def test_figures(self):
        fig_a = self.current_collector.plot_a_side_view()
        fig_b = self.current_collector.plot_b_side_view()

        # fig_a.show()
        # fig_b.show()


class TestNotchedCurrentCollector3(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.current_collector = NotchedCurrentCollector(
            material=self.material,
            thickness=15,
            length=3000,
            width=108,
            tab_width=30,
            tab_spacing=50,
            tab_height=7,
            bare_lengths_a_side=(15, 80),
            bare_lengths_b_side=(20, 80),
            coated_tab_height=0,
            insulation_width=0,
        )

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_serialization(self):
        serialized = self.current_collector.serialize()
        deserialized = NotchedCurrentCollector.deserialize(serialized)
        self.assertEqual(self.current_collector, deserialized)

    def test_current_collector(self):
        """
        Test figures
        """
        fig1 = self.current_collector.plot_top_down_view()

        self.current_collector.insulation_width = 4
        self.current_collector.coated_tab_height = 2
        fig2 = self.current_collector.plot_top_down_view()

        # fig1.show()
        # fig2.show()


class TestTablessCurrentCollector(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial.from_database(name="Copper")

        self.current_collector = TablessCurrentCollector(
            material=self.material,
            thickness=8,
            length=2000,
            width=108,
            coated_width=100,
            bare_lengths_a_side=(15, 80),
            bare_lengths_b_side=(30, 140),
            insulation_width=8,
        )

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_current_collector(self):
        """
        Test instantiation
        """
        self.assertIsInstance(self.current_collector, TablessCurrentCollector)
        self.assertAlmostEqual(self.current_collector.thickness, 8, places=5)
        self.assertEqual(self.current_collector.length, 2000)
        self.assertAlmostEqual(self.current_collector.width, 108, places=5)
        self.assertAlmostEqual(self.current_collector.coated_width, 100, places=5)
        self.assertEqual(self.current_collector.bare_lengths_a_side, (15, 80))
        self.assertEqual(self.current_collector.bare_lengths_b_side, (30, 140))
        self.assertEqual(round(self.current_collector._thickness, 6), 0.000008)
        self.assertEqual(round(self.current_collector._coated_width, 6), 0.1)

    def test_figures(self):
        fig_a = self.current_collector.plot_a_side_view()
        fig_b = self.current_collector.plot_b_side_view()
        fig_c = self.current_collector.plot_right_left_view()
        fig_d = self.current_collector.plot_top_down_view()

        # fig_a.show(renderer='browser')
        # fig_b.show(renderer='browser')
        # fig_c.show(renderer='browser')
        # fig_d.show(renderer='browser')

    def test_width_setter(self):
        """
        Test width setter
        """
        fig1 = self.current_collector.plot_top_down_view()
        self.assertAlmostEqual(self.current_collector.coated_width, 100, places=5)

        self.current_collector.width = 208
        fig2 = self.current_collector.plot_top_down_view()
        self.assertAlmostEqual(self.current_collector.width, 208, places=5)
        self.assertAlmostEqual(self.current_collector.coated_width, 200, places=5)

        # fig1.show()
        # fig2.show()

    def test_tab_height_setter(self):
        """
        Test tab height setter
        """
        fig1 = self.current_collector.plot_top_down_view()
        self.assertAlmostEqual(self.current_collector.tab_height, 8, places=5)

        self.current_collector.tab_height = 20
        fig2 = self.current_collector.plot_top_down_view()
        self.assertAlmostEqual(self.current_collector.tab_height, 20, places=5)

        # fig1.show()
        # fig2.show()

    def test_to_notched(self):
        new_current_collector = NotchedCurrentCollector.from_tabless(self.current_collector)
        self.assertIsInstance(new_current_collector, NotchedCurrentCollector)


class TestWeldTab(unittest.TestCase):
    def setUp(self):
        """
        Set up
        """
        self.material = CurrentCollectorMaterial.from_database(name="Copper")

        self.weldtab = WeldTab(material=self.material, width=5, length=115, thickness=20)

    def test_equality(self):
        copy_cc = deepcopy(self.weldtab)
        condition = copy_cc == self.weldtab
        self.assertTrue(condition)

    def test_weldtab(self):
        """
        Test instantiation
        """
        self.assertIsInstance(self.weldtab, WeldTab)
        self.assertEqual(self.weldtab.width, 5)
        self.assertEqual(self.weldtab.length, 115)
        self.assertEqual(self.weldtab.thickness, 20)
        self.assertEqual(round(self.weldtab._width, 6), 0.005)
        self.assertEqual(round(self.weldtab._length, 6), 0.115)
        self.assertEqual(round(self.weldtab._thickness, 6), 0.00002)
        self.assertEqual(self.weldtab._foil_area, 0.00115)

    def test_plots(self):
        """
        Test plots
        """
        fig1 = self.weldtab.plot_view()
        fig2 = self.weldtab.plot_side_view()

        # fig1.show()
        # fig2.show()


class TestTabWeldedCurrentCollector(unittest.TestCase):
    
    def setUp(self):
        """
        Set up
        """
        self.tab_material = CurrentCollectorMaterial.from_database(name="Copper")
        self.cc_material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.weld_tab = WeldTab(material=self.tab_material, width=5, length=115, thickness=20)

        self.current_collector = TabWeldedCurrentCollector(
            material=self.cc_material,
            weld_tab=self.weld_tab,
            length=820,
            width=108,
            thickness=15,
            weld_tab_positions=[30, 100, 500],
            skip_coat_width=20,
            tab_weld_side="a",
            tab_overhang=10,
            bare_lengths_a_side=(15, 80),
            bare_lengths_b_side=(20, 80),
        )

    def test_equality(self):
        copy_cc = deepcopy(self.current_collector)
        condition = copy_cc == self.current_collector
        self.assertTrue(condition)

    def test_current_collector(self):
        self.assertIsInstance(self.current_collector, TabWeldedCurrentCollector)
        self.assertAlmostEqual(self.current_collector.length, 820, places=5)
        self.assertEqual(self.current_collector.width, 108)
        self.assertAlmostEqual(self.current_collector.thickness, 15, places=5)
        self.assertEqual(self.current_collector.weld_tab_positions, [30, 100, 500])
        self.assertAlmostEqual(self.current_collector.skip_coat_width, 20, places=5)
        self.assertEqual(self.current_collector.tab_weld_side, "a")
        self.assertAlmostEqual(self.current_collector.tab_overhang, 10, places=5)
        self.assertEqual(self.current_collector.bare_lengths_a_side, (15, 80))
        self.assertEqual(self.current_collector.bare_lengths_b_side, (20, 80))
        self.assertEqual(round(self.current_collector._thickness, 6), 0.000015)
        self.assertEqual(round(self.current_collector._weld_tab_positions[0], 6), 0.03)
        self.assertEqual(round(self.current_collector._weld_tab_positions[1], 6), 0.1)
        self.assertEqual(round(self.current_collector._skip_coat_width, 6), 0.02)
        self.assertEqual(round(self.current_collector._tab_overhang, 6), 0.01)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[0], 6), 0.015)
        self.assertEqual(round(self.current_collector._bare_lengths_a_side[1], 6), 0.08)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[0], 6), 0.02)
        self.assertEqual(round(self.current_collector._bare_lengths_b_side[1], 6), 0.08)
        self.assertAlmostEqual(self.current_collector.foil_area, 1771.2, places=2)
        self.assertAlmostEqual(self.current_collector.coated_area, 1431.0, places=2)

    def test_plots(self):
        """
        Test plots
        """
        fig1 = self.current_collector.plot_top_down_view()
        fig2 = self.current_collector.plot_a_side_view()
        fig3 = self.current_collector.plot_b_side_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_length_setter(self):
        self.current_collector.length = 2000
        self.assertEqual(self.current_collector.length, 2000)
        fig1 = self.current_collector.plot_top_down_view()
        # fig1.show()

    def test_tab_thickness_setter(self):
        self.assertAlmostEqual(self.current_collector.tab_thickness, 20, places=9)
        self.assertEqual(self.current_collector.tab_thickness_range, (10, 200))
        self.assertEqual(self.current_collector.tab_thickness_hard_range, (1, 2000))
        mass = self.current_collector.mass
        self.current_collector.tab_thickness = 150
        self.assertAlmostEqual(self.current_collector.tab_thickness, 150, places=9)
        # every placed tab is a copy of the spec, so all of them follow
        for tab in self.current_collector.weld_tabs:
            self.assertAlmostEqual(tab._thickness, 150e-6, places=15)
        self.assertGreater(self.current_collector.mass, mass)
        with self.assertRaises(ValueError):
            self.current_collector.tab_thickness = -5

    def test_length_setter_retains_weld_tabs(self):
        """Weld tabs that no longer fit are deactivated, not destroyed."""
        self.current_collector.length = 200
        self.assertEqual(self.current_collector.weld_tab_positions, [30, 100])
        self.assertEqual(len(self.current_collector.weld_tabs), 2)

        self.current_collector.length = 820
        self.assertEqual(self.current_collector.weld_tab_positions, [30, 100, 500])
        self.assertEqual(len(self.current_collector.weld_tabs), 3)

    def test_length_setter_retains_weld_tabs_for_legacy_objects(self):
        """Payloads written before the requested positions existed still work.

        SerializerMixin._from_dict rebuilds objects without calling __init__, so the
        requested positions have to be seeded lazily from the active ones.
        """
        legacy = TabWeldedCurrentCollector.deserialize(self.current_collector.serialize())
        del legacy._requested_weld_tab_positions

        legacy.length = 200
        self.assertEqual(legacy.weld_tab_positions, [30, 100])

        legacy.length = 820
        self.assertEqual(legacy.weld_tab_positions, [30, 100, 500])

    def test_material_setter(self):
        new_material = CurrentCollectorMaterial.from_database(name="Aluminum")
        tab = self.current_collector.weld_tab
        tab.material = new_material
        self.current_collector.weld_tab = tab
        self.assertEqual(self.current_collector.weld_tab.material.name, "Aluminum")

        fig1 = self.current_collector.plot_a_side_view()
        # fig1.show()

    def test_to_notched(self):
        new_current_collector = NotchedCurrentCollector.from_tab_welded(self.current_collector)
        self.assertIsInstance(new_current_collector, NotchedCurrentCollector)

        fig1 = new_current_collector.plot_top_down_view()

        new_current_collector.insulation_width = 4
        new_current_collector.coated_tab_height = 2
        fig2 = new_current_collector.plot_top_down_view()

        # fig1.show()
        # fig2.show()

    def test_to_tabless(self):
        new_current_collector = TablessCurrentCollector.from_tab_welded(self.current_collector)
        self.assertIsInstance(new_current_collector, TablessCurrentCollector)

    def test_flip(self):
        fig1 = self.current_collector.plot_top_down_view()
        self.current_collector._flip("y")
        fig2 = self.current_collector.plot_top_down_view()

        # fig1.show()
        # fig2.show()

    def test_flip_and_set_datum(self):
        self.current_collector.length = 300
        fig11 = self.current_collector.plot_top_down_view()
        self.current_collector._flip("y")
        self.current_collector.datum = (200, 150, 50)
        fig21 = self.current_collector.plot_top_down_view()

        figure1 = go.Figure(data=fig11.data + fig21.data)
        # figure1.show()
