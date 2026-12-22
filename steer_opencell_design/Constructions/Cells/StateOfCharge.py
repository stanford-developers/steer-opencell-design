# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""State of charge: how a cell's dimensions change as it charges.

A design describes the cell as built. :meth:`_Cell.at_state_of_charge` resizes a copy
of it in three steps:

1. **Charge.** A state of charge is a position on the cell's capacity curve, and so the
   charge moved since the cell was built: in for a cell built discharged, out for one
   built charged.
2. **Electrodes.** Each active material grows or shrinks by its ``expansion_coefficient``
   in proportion to the charge it took part in, and the pores of the coating keep their
   volume. An anode-free anode gains the metal plated on its foil, under its interlayer.
   Where no electrode faces a coating nothing moves, and it stays as built: outside the
   anodes at a stack's ends, and at the ends of a roll's strip.
3. **Container.** A pouch follows its assembly, and so does a flex-frame's film once the
   stack is thicker than the frame. In a rigid can the assembly takes up the change:

   * a stack grows to the wall and is compressed from there, and so is a flat roll once
     the slot at its centre has given what it can;
   * a round roll is held by its own foils, which resist like hoops. A swelling turn
     presses on the turns inside it, so much of the swelling closes pores instead of
     reaching the outside (:func:`_balance_roll`), and the can pushes back once the
     roll touches it;
   * a round roll whose layers shrink keeps its size, and gaps open between its turns.

