# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Separator component for battery cells."""

from steer_core.Constants.Units import *

from steer_core.Mixins.Coordinates import CoordinateMixin
from steer_core.Mixins.Datum import DatumMixin
from steer_core.Mixins.TypeChecker import ValidationMixin
from steer_core.Mixins.Dunder import DunderMixin
from steer_core.Mixins.Plotter import PlotterMixin
from steer_core.Mixins.Serializer import SerializerMixin
from steer_core.Mixins.Propagation import PropagationMixin, propagating_setter

from steer_core.Decorators.Coordinates import calculate_coordinates
from steer_core.Decorators.General import (
    calculate_all_properties,
    calculate_bulk_properties,
)

from steer_opencell_design.Materials.Other import SeparatorMaterial
from steer_opencell_design.Materials.Binders import Binder
from steer_opencell_design.Materials.Electrolytes import SolidElectrolyte
from steer_opencell_design.Utils.Constants import MASS_FRACTION_SUM_TOLERANCE

from steer_opencell_design.Components.Electrodes import _Electrode

from typing import Dict, Optional, Tuple
from copy import deepcopy
import warnings

import numpy as np
import pandas as pd
import plotly.graph_objects as go


class Separator(
    CoordinateMixin,
    DatumMixin,
    ValidationMixin,
    DunderMixin,
    PlotterMixin,
    PropagationMixin,
    SerializerMixin,
    ):
    """Porous separator membrane that electrically isolates the anode from the cathode while allowing ion transport. Manages separator geometry (length, width, thickness), coordinates, and Plotly visualization traces."""

    # How the separator is made: a film or sheet is freestanding (see
    # SolidElectrolyteSeparator for one coated onto the cathode)
    _deposition = "freestanding"

    # Through-thickness stiffness (Pa), unless set: soaked polypropylene, between two
    # studies that disagree (docs/concepts/state-of-charge.md)
    _stiffness = 80e6

    def __init__(
        self,
        material: SeparatorMaterial,
        thickness: float,
        width: float = None,
        length: float = None,
        name: str = "Separator",
        datum: Tuple[float, float, float] = (0, 0, 0),
    ):
        """
        Initialize an object that represents a separator

        Parameters
        ----------
        material : SeparatorMaterial
            Material of the separator.
        thickness : float
            Thickness of the separator in um.
        width : float, optional
            Width of the separator in mm. If None, bulk properties won't be calculated until set.
        length : float, optional
            Length of the separator in mm. If None, bulk properties won't be calculated until set.
        name : str, optional
            Name of the separator. Defaults to 'Separator'.
        datum : Tuple[float, float, float], optional
            Datum point for the separator, used for positioning in 3D space. Defaults to (0, 0, 0).
        """
        self._folded = False
        self._rotated_xy = False
        self._flipped_x = False
        self._flipped_y = False
        self._flipped_z = False
        self._update_properties = False

        # Initialize _datum early so mixin properties work during component setup
        self._datum = tuple(float(d) * MM_TO_M for d in datum)

        self.datum = datum
        self.thickness = thickness
        self.material = material
        self.name = name

        # Set width and length after other properties
        if width is not None:
            self.width = width
        else:
            self._width = None

        if length is not None:
            self.length = length
        else:
            self._length = None

        self._calculate_all_properties()

        self._update_properties = True

    def _calculate_all_properties(self):
        """
        Calculate all properties of the separator.
        This method is called when length or width is set.
        """
        self._calculate_areal_properties()
        self._calculate_bulk_properties()
        self._calculate_coordinates()

    def _calculate_areal_properties(self):
        """Calculate areal cost from material properties and thickness."""
        self._areal_cost = self._material._specific_cost * self._material._density * self._thickness

    def _calculate_bulk_properties(self):
        """
        Calculate bulk properties of the separator.
        Only calculates if both length and width are available.
        """
        if self._length is None or self._width is None:
            self._area = None
            self._mass = None
            self._cost = None
            self._pore_volume = None
            return

        self._area = self._length * self._width

        _mass = self._area * self._material._density * self._thickness
        mass = _mass * KG_TO_G
        self._material.mass = mass

        self._mass = self._material._mass
        self._cost = self._material._cost
        self._pore_volume = self._material._volume * self._material._porosity

    def _calculate_coordinates(self):
        """
        Calculate coordinates only if length is available.
        """
        if self._length is None:
            self._coordinates = None
            return

        x, y = self.build_square_array(
            self._datum[0] - self._length / 2,
            self._datum[1] - self._width / 2,
            self._length,
            self._width,
        )

        x, y, z, _ = self.extrude_footprint(x, y, self._datum, self._thickness)

        self._coordinates = np.column_stack((x, y, z))

        if self._rotated_xy:
            self._rotate_90_xy(update_bool=False)

    def _rotate_90_xy(self, update_bool: bool = True) -> "Separator":
        """Rotate the separator 90 degrees in the x-y plane."""
        if self._coordinates is None:
            raise ValueError("Cannot rotate: length not set")

        self._coordinates = self.rotate_coordinates(self._coordinates, axis="z", angle=90, center=self._datum)

        if update_bool:
            self._rotated_xy = not self._rotated_xy

        return self

    def _set_width_range(self, electrode: _Electrode, extended_range: float):
        """Set the allowable width range based on an electrode's foil dimensions."""

        if not self._rotated_xy:
            self._width_range = (electrode._current_collector._y_foil_length, electrode._current_collector._y_foil_length + extended_range)
            
        elif self._rotated_xy:
            self._width_range = (electrode._current_collector._x_foil_length, electrode._current_collector._x_foil_length + extended_range)

    def _set_length_range(self, electrode: _Electrode, extended_range: float):
        """Set the allowable length range based on an electrode's foil dimensions."""

        if not self._rotated_xy:
            self._length_range = (electrode._current_collector._x_foil_length, electrode._current_collector._x_foil_length + extended_range)
        elif self._rotated_xy:
            self._length_range = (electrode._current_collector._y_foil_length, electrode._current_collector._y_foil_length + extended_range)

    def _flip(self, axis: str, bool_update: bool = True) -> None:
        """
        Function to rotate the current collector around a specified axis by 180 degrees
        around the current datum position.

        Parameters
        ----------
        axis : str
            The axis to rotate around. Must be 'x', 'y', or 'z'.
        """
        if axis not in ["x", "y", "z"]:
            raise ValueError("Axis must be 'x', 'y', or 'z'.")

        axis_map = {"x": "y", "y": "x", "z": "z"}

        rotation_axis = axis_map[axis]

        # Keep datum as the center of rotation - don't move it to origin
        # Rotate coordinates around the current datum position
        self._coordinates = self.rotate_coordinates(self._coordinates, rotation_axis, 180, center=self._datum)

        if bool_update:
            # update action booleans
            if axis == "x":
                self._flipped_x = not self._flipped_x
            if axis == "y":
                self._flipped_y = not self._flipped_y
            if axis == "z":
                self._flipped_z = not self._flipped_z

        return self

    def plot_top_down_view(self, **kwargs) -> go.Figure:
        """Generate a top-down Plotly figure of the separator."""
        if self._coordinates is None:
            raise ValueError("Cannot generate top-down view: length not set")

        fig = go.Figure()
        fig.add_trace(self.top_down_trace)

        return self.apply_plot_layout(
            fig,
            defaults={
                "xaxis": self.SCHEMATIC_X_AXIS,
                "yaxis": self.SCHEMATIC_Y_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )

    def plot_right_left_view(self, **kwargs) -> go.Figure:
        """Generate a right-left (side) Plotly figure of the separator."""
        if self._coordinates is None:
            raise ValueError("Cannot generate right-left view: length not set")

        fig = go.Figure()

        fig.add_trace(self.right_left_trace)

        # Side view shows the Y-Z plane; Z carries the aspect anchor.
        return self.apply_plot_layout(
            fig,
            defaults={
                "xaxis": self.SCHEMATIC_Y_AXIS,
                "yaxis": self.SCHEMATIC_Z_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )

    def plot_bottom_up_view(self, **kwargs) -> go.Figure:
        """Generate a bottom-up Plotly figure of the separator."""
        if self._coordinates is None:
            raise ValueError("Cannot generate bottom-up view: length not set")

        fig = go.Figure()

        fig.add_trace(self.bottom_up_trace)

        # X-Z plane: the unanchored X axis avoids a circular scaleanchor
        # (Z already anchors to X).
        return self.apply_plot_layout(
            fig,
            defaults={
                "xaxis": self.SCHEMATIC_X_AXIS_UNANCHORED,
                "yaxis": self.SCHEMATIC_Z_AXIS,
                "paper_bgcolor": "white",
                "plot_bgcolor": "white",
            },
            overrides=kwargs,
        )

    def get_center_line(self) -> np.ndarray:
        """Get the center line coordinates of the separator."""
        return self.get_xz_center_line(self._coordinates)

    @property
    def coordinates(self) -> pd.DataFrame:
        """Get the separator boundary coordinates as a DataFrame in mm."""
        if self._coordinates is None:
            return None

        return pd.DataFrame(self._coordinates, columns=["x", "y", "z"]).assign(
            x=lambda df: (df["x"].astype(float) * M_TO_MM).round(10),
            y=lambda df: (df["y"].astype(float) * M_TO_MM).round(10),
            z=lambda df: (df["z"].astype(float) * M_TO_MM).round(10),
        )

    @property
    def top_down_trace(self) -> go.Scatter:
        """Get the Plotly trace for the top-down separator view."""
        if self._coordinates is None:
            return None

        # get the side with the maximum z value
        coordinates = self.coordinates.query("z == z.max()")

        # make the body trace
        body_trace = go.Scatter(
            x=coordinates["x"],
            y=coordinates["y"],
            mode="lines",
            name=self.name,
            line=dict(color="black", width=1),
            fill="toself",
            fillcolor=self._material.color,
            legendgroup="Separator",
            showlegend=True,
        )

        return body_trace

    @property
    def right_left_trace(self) -> go.Scatter:
        """Get the Plotly trace for the right-left separator view."""
        if self._coordinates is None:
            return None

        # get the coordinates
        coordinates = self.order_coordinates_clockwise(self.coordinates, plane="yz")

        # make the trace
        trace = go.Scatter(
            x=coordinates["y"],
            y=coordinates["z"],
            mode="lines",
            name=self.name,
            line=dict(width=1, color="black"),
            fill="toself",
            fillcolor=self.material._color,
            legendgroup=self.name,
            showlegend=True,
        )

        return trace

    @property
    def bottom_up_trace(self) -> go.Scatter:
        """Get the Plotly trace for the bottom-up separator view."""
        if self._coordinates is None:
            return None

        # get the coordinates
        coordinates = self.order_coordinates_clockwise(self.coordinates, plane="xz")

        # add first row to end to close the shape
        coordinates = pd.concat([coordinates, coordinates.iloc[[0]]], ignore_index=True)

        # make the trace
        trace = go.Scatter(
            x=coordinates["x"],
            y=coordinates["z"],
            mode="lines",
            name=self.name,
            line=dict(width=1, color="black"),
            fill="toself",
            fillcolor=self.material._color,
            legendgroup=self.name,
            showlegend=True,
        )

        return trace

    @property
    def cost(self) -> float:
        """Get the total separator cost in $."""
        if self._cost is None:
            return None
        return self._cost

    @property
    def mass(self) -> float:
        """Get the total separator mass in g."""
        if self._mass is None:
            return None
        return self._mass * KG_TO_G

    @property
    def area(self) -> float:
        """Get the separator area in cm²."""
        if self._area is None:
            return None
        return self._area * M_TO_CM**2

    @property
    def areal_cost(self) -> float:
        """Get the separator areal cost in $/m²."""
        return self._areal_cost

    @property
    def areal_cost_range(self) -> Tuple[float, float]:
        """Get the allowable areal cost range in $/cm²."""
        _specific_cost_minimum = self.material._specific_cost_range[0]
        _specific_cost_maximum = self.material._specific_cost_range[1]
        _areal_cost_minimum = _specific_cost_minimum * self.material._density * self._thickness
        _areal_cost_maximum = _specific_cost_maximum * self.material._density * self._thickness
        return (
            _areal_cost_minimum,
            _areal_cost_maximum,
        )

    @property
    def stiffness(self) -> float:
        """Through-thickness stiffness in MPa, as the separator starts to compress
        (read by :meth:`_Cell.at_state_of_charge`)."""
        return self._stiffness * 1e-6

    @stiffness.setter
    def stiffness(self, stiffness: float) -> None:
        self.validate_positive_float(stiffness, "stiffness", strictly=True)
        self._stiffness = stiffness * 1e6

    @property
    def pore_volume(self) -> float:
        """Get the separator pore volume in mm³."""
        if self._pore_volume is None:
            return None
        return self._pore_volume * M_TO_MM**3

    @property
    def name(self) -> str:
        """Get the separator name."""
        return self._name

    @property
    def length(self) -> float:
        """Get the separator length in mm."""
        if self._length is None:
            return None
        return self._length * M_TO_MM

    @property
    def length_range(self):
        """Get the allowable separator length range in mm."""
        if hasattr(self, "_length_range") and hasattr(self, "_length"):
            return (
                self._length_range[0] * M_TO_MM,
                self._length_range[1] * M_TO_MM,
            )
        else:
            return (0, 500)

    @property
    def width(self) -> float:
        """Get the separator width in mm."""
        if self._width is None:
            return None
        return self._width * M_TO_MM

    @property
    def width_range(self):
        """Get the allowable separator width range in mm."""
        if hasattr(self, "_width_range"):
            return (
                self._width_range[0] * M_TO_MM,
                self._width_range[1] * M_TO_MM,
            )
        else:
            return (0, 300)

    @property
    def material(self) -> SeparatorMaterial:
        """Get the separator material."""
        return self._material

    @property
    def deposition(self) -> str:
        """How the separator is made: ``"freestanding"`` (a film or sheet)."""
        return self._deposition

    @property
    def thickness(self):
        """Get the separator thickness in um."""
        return self._thickness * M_TO_UM

    @property
    def thickness_range(self):
        """Get the allowable separator thickness range in um."""
        return (0, 100)

    @areal_cost.setter
    @calculate_all_properties
    def areal_cost(self, areal_cost: float) -> None:
        self.validate_positive_float(areal_cost, "Areal Cost")
        new_material_specific_cost = areal_cost / (self.material._density * self._thickness)  # $/kg
        self._material.specific_cost = new_material_specific_cost
        self.material = self._material 

    @name.setter
    def name(self, name: str) -> None:
        self.validate_string(name, "Name")
        self._name = name

    @length.setter
    @calculate_all_properties
    def length(self, length: float) -> None:
        self.validate_positive_float(length, "Length")
        self._length = float(length) * MM_TO_M

    @width.setter
    @calculate_all_properties
    def width(self, width: float) -> None:
        self.validate_positive_float(width, "Width")
        self._width = float(width) * MM_TO_M

    @material.setter
    @calculate_bulk_properties
    @propagating_setter(deepcopy=True)
    def material(self, material: SeparatorMaterial) -> None:
        self.validate_type(material, SeparatorMaterial, "Material")
        self._material = material  # Already a copy due to decorator

    # Override datum setter to use @calculate_coordinates decorator
    @DatumMixin.datum.setter
    @calculate_coordinates
    def datum(self, datum: Tuple[float, float, float]) -> None:
        self.validate_datum(datum)
        self._datum = (
            float(datum[0]) * MM_TO_M,
            float(datum[1]) * MM_TO_M,
            float(datum[2]) * MM_TO_M,
        )

    @thickness.setter
    @calculate_all_properties
    def thickness(self, thickness: float) -> None:
        self.validate_positive_float(thickness, "Thickness")
        self._thickness = float(thickness) * UM_TO_M


class SolidElectrolyteSeparator(Separator):
    """A solid-electrolyte layer between the electrodes, e.g. Li6PS5Cl with a little binder.

    Its material is derived from its composition and porosity: the density of
    the solids (volume additivity) times ``1 - porosity``, the mass-weighted
    cost, and the porosity. The mass, cost and pore volume then follow as for
    any separator. Editing the material directly lasts until the composition or
    porosity is next set.

    ``deposition`` says how the layer is made:

    * ``"freestanding"`` (default): a sheet, sized like any separator, against
      the anode.
    * ``"coated_on_cathode"``: coated onto the cathode, so it need not cover the
      anode, and a punched stack has no separator outside its outermost anodes.
    * ``"coated_on_anode"``: coated onto the anode (onto its collector when the
      anode is anode-free).

    A coated layer takes its electrode's footprint, the size and place of that
    electrode's foil, so it overhangs it nowhere: its width, length and overhangs
    follow the electrode.

    A Z-fold cannot take one: it folds a continuous separator web.
    """

    _DEPOSITIONS = ("freestanding", "coated_on_cathode", "coated_on_anode")

    _stiffness = 20e9  # a pressed sulfide's; oxides are stiffer still

    def __init__(
        self,
        solid_electrolytes: Dict[SolidElectrolyte, float],
        thickness: float,
        binders: Optional[Dict[Binder, float]] = None,
        porosity: float = 0.0,
        deposition: str = "freestanding",
        width: float = None,
        length: float = None,
        name: str = "Solid Electrolyte Separator",
        datum: Tuple[float, float, float] = (0, 0, 0),
    ):
        """
        Parameters
        ----------
        solid_electrolytes : Dict[SolidElectrolyte, float]
            Solid electrolytes and their mass fractions in percent.
        thickness : float
            Thickness of the separator in um.
        binders : Dict[Binder, float], optional
            Binders and their mass fractions in percent.
        porosity : float, optional
            Porosity of the layer in % (default 0, fully dense).
        deposition : str, optional
            ``"freestanding"`` (default), ``"coated_on_cathode"`` or ``"coated_on_anode"``.
        width, length : float, optional
            Dimensions of the separator in mm.
        name : str, optional
            Name of the separator.
        datum : Tuple[float, float, float], optional
            Datum point of the separator in mm.
        """
        self._update_properties = False
        self.deposition = deposition
        self.porosity = porosity
        self.solid_electrolytes = solid_electrolytes
        self.binders = binders if binders is not None else {}

        super().__init__(
            material=self._composite_material(),
            thickness=thickness,
            width=width,
            length=length,
            name=name,
            datum=datum,
        )

    def _composite_material(self) -> SeparatorMaterial:
        """The separator material the composition and porosity stand for."""
        components = [*self._solid_electrolytes.items(), *self._binders.items()]
        total = sum(fraction for _, fraction in components)
        if not (1.0 - MASS_FRACTION_SUM_TOLERANCE <= total <= 1.0 + MASS_FRACTION_SUM_TOLERANCE):
            warnings.warn(
                f"The mass percentages of the solid-electrolyte separator should sum to 100%. "
                f"Current sum: {round(total * 100, 1)}%",
                UserWarning,
            )
        solids_density = 1.0 / sum(fraction / material._density for material, fraction in components)
        return SeparatorMaterial(
            name=" + ".join(material.name for material, _ in components),
            density=solids_density * (1 - self._porosity) * KG_TO_G / M_TO_CM**3,
            specific_cost=sum(fraction * material._specific_cost for material, fraction in components),
            porosity=self._porosity * FRACTION_TO_PERCENT,
            color=max(components, key=lambda item: item[1])[0]._color,
        )

    def _rebuild_material(self) -> None:
        """Re-derive the material after the composition or porosity changed."""
        if getattr(self, "_material", None) is None:
            return  # still being constructed: the initializer sets it
        self._material._set_parent(None)
        self._material = self._composite_material()
        self._material._set_parent(self, "material")

    def _set_components(self, attribute: str, components, material_type, label: str) -> None:
        """Validate and store one composition dict, then re-derive the material.

        The members are copied, as ``Separator.material`` is, so a material shared
        with another component is not re-parented away from it.
        """
        if isinstance(components, material_type):
            # a member re-assigned by propagate_changes() after an edit: re-blend
            components = {material: fraction * 100 for material, fraction in getattr(self, attribute).items()}
        else:
            self.validate_type(components, dict, label)
            for material, fraction in components.items():
                self.validate_type(material, material_type, label)
                self.validate_percentage(fraction, f"Mass fraction for {material.name}")
            components = {deepcopy(material): fraction for material, fraction in components.items()}
        for material in getattr(self, attribute, {}):
            if material not in components:
                material._set_parent(None)
        setattr(self, attribute, {material: fraction / 100 for material, fraction in components.items()})
        for material in getattr(self, attribute):
            material._set_parent(self, attribute[1:])
        self._rebuild_material()

    @property
    def solid_electrolytes(self) -> Dict[SolidElectrolyte, float]:
        """Solid electrolytes mapped to their mass fractions in percent."""
        return {material: fraction * 100 for material, fraction in self._solid_electrolytes.items()}

    @solid_electrolytes.setter
    @calculate_all_properties
    def solid_electrolytes(self, solid_electrolytes: Dict[SolidElectrolyte, float]) -> None:
        if isinstance(solid_electrolytes, dict) and not solid_electrolytes:
            raise ValueError("A solid-electrolyte separator needs at least one solid electrolyte.")
        self._set_components("_solid_electrolytes", solid_electrolytes, SolidElectrolyte, "Solid electrolyte")

    @property
    def binders(self) -> Dict[Binder, float]:
        """Binders mapped to their mass fractions in percent."""
        return {material: fraction * 100 for material, fraction in self._binders.items()}

    @binders.setter
    @calculate_all_properties
    def binders(self, binders: Dict[Binder, float]) -> None:
        self._set_components("_binders", binders, Binder, "Binder")

    @property
    def porosity(self) -> float:
        """Porosity of the layer in %."""
        return self._porosity * FRACTION_TO_PERCENT

    @property
    def porosity_range(self) -> Tuple[float, float]:
        """Allowable porosity range in %."""
        return (0, 50)

    @porosity.setter
    @calculate_all_properties
    def porosity(self, porosity: float) -> None:
        self.validate_percentage(porosity, "Porosity")
        if porosity >= 100:
            raise ValueError("Separator porosity must be below 100%.")
        self._porosity = porosity / 100
        self._rebuild_material()

    @property
    def deposition(self) -> str:
        """``"freestanding"`` (a sheet), ``"coated_on_cathode"`` or ``"coated_on_anode"``."""
        return self._deposition

    @deposition.setter
    def deposition(self, deposition: str) -> None:
        if deposition not in self._DEPOSITIONS:
            raise ValueError(f"deposition must be one of {self._DEPOSITIONS}. Provided: {deposition!r}.")
        self._deposition = deposition
