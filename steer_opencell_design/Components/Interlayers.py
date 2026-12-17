# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Interlayer on the current collector of an anode-free anode."""

from steer_core.Constants.Units import *
from steer_core.Decorators.General import calculate_all_properties
from steer_core.Mixins.Dunder import DunderMixin
from steer_core.Mixins.Propagation import PropagationMixin
from steer_core.Mixins.Serializer import SerializerMixin
from steer_core.Mixins.TypeChecker import ValidationMixin
from steer_core.Utils import round_dict_recursive
from steer_materials.Base import _VolumedMaterialMixin

from steer_opencell_design.Utils.Constants import MASS_FRACTION_SUM_TOLERANCE

from copy import deepcopy
from typing import Dict, Optional, Tuple
import warnings


class Interlayer(ValidationMixin, DunderMixin, PropagationMixin, SerializerMixin):
    """An inert layer on an anode-free anode's current collector, such as an Ag-C nucleation layer.

    It covers both faces of the collector's coated area and adds mass, cost and
    thickness to the anode. It holds no charge: the lithium plates from the
    cathode, so the anode keeps the anode-free V = 0 proxy curve.
    """

    def __init__(
        self,
        materials: Dict[_VolumedMaterialMixin, float],
        thickness: float,
        porosity: float = 0.0,
        name: str = "Interlayer",
    ):
        """
        Parameters
        ----------
        materials : Dict[material, float]
            The materials of the layer and their mass fractions in percent, e.g.
            ``{silver: 25, carbon_black: 68, pvdf: 7}``. Any material with a mass
            (an ``InterlayerMaterial``, ``ConductiveAdditive``, ``Binder``, ...); an
            active material's capacity is not counted.
        thickness : float
            Thickness of the layer on each face in µm.
        porosity : float, optional
            Porosity of the layer in % (default 0).
        name : str, optional
            Name of the layer (default "Interlayer").
        """
        self._update_properties = False
        self._mass = None
        self._cost = None
        self._mass_breakdown = {}
        self._cost_breakdown = {}

        self.materials = materials
        self.thickness = thickness
        self.porosity = porosity
        self.name = name

        self._calculate_all_properties()
        self._update_properties = True

    def _calculate_all_properties(self) -> None:
        """Blend the materials (volume additivity, mass-weighted cost) and check the sum."""
        total = sum(self._materials.values())
        if not (1.0 - MASS_FRACTION_SUM_TOLERANCE <= total <= 1.0 + MASS_FRACTION_SUM_TOLERANCE):
            warnings.warn(
                f"The mass percentages of {self._name} should sum to 100%. "
                f"Current sum: {round(total * 100, 1)}%",
                UserWarning,
            )
        self._density = 1.0 / sum(fraction / material._density for material, fraction in self._materials.items())
        self._specific_cost = sum(fraction * material._specific_cost for material, fraction in self._materials.items())
        self._color = max(self._materials.items(), key=lambda item: item[1])[0]._color
        # solid mass per unit area of one face
        self._areal_mass = self._density * (1 - self._porosity) * self._thickness

    def _apply_to_area(self, area: float) -> None:
        """Set the mass, cost, pore volume and breakdowns of the layer over *area* (m², faces summed)."""
        self._mass = self._areal_mass * area
        self._cost = self._mass * self._specific_cost
        self._pore_volume = area * self._thickness * self._porosity
        self._mass_breakdown = {}
        self._cost_breakdown = {}
        for material, fraction in self._materials.items():
            material.mass = self._mass * fraction * KG_TO_G
            self._mass_breakdown[material.name] = material._mass
            self._cost_breakdown[material.name] = material._cost

    @property
    def materials(self) -> Dict[_VolumedMaterialMixin, float]:
        """The materials mapped to their mass fractions in percent."""
        return {material: fraction * 100 for material, fraction in self._materials.items()}

    @materials.setter
    @calculate_all_properties
    def materials(self, materials: Dict[_VolumedMaterialMixin, float]) -> None:
        if isinstance(materials, _VolumedMaterialMixin):
            # a member re-assigned by propagate_changes() after an edit: re-blend
            materials = self.materials
        else:
            self.validate_type(materials, dict, "Interlayer materials")
            if not materials:
                raise ValueError("An interlayer needs at least one material.")
            for material, fraction in materials.items():
                self.validate_type(material, _VolumedMaterialMixin, "Interlayer material")
                self.validate_percentage(fraction, f"Mass fraction for {material.name}")
            # copied, so a material shared with another component keeps its parent there
            materials = {deepcopy(material): fraction for material, fraction in materials.items()}
        for material in getattr(self, "_materials", {}):
            if material not in materials:
                material._set_parent(None)
        self._materials = {material: fraction / 100 for material, fraction in materials.items()}
        for material in self._materials:
            material._set_parent(self, "materials")

    @property
    def thickness(self) -> float:
        """Thickness of the layer on each face in µm."""
        return self._thickness * M_TO_UM

    @property
    def thickness_range(self) -> Tuple[float, float]:
        """Allowable thickness range in µm."""
        return (0, 50)

    @thickness.setter
    @calculate_all_properties
    def thickness(self, thickness: float) -> None:
        self.validate_positive_float(thickness, "Interlayer thickness")
        self._thickness = thickness * UM_TO_M

    @property
    def porosity(self) -> float:
        """Porosity of the layer in %."""
        return self._porosity * FRACTION_TO_PERCENT

    @property
    def porosity_range(self) -> Tuple[float, float]:
        """Allowable porosity range in %."""
        return (0, 80)

    @porosity.setter
    @calculate_all_properties
    def porosity(self, porosity: float) -> None:
        self.validate_percentage(porosity, "Interlayer porosity")
        if porosity >= 100:
            raise ValueError("Interlayer porosity must be below 100%.")
        self._porosity = porosity / 100

    @property
    def name(self) -> str:
        """Name of the layer."""
        return self._name

    @name.setter
    def name(self, name: str) -> None:
        self.validate_string(name, "Name")
        self._name = name

    @property
    def density(self) -> float:
        """Density of the layer's solids (pores excluded) in g/cm³."""
        return self._density * KG_TO_G / M_TO_CM**3

    @property
    def specific_cost(self) -> float:
        """Specific cost of the layer in $/kg."""
        return self._specific_cost

    @property
    def areal_mass(self) -> float:
        """Mass of the layer per unit area of one face in mg/cm²."""
        return self._areal_mass * KG_TO_MG / M_TO_CM**2

    @property
    def color(self) -> str:
        """Display colour: that of the material with the largest mass fraction."""
        return self._color

    @property
    def mass(self) -> Optional[float]:
        """Mass of the layer on its anode in g, or None before it is on one."""
        return None if self._mass is None else self._mass * KG_TO_G

    @property
    def cost(self) -> Optional[float]:
        """Cost of the layer on its anode in $, or None before it is on one."""
        return self._cost

    @property
    def mass_breakdown(self) -> Dict[str, float]:
        """Mass of each material in g."""
        return round_dict_recursive(self._mass_breakdown, precision=None, unit_conversion=KG_TO_G)

    @property
    def cost_breakdown(self) -> Dict[str, float]:
        """Cost of each material in $."""
        return round_dict_recursive(self._cost_breakdown, precision=None)