Capacity, energy, mass, cost and electrolyte stay as built; the volumetric energy
follows the new volume.
"""

from copy import copy, deepcopy
from typing import Callable, Dict, List, Optional, Tuple
import warnings

import numpy as np
from scipy.optimize import brentq

from steer_core.Constants.Units import *

from steer_opencell_design.Components.Separators import SolidElectrolyteSeparator
from steer_opencell_design.Constructions.Cells.FlexFrameCell import FlexFrameCell
from steer_opencell_design.Constructions.ElectrodeAssemblies.JellyRolls import (
    FlatWoundJellyRoll,
    WoundJellyRoll,
    _JellyRoll,
)
from steer_opencell_design.Constructions.Layups.StackProfile import center_line_segments

FARADAY = 96485.33212  # C/mol

# The metal an anode-free anode plates: molar mass (kg/mol), density (kg/m³), colour
PLATED_METALS = {
    "Lithium": (6.94e-3, 534.0, "#B8C0CC"),
    "Sodium": (22.98977e-3, 968.0, "#B8C0CC"),
}

MAX_PRESSURE = 100e6  # Pa: past this the layers crush, so the assembly does not fit
CRUSHED_STIFFNESS = 10e9  # Pa: past it, of what is left, so a solution still exists
CLOSED_SLOT = 2e-6  # m: a roll's centre once its first turn has met itself
SMALLEST_VOLUME = 1e-5  # what is left of a used-up foil, as a fraction, so it can be drawn
FIT_TOLERANCE = 1e-8  # m
NO_PORES = 1e-12  # m³: less is rounding
DRAWN_TOLERANCE = 1e-6  # m


def at_state_of_charge(cell, percent: float):
    """See :meth:`_Cell.at_state_of_charge`."""
    if cell.state_of_charge != cell.built_state_of_charge:
        raise ValueError("Call at_state_of_charge on the cell as built, not on a charged copy.")
    percent = float(percent)  # so a numpy int passes validate_percentage too
    cell.validate_percentage(percent, "State of charge")

    resized = percent != cell.built_state_of_charge
    charged = copy(cell)
    if resized:
        charged._electrode_assemblies = []  # rebuilt below, so not worth copying
    charged = deepcopy(charged)
    charged._state_of_charge = percent
    charged._swelling_report = report(cell, percent)

    if resized:
        built, assembly = cell._reference_electrode_assembly, charged._reference_electrode_assembly
        room = cell._assembly_room()
        for electrode in (assembly._layup._cathode, assembly._layup._anode):
            electrode._idle_coating = (electrode._coating_thickness, electrode._porosity)
        if isinstance(assembly, _JellyRoll):
            # its layers will change thickness where they were wound, not by turning
            assembly._ensure_winding()
            winding = assembly._winding
            turns = winding.template.turns(len(winding.s))
            assembly._held_turns = (turns, winding.s, winding.profile.length)
            _mark_facing(assembly._layup, winding)
        moved = _position(cell, percent)[1]
        areal = moved / (cell._n_electrode_assembly * built._interfacial_area)
        plated, unknown = _resize_electrodes(assembly._layup, areal)
        radius, pressures, fits = _take_up(assembly, built, room)
        assembly._layup._calculate_all_properties()
        assembly._calculate_all_properties()
        if radius is not None:
            # the drawn roll is within a few tens of µm of it: where the electrodes end,
            # the turns outside bend over steps that have changed height
            assembly._radius, assembly._diameter = radius, 2 * radius
        charged._calculate_geometry()
        encapsulation = charged._encapsulation
        if isinstance(charged, FlexFrameCell):
            # a stack that outgrows its frame pushes the film out
            frame = encapsulation._thickness * M_TO_MM
            encapsulation._volume *= max(charged.thickness, frame) / max(cell.thickness, frame)
        charged._volumetric_energy = charged._energy / encapsulation._volume
        # the assemblies are new: point them back at the cell, as deserialization does
        charged._restore_child_parent_refs()

        pores = built._pore_volume
        charged._swelling_report.update(
            plated_thickness=None if plated is None else plated * M_TO_UM,
            gap=_gap(charged, room),
            turn_gap=getattr(assembly._layup, "_turn_gap", 0.0) * M_TO_UM,
            pressure=pressures[0] * 1e-6,
            can_pressure=pressures[1] * 1e-6,
            pore_volume_change=(
                float(100 * (assembly._pore_volume / pores - 1)) if pores > NO_PORES else 0.0
            ),
            fits=fits,
            unknown_materials=unknown,
        )
        if unknown:
            warnings.warn(
                f"{cell.name}: no expansion coefficient for {', '.join(unknown)}, so the "
                "state of charge does not change its size.",
                UserWarning,
            )
    return charged


def report(cell, percent: float) -> Dict:
    """The :attr:`_Cell.swelling_report` of a cell at the size it was built with, at a
    place on its capacity curve."""
    capacity, _, voltage = _position(cell, percent)
    anode = cell._reference_electrode_assembly._layup._anode
    return {
        "state_of_charge": percent,
        "capacity": float(capacity * S_TO_H),
        "voltage": float(voltage),
        "plated_thickness": 0.0 if anode._is_anode_free else None,
        "gap": _gap(cell, cell._assembly_room()),
        "turn_gap": 0.0,
        "pressure": 0.0,
        "can_pressure": 0.0,
        "pore_volume_change": 0.0,
        "fits": True,
        "unknown_materials": [],
    }


def _gap(cell, room) -> Optional[float]:
    """What an assembly leaves (mm) of the ``room`` in a rigid can: on its radius, or on
    all the assemblies' thickness together. None in a container that follows it."""
    if room is None:
        return None
    assembly = cell._reference_electrode_assembly
    if isinstance(assembly, WoundJellyRoll):
        return float(max(room[0] - assembly._radius, 0.0) * M_TO_MM)
    left = max(room[0] - assembly._thickness, 0.0)
    return float(left * cell._n_electrode_assembly * M_TO_MM)


