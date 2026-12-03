# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Pouch (soft-pack) battery cell implementation."""

from steer_opencell_design.Components.Containers.Pouch import PouchEncapsulation
from steer_opencell_design.Constructions.ElectrodeAssemblies.Stacks import ZFoldStack, PunchedStack
from steer_opencell_design.Constructions.ElectrodeAssemblies.JellyRolls import FlatWoundJellyRoll
from steer_opencell_design.Materials.Electrolytes import Electrolyte
from steer_opencell_design.Constructions.Cells.Base import _Cell
from steer_opencell_design.Components.Electrodes import Cathode, Anode
from steer_opencell_design.Components.Separators import Separator

from steer_core.Decorators.General import calculate_all_properties, calculate_bulk_properties, recalculate
from steer_core.Constants.Units import *
from steer_core.Mixins.Propagation import propagating_setter

from typing import Any, Dict, List, Optional, Tuple
import math
import warnings
import plotly.graph_objects as go
import numpy as np


class PouchCell(_Cell):
    """Pouch (soft-pack) battery cell. Combines stacked electrode assemblies with laminate film encapsulation, terminals, and electrolyte."""

    _outline_shape = "box"

    @property
    def outline_dimensions(self) -> Optional[Tuple[float, float, float]]:
        """Outer ``(width, height, thickness)`` in mm (tabs excluded)."""
        try:
            return (float(self.width), float(self.height), float(self.thickness))
        except (AttributeError, TypeError, ValueError):
            return None

    def __init__(
        self,
        reference_electrode_assembly: ZFoldStack | PunchedStack | FlatWoundJellyRoll,
        n_electrode_assembly: int,
        encapsulation: PouchEncapsulation,
        electrolyte: Electrolyte,
        operating_voltage_window: Tuple[float, float] = (None, None),
        side_seal_thickness: float = 5,
        top_seal_thickness: float = 5,
        bottom_seal_thickness: float = 5,
        clipped_tab_length: float = None,
        electrolyte_overfill: float = 20,
        name: str = "Pouch Cell",
    ):
        """Create a pouch cell with stacked electrode assembly.

        Parameters
        ----------
        reference_electrode_assembly : ZFoldStack | PunchedStack | FlatWoundJellyRoll
            Electrochemical assembly defining cell capacity and voltage behavior.
            A flat wound jelly roll must already carry aligned notches.
        encapsulation : PouchEncapsulation
            Mechanical housing (canister, lid, terminals) defining external geometry
        electrolyte : Electrolyte
            Bulk electrolyte material with density and cost properties
        operating_voltage_window : Tuple[float, float]
            Operating voltage window (min_voltage, max_voltage) in volts
        electrolyte_overfill : float, optional
            Fractional overfill beyond pore volume (default: 0.2 = 20%)
        name : str, optional
            Display name for the cell (default: "Pouch Cell")
        n_electrode_assembly : int, optional
            Number of parallel electrode assemblies (default: 1)
        """
        
        super().__init__(
            reference_electrode_assembly=reference_electrode_assembly,
            encapsulation=encapsulation,
            n_electrode_assembly=n_electrode_assembly,
            electrolyte=electrolyte,
            electrolyte_overfill=electrolyte_overfill,
            operating_voltage_window=operating_voltage_window,
            name=name,
        )

        self.side_seal_thickness = side_seal_thickness
        self.top_seal_thickness = top_seal_thickness
        self.bottom_seal_thickness = bottom_seal_thickness
        self.clipped_tab_length = clipped_tab_length

        self._update_properties = True
        self._calculate_all_properties()

    def _calculate_all_properties(self) -> None:
        """Calculate all cell properties and position encapsulation."""
        self._make_assemblies()
        self._clip_tabs()
        self._position_assemblies()
        self._calculate_encapsulation_properties()
        super()._calculate_all_properties()

    def _calculate_encapsulation_properties(self) -> None:
        """Calculate and update all encapsulation-related properties.
        
        Orchestrates terminal positioning, encapsulation sizing, positioning,
        and hot-pressing operations in the correct sequence.
        """
        self._position_terminals()
        self._size_encapsulation()
        self._position_encapsulation()
        self._hot_press_encapsulation()

    def _terminal_tab_width(self, electrode_name: str):
        """The width (m) of an electrode's tab, which bounds its terminal; None
        when the assembly has no single tab width (e.g. a wound roll's notches)."""
        assemblies = getattr(self, "_electrode_assemblies", None) or [self._reference_electrode_assembly]
        reader = getattr(assemblies[0], "tab_stack_width", None)
        return reader(electrode_name) if reader is not None else None

    def _position_terminals(self) -> None:
        """Sit each terminal on its electrode's tab, centered across the assemblies.

        The assembly owns where its tab is and which edge it leaves from: a
        stack has one punched tab per collector, a flat-wound jelly roll has a
        stack of aligned notches whose physical x only the wound geometry
        knows. Asking ``tab_stack_x`` / ``tab_extends_positive_y`` keeps that
        difference where it belongs and leaves this method shape-agnostic.
        """
        assembly = self._electrode_assemblies[0]

        # Centered across the assemblies: the terminal is welded to the whole
        # stack of them, not to the first one.
        avg_assembly_z = np.mean(
            [each._datum[2] for each in self._electrode_assemblies]
        )

        for electrode_name in ("cathode", "anode"):
            terminal = getattr(self._encapsulation, f"_{electrode_name}_terminal")

            # a terminal is never wider than the tab it is welded to
            tab_width = getattr(assembly, "tab_stack_width", None)
            if tab_width is not None:
                terminal._fit_to_tab(tab_width(electrode_name))

            position_x = assembly.tab_stack_x(electrode_name)

            # Butt the terminal onto the tab: its near edge meets the tab tip,
            # so its center sits half a terminal beyond it. The assembly owns
            # where that tip is -- a punched tab stands at its full cut height,
            # a wound roll's notch stack only at the fraction winding leaves
            # uncrumpled -- and reading the cut height for both floated a
            # roll's terminal clear of the tab it is welded to, by more as the
            # tab was clipped longer.
            half_terminal = terminal._length / 2
            tip_y = assembly.tab_tip_y(electrode_name)
            if assembly.tab_extends_positive_y(electrode_name):
                position_y = tip_y + half_terminal
            else:
                position_y = tip_y - half_terminal

            terminal.datum = (
                position_x * M_TO_MM,
                position_y * M_TO_MM,
                avg_assembly_z * M_TO_MM,
            )

        self._encapsulation._terminals_positioned = True
        self._encapsulation._calculate_volume()

    def _seal_offset_y(self) -> float:
        """How far the film sits above the assembly it wraps, in meters.

        The pouch is as tall as the assembly plus both seals, and the cavity
        holding the assembly is centered on the assembly. So whenever the two
        seals differ, the film has to sit off-center by half that difference
        for each margin to come out at its own thickness.

        Without it the film stayed centered and the leftover split evenly, so
        both seals rendered as their mean: setting 1 mm and 5 mm drew 3 mm and
        3 mm, and 1 mm and 9 mm drew 5 mm and 5 mm. The numbers were right, the
        geometry was not, and the two seals looked welded together.

        A method rather than a property on purpose: the Database Explorer
        discovers a cell's float properties reflectively, and a leading
        underscore does not exempt them, so as a property this would surface
        in the UI as one of the cell's own quantities.
        """
        return (self._top_seal_thickness - self._bottom_seal_thickness) / 2

    def _position_encapsulation(self) -> None:
        """Center the pouch on its assembly, then offset it for unequal seals.

        The base implementation centers the encapsulation on the assembly,
        which is only the whole answer when the seals match. See
        :meth:`_seal_offset_y`.
        """
        super()._position_encapsulation()

        offset = self._seal_offset_y()
        if offset:
            datum_x, datum_y, datum_z = self._encapsulation.datum
            self._encapsulation.datum = (
                datum_x,
                datum_y + offset * M_TO_MM,
                datum_z,
            )

    def _hot_press_encapsulation(self) -> None:
        """Apply hot-pressing to top and bottom laminate sheets.
        
        Creates indentation cavities in both laminates to accommodate the electrode
        assembly stack. The cavity depth is half the total stack thickness, width
        matches the layup width, and height accounts for seal thicknesses. Top
        laminate is pressed inward (negative depth), bottom laminate outward
        (positive depth).
        """
        ref_assembly = self._reference_electrode_assembly
        _hot_press_depth_thickness = ref_assembly._thickness * self._n_electrode_assembly / 2
        _hot_press_width = ref_assembly.width * MM_TO_M
        _hot_press_height = self._encapsulation._top_laminate._height - self._top_seal_thickness - self._bottom_seal_thickness

        # The cavity datum is an offset from the film's own datum, and
        # _position_encapsulation has already moved the film by _seal_offset_y.
        # Subtracting it back keeps the cavity on the assembly, so the film --
        # not the pocket -- is what carries the seal asymmetry.
        _datum_x, _datum_y = ref_assembly.footprint_datum_xy
        _datum = (_datum_x, _datum_y - self._seal_offset_y())

        self._encapsulation._top_laminate._set_hot_press_state(
            -_hot_press_depth_thickness,
            _hot_press_width,
            _hot_press_height,
            _datum
        )

        self._encapsulation._bottom_laminate._set_hot_press_state(
            _hot_press_depth_thickness,
            _hot_press_width,
            _hot_press_height,
            _datum
        )

        self._encapsulation._top_laminate._calculate_coordinates()
        self._encapsulation._bottom_laminate._calculate_coordinates()

    def _size_encapsulation(self) -> None:
        """Calculate and set encapsulation dimensions.
        
        Determines the required width, height, and thickness of the encapsulation
        based on the electrode assembly dimensions plus seal thicknesses. Height is
        the larger of the current collector foil extents and the layup height
        (which accounts for separator overhang), width includes side seals, and
        thickness accounts for the stack and laminate thicknesses.
        """
        _foil_extent_y = self._electrode_assemblies[0].foil_extent_y

        ref_assembly = self._reference_electrode_assembly
        _assembly_height = ref_assembly.height * MM_TO_M
        _encapsulation_height = max(_foil_extent_y, _assembly_height) + self._top_seal_thickness + self._bottom_seal_thickness

        _encapsulation_width = ref_assembly.width * MM_TO_M + 2 * self._side_seal_thickness
        _encapsulation_thickness = ref_assembly._thickness * self._n_electrode_assembly + self._encapsulation._top_laminate._thickness + self._encapsulation._bottom_laminate._thickness

        encapsulation_width = _encapsulation_width * M_TO_MM
        encapsulation_height = _encapsulation_height * M_TO_MM
        encapsulation_thickness = _encapsulation_thickness * M_TO_MM

        with self._encapsulation.batch_updates():
            self._encapsulation.width = encapsulation_width
            self._encapsulation.height = encapsulation_height
            self._encapsulation.thickness = encapsulation_thickness

    def plot_side_view(self, **kwargs) -> go.Figure:
        """Get side view figure of the pouch cell.

        Parameters
        ----------
        kwargs : dict
            Additional keyword arguments for figure customization

        Returns
        -------
        go.Figure
            Plotly figure object representing the side view of the pouch cell
        """
        figure = go.Figure()

        traces = []

        for i, assembly in enumerate(self.electrode_assemblies):
            assembly_traces = assembly.plot_side_view().data
            # Only show legend for first assembly
            if i > 0:
                for trace in assembly_traces:
                    trace.showlegend = False
            traces.extend(assembly_traces)

        encapsulation_traces = self.encapsulation.plot_side_view().data
        traces.extend(encapsulation_traces)

        figure.add_traces(traces)

        return self.apply_plot_layout(
            figure,
            defaults={
                "xaxis": self.SCHEMATIC_Y_AXIS,
                "yaxis": self.SCHEMATIC_Z_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )
    
    def plot_top_down_view(self, opacity = 0.3, **kwargs) -> go.Figure:
        """Get top-down view figure of the pouch cell.

        Parameters
        ----------
        opacity : float
            Opacity level for all traces (0.0 to 1.0)
        kwargs : dict
            Additional keyword arguments for figure customization

        Returns
        -------
        go.Figure
            Plotly figure object representing the top-down view of the pouch cell
        """
        figure = go.Figure()

        traces = []

        # Ask the ASSEMBLY, not its layup (parity with PrismaticCell). A stack
        # delegates straight back to the layup, so its figure is unchanged; a
        # jelly roll draws its pressed racetrack instead of the 3.2 m unwound
        # laminate, which is not a top-down view of anything the pouch contains.
        first_assembly = self._electrode_assemblies[0]
        assembly_traces = first_assembly.plot_top_down_view(opacity=opacity).data
        traces.extend(assembly_traces)

        encapsulation_traces = self.encapsulation.plot_top_down_view().data
        
        # Apply opacity only to encapsulation traces
        for trace in encapsulation_traces:
            self.adjust_trace_opacity(trace, opacity)
        
        traces.extend(encapsulation_traces)

        figure.add_traces(traces)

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
    def side_seal_thickness(self) -> float:
        """Get side seal thickness."""
        return self._side_seal_thickness * M_TO_MM
    
    @property
    def side_seal_thickness_range(self) -> Tuple[float, float]:
        """Get the valid range for side seal thickness in mm."""
        return (0.1, 20.0)
    
    @property
    def side_seal_thickness_hard_range(self) -> Tuple[float, float]:
        """Get the hard limit range for side seal thickness in mm."""
        return (0.1, 50.0)
    
    @property
    def top_seal_thickness(self) -> float:
        """Get top seal thickness."""
        return self._top_seal_thickness * M_TO_MM
    
    @property
    def top_seal_thickness_range(self) -> Tuple[float, float]:
        """Get the valid range for top seal thickness in mm."""
        return (0.1, 20.0)
    
    @property
    def top_seal_thickness_hard_range(self) -> Tuple[float, float]:
        """Get the hard limit range for top seal thickness in mm."""
        return (0.1, 50.0)
    
    @property
    def bottom_seal_thickness(self) -> float:
        """Get bottom seal thickness."""
        return self._bottom_seal_thickness * M_TO_MM
    
    @property
    def bottom_seal_thickness_range(self) -> Tuple[float, float]:
        """Get the valid range for bottom seal thickness in mm."""
        return (0.1, 20.0)
    
    @property
    def bottom_seal_thickness_hard_range(self) -> Tuple[float, float]:
        """Get the hard limit range for bottom seal thickness in mm."""
        return (0.1, 50.0)

    def _container_reference(self) -> Optional[float]:
        """The cell thickness: what a pouch cell holds (see ``fit_assemblies_to_container``)."""
        return self.thickness

    def fit_assemblies_to_container(self, reference: Optional[float] = None) -> List[Dict[str, Any]]:
        """Keep the cell thickness at ``reference`` mm, changing the assemblies.

        A pouch is sized from its assemblies, so the thickness to hold is given
        (from ``_container_reference``; a sweep passes the baseline's). The thickness
        change is shared over the ``n_electrode_assembly`` assemblies, as in the
        ``thickness`` setter, and then:

        - Stack: the most whole layers for which the cell is no thicker than
          ``reference`` (the ``thickness`` setter instead rounds to the nearest
          layer, which can be thicker).
        - Flat-wound roll: the electrode length is re-solved with the roll's
          ``thickness`` setter; the solver stops within its own tolerance, so
          the cell can end a few micrometres thicker.
        """
        if reference is None:
            raise ValueError("A pouch cell holds its thickness: give the thickness to keep, in mm.")
        target = float(reference)
        assembly = self._reference_electrode_assembly
        assembly_target = assembly.thickness + (target - self.thickness) / self._n_electrode_assembly
        if isinstance(assembly, FlatWoundJellyRoll):
            if self.thickness != target:
                assembly.thickness = assembly_target
                self.reference_electrode_assembly = assembly
        else:
            base, per_layer = assembly._compute_thickness_components()
            estimate = math.floor((assembly_target * MM_TO_M - base) / per_layer)
            self._fit_stack_layers(estimate, lambda: self.thickness <= target)
        return [self._fit_record("thickness", self.thickness, target, target)]

    @property
    def reference_electrode_assembly(self) -> ZFoldStack | PunchedStack | FlatWoundJellyRoll:
        """Get reference electrode assembly."""
        return self._reference_electrode_assembly
    
    @property
    def encapsulation(self) -> PouchEncapsulation:
        """Get encapsulation."""
        return self._encapsulation
    
    @property
    def clipped_tab_length(self) -> Optional[float]:
        """Get clipped tab length in mm, or None when the tabs are unclipped.

        The setter accepts None (the constructor's default) and ``_clip_tabs``
        treats it as "leave the tabs alone", so a pouch can legitimately have no
        clip length -- including any cell converted from another form factor,
        which cannot supply one it never had. Report that rather than raising on
        the arithmetic.
        """
        clipped = self._effective_clipped_tab_length()
        return None if clipped is None else clipped * M_TO_MM
    
    @property
    def clipped_tab_length_range(self) -> Tuple[float, float]:
        """Get valid range for clipped tab length.
        
        Returns
        -------
        Tuple[float, float]
            (min, max) clipped tab length in mm. Maximum is limited by the
            shortest free (uncoated) tab length among cathode and anode.
        """
        ref_assembly = self._reference_electrode_assembly
        _cathode_cc = ref_assembly._layup._cathode._current_collector
        _cathode_tab_length = _cathode_cc._tab_height
        _cathode_coated_tab_length = _cathode_cc._coated_tab_height
        _free_cathode_tab_length = _cathode_tab_length - _cathode_coated_tab_length
        
        _anode_cc = ref_assembly._layup._anode._current_collector
        _anode_tab_length = _anode_cc._tab_height
        _anode_coated_tab_length = _anode_cc._coated_tab_height
        _free_anode_tab_length = _anode_tab_length - _anode_coated_tab_length
        
        max_clipped_tab_length = min(_free_cathode_tab_length, _free_anode_tab_length) * M_TO_MM
        return (0.0, max_clipped_tab_length)

    @property
    def height(self) -> float:
        """Get the total cell height in mm (assembly + seals)."""
        assembly_height = self._reference_electrode_assembly.height
        top_seal_height = self.top_seal_thickness
        bottom_seal_height = self.bottom_seal_thickness
        total_height = assembly_height + top_seal_height + bottom_seal_height
        return total_height
    
    @property
    def height_range(self) -> float:
        """Get the valid range for cell height in mm."""
        assembly_height_range = self._reference_electrode_assembly.height_range
        top_seal_height = self.top_seal_thickness
        bottom_seal_height = self.bottom_seal_thickness
        min_height = assembly_height_range[0] + top_seal_height + bottom_seal_height
        max_height = assembly_height_range[1] + top_seal_height + bottom_seal_height
        return (min_height, max_height)
    
    @property
    def height_hard_range(self) -> float:
        """Get the hard limit range for cell height in mm."""
        assembly_height_hard_range = self._reference_electrode_assembly.height_hard_range
        top_seal_height = self.top_seal_thickness
        bottom_seal_height = self.bottom_seal_thickness
        min_height = assembly_height_hard_range[0] + top_seal_height + bottom_seal_height
        max_height = assembly_height_hard_range[1] + top_seal_height + bottom_seal_height
        return (min_height, max_height)
    
    @property
    def width(self) -> float:
        """Get the total cell width in mm (assembly + side seals)."""
        assembly_width = self._reference_electrode_assembly.width
        side_seal_width = 2 * self.side_seal_thickness
        total_width = assembly_width + side_seal_width
        return total_width
    
    @property
    def width_range(self) -> float:
        """Get the valid range for cell width in mm."""
        assembly_width_range = self._reference_electrode_assembly.width_range
        side_seal_width = 2 * self.side_seal_thickness
        min_width = assembly_width_range[0] + side_seal_width
        max_width = assembly_width_range[1] + side_seal_width
        return (min_width, max_width)
    
    @property
    def width_hard_range(self) -> float:
        """Get the hard limit range for cell width in mm."""
        assembly_width_hard_range = self._reference_electrode_assembly.width_hard_range
        side_seal_width = 2 * self.side_seal_thickness
        min_width = assembly_width_hard_range[0] + side_seal_width
        max_width = assembly_width_hard_range[1] + side_seal_width
        return (min_width, max_width)
    
    @property
    def thickness(self) -> float:
        """Get the total cell thickness in mm (assemblies + laminates)."""
        _assembly_thickness = self._reference_electrode_assembly._thickness * self._n_electrode_assembly
        _laminate_thickness = self._encapsulation._top_laminate._thickness + self._encapsulation._bottom_laminate._thickness
        _total_thickness = _assembly_thickness + _laminate_thickness
        total_thickness = _total_thickness * M_TO_MM
        return total_thickness

    @property
    def thickness_range(self) -> float:
        """Get the valid range for cell thickness in mm."""
        assembly_thickness_range = self._reference_electrode_assembly.thickness_range
        laminate_thickness = (self._encapsulation._top_laminate._thickness + self._encapsulation._bottom_laminate._thickness) * M_TO_MM
        min_thickness = assembly_thickness_range[0] * self._n_electrode_assembly + laminate_thickness
        max_thickness = assembly_thickness_range[1] * self._n_electrode_assembly + laminate_thickness
        return (min_thickness, max_thickness)
    
    @property
    def thickness_hard_range(self) -> float:
        """Get the hard limit range for cell thickness in mm."""
        assembly_thickness_hard_range = self._reference_electrode_assembly.thickness_hard_range
        laminate_thickness = (self._encapsulation._top_laminate._thickness + self._encapsulation._bottom_laminate._thickness) * M_TO_MM
        min_thickness = assembly_thickness_hard_range[0] * self._n_electrode_assembly + laminate_thickness
        max_thickness = assembly_thickness_hard_range[1] * self._n_electrode_assembly + laminate_thickness
        return (min_thickness, max_thickness)

    @height.setter
    def height(self, value: float) -> None:

        # validate input
        self.validate_positive_float(value, "height")

        # get change in height
        current_height = self.height
        height_diff = value - current_height

        # adjust the assembly's footprint height by the difference
        self._reference_electrode_assembly.height = (
            self._reference_electrode_assembly.height + height_diff
        )
        self.reference_electrode_assembly = self.reference_electrode_assembly

    @width.setter
    def width(self, value: float) -> None:

        # validate input
        self.validate_positive_float(value, "width")

        # no narrower than the tabs, at their thinnest, can fit
        value = max(value, self.width_hard_range[0])

        # get change in width
        current_width = self.width
        width_diff = value - current_width

        # adjust the assembly's footprint width by the difference
        self._reference_electrode_assembly.width = (
            self._reference_electrode_assembly.width + width_diff
        )
        self.reference_electrode_assembly = self.reference_electrode_assembly

    @thickness.setter
    def thickness(self, value: float) -> None:

        # validate input
        self.validate_positive_float(value, "thickness")

        # get change in thickness
        current_thickness = self.thickness
        thickness_diff = value - current_thickness

        # adjust the layup thickness by the thickness difference
        new_layup_thickness = (self._reference_electrode_assembly._thickness * M_TO_MM) + thickness_diff / self._n_electrode_assembly

        self._reference_electrode_assembly.thickness = new_layup_thickness
        self.reference_electrode_assembly = self.reference_electrode_assembly

    @clipped_tab_length.setter
    @calculate_all_properties
    def clipped_tab_length(self, value: float) -> None:
        """Set clipped tab length with validation.
        
        Parameters
        ----------
        value : float
            New clipped tab length in mm
        """
        if value is None:
            self._clipped_tab_length = None
            return
        
        # Validate input
        self.validate_positive_float(value, "clipped_tab_length")

        # clipped tab length must be less than the cathode or anode tab length
        min_length, max_length = self.clipped_tab_length_range
        if not (min_length <= value <= max_length):
            raise ValueError(f"clipped_tab_length must be between {min_length:.2f} mm and {max_length:.2f} mm.")

        self._clipped_tab_length = float(value) * MM_TO_M
    
    @side_seal_thickness.setter
    @calculate_bulk_properties
    @recalculate("encapsulation_properties")
    def side_seal_thickness(self, value: float) -> None:
        """Set side seal thickness with validation.
        
        Parameters
        ----------
        value : float
            New side seal thickness in mm
        """
        self.validate_positive_float(value, "side_seal_thickness")
        self._side_seal_thickness = float(value) * MM_TO_M

    @top_seal_thickness.setter
    @calculate_bulk_properties
    @recalculate("encapsulation_properties")
    def top_seal_thickness(self, value: float) -> None:
        """Set top seal thickness with validation.
        
        Parameters
        ----------
        value : float
            New top seal thickness in mm
        """
        self.validate_positive_float(value, "top_seal_thickness")
        self._top_seal_thickness = float(value) * MM_TO_M

    @bottom_seal_thickness.setter
    @calculate_bulk_properties
    @recalculate("encapsulation_properties")
    def bottom_seal_thickness(self, value: float) -> None:
        """Set bottom seal thickness with validation.
        
        Parameters
        ----------
        value : float
            New bottom seal thickness in mm
        """
        self.validate_positive_float(value, "bottom_seal_thickness")
        self._bottom_seal_thickness = float(value) * MM_TO_M

    @reference_electrode_assembly.setter
    @calculate_all_properties
    @propagating_setter()
    def reference_electrode_assembly(self, value: ZFoldStack | PunchedStack | FlatWoundJellyRoll) -> None:
        """Set reference electrode assembly with validation.
        
        Parameters
        ----------
        value : ZFoldStack | PunchedStack | FlatWoundJellyRoll
            New electrode assembly to set
        """
        self.validate_type(value, (ZFoldStack, PunchedStack, FlatWoundJellyRoll), "reference_electrode_assembly")
        if isinstance(value, FlatWoundJellyRoll) and not value.notches_aligned:
            raise ValueError(
                "A flat wound jelly roll can only sit in a pouch once BOTH "
                "electrodes' notches are aligned: a pouch welds one terminal "
                "per electrode, so it needs one tab stack to weld it to. Call "
                "convert_to_aligned_notches() on the roll first (assigning a "
                "PouchEncapsulation to an existing cell does this for you)."
            )
        self._reference_electrode_assembly = value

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
        from steer_opencell_design.Components.Containers.Prismatic import PrismaticEncapsulation
        
        # Only allow PouchEncapsulation or PrismaticEncapsulation
        self.validate_type(value, (PouchEncapsulation, PrismaticEncapsulation), "encapsulation")
        
        # Check if encapsulation type matches cell type
        if isinstance(value, PouchEncapsulation):
            # Same type, proceed normally
            self._encapsulation = value
        else:
            # Different type, convert cell
            self._convert_to_cell_type(value)


