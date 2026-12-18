# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
import unittest
from unittest.mock import patch
import pandas as pd
import plotly.graph_objects as go
from copy import deepcopy
import numpy as np

from steer_opencell_design import (
    CathodeFormulation,
    AnodeFormulation,
    Cathode,
    Anode,
    Separator,
    NotchedCurrentCollector,
    PunchedCurrentCollector,
    TablessCurrentCollector,
    TabWeldedCurrentCollector,
    WeldTab,
    PunchedStack,
    ZFoldStack,
    WoundJellyRoll,
    FlatWoundJellyRoll,
    RoundMandrel,
    FlatMandrel,
    Tape,
    MonoLayer,
    ZFoldMonoLayer,
    Laminate,
    CathodeMaterial,
    AnodeMaterial,
    Binder,
    ConductiveAdditive,
    CurrentCollectorMaterial,
    SeparatorMaterial,
    InsulationMaterial,
    TapeMaterial,
    SolidElectrolyte,
    SolidElectrolyteSeparator,
    Interlayer,
    InterlayerMaterial,
)
from steer_core.Constants.Units import M_TO_MM, MM_TO_M
from steer_core.Constants.Universal import TWO_PI
from steer_opencell_design.Constructions.ElectrodeAssemblies.JellyRolls import (
    THETA_COL,
    TURNS_COL,
    X_COORD_COL,
    X_UNWRAPPED_COL,
    Z_COORD_COL,
)
from steer_opencell_design.Constructions.ElectrodeAssemblies.SpiralUtils import (
    SpiralCalculator,
)