# --------------------------------------------------------------------------- #
# 1. Charge
# --------------------------------------------------------------------------- #
def _position(cell, percent: float) -> Tuple[float, float, float]:
    """A state of charge's place on the cell's capacity curve (A s), the charge moved
    since the cell was built (A s, positive on charge) and the cell voltage there.

    A cell built discharged is followed up its first charge, from 0. One built charged
    is followed down its first discharge, to the capacity left at the minimum voltage. If
    that is above where it was built, as when nothing brings the lithium for a first
    discharge, the cell stays where it was built.
    """
    built = cell._capacity_as_built()
    if cell.built_state_of_charge:
        direction, empty, full = -1, min(cell._capacity_loss, built), built
    else:
        direction, empty, full = 1, built, cell._irreversible_capacity
    capacity = empty + (full - empty) * percent / 100

    def potential(curve) -> float:
        branch = curve[curve[:, 2] == direction]
        branch = branch[np.argsort(branch[:, 0], kind="stable")]  # they start with a step
        return np.interp(capacity, branch[:, 0], branch[:, 1])

    # from the electrodes' curves, which are finer than the cell's where they are steep
    voltage = potential(cell._cathode_capacity_curve)
    if cell._anode_capacity_curve is not None:  # an anode-free anode stands at 0 V
        voltage -= potential(cell._anode_capacity_curve)
    return capacity, capacity - built, voltage


# --------------------------------------------------------------------------- #
# 2. Electrodes
# --------------------------------------------------------------------------- #
def _resize_electrodes(layup, areal: float) -> Tuple[Optional[float], List[str]]:
    """Give the electrodes their size after ``areal`` (A s/m² of facing coating) of
    charge. Returns the thickness (m) of metal plated on each face of an anode-free
    anode, and the materials that kept their size for want of a coefficient."""
    unknown = []
    for electrode in (layup._cathode, layup._anode):
        if not electrode._is_anode_free:
            unknown += _resize_coating(electrode, areal)
    if not layup._anode._is_anode_free:
        return None, unknown
    sodium = any("Na" in m._reference for m in layup._cathode._formulation._active_materials)
    return _plate(layup._anode, max(areal, 0.0), "Sodium" if sodium else "Lithium"), unknown


def _mark_facing(laminate, winding) -> None:
    """Note the stretches (x in m) of each side of a roll's electrodes that the other one
    faces: a cathode's a side and an anode's b side at the same place on the strip, an
    anode's a side and a cathode's b side one turn further out
    (:meth:`_JellyRoll._calculate_interfacial_area`)."""
    cathode, anode = laminate._cathode, laminate._anode
    turn, x = winding.points_per_turn, winding.s + laminate.get_stack_profile().x_origin

    def coated(electrode, side: str) -> List[Tuple[float, float]]:
        area = getattr(electrode._current_collector, f"_{side}_side_coated_coordinates")
        return center_line_segments(electrode.get_xz_center_line(area))

    def a_turn_on(segments, here, there) -> List[Tuple[float, float]]:
        if len(x) <= turn:  # less than a turn: nothing lies over it
            return []
        return [tuple(np.interp(segment, here, there)) for segment in segments]

    outer, inner = x[turn:], x[:-turn]
    cathode._facing = {"a": coated(anode, "b"), "b": a_turn_on(coated(anode, "a"), inner, outer)}
    anode._facing = {"b": coated(cathode, "a"), "a": a_turn_on(coated(cathode, "b"), outer, inner)}


def _resize_coating(electrode, areal: float) -> List[str]:
    """Swell a coating's active materials, keeping its pore volume and mass."""
    if electrode._mass_loading <= 0:
        return []
    formulation = electrode._formulation
    formulation.basis = "mass"  # the fractions that a change of density leaves alone
    pores = electrode._coating_thickness * electrode._porosity
    unknown = []
    shares = _charge_per_material(formulation, areal / electrode._mass_loading)
    for material, charge in shares.items():
        if material.expansion_coefficient is None:
            unknown.append(material.name)
            continue
        # over the charge of the curve as measured: scaling the capacity scales the change
        growth = material._expansion_coefficient * charge / material._full_capacity(scaled=False)
        material._density /= max(1 + growth, SMALLEST_VOLUME)
    formulation._calculate_density()
    solids = electrode._mass_loading * formulation._specific_volume
    _set_porosity(electrode, pores / (solids + pores))
    return unknown


