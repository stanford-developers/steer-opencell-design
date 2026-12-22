# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Base classes and enums for electrode layup configurations."""

from abc import ABC, abstractmethod
from copy import copy, deepcopy
from enum import Enum
from typing import Tuple

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.optimize import brentq

from steer_core.Constants.Units import *
from steer_core.Decorators.Coordinates import calculate_volumes, calculate_coordinates
from steer_core.Decorators.General import calculate_all_properties, recalculate

from steer_core.Mixins.Colors import ColorMixin
from steer_core.Mixins.Coordinates import CoordinateMixin
from steer_core.Mixins.Datum import DatumMixin
from steer_core.Mixins.Dunder import DunderMixin
from steer_core.Mixins.Serializer import SerializerMixin
from steer_core.Mixins.TypeChecker import ValidationMixin
from steer_core.Mixins.Plotter import PlotterMixin
from steer_core.Mixins.Propagation import PropagationMixin, propagating_setter

from steer_opencell_design.Components.Electrodes import Anode, Cathode
from steer_opencell_design.Components.Separators import Separator
from steer_opencell_design.Constructions.Layups.OverhangUtils import OverhangMixin
from steer_opencell_design.Constructions.Layups.ArealCapacityCurveUtils import ArealCapacityCurveMixin
from steer_opencell_design.Components.CurrentCollectors.Base import _TapeCurrentCollector
from steer_opencell_design.Utils.Constants import (  # noqa: F401 (MINIMUM_VOLTAGE_RANGE_FRACTION re-exported)
    COLOR_FULL_CELL,
    MINIMUM_VOLTAGE_RANGE_FRACTION,
)


# Module-level constants for overhang ranges and plotting parameters
PLOT_PADDING_FACTOR = 0.05  # 5% padding for plot bounds
PLOT_FALLBACK_BOUND = 100.0  # Fallback axis bounds in mm

# Separator range extension constants for Laminate validation
# How far (m) a separator's width / length range reaches past its electrode's foil:
# absolute lengths, not fractions (100 mm and 1000 mm)
SEPARATOR_WIDTH_EXTENSION = 0.1
SEPARATOR_LENGTH_EXTENSION = 1.0

# Sampling resolution for flattened center line calculations
DEFAULT_X_SPACING = 0.004  # Default x-axis sampling spacing in meters (4mm)

# Thickness calculation fallback
THICKNESS_FALLBACK = 0.0  # Return value when thickness cannot be determined


class NPRatioControlMode(Enum):
    """Control modes for N/P ratio adjustments."""
    FIXED_ANODE = "fixed_anode"
    FIXED_CATHODE = "fixed_cathode"
    FIXED_THICKNESS = "fixed_thickness"


class ElectrodeOrientation(Enum):
    """Orientation options for electrode layups."""
    TRANSVERSE = "transverse"
    LONGITUDINAL = "longitudinal"