class TestRoundJellyRoll(unittest.TestCase):

    def setUp(self):
        ########################
        # make a basic cathode
        ########################
        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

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

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        material = AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = AnodeFormulation(
            active_materials={material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        current_collector = NotchedCurrentCollector(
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

        anode = Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=current_collector,
            calender_density=1.1,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = Separator(
            material=separator_material, thickness=25, width=310, length=5000
        )

        bottom_separator = Separator(
            material=separator_material, thickness=25, width=310, length=7000
        )

        layup = Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = RoundMandrel(
            diameter=5,
            length=350,
        )

        tape_material = TapeMaterial.from_database("Kapton")
        tape_material.density = 1.42
        tape_material.specific_cost = 70

        tape = Tape(material=tape_material, thickness=30)

        self.my_jellyroll = WoundJellyRoll(
            laminate=layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=5,
        )

    def _interface_terms(self, roll):
        cathode = roll._get_electrode_coordinates("cathode")
        anode = roll._get_electrode_coordinates("anode")
        within = roll._within_turn_interface_area(cathode["a_side"], anode["b_side"])
        between = roll._between_turns_interface_area(anode["a_side"], cathode["b_side"])
        return within, between

    def test_interfacial_area_pairs_the_facing_coatings(self):
        """The cathode is a turn's inner electrode: its a side faces the anode's
        b side in the same turn, its b side the anode's a side a turn further in."""
        import shapely
        from shapely.geometry import Polygon

        roll = self.my_jellyroll
        within, between = self._interface_terms(roll)
        self.assertAlmostEqual(roll._interfacial_area, within + between, places=12)

        # independently: grid the cathode's b side, find the point wound one turn
        # beneath each cell, and count the cells where the anode's a side is coated
        winding = roll._winding
        p = winding.points_per_turn
        x0 = winding.profile.x_origin
        upper, lower = winding.s[p:] + x0, winding.s[:-p] + x0
        cathode_b = roll._get_electrode_coordinates("cathode")["b_side"]
        anode_a = roll._get_electrode_coordinates("anode")["a_side"]
        dx, dy = 0.5e-3, 0.5e-3
        xs = np.arange(np.nanmin(cathode_b[:, 0]) + dx / 2, np.nanmax(cathode_b[:, 0]), dx)
        ys = np.arange(np.nanmin(cathode_b[:, 1]) + dy / 2, np.nanmax(cathode_b[:, 1]), dy)
        gx, gy = np.meshgrid(xs, ys)
        cells = np.column_stack((gx.ravel(), gy.ravel()))
        on_cathode = shapely.contains_xy(
            Polygon(cathode_b[~np.isnan(cathode_b[:, 0])]), cells[:, 0], cells[:, 1]
        )
        has_turn_beneath = cells[:, 0] >= upper[0]
        beneath = np.column_stack((np.interp(cells[:, 0], upper, lower), cells[:, 1]))
        on_anode = shapely.contains_xy(
            Polygon(anode_a[~np.isnan(anode_a[:, 0])]), beneath[:, 0], beneath[:, 1]
        )
        grid = np.count_nonzero(on_cathode & has_turn_beneath & on_anode) * dx * dy
        self.assertAlmostEqual(between / grid, 1.0, delta=2e-3)

    def test_each_interface_follows_only_its_own_sides(self):
        roll = deepcopy(self.my_jellyroll)
        within, between = self._interface_terms(roll)
        collector = roll.layup.anode.current_collector

        # the anode's a side only faces the cathode's b side, a turn out
        collector.bare_lengths_a_side = (200, 600)
        collector.propagate_changes()
        within_a, between_a = self._interface_terms(roll)
        self.assertAlmostEqual(within_a, within, delta=1e-9 * within)
        self.assertLess(between_a, between)

        # the anode's b side only faces the cathode's a side, in the same turn
        collector.bare_lengths_b_side = (150, 550)
        collector.propagate_changes()
        within_b, between_b = self._interface_terms(roll)
        self.assertLess(within_b, within_a)
        self.assertAlmostEqual(between_b, between_a, delta=5e-3 * between_a)

    def test_capacity_is_areal_capacity_times_interfacial_area(self):
        roll = self.my_jellyroll
        areal = roll.layup.cathode._areal_capacity_curve[:, 0]
        np.testing.assert_allclose(
            roll._cathode_capacity_curve[:, 0], areal * roll._interfacial_area, rtol=1e-12
        )

    def test_basics(self):
        self.assertTrue(type(self.my_jellyroll), WoundJellyRoll)
        # Turns wound on the turn beneath them (1.1.0): 20.86 mm, was 20.80 when
        # each turn was pitched by the strip being laid.
        self.assertAlmostEqual(self.my_jellyroll.radius, 20.86, 2)
        self.assertAlmostEqual(self.my_jellyroll.diameter, 41.72, 2)
        # The coatings facing each other across each separator (1.2.1): this
        # anode's a and b sides have different bare lengths, so pairing them the
        # wrong way round gave 23895 (1.1% short).
        self.assertAlmostEqual(self.my_jellyroll.interfacial_area, 24163, 0)
        self.assertAlmostEqual(self.my_jellyroll.cost, 4.33, 2)
        # Measured with the radius setter's own geometry (tape wraps included),
        # so both ends can actually be wound; the old estimate said 8.73-30.55.
        # The minimum is the shortest layup: the bare foil ends + 100 mm coated.
        self.assertAlmostEqual(self.my_jellyroll.radius_range[0], 8.37, 2)
        self.assertAlmostEqual(self.my_jellyroll.radius_range[1], 30.74, 2)
        self.assertAlmostEqual(self.my_jellyroll.mass, 655.4, 1)

    def test_serialization(self):
        serialized = self.my_jellyroll.serialize()
        deserialized = WoundJellyRoll.deserialize(serialized)
        test_case = self.my_jellyroll == deserialized
        self.assertTrue(test_case)

    def test_plots(self):
        self.assertIsInstance(self.my_jellyroll, WoundJellyRoll)
        self.assertTrue(type(self.my_jellyroll.spiral) == pd.DataFrame)

        fig1 = self.my_jellyroll.plot_spiral()
        fig3 = self.my_jellyroll.plot_spiral(layered=False)
        fig4 = self.my_jellyroll.plot_capacity_curve()
        fig5 = self.my_jellyroll.plot_mass_breakdown()
        fig6 = self.my_jellyroll.plot_cost_breakdown()
        fig7 = self.my_jellyroll.plot_top_down_view()
        fig8 = self.my_jellyroll.plot_side_view()

        # fig1.show(renderer="browser")
        # fig3.show(renderer="browser")
        # fig4.show(renderer="browser")
        # fig5.show(renderer="browser")
        # fig6.show(renderer="browser")
        # fig7.show(renderer="browser")
        # fig8.show(renderer="browser")

    def test_datum_set(self):

        original_datum = self.my_jellyroll.datum

        new_datum = (50.0, 60.0, 70.0)

        self.my_jellyroll.datum = new_datum

        self.assertEqual(self.my_jellyroll.datum, new_datum)

        fig1 = self.my_jellyroll.plot_spiral()
        fig2 = self.my_jellyroll.plot_top_down_view()
        fig3 = self.my_jellyroll.plot_side_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_top_down_view(self):

        fig1 = self.my_jellyroll.plot_top_down_view()

        # now change the cathode cc to a tabless current collector
        cathode_current_collector = TablessCurrentCollector.from_notched(
            self.my_jellyroll._layup._cathode._current_collector
        )
        self.my_jellyroll._layup._cathode.current_collector = cathode_current_collector
        self.my_jellyroll._layup.cathode = self.my_jellyroll._layup._cathode
        self.my_jellyroll.layup = self.my_jellyroll._layup
        fig2 = self.my_jellyroll.plot_top_down_view()

        # now change the cathode cc to a tab welded current collector
        cathode_current_collector = TabWeldedCurrentCollector.from_tabless(
            self.my_jellyroll._layup._cathode._current_collector
        )
        self.my_jellyroll._layup._cathode.current_collector = cathode_current_collector
        self.my_jellyroll._layup.cathode = self.my_jellyroll._layup._cathode
        self.my_jellyroll.layup = self.my_jellyroll._layup
        fig3 = self.my_jellyroll.plot_top_down_view()

        # now also convert the anode cc to a tab welded current collector
        anode_current_collector = TabWeldedCurrentCollector.from_notched(
            self.my_jellyroll._layup._anode._current_collector
        )
        self.my_jellyroll._layup._anode.current_collector = anode_current_collector
        self.my_jellyroll._layup.anode = self.my_jellyroll._layup._anode
        self.my_jellyroll.layup = self.my_jellyroll._layup
        fig4 = self.my_jellyroll.plot_top_down_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()

    def test_high_res_spiral(self):

        fig1 = self.my_jellyroll.plot_spiral()
        self.my_jellyroll.calculate_high_resolution_roll()
        fig2 = self.my_jellyroll.plot_spiral()

        # fig1.show()
        # fig2.show()

    def test_roll_properties(self):
        """Test that roll_properties returns a properly formatted DataFrame with expected values."""

        # Test that roll_properties is a pandas DataFrame
        self.assertIsInstance(self.my_jellyroll.roll_properties, pd.DataFrame)

        expected_data = {
            "Anode A Side Coating Turns": 50.23,
            "Anode Current Collector Turns": 59.22,
            "Anode B Side Coating Turns": 52.14,
            "Cathode A Side Coating Turns": 59.22,
            "Cathode Current Collector Turns": 59.22,
            "Cathode B Side Coating Turns": 59.22,
            "Bottom Separator Turns": 129.61,
            "Bottom Separator Inner Turns": 67.30,
            "Bottom Separator Outer Turns": 11.68,
            "Top Separator Turns": 71.08,
            "Top Separator Inner Turns": 16.53,
            "Top Separator Outer Turns": 3.92,
        }

        expected_df = pd.DataFrame.from_dict(
            expected_data, orient="index", columns=["Turns"]
        )
        expected_df.index.name = "Component"

        # Get actual DataFrame
        actual_df = self.my_jellyroll.roll_properties

        # Test DataFrame structure
        self.assertEqual(actual_df.columns.tolist(), ["Turns"])

        # Test that all expected components are present
        for component in expected_data.keys():
            self.assertIn(component, actual_df.index, f"Missing component: {component}")

        # Test values to within 0.1 turns. The tolerance was relaxed from
        # ``places=1`` to ``delta=0.1`` because the Phase-3 segmented
        # analytic spiral integrator (which is exact rather than
        # adaptively-stepped RK) produces turn counts ~0.05% different from
        # the legacy RK4 baseline that originally pinned these values.
        for component, expected_value in expected_data.items():
            actual_value = actual_df.loc[component, "Turns"]
            self.assertAlmostEqual(
                actual_value,
                expected_value,
                delta=0.1,
                msg=f"Component {component}: expected {expected_value}, got {actual_value}",
            )

    def test_radius_setter(self):
        """Test that setting the radius updates the diameter correctly."""
        original_radius = self.my_jellyroll.radius

        # Set a new radius
        new_radius = original_radius + 5.0
        self.my_jellyroll.radius = new_radius

        # Check that diameter updated correctly
        self.assertAlmostEqual(self.my_jellyroll.radius, new_radius, 0)
        self.assertAlmostEqual(self.my_jellyroll.diameter, new_radius * 2, 0)
        self.assertAlmostEqual(self.my_jellyroll.cost, 6.6, 1)

    def test_radius_setter_reaches_both_ends_of_radius_range(self):
        """Every radius in ``radius_range`` can be wound: the range is measured
        with the setter's own geometry, so both ends set without a solver error
        and land where the range says."""
        low, high = self.my_jellyroll.radius_range
        for target in (low, high):
            roll = deepcopy(self.my_jellyroll)
            roll.radius = target
            self.assertAlmostEqual(roll.radius, target, 3)

    def test_radius_setter_accepts_a_bound_off_by_float_noise(self):
        """A target on a bound plus float noise (the app clamps to the bound, and
        the cell's delta arithmetic can land a hair outside) takes the bound."""
        low, _ = self.my_jellyroll.radius_range
        roll = deepcopy(self.my_jellyroll)
        roll.radius = low - 1e-9
        self.assertAlmostEqual(roll.radius, low, 6)

    def test_radius_below_range_still_raises(self):
        """Only float noise is absorbed: a radius genuinely below what the shortest
        layup can wind still fails."""
        low, _ = self.my_jellyroll.radius_range
        roll = deepcopy(self.my_jellyroll)
        with self.assertRaises(ValueError):
            roll.radius = low - 0.1

    def test_shortest_layup_is_the_bare_ends_plus_100_mm_coated(self):
        layup = self.my_jellyroll.layup
        # The layup bounds the cathode by the bare (uncoated) foil ends of either
        # electrode, here the anode's 500 mm.
        bare = max(
            electrode.current_collector._calculate_total_length_with_skip_coating()
            for electrode in (layup.cathode, layup.anode)
        ) * M_TO_MM
        self.assertAlmostEqual(layup.length_range[0], bare + 100.0, 6)
        # The hard minimum is the same shortest layup, not a fixed 250 mm.
        self.assertEqual(layup.length_hard_range[0], layup.length_range[0])

    def test_radius_hard_range_is_the_achievable_range(self):
        self.assertEqual(self.my_jellyroll.radius_hard_range, self.my_jellyroll.radius_range)
        low, high = self.my_jellyroll.radius_range
        self.assertEqual(self.my_jellyroll.diameter_hard_range, (low * 2, high * 2))

    def test_radius_range_follows_the_tape_wraps(self):
        """The range is cached until the roll changes: more tape wraps make the
        smallest windable roll bigger, and the range must say so."""
        low_before, _ = self.my_jellyroll.radius_range
        roll = deepcopy(self.my_jellyroll)
        roll.additional_tape_wraps = self.my_jellyroll.additional_tape_wraps + 10
        self.assertGreater(roll.radius_range[0], low_before + 0.1)

    def test_reading_radius_range_leaves_the_roll_unchanged(self):
        """The range is measured on shallow copies of the roll; measuring must not
        write into the roll's own geometry."""
        roll = deepcopy(self.my_jellyroll)
        roll._achievable_radius_range = None
        spirals = {k: np.copy(v) for k, v in roll._component_spirals.items()}
        radius = roll.radius
        roll.radius_range
        self.assertEqual(roll.radius, radius)
        for key, before in spirals.items():
            np.testing.assert_array_equal(roll._component_spirals[key], before)

    def test_a_saved_roll_does_not_carry_its_range_cache(self):
        """A design saved after its range was read must not store the cached
        range: whichever engine loads it recomputes the range itself."""
        roll = deepcopy(self.my_jellyroll)
        expected = roll.radius_range
        self.assertNotIn("_achievable_radius_range", roll._to_dict())
        loaded = WoundJellyRoll.deserialize(roll.serialize())
        self.assertIsNone(getattr(loaded, "_achievable_radius_range", None))
        self.assertEqual(loaded.radius_range, expected)

    def test_a_stale_saved_radius_range_is_ignored(self):
        """Designs saved before 1.0.57 carry the old estimated ``_radius_range``;
        it must never be reported."""
        roll = deepcopy(self.my_jellyroll)
        roll._radius_range = (0.001, 0.002)  # metres, as the old field held
        roll._achievable_radius_range = None
        self.assertGreater(roll.radius_range[0], 5.0)

    def test_to_flat_jelly_roll(self):

        flat_jellyroll = FlatWoundJellyRoll.from_round_jelly_roll(self.my_jellyroll)

        self.assertAlmostEqual(flat_jellyroll.interfacial_area, 24043, 0)
        # Slightly cheaper than the round roll it came from: the 60 mm notches
        # do not fit the 56.6 mm straight section of the pressed racetrack, so
        # they are trimmed to it. A notch has to lie on a flat face.
        self.assertAlmostEqual(flat_jellyroll.cost, 4.52, 2)
        # Flat dimensions include the whole outer layer (1.1.0); the taut spans
        # over steps on the straights (1.2.0) add ~0.07 mm.
        self.assertAlmostEqual(flat_jellyroll.thickness, 19.52, 1)
        self.assertAlmostEqual(flat_jellyroll.width, 76.00, 1)
        for electrode in ("cathode", "anode"):
            collector = getattr(flat_jellyroll.layup, electrode).current_collector
            self.assertLessEqual(
                collector.tab_width, flat_jellyroll.pressed_straight_length + 1e-9
            )

        figure = flat_jellyroll.plot_spiral()
        # figure.show()

    def test_breakdowns(self):
        """Test that mass_breakdown and cost_breakdown return expected values."""

        expected_mass_breakdown = {
            "Anode": {
                "Coating": {"Synthetic Graphite": 158.51, "CMC": 8.81, "super_P": 8.81},
                "Current Collector": 30.79,
                "Electrical Insulation": 1.63,
            },
            "Cathode": {
                "Coating": {"LFP": 303.7, "CMC": 6.39, "super_P": 9.59},
                "Current Collector": 29.68,
                "Electrical Insulation": 1.6,
            },
            "Separators": 87.42,
        }

        expected_cost_breakdown = {
            "Anode": {
                "Coating": {"Synthetic Graphite": 0.63, "CMC": 0.09, "super_P": 0.13},
                "Current Collector": 0.15,
                "Electrical Insulation": 0.19,
            },
            "Cathode": {
                "Coating": {"LFP": 1.82, "CMC": 0.06, "super_P": 0.14},
                "Current Collector": 0.15,
                "Electrical Insulation": 0.18,
            },
            "Separators": 0.17,
        }

        # Helper function to recursively compare nested dictionaries
        def assert_breakdown_values(actual, expected, breakdown_type, places=2):
            for key, value in expected.items():
                self.assertIn(key, actual, f"Missing key '{key}' in {breakdown_type}")
                if isinstance(value, dict):
                    # Recursive call for nested dictionaries
                    assert_breakdown_values(
                        actual[key], value, f"{breakdown_type}['{key}']", places
                    )
                else:
                    # Compare numeric values
                    self.assertAlmostEqual(
                        actual[key],
                        value,
                        places=places,
                        msg=f"{breakdown_type}['{key}']: expected {value}, got {actual[key]}",
                    )

        # Test mass breakdown
        actual_mass_breakdown = self.my_jellyroll.mass_breakdown
        assert_breakdown_values(
            actual_mass_breakdown, expected_mass_breakdown, "mass_breakdown"
        )

        # Test cost breakdown
        actual_cost_breakdown = self.my_jellyroll.cost_breakdown
        assert_breakdown_values(
            actual_cost_breakdown, expected_cost_breakdown, "cost_breakdown"
        )

    def test_radius_setter_after_tap_thickness_change(self):

        old_radius = self.my_jellyroll.radius
        old_tape_thickness = self.my_jellyroll.tape.thickness
        old_layup_length = self.my_jellyroll.layup.length

        new_tape_thickness = 100
        new_radius = old_radius + 5


        self.my_jellyroll.tape.thickness = new_tape_thickness
        self.my_jellyroll.tape.propagate_changes()

        new_layup_length = self.my_jellyroll.layup.length

        self.assertAlmostEqual(self.my_jellyroll.tape.thickness, new_tape_thickness, 2)
        self.assertGreater(self.my_jellyroll.radius, old_radius)
        self.assertEqual(new_layup_length, old_layup_length)

    def test_mandrel_setting(self):

        new_jellyroll = deepcopy(self.my_jellyroll)

        new_jellyroll.mandrel.diameter = 10
        new_jellyroll.mandrel = new_jellyroll.mandrel
        self.assertAlmostEqual(new_jellyroll.radius, 21.26, 1)

        new_jellyroll.mandrel.radius = 10
        new_jellyroll.mandrel = new_jellyroll.mandrel
        self.assertAlmostEqual(new_jellyroll.radius, 22.97, 1)

    def test_current_collector_length_set(self):
        """Test that setting the current collector length updates the jellyroll properties."""
        self.my_jellyroll.layup.cathode.current_collector.length = 2000
        self.my_jellyroll.layup.cathode.current_collector = (
            self.my_jellyroll.layup.cathode.current_collector
        )
        self.my_jellyroll.layup.cathode = self.my_jellyroll.layup.cathode
        self.my_jellyroll.layup = self.my_jellyroll.layup
        self.assertEqual(self.my_jellyroll.layup.cathode.current_collector.length, 2000)

    def test_tape_setter(self):

        original_radius = self.my_jellyroll._radius
        original_cost = self.my_jellyroll._cost
        original_figure = self.my_jellyroll.plot_spiral()

        new_tape_material = TapeMaterial.from_database("Polyester")
        new_tape_material.density = 1.38
        new_tape_material.specific_cost = 10
        self.my_jellyroll.tape.material = new_tape_material
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_cost = self.my_jellyroll._cost
        self.assertTrue(new_cost < original_cost)

        self.my_jellyroll.tape.thickness = 10
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_radius = self.my_jellyroll._radius
        self.assertTrue(new_radius < original_radius)

        new_figure = self.my_jellyroll.plot_spiral()

        # original_figure.show()
        # new_figure.show()

    def test_the_tape_follows_a_wider_anode(self):
        """A wider anode foil widens the tape and keeps it between the tabs."""
        collector = self.my_jellyroll.layup.anode.current_collector
        collector.width = 320
        collector.propagate_changes()
        roll = self.my_jellyroll
        foil = roll.layup.anode.current_collector._y_foil_length
        self.assertAlmostEqual(roll.tape._width, foil, places=9)
        tabs = roll._get_cathode_tab_y_position() + roll._get_anode_tab_y_position()
        self.assertAlmostEqual(roll.tape._datum[1], tabs / 2, places=9)

    def test_additional_wraps_setter(self):
        original_radius = self.my_jellyroll._radius
        original_cost = self.my_jellyroll._cost
        original_figure = self.my_jellyroll.plot_spiral()

        self.my_jellyroll.additional_tape_wraps = 20

        new_radius = self.my_jellyroll._radius
        new_cost = self.my_jellyroll._cost
        new_figure = self.my_jellyroll.plot_spiral()

        self.assertTrue(new_radius > original_radius)
        self.assertTrue(new_cost > original_cost)

        # original_figure.show()
        # new_figure.show()

    def test_set_wraps_to_zero(self):

        original_length = self.my_jellyroll._tape._length
        original_tape_wraps = self.my_jellyroll._additional_tape_wraps
        original_cost = self.my_jellyroll._cost
        original_mass = self.my_jellyroll._mass

        self.my_jellyroll.additional_tape_wraps = 0

        new_length = self.my_jellyroll._tape._length
        new_tape_wraps = self.my_jellyroll._additional_tape_wraps
        new_cost = self.my_jellyroll._cost
        new_mass = self.my_jellyroll._mass

        self.assertEqual(new_tape_wraps, 0)
        self.assertTrue(new_length < original_length)
        self.assertTrue(new_cost < original_cost)
        self.assertTrue(new_mass < original_mass)

    def test_tape_length_setter(self):

        original_length = self.my_jellyroll._tape._length
        original_tape_wraps = self.my_jellyroll._additional_tape_wraps
        original_cost = self.my_jellyroll._cost
        original_mass = self.my_jellyroll._mass

        self.my_jellyroll.tape.length = 2000
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_length = self.my_jellyroll._tape._length
        new_tape_wraps = self.my_jellyroll._additional_tape_wraps
        new_cost = self.my_jellyroll._cost
        new_mass = self.my_jellyroll._mass

        self.assertTrue(new_length > original_length)
        self.assertTrue(new_tape_wraps > original_tape_wraps)
        self.assertTrue(new_cost > original_cost)
        self.assertTrue(new_mass > original_mass)


class TestFlatJellyRoll(unittest.TestCase):

    def setUp(self):
        ########################
        # make a basic cathode
        ########################
        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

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

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        material = AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = AnodeFormulation(
            active_materials={material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        current_collector = NotchedCurrentCollector(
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

        anode = Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=current_collector,
            calender_density=1.15,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = Separator(
            material=separator_material, thickness=25, width=310, length=5000
        )

        bottom_separator = Separator(
            material=separator_material, thickness=25, width=310, length=7000
        )

        layup = Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = FlatMandrel(length=350, width=100, height=5)

        tape_material = TapeMaterial.from_database("Kapton")
        tape_material.density = 1.42
        tape_material.specific_cost = 70

        tape = Tape(material=tape_material, thickness=30)

        self.my_jellyroll = FlatWoundJellyRoll(
            laminate=layup, mandrel=mandrel, tape=tape, additional_tape_wraps=2
        )

    def test_basics(self):
        self.assertTrue(type(self.my_jellyroll), WoundJellyRoll)
        # Turns wound on the turn beneath them, measured on the outer face of the
        # outermost layer (1.1.0); centre lines gave 12.5 x 114.1. Spanning taut
        # over steps on the straights (1.2.0) gave 12.71 -> 12.74.
        self.assertAlmostEqual(self.my_jellyroll.thickness, 12.74, 2)
        self.assertAlmostEqual(self.my_jellyroll.width, 114.05, 2)
        self.assertAlmostEqual(self.my_jellyroll.cost, 4.18, 1)
        # facing coatings paired by side (1.2.1); 23725.2 when paired the wrong way
        self.assertAlmostEqual(self.my_jellyroll.interfacial_area, 23986.1, 0)
        # Measured with the setters' own geometry, so both ends can actually be
        # wound; the old estimate said 2.91-24.37 and 104.48-125.95. The minimum is
        # the shortest layup: the bare foil ends + 100 mm coated.
        self.assertAlmostEqual(self.my_jellyroll.thickness_range[0], 2.81, 1)
        self.assertAlmostEqual(self.my_jellyroll.thickness_range[1], 24.65, 1)
        self.assertAlmostEqual(self.my_jellyroll.width_range[0], 104.27, 1)
        self.assertAlmostEqual(self.my_jellyroll.width_range[1], 125.99, 1)

    def test_thickness_and_width_setters_reach_both_ends_of_their_ranges(self):
        """Every thickness and width in the ranges can be wound: both ends set
        without a solver error. Thickness lands within the setter's usual
        precision (at the shortest layup the full rebuild's rotation search finds
        a racetrack ~0.02 mm thinner than the setter's lightweight geometry).
        Width is only checked for "no error": the width setter's lightweight
        geometry disagrees with the full rebuild by up to ~1.2 mm at many lengths,
        a separate, older inaccuracy."""
        for dimension in ("thickness", "width"):
            low, high = getattr(self.my_jellyroll, f"{dimension}_range")
            for target in (low, high):
                roll = deepcopy(self.my_jellyroll)
                setattr(roll, dimension, target)
                if dimension == "thickness":
                    self.assertAlmostEqual(roll.thickness, target, delta=0.05)

    def test_a_saved_flat_roll_does_not_carry_its_range_cache(self):
        roll = deepcopy(self.my_jellyroll)
        roll.thickness_range
        self.assertNotIn("_achievable_extents_range", roll._to_dict())

    def test_thickness_below_range_still_raises(self):
        low, _ = self.my_jellyroll.thickness_range
        roll = deepcopy(self.my_jellyroll)
        with self.assertRaises(ValueError):
            roll.thickness = low - 0.1

    def test_thickness_aware_cathode_notches_align_at_physical_position(self):
        alignment_position = 50.0
        self.my_jellyroll.cathode_notch_alignment_position = alignment_position

        collector = self.my_jellyroll.layup.cathode.current_collector
        self.assertIsNotNone(collector.tab_center_positions)
        self.assertGreater(collector.n_tabs, 2)
        self.assertEqual(collector.n_tabs % 2, 0)

        spiral = self.my_jellyroll._component_spirals["cathode_current_collector"]
        valid = np.isfinite(spiral[:, X_UNWRAPPED_COL])
        component = spiral[valid]
        unwrapped = component[:, X_UNWRAPPED_COL]
        order = np.argsort(unwrapped)
        component = component[order]
        leading_edge = collector._datum[0] - collector._x_foil_length / 2
        centers_global = (
            leading_edge + np.asarray(collector.tab_center_positions) * MM_TO_M
        )
        marker_x = np.interp(
            centers_global,
            component[:, X_UNWRAPPED_COL],
            component[:, X_COORD_COL],
        )
        marker_z = np.interp(
            centers_global,
            component[:, X_UNWRAPPED_COL],
            component[:, Z_COORD_COL],
        )
        rotation_angle = self.my_jellyroll._last_rotation_angle
        mandrel_axis = np.array(
            [np.cos(rotation_angle), np.sin(rotation_angle)]
        )
        marker_coordinates = np.column_stack((marker_x, marker_z))
        marker_axis_positions = marker_coordinates @ mandrel_axis

        # Every notch lands at one longitudinal position: that is the alignment
        # the feature exists to provide. Asserted on the markers themselves so
        # it needs no datum carried through the display transforms.
        self.assertLess(np.ptp(marker_axis_positions), 1e-9)

        # The mapping from the requested position to that longitudinal position
        # is an exact offset, which pins the physical definition frame-free.
        first_axis_position = float(np.mean(marker_axis_positions))
        shift = 12.5
        self.my_jellyroll.cathode_notch_alignment_position = (
            alignment_position + shift
        )
        shifted_collector = self.my_jellyroll.layup.cathode.current_collector
        shifted_global = (
            shifted_collector._datum[0]
            - shifted_collector._x_foil_length / 2
            + np.asarray(shifted_collector.tab_center_positions) * MM_TO_M
        )
        shifted_markers = np.column_stack(
            (
                np.interp(
                    shifted_global,
                    component[:, X_UNWRAPPED_COL],
                    component[:, X_COORD_COL],
                ),
                np.interp(
                    shifted_global,
                    component[:, X_UNWRAPPED_COL],
                    component[:, Z_COORD_COL],
                ),
            )
        )
        shifted_axis_position = float(
            np.mean(shifted_markers @ mandrel_axis)
        )
        self.assertAlmostEqual(
            shifted_axis_position - first_axis_position, shift * MM_TO_M, places=6
        )
        self.my_jellyroll.cathode_notch_alignment_position = alignment_position

        marker_turns = np.floor(
            np.interp(
                centers_global,
                component[:, X_UNWRAPPED_COL],
                component[:, TURNS_COL],
            )
            + 1e-12
        ).astype(int)
        # The wound geometry is centered on the origin, so a turn's two notches
        # must straddle it: one on the +z branch, one on the -z branch.
        radial_axis = np.array([-np.sin(rotation_angle), np.cos(rotation_angle)])
        marker_radial_positions = marker_coordinates @ radial_axis
        for turn in np.unique(marker_turns):
            turn_positions = marker_radial_positions[marker_turns == turn]
            self.assertEqual(len(turn_positions), 2)
            self.assertTrue(np.any(turn_positions > 0))
            self.assertTrue(np.any(turn_positions < 0))

        # The physical x-coordinate is fixed, while the normalized phase shifts
        # as the racetrack radius and perimeter grow between turns.
        center_angles = np.interp(
            centers_global,
            component[:, X_UNWRAPPED_COL],
            component[:, THETA_COL],
        )
        center_phases = np.mod(center_angles, TWO_PI)
        self.assertGreater(np.ptp(center_phases), 1e-3)

        data = self.my_jellyroll.thickness_aware_notch_data["cathode"]
        edges = np.asarray(collector.tab_positions, dtype=float)
        self.assertEqual(data["alignment_position"], alignment_position)
        np.testing.assert_allclose(data["centers"], edges.mean(axis=1))
        np.testing.assert_allclose(data["gaps"], edges[1:, 0] - edges[:-1, 1])
        self.assertTrue(np.all(np.asarray(data["gaps"]) >= 0))

        figure = self.my_jellyroll.plot_notch_alignment()
        marker_trace = next(
            trace for trace in figure.data if trace.name == "Cathode notch centers"
        )
        self.assertEqual(len(marker_trace.x), collector.n_tabs)
        np.testing.assert_array_equal(
            np.asarray(marker_trace.customdata)[:, 1],
            np.floor(
                np.interp(
                    centers_global,
                    component[:, X_UNWRAPPED_COL],
                    component[:, TURNS_COL],
                )
                + 1e-12
            ),
        )

    def test_top_down_notch_stacks_use_physical_positions_and_transverse_sides(self):
        self.my_jellyroll.layup.electrode_orientation = "transverse"
        cathode_position = 50.0
        anode_position = 65.0
        self.my_jellyroll.cathode_notch_alignment_position = cathode_position
        self.my_jellyroll.anode_notch_alignment_position = anode_position

        figure = self.my_jellyroll.plot_top_down_view()
        cathode_body = next(
            trace
            for trace in figure.data
            if trace.name == "Cathode Current Collector"
        )
        anode_body = next(
            trace
            for trace in figure.data
            if trace.name == "Anode Current Collector"
        )
        self.assertNotIn(
            "Cathode notch stack", {trace.name for trace in figure.data}
        )
        self.assertNotIn("Anode notch stack", {trace.name for trace in figure.data})

        def tab_extension(trace, collector):
            x = np.asarray(trace.x)
            y = np.asarray(trace.y)
            foil_y_min = (
                collector._datum[1] - collector._y_foil_length / 2
            ) * M_TO_MM
            foil_y_max = (
                collector._datum[1] + collector._y_foil_length / 2
            ) * M_TO_MM
            outside = (y < foil_y_min - 1e-9) | (y > foil_y_max + 1e-9)
            return x[outside], y[outside], foil_y_min, foil_y_max

        cathode_tab_x, cathode_tab_y, _, cathode_foil_y_max = tab_extension(
            cathode_body, self.my_jellyroll.layup.cathode.current_collector
        )
        anode_tab_x, anode_tab_y, anode_foil_y_min, _ = tab_extension(
            anode_body, self.my_jellyroll.layup.anode.current_collector
        )

        # The schematic is axis-aligned with the collector body centered on
        # x = 0, so the stack sits at the notch's signed distance along the
        # mandrel axis from that center. Increasing edge distance must read
        # left-to-right regardless of the cross-section's display rotation.
        mandrel_axis_center = (
            self.my_jellyroll._pressed_mandrel_center_x / MM_TO_M
        )
        common_offset = -self.my_jellyroll._pressed_straight_length / 2 / MM_TO_M
        cathode_stack_center = (min(cathode_tab_x) + max(cathode_tab_x)) / 2
        anode_stack_center = (min(anode_tab_x) + max(anode_tab_x)) / 2
        self.assertAlmostEqual(
            cathode_stack_center,
            mandrel_axis_center + common_offset + cathode_position,
        )
        self.assertAlmostEqual(
            anode_stack_center,
            mandrel_axis_center + common_offset + anode_position,
        )
        self.assertAlmostEqual(
            anode_stack_center - cathode_stack_center,
            anode_position - cathode_position,
        )
        self.assertTrue(np.all(cathode_tab_y > cathode_foil_y_max))
        self.assertTrue(np.all(anode_tab_y < anode_foil_y_min))

    def test_top_down_notch_stacks_share_side_when_longitudinal(self):
        layup = self.my_jellyroll.layup
        layup.electrode_orientation = "longitudinal"
        self.my_jellyroll.layup = layup
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        self.my_jellyroll.anode_notch_alignment_position = 65.0

        figure = self.my_jellyroll.plot_top_down_view()
        cathode_body = next(
            trace
            for trace in figure.data
            if trace.name == "Cathode Current Collector"
        )
        anode_body = next(
            trace
            for trace in figure.data
            if trace.name == "Anode Current Collector"
        )

        for trace, collector in (
            (cathode_body, self.my_jellyroll.layup.cathode.current_collector),
            (anode_body, self.my_jellyroll.layup.anode.current_collector),
        ):
            y = np.asarray(trace.y)
            foil_y_max = (
                collector._datum[1] + collector._y_foil_length / 2
            ) * M_TO_MM
            self.assertTrue(np.any(y > foil_y_max))
            self.assertFalse(
                np.any(
                    y
                    < (collector._datum[1] - collector._y_foil_length / 2)
                    * M_TO_MM
                    - 1e-9
                )
            )

    def test_disabling_alignment_restores_scalar_spacing(self):
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        self.my_jellyroll.cathode_notch_alignment_position = None

        collector = self.my_jellyroll.layup.cathode.current_collector
        self.assertIsNone(collector.tab_center_positions)
        centers = np.asarray(collector.tab_positions, dtype=float).mean(axis=1)
        # The legacy pattern may clip its final tab at the foil boundary.
        for spacing in np.diff(centers)[:-1]:
            self.assertAlmostEqual(spacing, collector.tab_spacing)

    def test_disabling_alignment_restores_explicit_pattern(self):
        collector = self.my_jellyroll.layup.cathode.current_collector
        original_centers = [100.0, 300.0]
        collector.tab_center_positions = original_centers

        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        self.assertNotEqual(collector.tab_center_positions, original_centers)

        self.my_jellyroll.cathode_notch_alignment_position = None
        self.assertEqual(collector.tab_center_positions, original_centers)

    def test_recalculation_does_not_replace_explicit_pattern_snapshot(self):
        collector = self.my_jellyroll.layup.cathode.current_collector
        original_centers = [100.0, 300.0]
        collector.tab_center_positions = original_centers
        self.my_jellyroll.cathode_notch_alignment_position = 50.0

        self.my_jellyroll._calculate_all_properties()
        self.my_jellyroll._calculate_all_properties()
        self.my_jellyroll.cathode_notch_alignment_position = None

        self.assertEqual(collector.tab_center_positions, original_centers)

    def test_failed_alignment_recalculation_restores_all_pattern_state(self):
        collector = self.my_jellyroll.layup.cathode.current_collector
        original_centers = [100.0, 300.0]
        collector.tab_center_positions = original_centers
        original_positions = collector.tab_positions
        original_spiral = self.my_jellyroll.spiral.copy(deep=True)
        # Placing the wound roll for display runs after the notch centres are
        # applied; failing there exercises the restore path.
        translate = self.my_jellyroll._translate_spirals_xz
        calls = 0

        def fail_after_notches_are_applied(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("forced assembly recalculation failure")
            return translate(*args, **kwargs)

        with patch.object(
            self.my_jellyroll,
            "_translate_spirals_xz",
            side_effect=fail_after_notches_are_applied,
        ):
            with self.assertRaisesRegex(RuntimeError, "forced assembly"):
                self.my_jellyroll.cathode_notch_alignment_position = 50.0

        self.assertIsNone(self.my_jellyroll.cathode_notch_alignment_position)
        self.assertEqual(collector.tab_center_positions, original_centers)
        self.assertEqual(collector.tab_positions, original_positions)
        pd.testing.assert_frame_equal(self.my_jellyroll.spiral, original_spiral)

    def test_collector_pattern_writes_are_stored_but_superseded_while_aligned(self):
        """A pattern write while aligned is kept and applies once alignment ends.

        A stateless caller replays a stored edit log and cannot reorder it, so a
        spacing edit arriving after an alignment edit must not raise. The
        generated pattern still wins until alignment is disabled.
        """
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        collector = self.my_jellyroll.layup.cathode.current_collector
        aligned_positions = collector.tab_positions

        collector.tab_spacing = 200.0

        self.assertEqual(self.my_jellyroll.cathode_notch_alignment_position, 50.0)
        self.assertEqual(collector.tab_spacing, 200.0)
        self.assertEqual(collector.tab_positions, aligned_positions)

        # Explicit centers are likewise retained behind the generated pattern.
        collector.tab_center_positions = [100.0, 300.0]
        self.assertEqual(collector.tab_positions, aligned_positions)
        self.assertEqual(
            collector.requested_tab_center_positions, [100.0, 300.0]
        )

        self.my_jellyroll.cathode_notch_alignment_position = None

        collector = self.my_jellyroll.layup.cathode.current_collector
        self.assertEqual(collector.tab_center_positions, [100.0, 300.0])

    def test_replacing_an_aligned_collector_re_applies_the_alignment(self):
        """Swapping in another notched collector keeps the alignment working."""
        original_layup = self.my_jellyroll.layup
        replacement_collector = deepcopy(original_layup.cathode.current_collector)
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        aligned_positions = original_layup.cathode.current_collector.tab_positions

        original_layup.cathode.current_collector = replacement_collector
        self.my_jellyroll.layup = original_layup

        self.assertIs(
            self.my_jellyroll.layup.cathode.current_collector, replacement_collector
        )
        self.assertEqual(self.my_jellyroll.cathode_notch_alignment_position, 50.0)
        self.assertEqual(replacement_collector.tab_positions, aligned_positions)

    def test_swapping_to_a_tabless_collector_clears_the_alignment(self):
        """A collector that cannot carry notches heals rather than raising.

        The app converts component types before replaying field edits, so a
        stateless caller has no way to clear the position first.
        """
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        layup = self.my_jellyroll.layup
        tabless = TablessCurrentCollector.from_notched(
            layup.cathode.current_collector
        )

        layup.cathode.current_collector = tabless
        with self.assertWarnsRegex(UserWarning, "Cleared cathode_notch"):
            self.my_jellyroll.layup = layup

        self.assertIsNone(self.my_jellyroll.cathode_notch_alignment_position)
        self.assertNotIn("cathode", self.my_jellyroll.thickness_aware_notch_data)

    def test_setting_a_position_on_a_tabless_collector_is_rejected(self):
        """An explicit request for an impossible alignment still fails loudly."""
        layup = self.my_jellyroll.layup
        layup.cathode.current_collector = TablessCurrentCollector.from_notched(
            layup.cathode.current_collector
        )
        self.my_jellyroll.layup = layup

        with self.assertRaisesRegex(TypeError, "requires a NotchedCurrentCollector"):
            self.my_jellyroll.cathode_notch_alignment_position = 50.0

        self.assertIsNone(self.my_jellyroll.cathode_notch_alignment_position)

    def test_can_align_notches_reports_collector_capability(self):
        """The public question a caller asks before offering alignment.

        Distinct from whether a position is currently set: a notched collector
        can be aligned whether or not it already is.
        """
        for electrode_name in ("cathode", "anode"):
            with self.subTest(electrode=electrode_name):
                self.assertTrue(self.my_jellyroll.can_align_notches(electrode_name))
                self.assertIsNone(
                    getattr(
                        self.my_jellyroll,
                        f"{electrode_name}_notch_alignment_position",
                    )
                )

        layup = self.my_jellyroll.layup
        layup.cathode.current_collector = TablessCurrentCollector.from_notched(
            layup.cathode.current_collector
        )
        self.my_jellyroll.layup = layup

        self.assertFalse(self.my_jellyroll.can_align_notches("cathode"))
        self.assertTrue(self.my_jellyroll.can_align_notches("anode"))

        with self.assertRaisesRegex(ValueError, "cathode"):
            self.my_jellyroll.can_align_notches("separator")

    def test_default_notch_alignment_position_is_mid_straight(self):
        """The one position valid whenever the tab fits, and the setter takes it."""
        for electrode_name in ("cathode", "anode"):
            with self.subTest(electrode=electrode_name):
                default = self.my_jellyroll.default_notch_alignment_position(
                    electrode_name
                )
                lower, upper = getattr(
                    self.my_jellyroll,
                    f"{electrode_name}_notch_alignment_position_range",
                )
                self.assertAlmostEqual(default, (lower + upper) / 2)
                self.assertAlmostEqual(
                    default, self.my_jellyroll.pressed_straight_length / 2
                )

                setattr(
                    self.my_jellyroll,
                    f"{electrode_name}_notch_alignment_position",
                    default,
                )
                self.assertIn(
                    electrode_name, self.my_jellyroll.thickness_aware_notch_data
                )

    def test_default_notch_alignment_position_rejects_an_unalignable_electrode(self):
        layup = self.my_jellyroll.layup
        layup.anode.current_collector = TablessCurrentCollector.from_notched(
            layup.anode.current_collector
        )
        self.my_jellyroll.layup = layup

        with self.assertRaisesRegex(TypeError, "cannot carry aligned notches"):
            self.my_jellyroll.default_notch_alignment_position("anode")

    def test_tab_width_is_capped_by_the_racetrack_straight_section(self):
        """A notch has to lie on a flat face, so it cannot outgrow it."""
        straight = self.my_jellyroll.pressed_straight_length
        for electrode_name in ("cathode", "anode"):
            with self.subTest(electrode=electrode_name):
                collector = getattr(
                    self.my_jellyroll.layup, electrode_name
                ).current_collector
                self.assertAlmostEqual(collector.tab_width_range[1], straight)
                # The racetrack limit is not negotiable, so there is no softer
                # version of it.
                self.assertEqual(
                    collector.tab_width_hard_range, collector.tab_width_range
                )

    def test_oversized_tab_is_trimmed_to_the_racetrack(self):
        """Regression: a tab wider than the straight section used to be accepted.

        Unaligned it was silently wrong -- notches wider than the flat face
        they sit on -- and aligning it afterwards raised instead.
        """
        straight = self.my_jellyroll.pressed_straight_length
        collector = self.my_jellyroll.layup.cathode.current_collector

        collector.tab_width = straight * 1.5
        collector.propagate_changes()

        collector = self.my_jellyroll.layup.cathode.current_collector
        self.assertAlmostEqual(collector.tab_width, straight)

        # And the alignment that used to be impossible now works.
        self.my_jellyroll.cathode_notch_alignment_position = straight / 2
        self.assertIn("cathode", self.my_jellyroll.thickness_aware_notch_data)

    def test_widening_an_aligned_tab_keeps_the_alignment(self):
        """Clamping must not knock out an alignment that was already set."""
        straight = self.my_jellyroll.pressed_straight_length
        self.my_jellyroll.cathode_notch_alignment_position = straight / 2

        collector = self.my_jellyroll.layup.cathode.current_collector
        collector.tab_width = straight * 2
        collector.propagate_changes()

        self.assertAlmostEqual(
            self.my_jellyroll.layup.cathode.current_collector.tab_width, straight
        )
        self.assertAlmostEqual(
            self.my_jellyroll.cathode_notch_alignment_position, straight / 2
        )

    def test_collector_outside_a_flat_roll_keeps_the_generic_tab_width_range(self):
        """No racetrack to bound it: a standalone collector is unaffected."""
        from steer_opencell_design.Components.CurrentCollectors.Notched import (
            TAB_WIDTH_MAX,
        )

        loose = deepcopy(self.my_jellyroll.layup.cathode.current_collector)
        loose._set_parent(None)

        self.assertAlmostEqual(loose.tab_width_range[1], TAB_WIDTH_MAX * 1000)

    def test_notch_alignment_position_ranges_follow_the_range_convention(self):
        """``<field>_range`` tuples, discoverable generically like thickness_range."""
        for electrode_name in ("cathode", "anode"):
            with self.subTest(electrode=electrode_name):
                collector = getattr(
                    self.my_jellyroll.layup, electrode_name
                ).current_collector
                bounds = getattr(
                    self.my_jellyroll,
                    f"{electrode_name}_notch_alignment_position_range",
                )
                self.assertIsInstance(bounds, tuple)
                self.assertEqual(len(bounds), 2)
                self.assertAlmostEqual(bounds[0], collector.tab_width / 2)
                self.assertAlmostEqual(
                    bounds[1],
                    self.my_jellyroll.pressed_straight_length
                    - collector.tab_width / 2,
                )

                # The bounds must actually bracket what the setter accepts.
                setattr(
                    self.my_jellyroll,
                    f"{electrode_name}_notch_alignment_position",
                    bounds[0],
                )
                with self.assertRaises(ValueError):
                    setattr(
                        self.my_jellyroll,
                        f"{electrode_name}_notch_alignment_position",
                        bounds[0] - 1.0,
                    )

    def test_alignment_configuration_serializes_for_both_electrodes(self):
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        self.my_jellyroll.anode_notch_alignment_position = 65.0

        restored = FlatWoundJellyRoll.deserialize(self.my_jellyroll.serialize())

        self.assertEqual(restored.cathode_notch_alignment_position, 50.0)
        self.assertEqual(restored.anode_notch_alignment_position, 65.0)
        self.assertGreater(restored.layup.cathode.current_collector.n_tabs, 2)
        self.assertGreater(restored.layup.anode.current_collector.n_tabs, 2)
        self.assertIn("cathode", restored.thickness_aware_notch_data)
        self.assertIn("anode", restored.thickness_aware_notch_data)

    def test_serialized_alignment_restores_original_explicit_pattern(self):
        collector = self.my_jellyroll.layup.cathode.current_collector
        original_centers = [100.0, 300.0]
        collector.tab_center_positions = original_centers
        self.my_jellyroll.cathode_notch_alignment_position = 50.0

        restored = FlatWoundJellyRoll.deserialize(self.my_jellyroll.serialize())
        restored_collector = restored.layup.cathode.current_collector
        self.assertNotEqual(restored_collector.tab_center_positions, original_centers)

        restored.cathode_notch_alignment_position = None
        self.assertEqual(restored_collector.tab_center_positions, original_centers)

    def test_shrinking_an_aligned_roll_regenerates_the_pattern(self):
        """Generated centers are a cache, so a smaller roll re-solves them.

        Regression: previously any shrink raised
        ``ValueError: Each tab center must keep the full tab within the foil
        length`` from stale centers, and left the collector and layup lengths
        disagreeing. Cells drive resizing through ``assembly.thickness``.
        """
        self.my_jellyroll.cathode_notch_alignment_position = 50.0
        self.my_jellyroll.anode_notch_alignment_position = 65.0

        def assert_consistent():
            for electrode_name in ("cathode", "anode"):
                collector = getattr(
                    self.my_jellyroll.layup, electrode_name
                ).current_collector
                self.assertAlmostEqual(
                    collector.x_foil_length, self.my_jellyroll.layup.length, places=6
                )
                self.assertGreater(collector.n_tabs, 2)
                self.assertEqual(collector.n_tabs % 2, 0)

        # Brent converges on layup length, so the achieved dimension lands
        # within its tolerance rather than exactly on target.
        self.my_jellyroll.thickness = 11.0
        self.assertAlmostEqual(self.my_jellyroll.thickness, 11.0, delta=0.5)
        assert_consistent()

        self.my_jellyroll.width = 110.0
        self.assertAlmostEqual(self.my_jellyroll.width, 110.0, delta=0.5)
        assert_consistent()

        self.my_jellyroll.layup.length = 4000
        self.my_jellyroll.layup = self.my_jellyroll.layup
        assert_consistent()

    def test_alignment_updates_electrode_and_assembly_mass(self):
        """Alignment changes the notch count, so mass and cost must follow."""
        collector = self.my_jellyroll.layup.cathode.current_collector
        before = (
            collector.mass,
            self.my_jellyroll.layup.cathode.mass,
            self.my_jellyroll.mass,
            self.my_jellyroll.cost,
        )

        self.my_jellyroll.cathode_notch_alignment_position = 50.0

        collector = self.my_jellyroll.layup.cathode.current_collector
        after = (
            collector.mass,
            self.my_jellyroll.layup.cathode.mass,
            self.my_jellyroll.mass,
            self.my_jellyroll.cost,
        )
        for index, (old, new) in enumerate(zip(before, after)):
            with self.subTest(quantity=index):
                self.assertNotAlmostEqual(old, new, places=6)

        # The electrode's increase (collector foil plus the coating that the
        # changed notch pattern exposes) must show up one-for-one in the roll.
        self.assertGreater(after[1] - before[1], after[0] - before[0])
        self.assertAlmostEqual(after[2] - before[2], after[1] - before[1], places=9)

        # And it must survive a recalculation and a serialization round trip.
        self.my_jellyroll._calculate_all_properties()
        self.assertAlmostEqual(self.my_jellyroll.mass, after[2], places=9)
        restored = FlatWoundJellyRoll.deserialize(self.my_jellyroll.serialize())
        self.assertAlmostEqual(restored.mass, after[2], places=9)

    def test_alignment_requires_a_turn_wide_enough_for_the_tab(self):
        """A pattern with no complete turn must fail loudly, not silently."""
        with patch.object(
            SpiralCalculator,
            "aligned_positions_at_x",
            return_value=np.empty(0),
        ):
            with self.assertRaisesRegex(ValueError, "no complete turn"):
                self.my_jellyroll.cathode_notch_alignment_position = 50.0

    def test_alignment_rollback_failure_reports_the_original_cause(self):
        """A failing rollback must not hide why the requested change failed."""
        calculate = self.my_jellyroll._calculate_all_properties
        calls = 0

        def fail_twice(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("original alignment failure")
            if calls == 2:
                raise RuntimeError("rollback failure")
            return calculate(*args, **kwargs)

        with patch.object(
            self.my_jellyroll,
            "_calculate_all_properties",
            side_effect=fail_twice,
        ):
            with self.assertRaises(RuntimeError) as caught:
                self.my_jellyroll.cathode_notch_alignment_position = 50.0

        self.assertIn("Failed to restore", str(caught.exception))
        self.assertIsInstance(caught.exception.__cause__, RuntimeError)
        self.assertIn("rollback failure", str(caught.exception.__cause__))

    def test_longitudinal_top_down_body_trims_the_tab_edge_for_both_electrodes(self):
        """Which y-edge carries the integral tab follows the collector geometry.

        A LONGITUDINAL layup leaves both electrodes unflipped, so both tabs sit
        on the +y edge. The schematic must trim the crumpled tab from that edge
        rather than assuming cathode-up / anode-down.
        """
        self.my_jellyroll.layup.electrode_orientation = "longitudinal"
        self.my_jellyroll.layup = self.my_jellyroll.layup

        for electrode_name in ("cathode", "anode"):
            with self.subTest(electrode=electrode_name):
                collector = getattr(
                    self.my_jellyroll.layup, electrode_name
                ).current_collector
                self.assertTrue(
                    self.my_jellyroll._collector_tab_extends_positive_y(collector)
                )

                foil_y = collector._foil_coordinates[:, 1]
                foil_y = foil_y[np.isfinite(foil_y)]
                crumpled_height = (
                    collector._tab_height
                    * self.my_jellyroll._collector_tab_crumple_factor
                )
                rectangle_y = self.my_jellyroll._component_top_down_coordinates[
                    f"{electrode_name}_current_collector"
                ][:, 1]

                # The crumple must come off the tab edge (+y here) and leave the
                # opposite foil edge intact for both electrodes.
                self.assertAlmostEqual(
                    float(np.max(rectangle_y)),
                    float(np.max(foil_y)) - crumpled_height,
                    places=9,
                )
                self.assertAlmostEqual(
                    float(np.min(rectangle_y)), float(np.min(foil_y)), places=9
                )

    def test_roll_rebuilt_without_alignment_attributes_still_recalculates(self):
        """A payload written before notch alignment existed must still rebuild.

        Regression: ``SerializerMixin._from_dict`` uses ``cls.__new__`` and never
        runs ``__init__``, so every cell stored before this feature shipped lacks
        the ``_*_notch_alignment_position`` attributes. Reading them directly
        raised ``AttributeError`` on the first recalculation, which callers that
        propagate best-effort swallow -- leaving a silently stale roll.
        """
        legacy = deepcopy(self.my_jellyroll)
        for name in (
            "_cathode_notch_alignment_position",
            "_anode_notch_alignment_position",
        ):
            delattr(legacy, name)

        self.assertIsNone(legacy.cathode_notch_alignment_position)
        self.assertIsNone(legacy.anode_notch_alignment_position)
        self.assertEqual(legacy.thickness_aware_notch_data, {})

        original_straight = legacy.pressed_straight_length
        legacy.mandrel.height = legacy.mandrel.height * 1.5
        legacy.mandrel.propagate_changes()

        # The whole pipeline ran: the pressed racetrack *and* everything after it.
        self.assertNotAlmostEqual(
            legacy.pressed_straight_length, original_straight, places=6
        )
        self.assertGreater(len(legacy._component_top_down_coordinates), 0)

        # And alignment still works once configured on the rebuilt object.
        legacy.cathode_notch_alignment_position = 50.0
        self.assertIn("cathode", legacy.thickness_aware_notch_data)

    def test_alignment_position_keeps_complete_tab_on_straight_section(self):
        original_position = self.my_jellyroll.cathode_notch_alignment_position
        original_centers = list(
            self.my_jellyroll.layup.cathode.current_collector.tab_positions
        )
        with self.assertRaisesRegex(ValueError, "straight racetrack section"):
            self.my_jellyroll.cathode_notch_alignment_position = 0.0

        self.assertEqual(
            self.my_jellyroll.cathode_notch_alignment_position, original_position
        )
        self.assertEqual(
            self.my_jellyroll.layup.cathode.current_collector.tab_positions,
            original_centers,
        )

        collector = self.my_jellyroll.layup.cathode.current_collector
        minimum_position = collector._tab_width / 2 / MM_TO_M
        self.my_jellyroll.cathode_notch_alignment_position = minimum_position
        self.assertAlmostEqual(
            self.my_jellyroll.cathode_notch_alignment_position, minimum_position
        )
        minimum_target = self.my_jellyroll._notch_alignment_target_x(
            minimum_position * MM_TO_M,
            collector,
            "cathode_notch_alignment_position",
        )
        self.assertAlmostEqual(
            minimum_target - collector._tab_width / 2,
            self.my_jellyroll._pressed_mandrel_center_x
            - self.my_jellyroll._pressed_straight_length / 2,
        )

        maximum_position = (
            self.my_jellyroll._pressed_straight_length - collector._tab_width / 2
        ) / MM_TO_M
        self.my_jellyroll.cathode_notch_alignment_position = maximum_position
        self.assertAlmostEqual(
            self.my_jellyroll.cathode_notch_alignment_position, maximum_position
        )

    def test_alignment_target_ignores_outer_turn_radius_and_rotation(self):
        collector = self.my_jellyroll.layup.cathode.current_collector
        position = 50.0 * MM_TO_M
        target_before = self.my_jellyroll._notch_alignment_target_x(
            position, collector, "cathode_notch_alignment_position"
        )

        # Model a new asymmetric outer point extending farther to the left.
        non_tape_spirals = {
            name: spiral
            for name, spiral in self.my_jellyroll._component_spirals.items()
            if name != "tape"
        }
        component_name = min(
            non_tape_spirals,
            key=lambda name: np.nanmin(non_tape_spirals[name][:, X_COORD_COL]),
        )
        row_index = int(
            np.nanargmin(non_tape_spirals[component_name][:, X_COORD_COL])
        )
        self.my_jellyroll._component_spirals[component_name][
            row_index, X_COORD_COL
        ] -= 1.0 * MM_TO_M
        self.my_jellyroll._last_rotation_angle = np.pi / 3

        target_after = self.my_jellyroll._notch_alignment_target_x(
            position, collector, "cathode_notch_alignment_position"
        )
        self.assertAlmostEqual(target_after, target_before)

    def test_dimension_setters_tolerate_a_user_explicit_pattern(self):
        """Probing shorter layup lengths must not trip pattern validation.

        The dimension setters copy the layup and shrink it through Brent's
        method. Centers that no longer fit are deactivated on the copy rather
        than raising, so no bespoke pattern-stripping copy helper is needed.
        """
        anode_collector = self.my_jellyroll.layup.anode.current_collector
        anode_collector.tab_center_positions = [100.0, 300.0, 700.0, 1200.0]
        original_layup_length = self.my_jellyroll.layup.length

        self.my_jellyroll.thickness = 12.0

        self.assertAlmostEqual(self.my_jellyroll.thickness, 12.0, places=1)
        self.assertNotAlmostEqual(
            self.my_jellyroll.layup.length, original_layup_length, places=3
        )
        np.testing.assert_allclose(
            self.my_jellyroll.layup.anode.current_collector
            .requested_tab_center_positions,
            [100.0, 300.0, 700.0, 1200.0],
        )

    def test_serialization(self):
        serialized = self.my_jellyroll.serialize()
        deserialized = FlatWoundJellyRoll.deserialize(serialized)
        self.assertEqual(self.my_jellyroll, deserialized)

    def test_plots(self):

        self.assertIsInstance(self.my_jellyroll, FlatWoundJellyRoll)
        self.assertTrue(type(self.my_jellyroll.spiral) == pd.DataFrame)

        fig1 = self.my_jellyroll.plot_spiral()
        fig3 = self.my_jellyroll.plot_spiral(layered=False)
        fig4 = self.my_jellyroll.plot_capacity_curve()
        fig5 = self.my_jellyroll.plot_mass_breakdown()
        fig6 = self.my_jellyroll.plot_cost_breakdown()
        fig7 = self.my_jellyroll.plot_top_down_view()
        fig8 = self.my_jellyroll.plot_side_view()

        # fig1.show()
        # fig3.show()
        # fig4.show()
        # fig5.show()
        # fig6.show()
        # fig7.show()
        # fig8.show()

    def test_datum_set(self):

        original_datum = self.my_jellyroll.datum

        new_datum = (50.0, 60.0, 70.0)

        self.my_jellyroll.datum = new_datum

        self.assertEqual(self.my_jellyroll.datum, new_datum)

        fig1 = self.my_jellyroll.plot_spiral()
        fig2 = self.my_jellyroll.plot_top_down_view()
        fig3 = self.my_jellyroll.plot_side_view()

        # fig1.show()
        # fig2.show()
        # fig3.show()

    def test_high_res_spiral(self):

        fig1 = self.my_jellyroll.plot_spiral()
        self.my_jellyroll.calculate_high_resolution_roll()
        fig2 = self.my_jellyroll.plot_spiral()

        # fig1.show()
        # fig2.show()

    def test_roll_properties(self):
        """Test that roll_properties returns a properly formatted DataFrame with expected values."""

        # Test that roll_properties is a pandas DataFrame
        self.assertIsInstance(self.my_jellyroll.roll_properties, pd.DataFrame)

        expected_data = {
            "Anode A Side Coating Turns": 17.71,
            "Anode Current Collector Turns": 20.04,
            "Anode B Side Coating Turns": 18.40,
            "Cathode A Side Coating Turns": 20.04,
            "Cathode Current Collector Turns": 20.04,
            "Cathode B Side Coating Turns": 20.04,
            "Bottom Separator Turns": 31.42,
            "Bottom Separator Inner Turns": 7.25,
            "Bottom Separator Outer Turns": 6.13,
            "Top Separator Turns": 22.41,
            "Top Separator Inner Turns": 2.33,
            "Top Separator Outer Turns": 2.04,
        }

        expected_df = pd.DataFrame.from_dict(
            expected_data, orient="index", columns=["Turns"]
        )
        expected_df.index.name = "Component"

        # Get actual DataFrame
        actual_df = self.my_jellyroll.roll_properties

        # Test DataFrame structure
        self.assertEqual(actual_df.columns.tolist(), ["Turns"])

        # Test that all expected components are present
        for component in expected_data.keys():
            self.assertIn(component, actual_df.index, f"Missing component: {component}")

        # Test values (rounded to 2 decimal places)
        for component, expected_value in expected_data.items():
            actual_value = actual_df.loc[component, "Turns"]
            self.assertAlmostEqual(
                actual_value,
                expected_value,
                places=1,
                msg=f"Component {component}: expected {expected_value}, got {actual_value}",
            )

    def test_thickness_setter(self):
        """Test that setting the thickness updates the width correctly."""
        original_thickness = self.my_jellyroll.thickness

        # Set a new thickness
        new_thickness = original_thickness + 5.0
        self.my_jellyroll.thickness = new_thickness

        # Check that width updated correctly
        self.assertAlmostEqual(self.my_jellyroll.thickness, new_thickness, 1)

    def test_width_setter(self):
        """Test that setting the width updates the thickness correctly."""
        original_width = self.my_jellyroll.width

        # Set a new width
        new_width = original_width + 2
        self.my_jellyroll.width = new_width

        # Check that thickness updated correctly
        self.assertAlmostEqual(self.my_jellyroll.width, new_width, 0)

    def test_to_wound_jelly_roll(self):
        """Test converting a FlatWoundJellyRoll to a WoundJellyRoll."""

        wound_jellyroll = WoundJellyRoll.from_flat_jelly_roll(self.my_jellyroll)

        self.assertIsInstance(wound_jellyroll, WoundJellyRoll)
        self.assertAlmostEqual(wound_jellyroll.interfacial_area, 24160, 0)
        self.assertAlmostEqual(wound_jellyroll.cost, 3.97, 1)
        self.assertAlmostEqual(wound_jellyroll.radius, 20.58, 2)
        self.assertAlmostEqual(wound_jellyroll.diameter, 41.16, 2)

        figure = wound_jellyroll.plot_spiral()
        # figure.show()

    def test_tape_setter(self):
        """Test that changing the tape material updates cost and geometry correctly."""
        original_thickness = self.my_jellyroll._thickness
        original_cost = self.my_jellyroll._cost
        original_figure = self.my_jellyroll.plot_spiral()

        # Change tape material to a cheaper option
        new_tape_material = TapeMaterial.from_database("Polyester")
        new_tape_material.density = 1.38
        new_tape_material.specific_cost = 10
        self.my_jellyroll.tape.material = new_tape_material
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_cost = self.my_jellyroll._cost
        self.assertTrue(new_cost < original_cost)

        # Change tape thickness to a smaller value
        self.my_jellyroll.tape.thickness = 10
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_thickness = self.my_jellyroll._thickness
        self.assertTrue(new_thickness < original_thickness)

        new_figure = self.my_jellyroll.plot_spiral()

        # original_figure.show()
        # new_figure.show()

    def test_additional_wraps_setter(self):
        """Test that changing additional tape wraps updates geometry and cost correctly."""
        original_thickness = self.my_jellyroll._thickness
        original_cost = self.my_jellyroll._cost
        original_tape_length = self.my_jellyroll._tape._length
        original_figure = self.my_jellyroll.plot_spiral()

        # Increase additional tape wraps
        self.my_jellyroll.additional_tape_wraps = 20

        new_thickness = self.my_jellyroll._thickness
        new_cost = self.my_jellyroll._cost
        new_tape_length = self.my_jellyroll._tape._length
        new_figure = self.my_jellyroll.plot_spiral()

        self.assertTrue(new_thickness > original_thickness)
        self.assertTrue(new_cost > original_cost)
        self.assertTrue(new_tape_length > original_tape_length)

        # original_figure.show()
        # new_figure.show()

    def test_set_wraps_to_zero(self):

        original_length = self.my_jellyroll._tape._length
        original_tape_wraps = self.my_jellyroll._additional_tape_wraps
        original_cost = self.my_jellyroll._cost
        original_mass = self.my_jellyroll._mass

        self.my_jellyroll.additional_tape_wraps = 0

        new_length = self.my_jellyroll._tape._length
        new_tape_wraps = self.my_jellyroll._additional_tape_wraps
        new_cost = self.my_jellyroll._cost
        new_mass = self.my_jellyroll._mass

        self.assertEqual(new_tape_wraps, 0)
        self.assertTrue(new_length < original_length)
        self.assertTrue(new_cost < original_cost)
        self.assertTrue(new_mass < original_mass)

    def test_tape_length_setter(self):

        original_length = self.my_jellyroll._tape._length
        original_tape_wraps = self.my_jellyroll._additional_tape_wraps
        original_cost = self.my_jellyroll._cost
        original_mass = self.my_jellyroll._mass

        self.my_jellyroll.tape.length = 2000
        self.my_jellyroll.tape = self.my_jellyroll.tape

        new_length = self.my_jellyroll._tape._length
        new_tape_wraps = self.my_jellyroll._additional_tape_wraps
        new_cost = self.my_jellyroll._cost
        new_mass = self.my_jellyroll._mass

        self.assertTrue(new_length > original_length)
        self.assertTrue(new_tape_wraps > original_tape_wraps)
        self.assertTrue(new_cost > original_cost)
        self.assertTrue(new_mass > original_mass)

    def test_serialization_preserves_propagation_capability(self):
        """Test that propagate_changes() works correctly after serialization/deserialization.

        Tests that:
        1. Modifying a property low in the hierarchy (current_collector.length)
        2. Calling propagate_changes() on that child object
        3. Updates a property at a higher level (jellyroll.thickness)

        This should work both before and after serialization.
        """
        # Get original properties
        original_thickness = self.my_jellyroll.thickness
        original_length = self.my_jellyroll.layup.length

        # Modify low in hierarchy (current collector length)
        self.my_jellyroll.layup.length = original_length + 1000

        # Call propagate_changes() to bubble up the change
        self.my_jellyroll.layup.propagate_changes()

        # Verify parent property (thickness) changed
        self.assertGreater(self.my_jellyroll.thickness, original_thickness)
        modified_thickness = self.my_jellyroll.thickness

        # Reset and verify
        self.my_jellyroll.layup.length = original_length
        self.my_jellyroll.layup.propagate_changes()
        self.assertAlmostEqual(
            self.my_jellyroll.thickness, original_thickness, places=1
        )

        # Serialize and deserialize
        serialized = self.my_jellyroll.serialize()
        deserialized_jr = FlatWoundJellyRoll.deserialize(serialized)

        # Verify deserialized has same properties
        self.assertAlmostEqual(deserialized_jr.thickness, original_thickness, places=1)
        self.assertAlmostEqual(deserialized_jr.layup.length, original_length, places=5)

        # Modify low in hierarchy on deserialized object
        deserialized_jr.layup.length = original_length + 1000

        # Call propagate_changes() on deserialized object
        deserialized_jr.layup.propagate_changes()

        # Verify parent property changed on deserialized object
        self.assertGreater(deserialized_jr.thickness, original_thickness)
        self.assertAlmostEqual(deserialized_jr.thickness, modified_thickness, places=1)


class TestPunchedStack(unittest.TestCase):
    """Tests for the PunchedStack electrode assembly built from a MonoLayer."""

    def setUp(self):
        # Replicate MonoLayer setup similar to TestSimpleMonoLayer in test_layups
        cathode_active = CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=320,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = Cathode(
            formulation=cathode_formulation,
            mass_loading=14.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        anode_active = AnodeMaterial.from_database("Synthetic Graphite")
        anode_active.specific_cost = 4
        anode_active.density = 2.2

        anode_formulation = AnodeFormulation(
            active_materials={anode_active: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = PunchedCurrentCollector(
            material=cc_material,
            width=304,
            height=324,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = Anode(
            formulation=anode_formulation,
            mass_loading=10.68,
            current_collector=anode_cc,
            calender_density=1.1,
            insulation_thickness=10,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        separator = Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        monolayer = MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        # default stack for reuse in tests
        self.stack = PunchedStack(layup=monolayer, n_layers=20)

    def test_punched_stack_basic_structure(self):
        self.assertIsInstance(self.stack, PunchedStack)
        self.assertAlmostEqual(self.stack.thickness, 7.64, 2)
        # the thickness at one layer, exact (it used to be rounded up to 0.01 mm,
        # which the layer-snapping setter could not reach)
        self.assertAlmostEqual(self.stack.thickness_range[0], 0.6216, places=4)
        self.assertAlmostEqual(self.stack.thickness_range[1], 22.4169, places=4)
        self.assertAlmostEqual(self.stack.thickness_hard_range[1], 369.66, 2)
        self.assertEqual(len(self.stack.stack), 83)
        self.assertAlmostEqual(self.stack.pore_volume, 293.27, 2)

    def test_clear_cached_data_clears_whole_electrode(self):
        """Clearing the assembly must not leave values derived from the curve behind."""
        cathode = self.stack.layup.cathode
        self.assertIsNotNone(cathode.reversible_areal_capacity)

        self.stack._clear_cached_data()

        # the curve and everything derived from it go together, so the public
        # properties cannot disagree
        self.assertIsNone(cathode.areal_capacity_curve)
        self.assertIsNone(cathode.reversible_areal_capacity)
        self.assertIsNone(cathode.reversible_areal_capacity_range)

    def test_serialization(self):
        serialized = self.stack.serialize()
        deserialized = PunchedStack.deserialize(serialized)
        test_case = self.stack == deserialized
        self.assertTrue(test_case)

    def test_breakdown_plots(self):
        fig5 = self.stack.plot_mass_breakdown()
        fig6 = self.stack.plot_cost_breakdown()
        # fig5.show()
        # fig6.show()

    def test_right_left_view(self):
        """Test right and left side views of the punched stack."""
        fig_right = self.stack.plot_side_view()
        # fig_right.show()

    def test_get_capacity_curve(self):
        """Test getting the full-cell capacity curve of the punched stack."""
        curve = self.stack.plot_capacity_curve()
        # curve.show()

    def test_breakdowns(self):

        def sum_nested_dict(data):
            """Recursively sum all numeric values in a nested dictionary"""
            total = 0
            for key, value in data.items():
                if isinstance(value, dict):
                    total += sum_nested_dict(value)  # Recursive call for nested dict
                elif isinstance(value, (int, float)):
                    total += value
            return total

        self.assertAlmostEqual(
            self.stack._cost, sum_nested_dict(self.stack._cost_breakdown), 5
        )
        self.assertAlmostEqual(
            self.stack._mass, sum_nested_dict(self.stack._mass_breakdown), 5
        )
        self.assertAlmostEqual(
            self.stack.cost, sum_nested_dict(self.stack.cost_breakdown), 1
        )
        self.assertAlmostEqual(
            self.stack.mass, sum_nested_dict(self.stack.mass_breakdown), 1
        )

        mass_breakdown_fig = self.stack.plot_mass_breakdown()
        cost_breakdown_fig = self.stack.plot_cost_breakdown()

        # mass_breakdown_fig.show()
        # cost_breakdown_fig.show()

    def test_from_layup_constructor(self):

        layup = deepcopy(self.stack.layup)

        stack_from_layup = PunchedStack.from_layup(
            layup=layup,
            n_layers=20,
        )

        self.assertIsInstance(stack_from_layup, PunchedStack)
        self.assertAlmostEqual(stack_from_layup.thickness, 7.64, 2)
        # the thickness at one layer, exact (it used to be rounded up to 0.01 mm,
        # which the layer-snapping setter could not reach)
        self.assertAlmostEqual(stack_from_layup.thickness_range[0], 0.6216, places=4)
        self.assertAlmostEqual(stack_from_layup.thickness_range[1], 22.4169, places=4)
        self.assertAlmostEqual(stack_from_layup.thickness_hard_range[1], 369.66, 2)
        self.assertEqual(len(stack_from_layup.stack), 83)

    def test_different_layup_type(self):

        self.assertEqual(type(self.stack), PunchedStack)
        original_cost = self.stack._cost
        original_mass = self.stack._mass
        original_layer_count = self.stack.n_layers

        anode = deepcopy(self.stack.layup.anode)
        cathode = deepcopy(self.stack.layup.cathode)
        separator = deepcopy(self.stack.layup.separator)

        new_layup = ZFoldMonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        self.stack.layup = new_layup
        self.assertEqual(type(self.stack), ZFoldStack)

        new_cost = self.stack._cost
        new_mass = self.stack._mass
        new_layer_count = self.stack.n_layers

        self.assertLess(new_cost, original_cost)
        self.assertLess(new_mass, original_mass)
        self.assertEqual(new_layer_count, original_layer_count)

    def test_serialization_preserves_propagation_capability(self):
        """Test that propagate_changes() works correctly after serialization/deserialization.

        Tests that:
        1. Modifying a property low in the hierarchy (layup.cathode.mass_loading)
        2. Calling propagate_changes() on that child object
        3. Updates a property at a higher level (stack.mass)

        This should work both before and after serialization.
        """
        # Get original properties
        original_mass = self.stack.mass
        original_mass_loading = self.stack.layup.cathode.mass_loading

        # Modify low in hierarchy (cathode mass loading)
        self.stack.layup.cathode.mass_loading = original_mass_loading * 1.5

        # Call propagate_changes() to bubble up the change
        self.stack.layup.cathode.propagate_changes()

        # Verify parent property (mass) changed
        self.assertGreater(self.stack.mass, original_mass)
        modified_mass = self.stack.mass

        # Reset and verify
        self.stack.layup.cathode.mass_loading = original_mass_loading
        self.stack.layup.cathode.propagate_changes()
        self.assertAlmostEqual(self.stack.mass, original_mass, places=1)

        # Serialize and deserialize
        serialized = self.stack.serialize()
        deserialized_stack = PunchedStack.deserialize(serialized)

        # Verify deserialized has same properties
        self.assertAlmostEqual(deserialized_stack.mass, original_mass, places=1)
        self.assertAlmostEqual(
            deserialized_stack.layup.cathode.mass_loading,
            original_mass_loading,
            places=10,
        )

        # Modify low in hierarchy on deserialized object
        deserialized_stack.layup.cathode.mass_loading = original_mass_loading * 1.5

        # Call propagate_changes() on deserialized object
        deserialized_stack.layup.cathode.propagate_changes()

        # Verify parent property changed on deserialized object
        self.assertGreater(deserialized_stack.mass, original_mass)
        self.assertAlmostEqual(deserialized_stack.mass, modified_mass, places=1)


class TestZFoldStack(unittest.TestCase):
    """Tests for the ZFoldStack electrode assembly built from a MonoLayer."""

    def setUp(self):
        # Replicate MonoLayer setup similar to TestSimpleMonoLayer in test_layups
        cathode_active = CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=320,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = Cathode(
            formulation=cathode_formulation,
            mass_loading=14.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        anode_active = AnodeMaterial.from_database("Synthetic Graphite")
        anode_active.specific_cost = 4
        anode_active.density = 2.2

        anode_formulation = AnodeFormulation(
            active_materials={anode_active: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        cc_material = CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = PunchedCurrentCollector(
            material=cc_material,
            width=304,
            height=324,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = Anode(
            formulation=anode_formulation,
            mass_loading=10.68,
            current_collector=anode_cc,
            calender_density=1.1,
            insulation_thickness=10,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        separator = Separator(material=separator_material, thickness=25, width=310)

        monolayer = ZFoldMonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        # default stack for reuse in tests
        self.stack = ZFoldStack(
            layup=monolayer, n_layers=20, additional_separator_wraps=5
        )

    def test_z_fold_stack_basic_structure(self):
        self.assertIsInstance(self.stack, ZFoldStack)
        self.assertEqual(len(self.stack.stack), 93)

    def test_right_left_view(self):
        """Test right and left side views of the punched stack."""
        fig_right = self.stack.plot_side_view()
        # fig_right.show()

    def test_datum_set(self):

        fig1 = self.stack.plot_side_view()
        fig2 = self.stack.plot_top_down_view()
        self.stack.datum = (100.0, 200.0, 300.0)
        fig3 = self.stack.plot_side_view()
        fig4 = self.stack.plot_top_down_view()
        # fig1.show()
        # fig2.show()
        # fig3.show()
        # fig4.show()

    def test_additional_separator_wrap_setter(self):
        fig1 = self.stack.plot_side_view()
        self.stack.additional_separator_wraps = 40
        fig2 = self.stack.plot_side_view()
        # fig1.show()
        # fig2.show()

    def test_get_capacity_curve(self):
        """Test getting the full-cell capacity curve of the punched stack."""
        curve = self.stack.plot_capacity_curve()
        # curve.show()

    def test_breakdowns(self):

        def sum_nested_dict(data):
            """Recursively sum all numeric values in a nested dictionary"""
            total = 0
            for key, value in data.items():
                if isinstance(value, dict):
                    total += sum_nested_dict(value)  # Recursive call for nested dict
                elif isinstance(value, (int, float)):
                    total += value
            return total

        self.assertAlmostEqual(
            self.stack._cost, sum_nested_dict(self.stack._cost_breakdown), 5
        )
        self.assertAlmostEqual(
            self.stack._mass, sum_nested_dict(self.stack._mass_breakdown), 5
        )
        self.assertAlmostEqual(
            self.stack.cost, sum_nested_dict(self.stack.cost_breakdown), 1
        )
        self.assertAlmostEqual(
            self.stack.mass, sum_nested_dict(self.stack.mass_breakdown), 1
        )

        mass_breakdown_fig = self.stack.plot_mass_breakdown()
        cost_breakdown_fig = self.stack.plot_cost_breakdown()

        # mass_breakdown_fig.show()
        # cost_breakdown_fig.show()

    def test_different_layup_type(self):
        """Test converting ZFoldStack to PunchedStack by changing layup type."""

        self.assertEqual(type(self.stack), ZFoldStack)
        original_cost = self.stack._cost
        original_mass = self.stack._mass

        anode = deepcopy(self.stack.layup.anode)
        cathode = deepcopy(self.stack.layup.cathode)
        separator = deepcopy(self.stack.layup.separator)

        new_layup = MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        self.stack.layup = new_layup
        self.assertEqual(type(self.stack), PunchedStack)

        new_cost = self.stack._cost
        new_mass = self.stack._mass

        # PunchedStack should have higher cost and mass than ZFoldStack
        # (since ZFoldStack has additional separator wraps that reduce material usage)
        self.assertLess(new_cost, original_cost)
        self.assertLess(new_mass, original_mass)


class TestRoundJellyRollWithTabWelded(unittest.TestCase):

    def setUp(self):

        self.tab_material = CurrentCollectorMaterial.from_database(name="Copper")
        self.cc_material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.weld_tab = WeldTab(
            material=self.tab_material, width=5, length=115, thickness=20
        )

        cathode_current_collector = TabWeldedCurrentCollector(
            material=self.cc_material,
            weld_tab=self.weld_tab,
            length=1820,
            width=108,
            thickness=15,
            weld_tab_positions=[100, 1000, 1400],
            skip_coat_width=30,
            tab_weld_side="a",
            tab_overhang=10,
        )

        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        formulation = CathodeFormulation(active_materials={material: 100})

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=cathode_current_collector,
            calender_density=2.60,
        )

        anode_current_collector = deepcopy(cathode_current_collector)
        anode_current_collector.length = 1860

        material = AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = AnodeFormulation(active_materials={material: 100})

        anode = Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=anode_current_collector,
            calender_density=1.1,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = Separator(
            material=separator_material, thickness=25, width=310, length=2200
        )
        bottom_separator = Separator(
            material=separator_material, thickness=25, width=310, length=2200
        )

        self.layup = Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = RoundMandrel(
            diameter=5,
            length=350,
        )

        self.my_jellyroll = WoundJellyRoll(
            laminate=self.layup,
            mandrel=mandrel,
        )

    def test_type(self):
        self.assertIsInstance(self.my_jellyroll, WoundJellyRoll)

    def test_shortest_layup_keeps_the_first_weld_tab(self):
        """A layup shorter than the first weld tab drops every tab, and a
        tab-welded roll with none cannot be built. The cathode's first tab sits at
        100 mm and is 5 mm wide, so the shortest layup is 102.5 mm, just above the
        100 mm coated minimum."""
        self.assertAlmostEqual(self.layup.length_range[0], 102.5, 6)
        self.assertEqual(self.layup.length_hard_range[0], self.layup.length_range[0])

    def test_anode_tab_floor_is_shifted_by_the_anode_overhang(self):
        """The length setter moves both foils together, so an anode whose foil is
        40 mm longer than the laminate needs a laminate of its tab floor - 40."""
        layup = deepcopy(self.layup)
        layup._anode._current_collector.weld_tab_positions = [400]
        self.assertAlmostEqual(layup.length_range[0], 400 + 2.5 - 40, 6)

    def test_radius_setter_reaches_the_smallest_roll_that_keeps_its_tabs(self):
        """Setting the radius at the bottom of its range used to fail while
        drawing the roll's weld tabs on tab-welded collectors."""
        low, _ = self.my_jellyroll.radius_range
        roll = deepcopy(self.my_jellyroll)
        roll.radius = low
        self.assertAlmostEqual(roll.radius, low, 3)
        self.assertTrue(roll.layup.cathode.current_collector.weld_tab_positions)

    def test_plots(self):

        self.assertIsInstance(self.my_jellyroll, WoundJellyRoll)
        self.assertTrue(type(self.my_jellyroll.spiral) == pd.DataFrame)

        fig1 = self.my_jellyroll.plot_spiral()
        fig3 = self.my_jellyroll.plot_spiral(layered=False)
        fig4 = self.my_jellyroll.plot_capacity_curve()

        # fig1.show()
        # fig3.show()
        # fig4.show()

    def test_radius_setter(self):
        """Test that setting the radius updates the diameter correctly."""
        original_radius = self.my_jellyroll.radius

        # Set a new radius
        new_radius = original_radius + 5.0
        self.my_jellyroll.radius = new_radius

        # Check that diameter updated correctly
        self.assertAlmostEqual(self.my_jellyroll.radius, new_radius, 1)

    def test_set_new_tab_positions_then_radius_setter(self):
        """Test that setting new tab positions and then changing the radius updates the diameter correctly."""
        original_radius = self.my_jellyroll.radius
        original_requested_tab_positions = self.my_jellyroll.layup.cathode.current_collector._requested_weld_tab_positions

        # Set new tab positions
        new_tab_positions = [200, 300, 500, 800, 1000, 1200]
        self.my_jellyroll.layup.cathode.current_collector.weld_tab_positions = new_tab_positions
        self.my_jellyroll.layup.cathode.current_collector.propagate_changes()

        new_requested_tab_positions = self.my_jellyroll.layup.cathode.current_collector._requested_weld_tab_positions

        for i, j in zip(new_requested_tab_positions, original_requested_tab_positions):
            self.assertNotAlmostEqual(i, j, 3)

        # Set a new radius
        new_radius = original_radius + 5.0
        self.my_jellyroll.radius = new_radius
        self.my_jellyroll.propagate_changes()

        # Check that diameter updated correctly
        self.assertAlmostEqual(self.my_jellyroll.radius, new_radius, 1)


class TestFlatJellyRollWithTabWelded(unittest.TestCase):

    def setUp(self):

        self.tab_material = CurrentCollectorMaterial.from_database(name="Copper")
        self.cc_material = CurrentCollectorMaterial.from_database(name="Aluminum")

        self.weld_tab = WeldTab(
            material=self.tab_material, width=5, length=115, thickness=20
        )

        cathode_current_collector = TabWeldedCurrentCollector(
            material=self.cc_material,
            weld_tab=self.weld_tab,
            length=1820,
            width=108,
            thickness=15,
            weld_tab_positions=[100, 1000, 1400],
            skip_coat_width=30,
            tab_weld_side="a",
            tab_overhang=10,
        )

        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        formulation = CathodeFormulation(active_materials={material: 100})

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=cathode_current_collector,
            calender_density=2.60,
        )

        anode_current_collector = deepcopy(cathode_current_collector)
        anode_current_collector.length = 1860

        material = AnodeMaterial.from_database("Synthetic Graphite")
        material.specific_cost = 4
        material.density = 2.2

        formulation = AnodeFormulation(active_materials={material: 100})

        anode = Anode(
            formulation=formulation,
            mass_loading=7.2,
            current_collector=anode_current_collector,
            calender_density=1.1,
        )

        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )

        top_separator = Separator(
            material=separator_material, thickness=25, width=310, length=2200
        )
        bottom_separator = Separator(
            material=separator_material, thickness=25, width=310, length=2200
        )

        self.layup = Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = FlatMandrel(length=350, width=100, height=5)

        self.my_jellyroll = FlatWoundJellyRoll(
            laminate=self.layup,
            mandrel=mandrel,
        )

    def test_type(self):
        self.assertIsInstance(self.my_jellyroll, FlatWoundJellyRoll)

    def test_plots(self):

        self.assertIsInstance(self.my_jellyroll, FlatWoundJellyRoll)
        self.assertTrue(type(self.my_jellyroll.spiral) == pd.DataFrame)

        fig1 = self.my_jellyroll.plot_spiral()
        fig3 = self.my_jellyroll.plot_spiral(layered=False)
        fig4 = self.my_jellyroll.plot_capacity_curve()

        # fig1.show()
        # fig3.show()
        # fig4.show()

    def test_thickness_setter(self):
        """Test that setting the thickness updates the width correctly."""
        original_thickness = self.my_jellyroll.thickness

        # Set a new thickness
        new_thickness = original_thickness + 5.0
        self.my_jellyroll.thickness = new_thickness

        # Check that width updated correctly
        self.assertAlmostEqual(self.my_jellyroll.thickness, new_thickness, 2)

    def test_width_setter(self):
        """Test that setting the width updates the thickness correctly."""
        original_width = self.my_jellyroll.width

        # Set a new width
        new_width = original_width + 2
        self.my_jellyroll.width = new_width

        # A tightly wound flat roll's width grows in steps (each new wrap over
        # an end adds its thickness), so the setter lands on the nearest step.
        self.assertAlmostEqual(self.my_jellyroll.width, new_width, delta=0.1)


class TestAssemblyPropagation(unittest.TestCase):
    """Test update propagation behavior for electrode assemblies."""

    def setUp(self):
        # Create cathode
        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        current_collector_material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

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

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=current_collector,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        # Create anode
        anode_material = AnodeMaterial.from_database("Synthetic Graphite")
        anode_material.specific_cost = 4
        anode_material.density = 2.2

        anode_formulation = AnodeFormulation(
            active_materials={anode_material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )

        anode_cc = NotchedCurrentCollector(
            material=current_collector_material,
            length=4500,
            width=306,
            thickness=8,
            tab_width=60,
            tab_spacing=100,
            tab_height=18,
            insulation_width=6,
            coated_tab_height=2,
        )

        anode = Anode(
            formulation=anode_formulation,
            mass_loading=10,
            current_collector=anode_cc,
            calender_density=1.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        # Create separators
        separator_material = SeparatorMaterial(
            name="PE", specific_cost=1.5, density=1.0, color="#EEEEEE", porosity=40
        )
        top_separator = Separator(
            material=separator_material,
            thickness=12,
            length=4550,
            width=310,
        )
        bottom_separator = Separator(
            material=separator_material,
            thickness=12,
            length=4550,
            width=310,
        )

        # Create laminate
        self.layup = Laminate(
            cathode=cathode,
            anode=anode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        # Create jelly roll
        mandrel = RoundMandrel(diameter=4, length=300)

        self.jelly_roll = WoundJellyRoll(
            laminate=self.layup,
            mandrel=mandrel,
        )

    def test_layup_parent_reference(self):
        """Test that jelly roll's layup has parent reference to assembly.

        Note: Assembly makes a deepcopy of components, so we check the assembly's copy,
        not the original object passed to the constructor.
        """
        parent = self.jelly_roll.layup._get_parent()
        self.assertIsNotNone(parent)
        self.assertIs(parent, self.jelly_roll)

    def test_replace_layup_clears_old_parent(self):
        """Test that replacing layup clears old layup's parent.

        Note: Assembly makes deepcopies, so we track the assembly's copy of the layup.
        """
        # Get the assembly's copy of the original layup
        old_layup_in_assembly = self.jelly_roll.layup

        # Create new components for a new layup
        material = CathodeMaterial.from_database("LFP")
        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")
        formulation = CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2.5},
            conductive_additives={conductive_additive: 2.5},
        )
        current_collector_material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )
        cathode_cc = NotchedCurrentCollector(
            material=current_collector_material,
            length=4000,
            width=280,
            thickness=8,
            tab_width=50,
            tab_spacing=180,
            tab_height=16,
            insulation_width=5,
            coated_tab_height=2,
        )
        insulation = InsulationMaterial.from_database("Aluminium Oxide, 99.5%")
        new_cathode = Cathode(
            formulation=formulation,
            mass_loading=10,
            current_collector=cathode_cc,
            calender_density=2.50,
            insulation_material=insulation,
            insulation_thickness=8,
        )

        anode_material = AnodeMaterial.from_database("Synthetic Graphite")
        anode_formulation = AnodeFormulation(
            active_materials={anode_material: 90},
            binders={binder: 5},
            conductive_additives={conductive_additive: 5},
        )
        anode_cc = NotchedCurrentCollector(
            material=current_collector_material,
            length=4000,
            width=286,
            thickness=8,
            tab_width=50,
            tab_spacing=90,
            tab_height=16,
            insulation_width=5,
            coated_tab_height=2,
        )
        new_anode = Anode(
            formulation=anode_formulation,
            mass_loading=8,
            current_collector=anode_cc,
            calender_density=1.50,
            insulation_material=insulation,
            insulation_thickness=8,
        )

        separator_material = SeparatorMaterial(
            name="PE", specific_cost=1.5, density=1.0, color="#EEEEEE", porosity=40
        )
        new_top_separator = Separator(
            material=separator_material,
            thickness=10,
            length=4100,
            width=290,
        )
        new_bottom_separator = Separator(
            material=separator_material,
            thickness=10,
            length=4100,
            width=290,
        )

        new_layup = Laminate(
            cathode=new_cathode,
            anode=new_anode,
            top_separator=new_top_separator,
            bottom_separator=new_bottom_separator,
        )

        # Replace layup
        self.jelly_roll.layup = new_layup

        # Old assembly's copy should have no parent after replacement
        self.assertIsNone(old_layup_in_assembly._get_parent())
        # New assembly's copy (not the original new_layup) should have parent
        self.assertIs(self.jelly_roll.layup._get_parent(), self.jelly_roll)

    def test_propagate_changes_from_layup_to_assembly(self):
        """Test that propagate_changes from layup reaches assembly."""
        # Should not raise - use assembly's copy since that's what has parent reference
        self.jelly_roll.layup.propagate_changes()

    def test_propagate_changes_from_electrode_to_assembly(self):
        """Test that propagate_changes from electrode bubbles up through layup to assembly."""
        # Should not raise - propagates Electrode -> Layup -> Assembly
        # Use assembly's copy of layup
        old_layup_cost = self.jelly_roll._cost
        self.jelly_roll.layup.cathode.current_collector.thickness = 30
        self.jelly_roll.layup.cathode.current_collector.propagate_changes()
        new_layup_cost = self.jelly_roll._cost
        self.assertTrue(new_layup_cost > old_layup_cost)

    def test_propagate_changes_from_current_collector_to_assembly(self):
        """Test that propagate_changes from current collector bubbles up through full hierarchy."""
        # Should not raise - propagates CC -> Electrode -> Layup -> Assembly
        # Use assembly's copies
        self.jelly_roll.layup.cathode.current_collector.propagate_changes()


class TestAnodeFreeRoundJellyRoll(unittest.TestCase):
    """Tests for a WoundJellyRoll built with an anode-free anode (no formulation)."""

    def setUp(self):
        # --- cathode (normal) ---
        material = CathodeMaterial.from_database("LFP")
        material.specific_cost = 6
        material.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        formulation = CathodeFormulation(
            active_materials={material: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cc_material = CurrentCollectorMaterial(
            name="Aluminum", specific_cost=5, density=2.7, color="#AAAAAA"
        )

        cathode_cc = NotchedCurrentCollector(
            material=cc_material,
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

        cathode = Cathode(
            formulation=formulation,
            mass_loading=12,
            current_collector=cathode_cc,
            calender_density=2.60,
            insulation_material=insulation,
            insulation_thickness=10,
        )

        # --- anode-free anode ---
        anode_cc = NotchedCurrentCollector(
            material=cc_material,
            length=4500,
            width=306,
            thickness=8,
            tab_width=60,
            tab_spacing=100,
            tab_height=18,
            insulation_width=6,
            coated_tab_height=2,
        )

        anode = Anode(current_collector=anode_cc)

        # --- separator ---
        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )
        top_separator = Separator(
            material=separator_material, thickness=25, width=310, length=5000
        )
        bottom_separator = Separator(
            material=separator_material, thickness=25, width=310, length=7000
        )

        layup = Laminate(
            anode=anode,
            cathode=cathode,
            top_separator=top_separator,
            bottom_separator=bottom_separator,
        )

        mandrel = RoundMandrel(diameter=5, length=350)

        tape_material = TapeMaterial.from_database("Kapton")
        tape_material.density = 1.42
        tape_material.specific_cost = 70
        tape = Tape(material=tape_material, thickness=30)

        self.my_jellyroll = WoundJellyRoll(
            laminate=layup,
            mandrel=mandrel,
            tape=tape,
            additional_tape_wraps=5,
        )

    # --- construction ---

    def test_construction(self):
        """WoundJellyRoll with anode-free anode should construct without error."""
        self.assertIsInstance(self.my_jellyroll, WoundJellyRoll)
        self.assertTrue(self.my_jellyroll._layup._anode._is_anode_free)

    def test_basic_properties(self):
        """Basic geometry properties should be computable for anode-free."""
        self.assertGreater(self.my_jellyroll.radius, 0)
        self.assertGreater(self.my_jellyroll.diameter, 0)
        self.assertGreater(self.my_jellyroll.mass, 0)
        self.assertGreater(self.my_jellyroll.cost, 0)
        self.assertGreater(self.my_jellyroll.interfacial_area, 0)

    # --- spiral ---

    def test_spiral_dataframe(self):
        """Spiral DataFrame should be computable."""
        self.assertIsInstance(self.my_jellyroll.spiral, pd.DataFrame)

    def test_spiral_plot(self):
        """Spiral plot should render without error."""
        fig = self.my_jellyroll.plot_spiral()
        self.assertIsInstance(fig, go.Figure)
        self.assertGreater(len(fig.data), 0)
        # Should not contain anode coating traces
        for trace in fig.data:
            if hasattr(trace, "name") and trace.name is not None:
                self.assertNotIn("Anode a-side Coating", trace.name)
                self.assertNotIn("Anode b-side Coating", trace.name)
        # fig.show()

    def test_spiral_plot_layered(self):
        """Layered spiral plot should render without error."""
        fig = self.my_jellyroll.plot_spiral(layered=False)
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    # --- views ---

    def test_top_down_view(self):
        """Top-down view should render without error."""
        fig = self.my_jellyroll.plot_top_down_view()
        self.assertIsInstance(fig, go.Figure)
        self.assertGreater(len(fig.data), 0)
        # fig.show()

    def test_side_view(self):
        """Side view should render without error."""
        fig = self.my_jellyroll.plot_side_view()
        self.assertIsInstance(fig, go.Figure)
        self.assertGreater(len(fig.data), 0)
        # fig.show()

    def test_views_draw_an_interlayer(self):
        """An interlayer is the anode-free anode's coating: the roll's views draw it."""
        anode = self.my_jellyroll.layup.anode
        self.assertNotIn("Anode a-side Coating", [t.name for t in self.my_jellyroll.plot_spiral().data])
        anode.interlayer = Interlayer(
            materials={InterlayerMaterial(name="Silver", density=10.49, specific_cost=900.0): 25,
                       ConductiveAdditive(name="Carbon black", density=2.0, specific_cost=5.0): 75},
            thickness=10,
            porosity=40,
        )
        anode.propagate_changes()
        for figure in (self.my_jellyroll.plot_spiral(), self.my_jellyroll.plot_top_down_view()):
            names = [t.name for t in figure.data]
            self.assertIn("Anode a-side Coating", names)
            self.assertIn("Anode b-side Coating", names)

    # --- capacity ---

    def test_capacity_plot(self):
        """Capacity plot should render (no anode curve)."""
        fig = self.my_jellyroll.plot_capacity_curve()
        self.assertIsInstance(fig, go.Figure)
        # Should have cathode + full-cell but no anode
        trace_names = [t.name for t in fig.data if t.name]
        has_anode = any("Anode" in n for n in trace_names)
        self.assertFalse(
            has_anode, "Anode capacity trace should not appear for anode-free"
        )
        # fig.show()

    # --- breakdowns ---

    def test_mass_breakdown(self):
        """Mass breakdown should not include anode coating entries."""
        breakdown = self.my_jellyroll.mass_breakdown
        self.assertIsInstance(breakdown, dict)
        # Anode key should still exist (current collector contributes)
        self.assertIn("Anode", breakdown)
        self.assertIn("Current Collector", breakdown["Anode"])
        # Coating sub-dict should be empty or absent
        coating = breakdown["Anode"].get("Coating", {})
        self.assertEqual(
            len(coating), 0, "Anode coating breakdown should be empty for anode-free"
        )

    def test_cost_breakdown(self):
        """Cost breakdown should not include anode coating entries."""
        breakdown = self.my_jellyroll.cost_breakdown
        self.assertIsInstance(breakdown, dict)
        self.assertIn("Anode", breakdown)
        coating = breakdown["Anode"].get("Coating", {})
        self.assertEqual(
            len(coating), 0, "Anode coating cost should be empty for anode-free"
        )

    def test_mass_breakdown_plot(self):
        """Mass breakdown plot should render."""
        fig = self.my_jellyroll.plot_mass_breakdown()
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    def test_cost_breakdown_plot(self):
        """Cost breakdown plot should render."""
        fig = self.my_jellyroll.plot_cost_breakdown()
        self.assertIsInstance(fig, go.Figure)
        # fig.show()

    # --- serialization ---

    def test_serialization(self):
        """Serialize → deserialize should preserve anode-free state."""
        serialized = self.my_jellyroll.serialize()
        deserialized = WoundJellyRoll.deserialize(serialized)
        self.assertTrue(deserialized._layup._anode._is_anode_free)
        self.assertAlmostEqual(deserialized.radius, self.my_jellyroll.radius, places=2)

    # --- conversion ---

    def test_to_flat_jelly_roll(self):
        """Conversion to FlatWoundJellyRoll should work for anode-free."""
        flat_jr = FlatWoundJellyRoll.from_round_jelly_roll(self.my_jellyroll)
        self.assertIsInstance(flat_jr, FlatWoundJellyRoll)
        self.assertTrue(flat_jr._layup._anode._is_anode_free)
        self.assertGreater(flat_jr.thickness, 0)
        self.assertGreater(flat_jr.width, 0)
        # fig = flat_jr.plot_spiral()
        # fig.show()

    def test_roll_properties(self):
        """Roll properties DataFrame should be computable."""
        props = self.my_jellyroll.roll_properties
        self.assertIsInstance(props, pd.DataFrame)
        # Anode coating turns should be 0 (no coating)
        for name in props.index:
            if "Anode" in name and "Coating" in name:
                self.assertAlmostEqual(
                    props.loc[name, "Turns"],
                    0,
                    places=1,
                    msg=f"{name} should have 0 turns for anode-free",
                )


class TestAnodeFreePunchedStack(unittest.TestCase):
    """Tests for a PunchedStack built with an anode-free anode (no formulation)."""

    def setUp(self):
        # --- cathode (normal) ---
        cathode_active = CathodeMaterial.from_database("LFP")
        cathode_active.specific_cost = 6
        cathode_active.density = 3.6

        conductive_additive = ConductiveAdditive(
            name="super_P", specific_cost=15, density=2.0, color="#000000"
        )
        binder = Binder(name="CMC", specific_cost=10, density=1.5, color="#FFFFFF")

        cathode_formulation = CathodeFormulation(
            active_materials={cathode_active: 95},
            binders={binder: 2},
            conductive_additives={conductive_additive: 3},
        )

        cathode_cc_material = CurrentCollectorMaterial(
            name="Copper", specific_cost=5, density=2.7, color="#FFAE00"
        )

        cathode_cc = PunchedCurrentCollector(
            material=cathode_cc_material,
            width=300,
            height=320,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=50,
        )

        cathode = Cathode(
            formulation=cathode_formulation,
            mass_loading=14.2,
            current_collector=cathode_cc,
            calender_density=2.60,
        )

        # --- anode-free anode ---
        cc_material = CurrentCollectorMaterial(
            name="Aluminium", specific_cost=5, density=2.7, color="#717171"
        )

        anode_cc = PunchedCurrentCollector(
            material=cc_material,
            width=304,
            height=324,
            thickness=8,
            tab_width=60,
            tab_height=18,
            tab_position=250,
        )

        anode = Anode(current_collector=anode_cc)

        # --- separator ---
        separator_material = SeparatorMaterial(
            name="Polyethylene",
            specific_cost=2,
            density=0.94,
            color="#FDFDB7",
            porosity=45,
        )
        separator = Separator(
            material=separator_material, thickness=25, width=310, length=326
        )

        monolayer = MonoLayer(
            anode=anode,
            cathode=cathode,
            separator=separator,
        )

        self.stack = PunchedStack(
            layup=monolayer,
            n_layers=20,
        )

    # --- construction ---

    def test_construction(self):
        """PunchedStack with anode-free should construct without error."""
        self.assertIsInstance(self.stack, PunchedStack)
        self.assertTrue(self.stack._layup._anode._is_anode_free)

    def test_basic_properties(self):
        """Basic geometry properties should be computable."""
        self.assertGreater(self.stack.thickness, 0)
        self.assertGreater(self.stack.mass, 0)
        self.assertGreater(self.stack.cost, 0)
        self.assertGreater(self.stack.pore_volume, 0)

    # --- stacking ---

    def test_stack_structure(self):
        """Stack should contain expected number of layers."""
        self.assertGreater(len(self.stack.stack), 0)

    def test_interfacial_area(self):
        """Interfacial area should be computable (uses CC foil for anode-free)."""
        self.assertGreater(self.stack.interfacial_area, 0)

    # --- views ---

    def test_side_view(self):
        """Side view should render without anode coating traces."""
        fig = self.stack.plot_side_view()
        self.assertIsInstance(fig, go.Figure)
        self.assertGreater(len(fig.data), 0)
        # Should not contain anode coating traces
        for trace in fig.data:
            if hasattr(trace, "name") and trace.name is not None:
                self.assertNotIn("Anode A Side", trace.name)
                self.assertNotIn("Anode B Side", trace.name)
        # fig.show()

    # --- capacity ---

    def test_capacity_plot(self):
        """Capacity plot should render (no anode curve)."""
        fig = self.stack.plot_capacity_curve()
        self.assertIsInstance(fig, go.Figure)
        trace_names = [t.name for t in fig.data if t.name]
        has_anode = any("Anode" in n for n in trace_names)
        self.assertFalse(
            has_anode, "Anode capacity trace should not appear for anode-free"
        )
        # fig.show()

    # --- breakdowns ---

    def test_mass_breakdown(self):
        """Mass breakdown should not include anode coating entries."""
        breakdown = self.stack.mass_breakdown
        self.assertIsInstance(breakdown, dict)
        self.assertIn("Anodes", breakdown)
        self.assertIn("Current Collector", breakdown["Anodes"])
        coating = breakdown["Anodes"].get("Coating", {})
        self.assertEqual(
            len(coating), 0, "Anode coating breakdown should be empty for anode-free"
        )

    def test_cost_breakdown(self):
        """Cost breakdown should not include anode coating entries."""
        breakdown = self.stack.cost_breakdown
        self.assertIsInstance(breakdown, dict)
        self.assertIn("Anodes", breakdown)
        coating = breakdown["Anodes"].get("Coating", {})
        self.assertEqual(
            len(coating), 0, "Anode coating cost should be empty for anode-free"
        )

    def test_breakdown_plots(self):
        """Breakdown plots should render."""
        fig_mass = self.stack.plot_mass_breakdown()
        fig_cost = self.stack.plot_cost_breakdown()
        self.assertIsInstance(fig_mass, go.Figure)
        self.assertIsInstance(fig_cost, go.Figure)
        # fig_mass.show()
        # fig_cost.show()

    # --- serialization ---

    def test_serialization(self):
        """Serialize → deserialize should preserve anode-free state."""
        serialized = self.stack.serialize()
        deserialized = PunchedStack.deserialize(serialized)
        self.assertTrue(deserialized._layup._anode._is_anode_free)
        self.assertAlmostEqual(deserialized.thickness, self.stack.thickness, places=2)

    # --- propagation ---

    def test_propagate_changes(self):
        """Propagating cathode changes should update assembly."""
        old_mass = self.stack.mass
        self.stack.layup.cathode.mass_loading = 20
        self.stack.layup.cathode.propagate_changes()
        self.assertGreater(self.stack.mass, old_mass)


class TestSolidElectrolyteAssemblies(unittest.TestCase):
    """Sulfide anode-free stacks and rolls: no outer coated separators, interlayer thickness."""

    @staticmethod
    def _parts(deposition, interlayer):
        lpscl = SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50.0)
        nmc = CathodeMaterial.from_database("NMC811")
        cathode = Cathode(
            formulation=CathodeFormulation(active_materials={nmc: 75}, solid_electrolytes={lpscl: 25}),
            current_collector=PunchedCurrentCollector(
                material=CurrentCollectorMaterial.from_database("Aluminum"),
                width=50, height=60, tab_height=10, tab_width=15, tab_position=12, thickness=12,
            ),
            mass_loading=25,
            porosity=8,
        )
        seed = None
        if interlayer:
            seed = Interlayer(
                materials={InterlayerMaterial(name="Silver", density=10.49, specific_cost=900.0): 25,
                           ConductiveAdditive(name="Carbon black", density=2.0, specific_cost=5.0): 75},
                thickness=10,
                porosity=40,
            )
        anode = Anode(
            current_collector=PunchedCurrentCollector(
                material=CurrentCollectorMaterial.from_database("Copper"),
                width=52, height=62, tab_height=10, tab_width=15, tab_position=38, thickness=8,
            ),
            interlayer=seed,
        )
        separator = SolidElectrolyteSeparator(
            solid_electrolytes={lpscl: 100}, thickness=30, deposition=deposition, width=50, length=60
        )
        return MonoLayer(cathode=cathode, anode=anode, separator=separator)

    def test_coated_stack_has_no_outer_separators(self):
        coated = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=False), n_layers=5)
        freestanding = PunchedStack(layup=self._parts("freestanding", interlayer=False), n_layers=5)
        self.assertEqual(len(coated._separators), 2 * 5)
        self.assertEqual(len(freestanding._separators), 2 * 5 + 2)
        self.assertIsInstance(coated._stack[0], Anode)
        self.assertIsInstance(coated._stack[-1], Anode)
        self.assertAlmostEqual(freestanding.thickness - coated.thickness, 2 * 30e-3, places=9)
        # coated on the anode, every anode face is coated, the outer ones too
        onto_anode = PunchedStack(layup=self._parts("coated_on_anode", interlayer=False), n_layers=5)
        self.assertEqual(len(onto_anode._separators), 2 * 5 + 2)

    def test_interlayer_thickens_the_stack(self):
        bare = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=False), n_layers=5)
        seeded = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=True), n_layers=5)
        # six anodes, an interlayer on both faces of each
        self.assertAlmostEqual(seeded.thickness - bare.thickness, 6 * 2 * 10e-3, places=9)
        self.assertGreater(seeded.mass, bare.mass)

    def test_side_view_draws_the_interlayer(self):
        """The interlayer is an anode-free anode's coating: the side view draws it."""
        seeded = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=True), n_layers=5)
        traces = {trace.name: trace for trace in seeded.plot_side_view().data}
        colour = seeded.layup.anode.interlayer._color
        self.assertEqual(traces["Anode A Side"].fillcolor, colour)
        self.assertEqual(traces["Anode B Side"].fillcolor, colour)
        bare = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=False), n_layers=5)
        self.assertNotIn("Anode A Side", [trace.name for trace in bare.plot_side_view().data])

    def test_interlayer_edit_reaches_the_stack(self):
        stack = PunchedStack(layup=self._parts("coated_on_cathode", interlayer=True), n_layers=5)
        before = stack.thickness
        interlayer = stack.layup.anode.interlayer
        interlayer.thickness = 5
        interlayer.propagate_changes()
        self.assertAlmostEqual(before - stack.thickness, 6 * 2 * 5e-3, places=9)


if __name__ == "__main__":
    unittest.main()