def _charge_per_material(formulation, charge: float) -> Dict:
    """The charge (A s/kg) each active material has taken part in, for ``charge`` per kg
    of coating since the cell was built (positive on charge).

    A blend's materials sit at one potential, so their half-cell curves decide how they
    share it: each has gone from the charge it was made with to its charge there. The
    blend's curve starts where the last of theirs does, and up to there they share in
    proportion.
    """
    fractions = [fraction for _, fraction in formulation._converted_fractions("mass")]
    blend = {m: x for m, x in zip(formulation._active_materials, fractions) if x > 0}
    if len(blend) == 1:
        return {material: charge / fraction for material, fraction in blend.items()}

    def branch(material) -> np.ndarray:
        curve = material._specific_capacity_curve
        return curve[curve[:, 2] == (1 if charge > 0 else -1)]

    # what each holds along the blend's curve and, last, as made
    voltages = branch(formulation)[:, 1]
    held = {
        material: np.append(
            _capacity_at(voltages, branch(material)),
            material._full_capacity() if material.made_charged else 0.0,
        )
        for material in blend
    }
    together = sum(fraction * held[material] for material, fraction in blend.items())
    order = np.argsort(together, kind="stable")
    return {
        material: np.interp(together[-1] + charge, together[order], path[order]) - path[-1]
        for material, path in held.items()
    }


def _capacity_at(voltages: np.ndarray, half_cell: np.ndarray) -> np.ndarray:
    """A half-cell branch's capacity (A s/kg) at each voltage. Its rows are read in their
    order, so that a plateau is crossed once and not back and forth."""
    side = 1 if half_cell[0, 1] <= half_cell[-1, 1] else -1
    order = np.argsort(side * half_cell[:, 1], kind="stable")
    return np.interp(side * voltages, side * half_cell[order, 1], half_cell[order, 0])


def _set_porosity(electrode, porosity: float) -> None:
    """Give a coating this porosity at its mass loading; its thickness follows."""
    electrode._calender_density = electrode._formulation._density * (1 - porosity)
    electrode._calculate_all_properties()


def _plate(anode, areal: float, metal: str) -> float:
    """Plate ``areal`` (A s/m²) of metal on an anode-free anode; returns its thickness.

    It grows on the foil, under the anode's interlayer if it has one. Its mass came from
    the cathode, where it is already counted.
    """
    molar_mass, density, color = PLATED_METALS[metal]
    thickness = areal * molar_mass / (FARADAY * density)
    if thickness:
        anode._plated = (metal, thickness, color)
        anode._calculate_all_properties()
    return thickness


