# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Cylindrical battery cell implementation."""

from steer_opencell_design.Components.Containers.Cylindrical import CylindricalEncapsulation
from steer_opencell_design.Constructions.ElectrodeAssemblies.JellyRolls import WoundJellyRoll, FlatWoundJellyRoll
from steer_opencell_design.Materials.Electrolytes import Electrolyte
from steer_opencell_design.Constructions.Cells.Base import _Cell
from steer_opencell_design.Utils.Constants import DIMENSION_FIT_TOLERANCE_M
from steer_opencell_design.Utils.Validation import fit_diagnostic

from steer_core.Decorators.General import calculate_all_properties
from steer_core.Constants.Units import *
from steer_core.Mixins.Propagation import propagating_setter

from typing import Any, Dict, List, Optional, Tuple, Union
import warnings
import plotly.graph_objects as go


class CylindricalCell(_Cell):
    """Complete cylindrical battery cell (e.g., 18650, 21700, 4680 format). Combines a wound jelly roll with a cylindrical canister encapsulation and electrolyte."""

    _outline_shape = "cylinder"

    @property
    def outline_dimensions(self) -> Optional[Tuple[float, float, float]]:
        """``(diameter, height, diameter)`` in mm: the axis is the cell's height."""
        try:
            diameter = float(self.diameter)
            return (diameter, float(self.height), diameter)
        except (AttributeError, TypeError, ValueError):
            return None

    def __init__(
        self,
        reference_electrode_assembly: WoundJellyRoll,
        encapsulation: CylindricalEncapsulation,
        electrolyte: Electrolyte,
        operating_voltage_window: Tuple[float, float] = (None, None),
        electrolyte_overfill: float = 20,
        name: str = "Cylindrical Cell",
    ):
        """Create a cylindrical cell with wound jelly roll electrode assembly.

        Parameters
        ----------
        reference_electrode_assembly : WoundJellyRoll
            Electrochemical stack defining cell capacity and voltage behavior
        encapsulation : CylindricalEncapsulation
            Mechanical housing (canister, lid, terminals) defining external geometry
        electrolyte : Electrolyte
            Bulk electrolyte material with density and cost properties
        operating_voltage_window : Tuple[float, float]
            Operating voltage window (min_voltage, max_voltage) in volts
        electrolyte_overfill : float, optional
            Fractional overfill beyond pore volume (default: 20%)
        name : str, optional
            Display name for the cell (default: "Cylindrical Cell")
        n_electrode_assembly : int, optional
            Number of parallel electrode assemblies (default: 1)
        """
        
        super().__init__(
            reference_electrode_assembly=reference_electrode_assembly,
            encapsulation=encapsulation,
            n_electrode_assembly=1,
            electrolyte=electrolyte,
            electrolyte_overfill=electrolyte_overfill,
            operating_voltage_window=operating_voltage_window,
            name=name,
        )

        self._update_properties = True
        self._calculate_all_properties()

    def _calculate_all_properties(self) -> None:
        """Calculate all cell properties and position encapsulation."""
        self._make_assemblies()
        self._position_assemblies()
        super()._calculate_all_properties()
        self._position_encapsulation()
        self._validate_assembly_encapsulation_fit(self._reference_electrode_assembly, self._encapsulation)
        
    def _position_encapsulation(self) -> None:
        """Align encapsulation vertically to match jelly roll mid-point."""
        jelly_roll_mid_y_point = self._reference_electrode_assembly._mid_y_point
        encapsulation_mid_y_point = self._encapsulation._mid_y_point

        y_offset = jelly_roll_mid_y_point - encapsulation_mid_y_point

        self._encapsulation.datum = (
            self._encapsulation._datum[0] * M_TO_MM,
            (self._encapsulation._datum[1] + y_offset) * M_TO_MM,
            self._encapsulation._datum[2] * M_TO_MM,
        )

    def _get_cathode_terminal_y_position(self, encapsulation: CylindricalEncapsulation) -> float:
        """Extract cathode terminal connector Y position from encapsulation.
        
        Parameters
        ----------
        encapsulation : CylindricalEncapsulation
            Encapsulation to extract position from
            
        Returns
        -------
        float
            Minimum Y coordinate of cathode terminal connector (meters)
        """
        return encapsulation._cathode_terminal_connector._coordinates[:, 1].min()

    def _get_anode_terminal_y_position(self, encapsulation: CylindricalEncapsulation) -> float:
        """Extract anode terminal connector Y position from encapsulation.
        
        Parameters
        ----------
        encapsulation : CylindricalEncapsulation
            Encapsulation to extract position from
            
        Returns
        -------
        float
            Maximum Y coordinate of anode terminal connector (meters)
        """
        return encapsulation._anode_terminal_connector._coordinates[:, 1].max()

    def _is_within_tolerance(self, value1: float, value2: float, tolerance: float) -> bool:
        """Check if two values are within tolerance of each other.
        
        Parameters
        ----------
        value1 : float
            First value to compare
        value2 : float
            Second value to compare
        tolerance : float
            Maximum allowed difference
            
        Returns
        -------
        bool
            True if values are within tolerance
        """
        return abs(value1 - value2) <= tolerance

    def _validate_assembly_height_fit(
        self, 
        assembly: WoundJellyRoll, 
        encapsulation: CylindricalEncapsulation
    ) -> None:
        """Validate that assembly height fits within encapsulation height.
        
        Parameters
        ----------
        assembly : WoundJellyRoll
            Electrode assembly to validate
        encapsulation : CylindricalEncapsulation
            Encapsulation to validate against
        """
        if assembly._total_height > encapsulation._internal_height + DIMENSION_FIT_TOLERANCE_M:

            warnings.warn(
                f"Assembly height ({assembly.total_height} mm) exceeds "
                f"encapsulation internal height ({encapsulation.internal_height} mm). "
                "Please ensure compatibility."
            )

    def _validate_assembly_radius_fit(
        self, 
        assembly: WoundJellyRoll, 
        encapsulation: CylindricalEncapsulation
    ) -> None:
        """Validate that assembly radius fits within encapsulation radius.
        
        Parameters
        ----------
        assembly : WoundJellyRoll
            Electrode assembly to validate
        encapsulation : CylindricalEncapsulation
            Encapsulation to validate against
        """
        if assembly._radius > encapsulation._canister._inner_radius + DIMENSION_FIT_TOLERANCE_M:

            warnings.warn(
                f"Assembly radius ({assembly.radius} mm) exceeds "
                f"encapsulation internal radius ({encapsulation._canister.inner_radius} mm). "
                "Please ensure compatibility."
            )

    def _fit_diagnostics(self) -> List[Dict[str, Any]]:
        """The jelly roll against the can's internal height and radius.

        The same comparisons, and the same 2 mm ``DIMENSION_FIT_TOLERANCE_M``,
        as the ``UserWarning`` from ``_validate_assembly_height_fit`` and
        ``_validate_assembly_radius_fit`` (a roll and can that are equal up to
        floating-point rounding, as in the NMC811 reference cell, fit). Unlike
        the warning, a diagnostic is structured and is also reported for an
        overlap within the tolerance.
        """
        assembly = self._reference_electrode_assembly
        encapsulation = self._encapsulation
        diagnostics = [
            fit_diagnostic(
                "assembly_height_exceeds_can",
                "reference_electrode_assembly",
                "height",
                assembly._total_height * M_TO_MM,
                encapsulation._internal_height * M_TO_MM,
            ),
            fit_diagnostic(
                "assembly_radius_exceeds_can",
                "reference_electrode_assembly",
                "radius",
                assembly._radius * M_TO_MM,
                encapsulation._canister._inner_radius * M_TO_MM,
            ),
        ]
        return [diagnostic for diagnostic in diagnostics if diagnostic is not None]

    def _validate_assembly_encapsulation_fit(
        self, 
        assembly: WoundJellyRoll, 
        encapsulation: CylindricalEncapsulation
    ) -> None:
        """Validate that assembly fits within encapsulation and tabs align with terminals.
        
        Parameters
        ----------
        assembly : WoundJellyRoll
            Electrode assembly to validate
        encapsulation : CylindricalEncapsulation
            Encapsulation to validate against
        """
        self._validate_assembly_height_fit(assembly, encapsulation)
        self._validate_assembly_radius_fit(assembly, encapsulation)

    def _check_assembly_dimensions(self, assembly: WoundJellyRoll) -> None:
        """Validate assembly dimensions against current encapsulation.
        
        Parameters
        ----------
        assembly : WoundJellyRoll
            Assembly to validate
        """
        self._validate_assembly_encapsulation_fit(assembly, self._encapsulation)

    def _check_encapsulation_dimensions(self, encapsulation: CylindricalEncapsulation) -> None:
        """Validate encapsulation dimensions against current assembly.
        
        Parameters
        ----------
        encapsulation : CylindricalEncapsulation
            Encapsulation to validate
        """
        self._validate_assembly_encapsulation_fit(self._reference_electrode_assembly, encapsulation)

    def fit_assembly_radius_to_canister(self) -> None:
        """Resize the jelly roll radius to match the canister inner radius."""
        target_radius = self._encapsulation._canister.inner_radius
        self._reference_electrode_assembly.radius = target_radius
        self.reference_electrode_assembly = self._reference_electrode_assembly
        return self
    
    def _container_reference(self) -> None:
        """Nothing beyond the canister: a sweep fills it (no clearance)."""
        return None

    def fit_assemblies_to_container(self, reference: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
        """Resize the jelly roll to the canister, keeping the canister.

        The roll's radius is set to the canister's inner radius less the radial
        clearance in ``reference`` (``{"radius": mm}``; none given: no
        clearance, as ``fit_assembly_radius_to_canister``), which re-solves
        the electrode length with the roll's ``radius`` setter. A roll already
        at that radius is left as it is. The height (the electrode width) is a
        design choice and is not changed. The solver stops within its own
        tolerance, so the roll can end a few micrometres larger than the
        target; the cell's ``geometry_diagnostics`` report any overlap with the
        canister.
        """
        cavity = self._encapsulation._canister.inner_radius
        target = cavity - (reference or {}).get("radius", 0.0)
        assembly = self._reference_electrode_assembly
        if assembly.radius != target:
            assembly.radius = target
            self.reference_electrode_assembly = assembly
        return [self._fit_record("radius", self._reference_electrode_assembly.radius, target, cavity)]

    def fit_assembly_height_to_canister(self) -> None:
        """Resize the jelly roll height to match the canister internal height."""
        target_height = self._encapsulation.internal_height
        self._reference_electrode_assembly.height = target_height
        self.reference_electrode_assembly = self._reference_electrode_assembly
        return self
    
    def fit_encapsulation_radius_to_assembly(self, clearance: float = 0) -> None:
        """Fit the encapsulation radius to the electrode assembly.
        
        Delegates to CylindricalEncapsulation.fit_radius() using the reference
        electrode assembly.
        
        Parameters
        ----------
        clearance : float, optional
            Additional clearance in mm (default: 0)
        """
        self._encapsulation.fit_radius(self._reference_electrode_assembly, clearance)
        self._position_encapsulation()
    
    def fit_encapsulation_height_to_assembly(self, clearance: float = 0) -> None:
        """Fit the encapsulation internal height to the electrode assembly.
        
        Delegates to CylindricalEncapsulation.fit_height() using the reference
        electrode assembly.
        
        Parameters
        ----------
        clearance : float, optional
            Additional clearance in mm (default: 0)
        """
        self._encapsulation.fit_height(self._reference_electrode_assembly, clearance)
        self._position_encapsulation()

    def plot_top_down_view(self, **kwargs) -> go.Figure:
        """Generate top down view plot showing encapsulation and jelly roll cross-section.
        
        Parameters
        ----------
        **kwargs
            Additional layout options (paper_bgcolor, plot_bgcolor, title, etc.)
            
        Returns
        -------
        go.Figure
            Plotly figure with combined encapsulation and jelly roll traces
        """
        encapsulation_plot = self._encapsulation.plot_side_view()
        jellyroll_plot = self._reference_electrode_assembly.plot_top_down_view()
        encapsulation_traces = encapsulation_plot['data']
        jellyroll_traces = jellyroll_plot['data']
        traces = encapsulation_traces + jellyroll_traces

        figure = go.Figure(data=traces)

        return self.apply_plot_layout(
            figure,
            defaults={
                "xaxis": self.SCHEMATIC_X_AXIS,
                "yaxis": self.SCHEMATIC_Y_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )

    def plot_cross_section(self, **kwargs) -> go.Figure:
        """Generate cross-section view showing the spiral winding and canister."""

        spiral_plot = self._reference_electrode_assembly.plot_spiral()
        spiral_traces = spiral_plot['data']
        encapsulation_trace = self._encapsulation._canister.top_down_cross_section_trace
        traces = spiral_traces + (encapsulation_trace,)

        figure = go.Figure(data=traces)

        return self.apply_plot_layout(
            figure,
            defaults={
                "xaxis": self.SCHEMATIC_X_AXIS,
                "yaxis": self.SCHEMATIC_Y_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )
        
    @property
    def radius(self) -> float:
        """Get the cell outer radius in mm."""
        assembly_radius = self._reference_electrode_assembly.radius
        encapsulation_radius = self._encapsulation.radius
        max_radius = max(assembly_radius, encapsulation_radius)
        return max_radius
    
    @staticmethod
    def _shifted_range(
        cell_value: float, parts: Tuple[Tuple[float, Tuple[float, float]], ...]
    ) -> Tuple[float, float]:
        """The cell values (min, max) a delta setter can reach.

        The radius and height setters move every part by the same amount as the
        cell, so a part sitting ``offset = cell_value - part_value`` inside the
        cell can reach a cell value of its own range shifted by that offset (the
        can sits ~0.4 mm outside a Tesla 4680's jelly roll, so the roll's minimum
        of 6.94 mm means a cell minimum of ~7.31 mm). The cell's range is where
        every part's shifted range overlaps. ``parts`` is
        ``((part_value, (part_min, part_max)), ...)``.
        """
        low = max(part_min + cell_value - value for value, (part_min, _) in parts)
        high = min(part_max + cell_value - value for value, (_, part_max) in parts)
        return (low, high)

    @property
    def radius_range(self) -> Tuple[float, float]:
        """The cell radii (min, max) in mm the radius setter can reach."""
        assembly = self._reference_electrode_assembly
        encapsulation = self._encapsulation
        return self._shifted_range(
            self.radius,
            (
                (assembly.radius, assembly.radius_range),
                (encapsulation.radius, encapsulation.radius_range),
            ),
        )

    @property
    def radius_hard_range(self) -> Tuple[float, float]:
        """The hard limits for cell radius in mm: nothing outside the achievable
        range can be built, so the hard range is that range."""
        return self.radius_range
    
    @property
    def diameter(self) -> float:
        """Get the cell outer diameter in mm."""
        return self.radius * 2
    
    @property
    def diameter_range(self) -> Tuple[float, float]:
        """Get the valid range for cell diameter in mm."""
        radius_range = self.radius_range
        return (radius_range[0] * 2, radius_range[1] * 2)
    
    @property
    def diameter_hard_range(self) -> Tuple[float, float]:
        """The hard limits for cell diameter in mm (twice the radius limits)."""
        min_radius, max_radius = self.radius_hard_range
        return (min_radius * 2, max_radius * 2)

    @property
    def height(self) -> float:
        """Get the cell height in mm."""
        assembly_height = self._reference_electrode_assembly.height
        encapsulation_height = self._encapsulation.canister.height
        max_height = max(assembly_height, encapsulation_height)
        return max_height
    
    @property
    def height_range(self) -> Tuple[float, float]:
        """The cell heights (min, max) in mm the height setter can reach."""
        assembly = self._reference_electrode_assembly
        encapsulation = self._encapsulation
        return self._shifted_range(
            self.height,
            (
                (assembly.height, assembly.height_range),
                (encapsulation.height, encapsulation.height_range),
            ),
        )

    @property
    def height_hard_range(self) -> Tuple[float, float]:
        """The hard limits for cell height in mm: the achievable range."""
        return self.height_range

    @property
    def reference_electrode_assembly(self) -> WoundJellyRoll:
        """Get the reference wound jelly roll electrode assembly."""
        return self._reference_electrode_assembly
    
    @property
    def encapsulation(self) -> CylindricalEncapsulation:
        """Get the cylindrical encapsulation."""
        return self._encapsulation
    
    @property
    def n_electrode_assembly(self) -> int:
        """Get the number of electrode assemblies (always 1 for cylindrical)."""
        return 1

    @radius.setter
    def radius(self, value: float) -> None:
        current_radius = self.radius
        radius_diff = value - current_radius
        self._reference_electrode_assembly.radius = self._reference_electrode_assembly.radius + radius_diff
        self._encapsulation.radius = self._encapsulation.radius + radius_diff
        self.reference_electrode_assembly = self.reference_electrode_assembly

    @diameter.setter
    def diameter(self, value: float) -> None:
        self.validate_positive_float(value, "Diameter")
        self.radius = value / 2

    @height.setter
    def height(self, value: float) -> None:
        current_height = self.height
        height_diff = value - current_height
        self._reference_electrode_assembly.height = self._reference_electrode_assembly.height + height_diff
        self._encapsulation.height = self._encapsulation.height + height_diff
        self.reference_electrode_assembly = self.reference_electrode_assembly

    @reference_electrode_assembly.setter
    @calculate_all_properties
    @propagating_setter()
    def reference_electrode_assembly(self, value: Union[WoundJellyRoll, FlatWoundJellyRoll]) -> None:
        """Set reference electrode assembly with validation.
        
        If a FlatWoundJellyRoll is provided, the cell will be automatically converted
        to a PrismaticCell with a transverse connector orientation encapsulation.
        
        Parameters
        ----------
        value : Union[WoundJellyRoll, FlatWoundJellyRoll]
            New electrode assembly to set. If FlatWoundJellyRoll, cell converts to PrismaticCell.
        """
        self.validate_type(value, (WoundJellyRoll, FlatWoundJellyRoll), "reference_electrode_assembly")
        
        # If FlatWoundJellyRoll is provided, convert to PrismaticCell
        if isinstance(value, FlatWoundJellyRoll):
            self._convert_to_prismatic_cell(value)
            return
        
        self._reference_electrode_assembly = value
    
    def _convert_to_prismatic_cell(self, flat_jelly_roll: FlatWoundJellyRoll) -> None:
        """Convert this CylindricalCell to a PrismaticCell with the given FlatWoundJellyRoll.
        
        Parameters
        ----------
        flat_jelly_roll : FlatWoundJellyRoll
            The flat wound jelly roll to use as the reference electrode assembly
        """
        from steer_opencell_design.Components.Containers.Prismatic import PrismaticEncapsulation, ConnectorOrientation
        from steer_opencell_design.Constructions.Cells.PrismaticCell import PrismaticCell
        
        # Convert encapsulation to PrismaticEncapsulation
        prismatic_encapsulation = PrismaticEncapsulation.from_cylindrical(self._encapsulation)
        prismatic_encapsulation.connector_orientation = ConnectorOrientation.TRANSVERSE

        # fit the prismatic container to the jelly roll
        prismatic_encapsulation.fit_to_electrode_assembly(flat_jelly_roll)
        
        # Create new PrismaticCell with the flat jelly roll
        new_cell = PrismaticCell(
            reference_electrode_assembly=flat_jelly_roll,
            n_electrode_assembly=1,
            encapsulation=prismatic_encapsulation,
            electrolyte=self._electrolyte,
            operating_voltage_window=self._operating_voltage_window,
            electrolyte_overfill=self._electrolyte_overfill,
            name=self._name,
        )
        
        # Copy all attributes from new cell to self (in-place conversion)
        self.__class__ = PrismaticCell
        self.__dict__.update(new_cell.__dict__)
        
        # Restore parent references so children point to self, not new_cell
        self._restore_child_parent_refs()

    @encapsulation.setter
    @calculate_all_properties
    @propagating_setter()
    def encapsulation(self, value) -> None:
        """Set encapsulation with validation. Automatically converts cell type if encapsulation type changes.
        
        Parameters
        ----------
        value : _Container
            New encapsulation to set. Can be any container type (Prismatic, Pouch, Cylindrical).
            If type differs from current cell type, cell will be automatically converted.
        """
        self.validate_type(value, CylindricalEncapsulation, "encapsulation")
        self._encapsulation = value

    @property
    def n_electrode_assembly_range(self) -> Tuple[int, int]:
        """Cylindrical cells hold exactly one electrode assembly."""
        return (1, 1)

    @property
    def n_electrode_assembly_hard_range(self) -> Tuple[int, int]:
        return (1, 1)

    @n_electrode_assembly.setter
    def n_electrode_assembly(self, value: int) -> None:
        """Set number of electrode assemblies with validation.
        
        Parameters
        ----------
        value : int
            Number of parallel electrode assemblies (must be 1 for cylindrical cells)
        """
        if value != 1:
            raise ValueError("Cylindrical cells can only have 1 electrode assembly.")
        
        self._n_electrode_assembly = value