class _Layup(
    ABC,
    CoordinateMixin,
    DatumMixin,
    ValidationMixin, 
    PropagationMixin,
    SerializerMixin, 
    ColorMixin, 
    DunderMixin,
    PlotterMixin,
    ArealCapacityCurveMixin,
    OverhangMixin,
):
    """
    Base class for layup structures containing common functionality for overhang calculations
    and electrode positioning. This class provides the foundation for both MonoLayer and Laminate classes.

    This class handles:
    - Anode overhang calculations relative to cathode
    - Overhang control modes (FIXED_COMPONENT and FIXED_OVERHANGS)
    - Common properties and validation for electrode layup structures
    """

    def __init__(
        self,
        cathode: Cathode,
        bottom_separator: Separator,
        anode: Anode,
        top_separator: Separator,
        electrode_orientation: ElectrodeOrientation,
        name: str = "Layup",
    ):
        """
        Initialize the base layup with anode and cathode components.

        Parameters
        ----------
        anode : Anode
            The anode component of the layup.
        cathode : Cathode
            The cathode component of the layup.
        electrode_orientation : ElectrodeOrientation
            The orientation of the electrode (default: ElectrodeOrientation.TRANSVERSE).
        name : str, optional
            Name of the layup (default: "Layup").
        """
        super().__init__()

        self._update_properties = False
        self._flipped_x = False
        self._flipped_y = False
        self._flipped_z = False

        self.np_ratio_control_mode = NPRatioControlMode.FIXED_ANODE

        self.cathode = cathode
        self._datum = cathode._datum  # Initialize datum from cathode
        self._set_bottom_separator(bottom_separator)
        self.anode = anode
        self._set_top_separator(top_separator)
        self.electrode_orientation = electrode_orientation
        self.name = name

    def _calculate_all_properties(self):
        self._calculate_bulk_properties()
        self._calculate_coordinates()
        self._calculate_electrochemical_properties()
        self._calculate_voltage_limits()

    @abstractmethod
    def _calculate_bulk_properties(self):
        pass

    def _calculate_coordinates(self):
        # a separator coated onto an electrode takes that electrode's footprint (its
        # foil's size and place), so it overhangs it nowhere; the layup's size follows
        coated = {"coated_on_cathode": self._cathode, "coated_on_anode": self._anode}
        fitted = False
        separators = (getattr(self, "_canonical_separator", None), self._bottom_separator, self._top_separator)
        for separator in separators:
            electrode = coated.get(getattr(separator, "deposition", None))
            if electrode is None:
                continue
            foil = electrode._current_collector
            size = (foil._x_foil_length, foil._y_foil_length)  # rotated: width along x
            separator._width, separator._length = size if separator._rotated_xy else size[::-1]
            separator._datum = (foil._datum[0], foil._datum[1], separator._datum[2])
            separator._calculate_bulk_properties()
            separator._calculate_coordinates()
            fitted = True
        if fitted:
            self._calculate_bulk_properties()
        self._set_z_positions()
        super()._calculate_coordinates()

    def _calculate_electrochemical_properties(self):
        self._calculate_areal_capacity_curves()

    def _calculate_voltage_limits(self) -> None:
        """Calculate upper and lower voltage limits for the operating window."""
        if hasattr(self, '_areal_capacity_curve') and self._areal_capacity_curve is not None:
            self._calculate_upper_voltage_limit_range()
            self._calculate_lower_voltage_limit_range()
            
            # Only set default values if they haven't been explicitly set, otherwise clamp to new ranges
            if not hasattr(self, '_minimum_operating_voltage') or self._minimum_operating_voltage is None:
                self._minimum_operating_voltage = min(self._minimum_operating_voltage_range)
            else:
                # Clamp existing value to new range
                range_min = min(self._minimum_operating_voltage_range)
                range_max = max(self._minimum_operating_voltage_range)
                self._minimum_operating_voltage = np.clip(self._minimum_operating_voltage, range_min, range_max)
            
            if not hasattr(self, '_operating_voltage_window') or self._operating_voltage_window is None:
                self._operating_voltage_window = (self._minimum_operating_voltage, self._maximum_operating_voltage)
            else:
                # Update with potentially clamped values
                self._operating_voltage_window = (self._minimum_operating_voltage, self._maximum_operating_voltage)

    def _calculate_lower_voltage_limit_range(self) -> None:
        """Calculate the minimum operating voltage range from discharge curve.

        The lower voltage limit is allowed to vary between the minimum discharge
        voltage and ``V_min + MINIMUM_VOLTAGE_RANGE_FRACTION * (V_max - V_min)``
        (currently 50% of the discharge voltage span). This provides a safe
        operating window above the absolute minimum voltage of the discharge
        curve.
        """
        # Extract discharge voltages directly using boolean indexing
        discharge_mask = self._areal_capacity_curve[:, 2] == -1
        discharge_voltages = self._areal_capacity_curve[discharge_mask, 1]

        # Calculate min and max in one pass using numpy's aminmax (faster than separate calls)
        _lower_voltage_minimum, voltage_max = discharge_voltages.min(), discharge_voltages.max()

        # Calculate top limit directly
        _lower_voltage_top_limit = _lower_voltage_minimum + (voltage_max - _lower_voltage_minimum) * MINIMUM_VOLTAGE_RANGE_FRACTION

        # set the minimum operating voltage range
        self._minimum_operating_voltage_range = (_lower_voltage_minimum, _lower_voltage_top_limit)

    def _compute_voltage_and_capacity_at_cutoff(self, layup_or_formulation, voltage_cutoff: float) -> Tuple[float, float]:
        """Helper method to compute max voltage and reversible capacity at a given voltage cutoff.
        
        Can operate on either a layup copy (legacy) or a formulation copy (lightweight).
        When a formulation copy is provided, the cathode areal curve is recomputed
        from the formulation's capacity curve and the original cathode's coated area.
        
        Parameters
        ----------
        layup_or_formulation : _Layup | _ElectrodeFormulation
            Either a layup copy whose cathode will be modified, or a formulation
            copy that will be used to compute the areal curve directly.
        voltage_cutoff : float
            Cathode voltage cutoff to apply
            
        Returns
        -------
        Tuple[float, float]
            Maximum voltage and reversible areal capacity at the given cutoff
        """
        # Check if we received a formulation copy (lightweight path)
        if hasattr(layup_or_formulation, '_specific_capacity_curve') and not hasattr(layup_or_formulation, '_cathode'):
            formulation = layup_or_formulation
            formulation.voltage_cutoff = voltage_cutoff

            # Compute cathode areal curve from formulation capacity curve
            curve = formulation._capacity_curve.copy()
            coated_area = self._cathode._current_collector._coated_area
            areal_cap = curve[:, 0] / coated_area
            cathode_areal = np.column_stack([areal_cap, curve[:, 1], curve[:, 2]])

            areal_curve = self._pair_with_anode(cathode_areal)[0]
        else:
            # Legacy path: full layup copy
            layup = layup_or_formulation
            layup._cathode._formulation.voltage_cutoff = voltage_cutoff
            layup._cathode.formulation = layup._cathode._formulation

            areal_curve = self._pair_with_anode(layup._cathode._areal_capacity_curve)[0]
        
        discharge_mask = areal_curve[:, 2] == -1
        discharge_curve = areal_curve[discharge_mask]
        
        max_voltage = areal_curve[:, 1].max()
        reversible_capacity = discharge_curve[:, 0].max() - discharge_curve[:, 0].min()
        
        return max_voltage, reversible_capacity

    def _calculate_upper_voltage_limit_range(self) -> None:
        """Calculate the maximum operating voltage range from cathode voltage cutoff range.
        
        Determines the upper voltage bounds by testing the cathode's voltage cutoff range
        and observing the resulting maximum voltages in the capacity curve.
        
        Uses a deep copy of the cathode formulation only (not the entire layup)
        to avoid copying coordinate arrays, separators, and current collectors.
        """
        # Get voltage cutoff range bounds
        _voltage_cutoff_range = self._cathode._formulation._voltage_operation_window
        _formulation_min_voltage, _formulation_max_voltage = min(_voltage_cutoff_range), max(_voltage_cutoff_range)

        # Copy only the formulation — much lighter than the entire layup
        _formulation = deepcopy(self._cathode._formulation)
        _formulation._parent = None
        _formulation._parent_attr_name = None

        # Get the current layup cutoff voltage
        _voltage_cutoff, _ = self._compute_voltage_and_capacity_at_cutoff(_formulation, _formulation.voltage_cutoff)

        # Get upper voltage max (at maximum formulation voltage)
        _upper_voltage_max, _upper_areal_reversible_capacity_max = self._compute_voltage_and_capacity_at_cutoff(
            _formulation, _formulation_max_voltage
        )

        # Get lower voltage min (at minimum formulation voltage)
        _upper_voltage_min, _upper_areal_reversible_capacity_min = self._compute_voltage_and_capacity_at_cutoff(
            _formulation, _formulation_min_voltage
        )

        # Set the maximum and minimum operating voltage ranges
        self._maximum_operating_voltage = _voltage_cutoff
        self._maximum_operating_voltage_range = (_upper_voltage_min, _upper_voltage_max)
        self._maximum_areal_reversible_capacity_range = (_upper_areal_reversible_capacity_min, _upper_areal_reversible_capacity_max)

        return (
            self._maximum_operating_voltage,
            self._maximum_operating_voltage_range, 
            self._maximum_areal_reversible_capacity_range
        )
    
    def _set_z_positions(self):

        _bottom_separator_z = self._cathode._current_collector._datum[2] + self._cathode._thickness / 2 + self._bottom_separator._thickness / 2
        _anode_z = _bottom_separator_z + self._bottom_separator._thickness / 2 + self._anode._thickness / 2
        _top_separator_z = _anode_z + self._anode._thickness / 2 + self._top_separator._thickness / 2

        self._bottom_separator.datum = (
            self._bottom_separator.datum[0],
            self._bottom_separator.datum[1],
            _bottom_separator_z * M_TO_MM,
        )

        self.anode.datum = (
            self.anode.datum[0],
            self.anode.datum[1],
            _anode_z * M_TO_MM,
        )

        self._top_separator.datum = (
            self._top_separator.datum[0],
            self._top_separator.datum[1],
            _top_separator_z * M_TO_MM,
        )

    def _resolve_anode_areal_curve(self, cathode_areal_curve: np.ndarray) -> np.ndarray:
        """Return the anode areal curve, or a V=0 proxy for anode-free designs.

        Parameters
        ----------
        cathode_areal_curve : np.ndarray
            Cathode half-cell curve used to construct the proxy when anode-free.

        Returns
        -------
        np.ndarray
            Real anode areal curve, or a synthetic V=0 proxy.
        """
        if self._anode._is_anode_free:
            return self._build_zero_voltage_anode_proxy(cathode_areal_curve)
        return self._anode._areal_capacity_curve

    def _made_areal_charges(self) -> Tuple[float, float]:
        """Charge (A s/m²) the cathode and the anode are made holding, in their active
        materials made charged: none in most cells."""
        cathode, anode = (
            0.0
            if electrode._is_anode_free or True not in electrode._formulation._made_states()
            else electrode._mass_loading * electrode._formulation._made_capacity()
            for electrode in (self._cathode, self._anode)
        )
        return cathode, anode

    def _is_foil(self) -> bool:
        """Whether the anode is made full, as a lithium or sodium foil is."""
        anode = self._anode
        return not anode._is_anode_free and anode._formulation._made_states() == {True}

    def _brings_no_lithium(self) -> bool:
        """Whether neither electrode is made with the lithium or sodium to cycle."""
        cathode, anode = self._cathode._formulation, self._anode._formulation
        return cathode._made_states() == {True} and (
            self._anode._is_anode_free or True not in anode._made_states()
        )

    def _pair_with_anode(
        self, cathode_curve: np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray, float]:
        """Pair a cathode areal curve with this layup's anode.

        The two are lined up where they were made. In most cells both are made
        discharged, so that is at zero capacity. A cathode made charged (sulfur) stands
        at its full charge instead, and a foil at its own, so the anode's curve moves by
        the difference between the charges they are made holding. That is where the
        cell's lithium is: a voltage cutoff does not move it. A foil has no more room,
        so what a cathode sends over is plated on top of it, at the foil's voltage.

        Returns the full-cell curve, the anode's curve on the cathode's capacity axis,
        and where on that axis (A s/m²) the full cell's capacity starts from zero.
        """
        anode_curve = self._resolve_anode_areal_curve(cathode_curve)
        cathode_made, anode_made = self._made_areal_charges()
        if not cathode_made and not anode_made:
            curve = self._compute_areal_full_cell_curve(cathode_curve, anode_curve)[1]
            return curve, anode_curve, 0.0

        end, full = cathode_curve[:, 0].max(), anode_curve[:, 0].max()
        if self._brings_no_lithium():  # shown as if the anode did
            anode_made = cathode_made if self._anode._is_anode_free else full
        elif self._is_foil():
            plated = [
                [capacity, np.median(anode_curve[anode_curve[:, 2] == direction, 1]), direction]
                for direction in (1, -1)
                for capacity in (full * (1 + 1e-9), max(full, anode_made) + end)
            ]
            anode_curve = np.vstack((anode_curve, plated))
        if self._anode._is_anode_free:  # a bare collector gives back all it was sent
            anode_curve = np.array([[x, 0.0, side] for side in (1, -1) for x in (0.0, end)])
        # at most to the cathode's end: a foil that small gives nothing at this cutoff
        shift = min(cathode_made - anode_made, end)
        anode_curve = anode_curve + [shift, 0, 0]
        curve = self._compute_areal_full_cell_curve(cathode_curve, anode_curve)[1]
        # an anode with no room left takes nothing, and one that keeps more than it was
        # sent gives nothing back
        curve[:, 0] = np.minimum(curve[:, 0], curve[curve[:, 2] == 1, 0][-1])
        start = curve[:, 0].min()
        curve[:, 0] -= start
        return curve, anode_curve, start

    def _half_cell_areal_curves(self) -> Tuple[np.ndarray, np.ndarray]:
        """The cathode's and the anode's areal curves on the full cell's capacity axis.

        A foil is drawn over the cell's own capacity, whatever it holds besides.
        """
        cathode_curve, anode_curve = self._cathode._areal_capacity_curve, self._anode._areal_capacity_curve
        if cathode_curve is None or not any(self._made_areal_charges()):
            return cathode_curve, anode_curve
        curve, paired, start = self._pair_with_anode(cathode_curve)
        if self._anode._is_anode_free:
            return cathode_curve - [start, 0, 0], None
        paired = paired - [start, 0, 0]
        if self._is_foil():
            foil, paired = paired, curve.copy()
            for direction in (1, -1):
                branch = foil[foil[:, 2] == direction]
                branch = branch[np.argsort(branch[:, 0], kind="stable")]
                rows = paired[:, 2] == direction
                paired[rows, 1] = np.interp(paired[rows, 0], branch[:, 0], branch[:, 1])
        return cathode_curve - [start, 0, 0], paired

    def _areal_charge_as_built(self) -> float:
        """Where the cell stands as built on its full cell's capacity axis (A s/m²): at
        zero unless its cathode is made charged."""
        cathode_made, _ = self._made_areal_charges()
        if not cathode_made:
            return 0.0
        return cathode_made - self._pair_with_anode(self._cathode._areal_capacity_curve)[2]

    def _calculate_areal_capacity_curves(self) -> Tuple[float, np.ndarray]:
        """
        Calculate the half-cell curves for the cathode and anode.

        For anode-free anodes (``_areal_capacity_curve is None``), a synthetic
        V = 0 proxy curve is constructed so the full-cell voltage equals the
        cathode voltage directly.  The N/P ratio is set to ``float('inf')``
        in this case.

        Returns
        -------
        Tuple[float, np.ndarray]
            A tuple containing the n/p ratio and the combined half-cell curve for the full cell.
        """
        cathode_ok = hasattr(self._cathode, '_areal_capacity_curve') and self._cathode._areal_capacity_curve is not None

        if not cathode_ok:
            # Cannot compute anything without cathode curve
            return self._np_ratio, self._areal_capacity_curve

        cathode_areal_curve = self._cathode._areal_capacity_curve

        anode_areal_curve = self._anode._areal_capacity_curve
        if not self._anode._is_anode_free and anode_areal_curve is None:
            return self._np_ratio, self._areal_capacity_curve

        self._areal_capacity_curve = self._pair_with_anode(cathode_areal_curve)[0]

        # an anode-free anode has an infinite capacity ratio
        if self._anode._is_anode_free:
            self._np_ratio = float('inf')
        else:
            self._np_ratio = (
                anode_areal_curve[:, 0].max() / cathode_areal_curve[:, 0].max()
            )

        return self._np_ratio, self._areal_capacity_curve

    def _update_anode_ranges(self, cathode: Cathode):
        """Update anode current collector ranges based on cathode."""
        self._anode.current_collector.set_ranges_from_reference(cathode.current_collector)

    @property
    def _separator_coated_on_cathode(self) -> bool:
        """Whether the separator is coated onto the cathode (``deposition``): it is then
        sized against the cathode and need not cover the anode."""
        separator = getattr(self, "_canonical_separator", None)
        if separator is None:
            separator = self._bottom_separator
        return separator.deposition == "coated_on_cathode"

    def _update_separator_sizes(self, cathode: Cathode):
        """Update separator dimensions to ensure proper coverage."""
        self._ensure_separator_coverage(self._bottom_separator, cathode, "bottom")
        if hasattr(self, '_top_separator') and self._top_separator is not None:
            self._ensure_separator_coverage(self._top_separator, cathode, "top")

    def _ensure_separator_coverage(self, separator: Separator, reference_electrode: Cathode, separator_name: str):
        """Ensure separator covers the reference electrode with thickness buffer."""
        if isinstance(reference_electrode, Anode) and separator.deposition == "coated_on_cathode":
            return  # a coating on the cathode need not cover the anode
        thickness_buffer = separator._thickness * M_TO_MM
        
        if separator._rotated_xy:
            # When rotated, width maps to x-direction, length to y-direction
            required_width = reference_electrode.current_collector.x_foil_length + thickness_buffer
            required_length = reference_electrode.current_collector.y_foil_length + thickness_buffer
            
            if separator._width < reference_electrode.current_collector._x_foil_length:
                new_separator = deepcopy(separator)
                new_separator.width = required_width
                if separator_name == "bottom":
                    self._bottom_separator = new_separator
                else:
                    self._top_separator = new_separator
                separator = new_separator
                
            if separator._length < reference_electrode.current_collector._y_foil_length:
                new_separator = deepcopy(separator)
                new_separator.length = required_length
                if separator_name == "bottom":
                    self._bottom_separator = new_separator
                else:
                    self._top_separator = new_separator
        else:
            # When not rotated, length maps to x-direction, width to y-direction
            required_length = reference_electrode.current_collector.x_foil_length + thickness_buffer
            required_width = reference_electrode.current_collector.y_foil_length + thickness_buffer
            
            if separator._length < reference_electrode.current_collector._x_foil_length:
                new_separator = deepcopy(separator)
                new_separator.length = required_length
                if separator_name == "bottom":
                    self._bottom_separator = new_separator
                else:
                    self._top_separator = new_separator
                separator = new_separator
                
            if separator._width < reference_electrode.current_collector._y_foil_length:
                new_separator = deepcopy(separator)
                new_separator.width = required_width
                if separator_name == "bottom":
                    self._bottom_separator = new_separator
                else:
                    self._top_separator = new_separator

    def _update_anode_dimensions(self, cathode: Cathode):
        """Update anode dimensions to match cathode if smaller."""
        anode_cc = self.anode.current_collector
        cathode_cc = cathode.current_collector
        
        # Check if x_foil_length needs updating
        if anode_cc._x_foil_length < cathode_cc._x_foil_length:
            new_anode_current_collector = deepcopy(anode_cc)
            new_anode_current_collector.x_foil_length = cathode_cc.x_foil_length
            self.anode.current_collector = new_anode_current_collector
            anode_cc = new_anode_current_collector
            
        # Check if y_foil_length needs updating
        if anode_cc._y_foil_length < cathode_cc._y_foil_length:
            new_anode_current_collector = deepcopy(anode_cc)
            new_anode_current_collector.y_foil_length = cathode_cc.y_foil_length
            self.anode.current_collector = new_anode_current_collector

    def _flip(self, axis: str) -> None:
        """
        Function to rotate the electrode around a specified axis by 180 degrees
        around the current datum position.

        Parameters
        ----------
        axis : str
            The axis to rotate around. Must be 'x', 'y', or 'z'.
        """
        if axis not in ["x", "y", "z"]:
            raise ValueError("Axis must be 'x', 'y', or 'z'.")

        self._cathode._flip(axis)
        self._anode._flip(axis)
        self._bottom_separator._flip(axis)
        self._top_separator._flip(axis)

        if axis == "x":
            self._flipped_x = not self._flipped_x
        if axis == "y":
            self._flipped_y = not self._flipped_y
        if axis == "z":
            self._flipped_z = not self._flipped_z

    def plot_top_down_view(self, opacity: float = 0.5, **kwargs) -> go.Figure:

        # Validate opacity using ColorMixin
        self.validate_opacity(opacity)

        fig = go.Figure()

        # Get trace groups
        cathode_fig = self._cathode.plot_top_down_view()

        # Check if separators have the same name and create distinct legend groups
        separators_same_name = self._bottom_separator.name == self._top_separator.name

        # Prepare all traces first
        cathode_traces = []
        for i, trace in enumerate(cathode_fig.data):
            trace.name = trace.name + " (Cathode)"
            trace.legendgroup = trace.name + " (Cathode)"
            # Use ColorMixin method to adjust trace opacity
            self.adjust_trace_opacity(trace, opacity)
            cathode_traces.append(trace)

        # Add bottom separator
        bottom_separator_trace = copy(self._bottom_separator.top_down_trace)
        if separators_same_name:
            bottom_separator_trace.name = f"{self._bottom_separator.name} (Bottom)"
            bottom_separator_trace.legendgroup = f"{self._bottom_separator.name}_bottom"
        else:
            bottom_separator_trace.name = f"{self._bottom_separator.name}"
            bottom_separator_trace.legendgroup = f"{self._bottom_separator.name}"
        # Use ColorMixin method to adjust trace opacity
        self.adjust_trace_opacity(bottom_separator_trace, opacity)

        anode_fig = self._anode.plot_top_down_view()
        anode_traces = []
        for i, trace in enumerate(anode_fig.data):
            trace.name = trace.name + " (Anode)"
            trace.legendgroup = trace.name + " (Anode)"
            trace.xaxis = "x"
            trace.yaxis = "y"
            # Use ColorMixin method to adjust trace opacity
            self.adjust_trace_opacity(trace, opacity)
            anode_traces.append(trace)

        # Add top separator
        top_separator_trace = copy(self._top_separator.top_down_trace)
        if separators_same_name:
            top_separator_trace.name = f"{self._top_separator.name} (Top)"
            top_separator_trace.legendgroup = f"{self._top_separator.name}_top"
        else:
            top_separator_trace.name = f"{self._top_separator.name}"
            top_separator_trace.legendgroup = f"{self._top_separator.name}"
        # Use ColorMixin method to adjust trace opacity
        self.adjust_trace_opacity(top_separator_trace, opacity)

        # Add traces in correct order based on x-axis flip state
        if self._flipped_x:
            # When flipped in x, add traces in reverse z-order
            fig.add_trace(top_separator_trace)
            for trace in anode_traces:
                fig.add_trace(trace)
            fig.add_trace(bottom_separator_trace)
            for trace in cathode_traces:
                fig.add_trace(trace)
        else:
            # Normal order (bottom to top in z)
            for trace in cathode_traces:
                fig.add_trace(trace)
            fig.add_trace(bottom_separator_trace)
            for trace in anode_traces:
                fig.add_trace(trace)
            fig.add_trace(top_separator_trace)

        # Calculate overall bounds to fix axis ranges
        all_x = []
        all_y = []

        # Collect coordinates from all traces
        for trace in fig.data:
            if hasattr(trace, "x") and trace.x is not None:
                all_x.extend([x for x in trace.x if x is not None])
            if hasattr(trace, "y") and trace.y is not None:
                all_y.extend([y for y in trace.y if y is not None])

        # Calculate bounds with some padding
        if all_x and all_y:
            x_min, x_max = min(all_x), max(all_x)
            y_min, y_max = min(all_y), max(all_y)

            # Add padding
            x_range = x_max - x_min
            y_range = y_max - y_min
            padding_x = x_range * PLOT_PADDING_FACTOR
            padding_y = y_range * PLOT_PADDING_FACTOR

            x_bounds = [x_min - padding_x, x_max + padding_x]
            y_bounds = [y_min - padding_y, y_max + padding_y]
        else:
            # Fallback bounds
            x_bounds = [-PLOT_FALLBACK_BOUND, PLOT_FALLBACK_BOUND]
            y_bounds = [-PLOT_FALLBACK_BOUND, PLOT_FALLBACK_BOUND]

        # Final layout with fixed axis ranges
        return self.apply_plot_layout(
            fig,
            defaults={
                "xaxis": {**self.SCHEMATIC_X_AXIS, "range": x_bounds},
                "yaxis": {**self.SCHEMATIC_Y_AXIS, "range": y_bounds},
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )

    def plot_areal_capacity_curve(self, **kwargs) -> go.Figure:
        """
        Generate areal capacity plot for the layup's electrode half-cells.

        Parameters
        ----------
        **kwargs
            Additional plotting parameters for customization

        Returns
        -------
        go.Figure
            Plotly figure with areal capacity curves

        Raises
        ------
        ValueError
            If half-cell data is missing or invalid
        """
        # Validate that half-cell data exists
        fig = go.Figure()

        traces = [
            self.cathode.areal_capacity_curve_trace,
            self.anode.areal_capacity_curve_trace,
            self.areal_capacity_curve_trace,
        ]
        if self._areal_capacity_curve is not None and any(self._made_areal_charges()):
            for trace, curve in zip(traces, self._half_cell_areal_curves()):
                if trace is not None:
                    trace.x = curve[:, 0] * S_TO_H * A_TO_mA / M_TO_CM**2
                    trace.y = curve[:, 1]
                    trace.customdata = np.where(curve[:, 2] == 1, "charge", "discharge")

        # Filter out None traces (e.g. anode-free has no anode curve trace)
        traces = [t for t in traces if t is not None]

        # add the traces
        fig.add_traces(traces)

        return self.apply_plot_layout(
            fig,
            defaults={
                "title": f"Areal Capacity Curves (N/P: {self.np_ratio:.3f})",
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
                "xaxis": {**self.SCATTER_X_AXIS, "title": "Areal Capacity (mAh/cm²)"},
                "yaxis": {
                    **self.SCATTER_Y_AXIS,
                    "title": "Voltage (V)",
                    "rangemode": "tozero",
                },
                "hovermode": "closest",
            },
            overrides=kwargs,
        )

    def plot_down_top_view(self, opacity: float = 0.2, **kwargs) -> go.Figure:
        """Generate bottom-up (cross-sectional) view of the layup.

        Parameters
        ----------
        **kwargs
            Additional plotting parameters for customization

        Returns
        -------
        go.Figure
            Plotly figure with bottom-up view of all layup components

        Raises
        ------
        ValueError
            If component trace data is missing or invalid
        """
        self._flip("x")
        try:
            return self.plot_top_down_view(opacity=opacity, **kwargs)
        finally:
            self._flip("x")

    @property
    def maximum_operating_voltage_range(self) -> Tuple[float, float]:
        """Maximum operating voltage range in volts."""
        return (
            self._maximum_operating_voltage_range[0],
            self._maximum_operating_voltage_range[1],
        )

    @property
    def maximum_areal_reversible_capacity_range(self) -> Tuple[float, float]:
        """Maximum areal capacity range in mAh/cm²."""
        capacity_conversion = S_TO_H * A_TO_mA / M_TO_CM**2
        return (
            self._maximum_areal_reversible_capacity_range[0] * capacity_conversion,
            self._maximum_areal_reversible_capacity_range[1] * capacity_conversion,
        )

    @property
    def minimum_operating_voltage_range(self) -> Tuple[float, float]:
        """Minimum operating voltage range in volts."""
        return (
            self._minimum_operating_voltage_range[0],
            self._minimum_operating_voltage_range[1],
        )

    @property
    def datum(self) -> Tuple[float, float, float]:
        """Layup datum anchored to the cathode datum.

        Returns
        -------
        (x, y, z) in mm: The datum coordinates.
        """
        # Initialize _datum from cathode if not yet set
        if not hasattr(self, '_datum') or self._datum is None:
            self._datum = self.cathode._datum
        return DatumMixin.datum.fget(self)

    @property
    def built_charged(self) -> bool:
        """Whether the cell is built charged: its cathode is made without the lithium or
        sodium it cycles (sulfur), so the anode has to bring it (a metal foil). A blend
        of both goes by most of its capacity."""
        return self._cathode._formulation.made_charged

    @property
    def np_ratio(self) -> float:
        """
        Get the n/p ratio of the layup.

        This library defines the N/P ratio as the ratio of the *maximum*
        areal capacities on the paired areal-capacity curves::

            np_ratio = max(anode areal capacity) / max(cathode areal capacity)

        i.e. the ratio of the max x-axis values on the two areal-capacity
        curves (see ``steer_core.CurveComposition`` and the
        "Unit and curve contract" section in the package docstring).

        Note that this is *not* the textbook reversible-capacity N/P unless
        the Q_max points of anode and cathode correspond to the same SOC
        window.

        Returns ``inf`` for anode-free designs.
        """
        return self._np_ratio

    @property
    def np_ratio_range(self) -> Tuple[float, float]:
        """
        The n/p ratios the ``np_ratio`` setter can reach from here: the setter
        rescales the anode (fixed cathode) or the cathode (fixed anode) mass
        loading, or splits the coating thickness (fixed thickness), so the range
        is the current ratio scaled by what that electrode's own range allows.
        """
        return self._np_ratio_reach(hard=False)

    @property
    def np_ratio_hard_range(self) -> Tuple[float, float]:
        return self._np_ratio_reach(hard=True)

    def _np_ratio_reach(self, hard: bool) -> Tuple[float, float]:
        suffix = "_hard_range" if hard else "_range"
        np_now = getattr(self, "_np_ratio", None)
        if self._anode._is_anode_free or not np_now:
            return (0.0, 0.0)
        mode = self.np_ratio_control_mode

        def loading_range(electrode):
            low, high = getattr(electrode, "mass_loading" + suffix)
            if not low or low <= 0:  # a hard range open at 0: use the soft minimum
                low = electrode.mass_loading_range[0]
            return low, high

        if mode == NPRatioControlMode.FIXED_CATHODE:
            low, high = loading_range(self._anode)
            now = self._anode.mass_loading
            return (np_now * low / now, np_now * high / now)
        if mode == NPRatioControlMode.FIXED_ANODE:
            low, high = loading_range(self._cathode)
            now = self._cathode.mass_loading
            return (np_now * now / high, np_now * now / low)
        # fixed total thickness: R = A t_a / (C (T - t_a)), t_a within both ranges
        t_a, t_c = self._anode.coating_thickness, self._cathode.coating_thickness
        total = t_a + t_c
        a_low, a_high = getattr(self._anode, "coating_thickness" + suffix)
        c_low, c_high = getattr(self._cathode, "coating_thickness" + suffix)
        low_a = max(a_low, total - c_high)
        high_a = min(a_high, total - c_low)

        def ratio(anode_thickness: float) -> float:
            return np_now * (anode_thickness / t_a) * (t_c / (total - anode_thickness))

        if not 0 < low_a <= high_a < total:
            return (np_now, np_now)
        return (ratio(low_a), ratio(high_a))

    @property
    def areal_capacity_curve(self) -> pd.DataFrame:
        """Get the areal capacity curve with proper units and formatting."""

        if self._areal_capacity_curve is None:
            return None

        # Pre-compute unit conversion factor
        capacity_conversion = S_TO_H * A_TO_mA / M_TO_CM**2

        # split into charge and discharge
        charge_mask = self._areal_capacity_curve[:, 2] == 1
        discharge_mask = self._areal_capacity_curve[:, 2] == -1
        _charge_curve = self._areal_capacity_curve[charge_mask]
        _discharge_curve = self._areal_capacity_curve[discharge_mask]

        # pad the end of the charge curve to the max capacity of the discharge curve
        _charge_curve = np.vstack([_charge_curve, _charge_curve[-1, :]])
        _discharge_curve = np.vstack([_discharge_curve[0, :], _discharge_curve])
        _curve = np.vstack([_charge_curve, _discharge_curve])
        _curve = _curve[np.isnan(_curve).sum(axis=1) == 0]

        # calculate the columns 
        areal_capacity = _curve[:, 0] * capacity_conversion
        voltage = _curve[:, 1]
        direction = np.where(_curve[:, 2] == 1, "charge", "discharge")
        
        # Create DataFrame with converted values directly
        return pd.DataFrame({
            "Areal Capacity (mAh/cm²)": areal_capacity,
            "Voltage (V)": voltage,
            "Direction": direction,
        })
    
    @property
    def areal_capacity_curve_trace(self) -> go.Scatter:

        if self.areal_capacity_curve is None:
            return None

        curve = self.areal_capacity_curve

        return go.Scatter(
            x=curve["Areal Capacity (mAh/cm²)"],
            y=curve["Voltage (V)"],
            mode="lines",
            name=f"{self.name} Full-Cell",
            line=dict(color=COLOR_FULL_CELL, width=3, shape="spline"),
            customdata=self.areal_capacity_curve["Direction"],
            hovertemplate="<b>Full-Cell</b><br>" + "Capacity: %{x:.2f} mAh/cm²<br>" + "Voltage: %{y:.3f} V<br>" + "Direction: %{customdata}<extra></extra>",
        )

    @property
    def cathode(self):
        return self._cathode

    @property
    def anode(self):
        return self._anode

    @property
    def np_ratio_control_mode(self) -> NPRatioControlMode:
        """Get the current N/P ratio control mode."""
        return self._np_ratio_control_mode
    
    @property
    def electrode_orientation(self) -> ElectrodeOrientation:
        """
        Get the electrode orientation.

        Returns
        -------
        ElectrodeOrientation
            The orientation of the electrode.
        """
        return self._electrode_orientation
    
    @property
    def operating_voltage_window(self) -> Tuple[float, float]:
        """Operating voltage window (min, max) in volts."""
        return (
            self._operating_voltage_window[0],
            self._operating_voltage_window[1],
        )

    @property
    def maximum_operating_voltage(self) -> float:
        """Maximum operating voltage in volts."""
        return self._operating_voltage_window[1]

    @property
    def minimum_operating_voltage(self) -> float:
        """Minimum operating voltage in volts."""
        return self._operating_voltage_window[0]

    # Override datum setter to sync with child components and use decorator
    @DatumMixin.datum.setter
    @calculate_coordinates
    def datum(self, new_datum: Tuple[float, float, float]):
        """Shift entire layup so cathode datum becomes ``new_datum``.

        All components (cathode, anode, separators) are translated by the same
        (dx, dy, dz) so relative overhangs and spacing are preserved.

        Parameters
        ----------
        new_datum : tuple[float, float, float]
            Target cathode datum in mm.
        """
        self.validate_datum(new_datum)

        # Initialize _datum from cathode if not yet set
        if not hasattr(self, '_datum') or self._datum is None:
            self._datum = self.cathode._datum

        old = self.cathode.datum

        dx = new_datum[0] - old[0]
        dy = new_datum[1] - old[1]
        dz = new_datum[2] - old[2]

        # Shift cathode first
        self.cathode.datum = new_datum

        # Components to shift (if present)
        for comp_attr in ["anode", "_bottom_separator", "_top_separator"]:
            comp = getattr(self, comp_attr)
            cx, cy, cz = comp.datum
            comp.datum = (cx + dx, cy + dy, cz + dz)

        # Store own datum
        self._datum = (
            float(new_datum[0]) * MM_TO_M,
            float(new_datum[1]) * MM_TO_M,
            float(new_datum[2]) * MM_TO_M,
        )

    @cathode.setter
    @calculate_all_properties
    @propagating_setter()
    def cathode(self, cathode: Cathode):
        """Set the cathode and update dependent components."""
        # validate the type
        self.validate_type(cathode, Cathode, "Cathode")

        # if there is an anode, update its ranges
        if self._update_properties:
            self._update_anode_ranges(cathode)
            self._update_separator_sizes(cathode)
            self._update_anode_dimensions(cathode)

        # set the cathode to self
        self._cathode = cathode

    def _set_bottom_separator(self, bottom_separator: Separator):
        """Internal method to set the bottom separator with validation and parent management."""
        # validate the type
        self.validate_type(bottom_separator, Separator, "Bottom Separator")

        # if there is an anode, update its ranges
        if not self._update_properties:

            bottom_separator._datum = (
                self.cathode._datum[0],
                self.cathode._datum[1],
                bottom_separator._datum[2],
            )

        elif self._update_properties:

            bottom_separator._datum = (
                self._bottom_separator._datum[0],
                self._bottom_separator._datum[1],
                bottom_separator._datum[2],
            )

        # Clear parent reference on old separator if exists
        if hasattr(self, '_bottom_separator') and self._bottom_separator is not None:
            self._bottom_separator._set_parent(None)
        # assign to self
        self._bottom_separator = bottom_separator
        # Set parent reference on new separator
        bottom_separator._set_parent(self)

    def _set_top_separator(self, top_separator: Separator):
        """Internal method to set the top separator with validation and parent management."""
        # validate the type
        self.validate_type(top_separator, Separator, "Top Separator")
        
        # if there is an anode, update its ranges
        if not self._update_properties:
            top_separator.datum = (
                self.cathode.datum[0],
                self.cathode.datum[1],
                top_separator.datum[2],
            )
        elif self._update_properties:
            top_separator.datum = (
                self._top_separator.datum[0],
                self._top_separator.datum[1],
                top_separator.datum[2],
            )

        # Clear parent reference on old separator if exists
        if hasattr(self, '_top_separator') and self._top_separator is not None:
            self._top_separator._set_parent(None)
        # assign to self
        self._top_separator = top_separator
        # Set parent reference on new separator
        top_separator._set_parent(self)

    @anode.setter
    @calculate_all_properties
    @propagating_setter(deepcopy=True)
    def anode(self, anode: Anode):

        # validate type
        self.validate_type(anode, Anode, "Anode")

        # assign to self (decorator handles deepcopy and parent refs)
        self._anode = anode

        # Post-assignment logic operates on self._anode (the copy)
        if isinstance(self._anode.current_collector, _TapeCurrentCollector):
            self.cathode.current_collector.set_ranges_from_reference_bare_lengths(self._anode)

        # set the ranges on the anode current collector based on the cathode current collector
        self._anode.current_collector.set_ranges_from_reference(self.cathode.current_collector)

        # modify the anodes datum position
        if not self._update_properties:
            self._anode.datum = (self.cathode.datum[0], self.cathode.datum[1], self._anode.datum[2])
        else:
            self._anode.datum = (self._anode.datum[0], self._anode.datum[1], self._anode.datum[2])

        # if there is an anode, update its ranges
        if self._update_properties:
            self._update_separator_sizes(self._anode)

    @np_ratio.setter
    @calculate_all_properties
    def np_ratio(self, np_ratio: float) -> None:
        """
        Set the n/p ratio (anode to cathode capacity ratio) of the layup.

        Parameters
        ----------
        np_ratio : float
            Target n/p ratio (must be > 0)
        """
        if self._anode._is_anode_free:
            return  # N/P ratio is not applicable for anode-free designs
        self.validate_positive_float(np_ratio, "np_ratio")

        if self.np_ratio_control_mode == NPRatioControlMode.FIXED_CATHODE:
            new_anode_mass_loading = (np_ratio / self._np_ratio) * self.anode._mass_loading
            self._anode.mass_loading = new_anode_mass_loading * (KG_TO_MG / M_TO_CM**2)

        elif self.np_ratio_control_mode == NPRatioControlMode.FIXED_ANODE:
            new_cathode_mass_loading = (self._np_ratio / np_ratio) * self.cathode._mass_loading
            self._cathode.mass_loading = new_cathode_mass_loading * (KG_TO_MG / M_TO_CM**2)

        elif self.np_ratio_control_mode == NPRatioControlMode.FIXED_THICKNESS:
            
            # store the initial coating thicknesses
            initial_anode_thickness = self._anode.coating_thickness
            initial_cathode_thickness = self._cathode.coating_thickness
            total_thickness = initial_anode_thickness + initial_cathode_thickness

            # Store the maximum capacity
            _anode_max_cap = max(self._anode._areal_capacity_curve[:, 0])  # Ah/m²
            _cathode_max_cap = max(self._cathode._areal_capacity_curve[:, 0])

            # get the capacity per thickness for each electrode
            _anode_cap_per_thickness = _anode_max_cap / initial_anode_thickness
            _cathode_cap_per_thickness = _cathode_max_cap / initial_cathode_thickness

            # Target ratio (R) relates thicknesses through:
            # (A * t_a') / (C * t_c') = R  with  t_a' + t_c' = T
            # => t_a' = (R * C * T) / (A + R * C)
            R = np_ratio
            A = _anode_cap_per_thickness
            C = _cathode_cap_per_thickness
            T = total_thickness

            new_anode_thickness = (R * C * T) / (A + R * C)
            new_cathode_thickness = T - new_anode_thickness

            self._anode.coating_thickness = new_anode_thickness
            self._cathode.coating_thickness = new_cathode_thickness

    @np_ratio_control_mode.setter
    def np_ratio_control_mode(self, mode: NPRatioControlMode):

        if isinstance(mode, NPRatioControlMode):
            self._np_ratio_control_mode = mode
            return
        
        elif isinstance(mode, str):
            for enum_member in NPRatioControlMode:
                if mode.lower().replace(" ", "_") == enum_member.value:
                    self._np_ratio_control_mode = enum_member
                    return

    @operating_voltage_window.setter
    @recalculate("electrochemical_properties")
    def operating_voltage_window(self, value: Tuple[float, float]) -> None:
        """Set operating voltage window (min, max) in volts."""
        old_update_state = self._update_properties
        self._update_properties = False
        self.minimum_operating_voltage = value[0]
        self.maximum_operating_voltage = value[1]
        self._operating_voltage_window = (self._minimum_operating_voltage, self._maximum_operating_voltage)
        self._update_properties = old_update_state

    @minimum_operating_voltage.setter
    @recalculate("electrochemical_properties")
    def minimum_operating_voltage(self, value: float) -> None:

        range_min = min(self._minimum_operating_voltage_range)
        range_max = max(self._minimum_operating_voltage_range)
        
        if value is None:
            value = range_min

        # validate positive float
        self.validate_positive_float(value, "minimum_operating_voltage")
        
        # clamp to operating voltage range
        if value < range_min:
            self._minimum_operating_voltage = range_min
        elif value > range_max:
            self._minimum_operating_voltage = range_max
        else:
            self._minimum_operating_voltage = value

        if self._update_properties:
            self._operating_voltage_window = (
                self._minimum_operating_voltage,
                self._maximum_operating_voltage,
            )

    @maximum_operating_voltage.setter
    @recalculate("electrochemical_properties")
    def maximum_operating_voltage(self, value: float) -> None:

        # get the minimum and maximum of the operating voltage range
        range_min = min(self._maximum_operating_voltage_range)
        range_max = max(self._maximum_operating_voltage_range)
        
        # if value is None, set to max of range
        if value is None:
            value = range_max

        # validate positive float
        self.validate_positive_float(value, "maximum_operating_voltage")
        
        # clamp values to range
        self._maximum_operating_voltage = np.clip(value, range_min, range_max)

        if self._update_properties:

            self._operating_voltage_window = (
                self._minimum_operating_voltage,
                self._maximum_operating_voltage,
            )

        def voltage_objective(cutoff: float):
            """Calculate difference between target and actual maximum voltage.
        
            Parameters
            ----------
            cutoff : float
                Cathode formulation voltage cutoff to test.
                
            Returns
            -------
            float
                Difference between achieved max voltage and target.
            """
            # get the cathode with modified cutoff
            _cathode = deepcopy(self._cathode)
            _cathode._formulation.voltage_cutoff = cutoff
            _cathode.formulation = _cathode._formulation

            # compute the full-cell curve
            full_cell_curve = self._pair_with_anode(_cathode._areal_capacity_curve)[0]

            # get the max voltage of the full-cell curve
            max_voltage = full_cell_curve[:, 1].max()

            # calculate the difference
            difference = max_voltage - self._maximum_operating_voltage

            # return the difference from target
            return difference

        vow_min = min(self._cathode._formulation._voltage_operation_window)
        vow_max = max(self._cathode._formulation._voltage_operation_window)
        f_lo = voltage_objective(vow_min)
        f_hi = voltage_objective(vow_max)

        # Handle boundary conditions to avoid brentq failure from floating-point precision
        if abs(f_hi) <= 1e-10:
            optimal_cathode_cutoff = vow_max
        elif abs(f_lo) <= 1e-10:
            optimal_cathode_cutoff = vow_min
        elif f_lo * f_hi > 0:
            raise ValueError(
                f"Cannot achieve maximum operating voltage of {self._maximum_operating_voltage:.3f} V. "
                f"Achievable range is [{self._maximum_operating_voltage_range[0]:.3f}, "
                f"{self._maximum_operating_voltage_range[1]:.3f}] V"
            )
        else:
            optimal_cathode_cutoff = brentq(
                voltage_objective,
                vow_min,
                vow_max,
                xtol=1e-5,
                rtol=1e-5,
            )

        # set the cathode formulation voltage cutoff
        self._cathode._formulation.voltage_cutoff = optimal_cathode_cutoff
        self._cathode.formulation = self._cathode._formulation
        self._cathode = self._cathode

    @electrode_orientation.setter
    def electrode_orientation(self, electrode_orientation: ElectrodeOrientation) -> None:
        """
        Set the electrode orientation of the layup.

        When electrode_orientation is ElectrodeOrientation.TRANSVERSE, ensures the anode tab comes out the bottom
        by flipping the anode if it's not already flipped in the y direction.

        Parameters
        ----------
        electrode_orientation : ElectrodeOrientation
            The orientation of the electrode.
        """
        previous = getattr(self, "_electrode_orientation", None)

        if isinstance(electrode_orientation, ElectrodeOrientation):
            self._electrode_orientation = electrode_orientation

        elif isinstance(electrode_orientation, str):
            for enum_member in ElectrodeOrientation:
                if electrode_orientation.lower().replace(" ", "_") == enum_member.value:
                    self._electrode_orientation = enum_member

        else:
            # validate the type
            self.validate_type(electrode_orientation, ElectrodeOrientation, "electrode_orientation")

        # if electrode_orientation is ElectrodeOrientation.TRANSVERSE, check and adjust anode orientation
        if self._electrode_orientation == ElectrodeOrientation.TRANSVERSE:
            if not self._anode._flipped_y:
                self._anode._flip("y")
            if self._cathode._flipped_y:
                self._cathode._flip("y")
        elif self._electrode_orientation == ElectrodeOrientation.LONGITUDINAL:
            if self._anode._flipped_y:
                self._anode._flip("y")
            if self._cathode._flipped_y:
                self._cathode._flip("y")

        # the anode's tab is measured from the other end once the orientation
        # changes; setting the same orientation again leaves it where it is
        if self._electrode_orientation != previous:
            self._mirror_anode_tab()

    def _mirror_anode_tab(self) -> None:
        """Measure the anode's tab position from the foil's other end."""
        if hasattr(self._anode._current_collector, "_tab_position"):
            _distance_from_end = self._anode._current_collector._x_foil_length - self._anode._current_collector._tab_position
            self._anode._current_collector.tab_position = _distance_from_end * M_TO_MM