# --------------------------------------------------------------------------- #
# 3. Container
# --------------------------------------------------------------------------- #
class _Layers:
    """The layers of a layup that give under pressure, and how often each repeats.

    A layer's pores close exponentially with pressure, as in calendering::

        strain = porosity * (1 - exp(-pressure / (stiffness * porosity)))

    so it starts at the layer's stiffness and never gives more than its pores. Foils
    and dense layers do not give.
    """

    def __init__(self, layup, repeats: Tuple[int, ...] = (2, 2, 1, 1, 0, 0)):
        electrodes = [layup._cathode, layup._anode]
        # where nothing faces them, last
        idle = [e._idle_coating or (0.0, 0.0) for e in electrodes]
        self.layup = layup
        # a stack's separators are copies of its own one, which its settings are made on
        self.canonical = getattr(layup, "_canonical_separator", None)
        separators = [layup._bottom_separator, layup._top_separator]
        if self.canonical is not None:
            separators[0] = self.canonical
        self.repeats = np.array(repeats, dtype=float)
        self.thickness = np.array(
            [e._coating_thickness for e in electrodes]
            + [s._thickness for s in separators]
            + [thickness for thickness, _ in idle]
        )
        self.porosity = np.array(
            [e._porosity for e in electrodes]
            + [s._material._porosity for s in separators]
            + [porosity for _, porosity in idle]
        )
        self.stiffness = np.array(
            [e._coating_stiffness for e in electrodes]
            + [s._stiffness for s in separators]
            + [e._coating_stiffness for e in electrodes]
        )

    def strain(self, pressure) -> np.ndarray:
        """How much of its thickness each layer gives, a row per pressure (Pa)."""
        scale = self.stiffness * np.maximum(self.porosity, 1e-12)
        return -self.porosity * np.expm1(-np.atleast_1d(pressure)[:, None] / scale)

    def give(self, pressure) -> np.ndarray:
        """Thickness (m) all the layers together give at each pressure (Pa)."""
        return self.strain(pressure) @ (self.repeats * self.thickness)

    def compliance(self, pressure) -> np.ndarray:
        """How fast :meth:`give` rises with pressure (m/Pa)."""
        scale = self.stiffness * np.maximum(self.porosity, 1e-12)
        slope = np.exp(-np.atleast_1d(pressure)[:, None] / scale) / self.stiffness
        return (slope * (self.porosity > 0)) @ (self.repeats * self.thickness)

    def pressure(self, give: float) -> float:
        """The pressure (Pa) that takes ``give`` (m) out, at most ``MAX_PRESSURE``."""
        if give <= 0:
            return 0.0
        if give >= self.give(MAX_PRESSURE)[0]:
            return MAX_PRESSURE
        return brentq(lambda p: self.give(p)[0] - give, 0.0, MAX_PRESSURE, xtol=1.0)

    def compress(self, pressure: float) -> None:
        """Set the layup's layers to their thickness and porosity at ``pressure`` (Pa)."""
        strain = self.strain(pressure)[0]
        thickness = self.thickness * (1 - strain)
        porosity = (self.porosity - strain) / (1 - strain)
        layup = self.layup
        for k, electrode in enumerate((layup._cathode, layup._anode)):
            if electrode._idle_coating is not None:
                electrode._idle_coating = (thickness[4 + k], porosity[4 + k])
            if not electrode._is_anode_free:
                _set_porosity(electrode, porosity[k])
            elif electrode._interlayer is not None:
                electrode._interlayer._thickness = thickness[k]
                electrode._interlayer._porosity = porosity[k]
                electrode._calculate_all_properties()
        for separator, k in (
            (layup._bottom_separator, 2), (layup._top_separator, 3), (self.canonical, 2)
        ):
            if separator is None:
                continue
            material = separator._material
            material._density *= separator._thickness / thickness[k]
            material._porosity = porosity[k]
            separator._thickness = thickness[k]
            if isinstance(separator, SolidElectrolyteSeparator):
                separator._porosity = porosity[k]
            separator._calculate_all_properties()


def _take_up(assembly, built, room) -> Tuple[Optional[float], Tuple[float, float], bool]:
    """Fit a resized assembly into the ``room`` its container leaves (None: all it wants).

    Returns the outer radius (m) of a round roll (None for the others), the highest
    pressure (Pa) between the layers with the pressure on the can, and whether it fits.
    """
    if isinstance(assembly, WoundJellyRoll):
        return _restrain_round_roll(assembly, built, room)
    if room is None:
        return None, (0.0, 0.0), True
    if isinstance(assembly, FlatWoundJellyRoll):
        pressure, fits = _restrain_flat_roll(assembly, room)
    else:
        pressure, fits = _restrain_stack(assembly, built, room)
    return None, (pressure, pressure), fits


def _restrain_stack(stack, built, room) -> Tuple[float, bool]:
    """Compress a stack to the wall it has grown past."""
    n = len(built._cathodes)  # as many anode sides face one: not the two outermost
    layers = _Layers(stack._layup, (2 * n, 2 * n, len(built._separators), 0, 0, 2))
    growth = n * sum(
        getattr(stack._layup, e)._thickness - getattr(built._layup, e)._thickness
        for e in ("_cathode", "_anode")
    )
    excess = built._thickness + growth - room[0]
    pressure = layers.pressure(excess)
    layers.compress(pressure)
    return pressure, bool(excess <= layers.give(MAX_PRESSURE)[0])


def _restrain_flat_roll(roll, room) -> Tuple[float, bool]:
    """Fit a flat roll into its can both ways: the slot at its centre closes for the can's
    thickness or opens for its width, and only what that leaves over is compressed."""

    def over(slot: float) -> Tuple[float, float]:
        """How much too thick and too wide (m) the roll is with its slot this high."""
        roll._pressed_height = max(slot, CLOSED_SLOT)
        roll._calculate_pressed_racetrack()
        roll._calculate_roll(_objective_mode=True)
        return roll._thickness - room[0], roll._width - room[1]

    layers, built = _Layers(roll._layup), roll._pressed_height

    def lacking(pressure: float) -> float:
        """The room (m) the roll lacks at a pressure (negative: has to spare), with its
        slot as high as the can's thickness allows: the higher, the less wide it is."""
        layers.compress(pressure)
        slot = built  # not where the last pressure left it, so that the order is no matter
        for _ in range(20):  # a few do: a slot adds its height to the roll's thickness
            thick, wide = over(slot)
            slot = roll._pressed_height - thick
            if abs(max(slot, CLOSED_SLOT) - roll._pressed_height) < FIT_TOLERANCE:
                break
        return max(wide, CLOSED_SLOT - slot)

    thick, wide = over(built)
    if max(thick, wide) <= FIT_TOLERANCE:
        return 0.0, True
    if lacking(0.0) <= FIT_TOLERANCE:
        if thick < 0 and over(roll._pressed_height)[1] < 0:  # opened further than it had to
            over(brentq(lambda slot: over(slot)[1], built, roll._pressed_height, xtol=FIT_TOLERANCE))
        return 0.0, True
    if lacking(MAX_PRESSURE) > 0:
        return MAX_PRESSURE, False
    # to 1 kPa, and on the side that fits: where a tab passes the bend there is a step
    pressure = min(brentq(lacking, 0.0, MAX_PRESSURE, xtol=1e3) + 1e3, MAX_PRESSURE)
    lacking(pressure)
    return pressure, True


def _restrain_round_roll(roll, built, room) -> Tuple[float, Tuple[float, float], bool]:
    """Let a round roll swell against its own foils and its can; returns its new outer
    radius (m) as well."""

    def turn(layup) -> float:
        separators = layup._bottom_separator._thickness + layup._top_separator._thickness
        return layup._cathode._thickness + layup._anode._thickness + separators

    layup, before = roll._layup, turn(built._layup)
    inner, outer = built._mandrel._radius, built._radius
    growth = turn(layup) - before
    if growth <= 0:
        # gaps open until the roll is as large as it was. The turns without a cathode
        # change by another amount, so what every turn needs is found by winding it.
        layup._turn_gap = -growth
        for _ in range(5):  # a few do
            roll._calculate_roll(_objective_mode=True)
            short = outer - roll._radius
            if abs(short) < DRAWN_TOLERANCE:
                break
            layup._turn_gap = max(layup._turn_gap + short / roll._held_turns[0][-1], 0.0)
        return outer, (0.0, 0.0), True

    layers = _Layers(layup)
    foils = (layup._cathode._current_collector, layup._anode._current_collector)
    hoop = sum(foil._thickness * foil._material.stiffness * 1e9 for foil in foils) / before
    gap = room[0] - outer
    # over all the turns: where the strip faces nothing it does not swell
    turns, places, _ = roll._held_turns
    through = lambda layup: np.trapezoid(layup.get_stack_profile().thickness_at(places), turns)
    was = through(built._layup)
    swelling = through(layup) / was - 1
    inward, outward, highest, on_can = _balance_roll(
        inner, outer, gap, swelling, hoop,
        lambda p: (layers.give(p) / before, layers.compliance(p) / before),
    )
    # Drawn between those radii with every turn alike: the pressure differs from turn to
    # turn, and one squeeze that gives the roll its thickness stands for all of them.
    inward = max(inward, CLOSED_SLOT / 2 - inner)
    roll._mandrel._radius = inner + inward
    roll._mandrel._diameter = 2 * roll._mandrel._radius
    thickness = was * (1 + (outward - inward) / (outer - inner))

    def too_thick(pressure: float) -> float:
        layers.compress(pressure)
        return through(layup) - thickness

    squeeze = MAX_PRESSURE if too_thick(MAX_PRESSURE) > 0 else 0.0
    if not squeeze and too_thick(0.0) > 0:
        squeeze = brentq(too_thick, 0.0, MAX_PRESSURE, xtol=1e3)
    layers.compress(squeeze)
    pressures = min(highest, MAX_PRESSURE), min(on_can, MAX_PRESSURE)
    return outer + outward, pressures, bool(highest <= MAX_PRESSURE or on_can == 0)


def _balance_roll(
    inner: float,
    outer: float,
    gap: float,
    swelling: float,
    hoop: float,
    give: Callable[[np.ndarray], Tuple[np.ndarray, np.ndarray]],
) -> Tuple[float, float, float, float]:
    """Where a swelling round roll comes to rest.

    Between the turns the pressure ``P`` and the outward displacement ``u`` obey::

        d(r P)/dr = -hoop * u / r        a turn stretched by u / r squeezes those inside it
        du/dr     = swelling - give(P)   what the layers' pores do not take up

    with no pressure at the open core, and at the outside either no pressure or, once
    the roll has crossed the ``gap`` (m), ``u = gap`` and the can's pressure. ``hoop`` is
    the foils' stiffness (Pa) averaged over a turn's thickness, ``swelling`` a turn's
    free growth as a fraction of its thickness, and ``give(P)`` the fraction the layers
    give at ``P`` and its slope. Finite volumes on radii that are finer near the core,
    solved by Newton's method.

    Returns the change (m) of the inner and of the outer radius, the highest pressure
    between the turns and the pressure on the can (Pa).
    """
    n = 150
    r = inner * (outer / inner) ** (np.arange(n + 1) / n)
    middle = (r[1:] + r[:-1]) / 2
    # u at the nodes from the pressures between them (rows: nodes, columns: pressures)
    displacement = np.zeros((n + 1, n))
    displacement[np.arange(n), np.arange(n)] = middle
    displacement[np.arange(1, n + 1), np.arange(n)] = -middle
    widths = np.diff(np.concatenate(([inner], middle, [outer])))
    displacement *= -(r / (hoop * widths))[:, None]

    def solve(outside: Optional[float]):
        rows, fixed = displacement.copy(), np.zeros(n + 1)
        if outside is not None:
            rows[-1], fixed[-1] = 0.0, outside
        growth, steps = np.diff(rows, axis=0), np.diff(r)
        pressure = np.zeros(n)
        for _ in range(100):
            crushed = np.maximum(pressure - MAX_PRESSURE, 0) / CRUSHED_STIFFNESS
            strain, slope = give(np.minimum(pressure, MAX_PRESSURE))
            slope = np.where(crushed > 0, 1 / CRUSHED_STIFFNESS, slope)
            residual = growth @ pressure + np.diff(fixed) - steps * (swelling - strain - crushed)
            step = np.linalg.solve(growth + np.diag(steps * slope), residual)
            pressure = np.maximum(pressure - step, 0.0)
            if np.abs(step).max() < 1e2:
                break
        return pressure, rows @ pressure + fixed

    pressure, u = solve(None)
    on_can = 0.0
    if u[-1] > gap:
        pressure, u = solve(gap)
        on_can = (middle[-1] * pressure[-1] - hoop * gap * widths[-1] / outer) / outer
    return u[0], u[-1], pressure.max(), on_can
