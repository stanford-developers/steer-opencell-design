# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Domain-specific validation utilities: electrochemistry and cell geometry."""

from typing import Any, Dict, List, Optional

from steer_core.Constants.Units import M_TO_MM
from steer_core.Mixins.TypeChecker import ValidationMixin

from steer_opencell_design.Utils.Constants import DIMENSION_FIT_TOLERANCE_M

ALLOWED_REFERENCE = ["Na/Na+", "Li/Li+"]


def validate_electrochemical_reference(reference: str) -> None:
    """Validate the electrochemical reference electrode.

    Parameters
    ----------
    reference : str
        The reference electrode to validate.

    Raises
    ------
    ValueError
        If *reference* is not one of the allowed values.
    """
    ValidationMixin.validate_string(reference, "Electrochemical reference")

    if reference not in ALLOWED_REFERENCE:
        raise ValueError(
            f"Invalid electrochemical reference: {reference}. "
            f"Must be one of {ALLOWED_REFERENCE}."
        )


# -----------------------------------------------------------------------------
# Geometric validity of a built cell
# -----------------------------------------------------------------------------

GEOMETRY_CLEAR = "clear"
"""No geometry diagnostic, or only notes that stay within the fit tolerance."""

GEOMETRY_ADJUSTED = "adjusted"
"""Fits, but the model changed part of the configuration it was given (for
example it left out weld tabs that no longer fit on a shortened foil)."""

GEOMETRY_CONFLICT = "conflict"
"""An assembly is larger than its encapsulation's cavity by more than the fit
tolerance. The model still computes every metric for such a design, so these
values describe a cell that cannot be assembled as specified."""

SEVERITY_CONFLICT = "conflict"
SEVERITY_WITHIN_TOLERANCE = "within_tolerance"
SEVERITY_ADJUSTED = "adjusted"
SEVERITY_REVIEW = "review"
"""Material data worth reviewing (see ``capacity_diagnostic``). Reported, never
fatal, and not part of ``geometry_status``."""


class DerivedCopyEditError(AttributeError):
    """A change was made to a copy the model generates, so it cannot be kept.

    Placed weld tabs, stack layers and a cell's electrode assemblies are
    rebuilt from their template on every recalculation, so a change made to
    one copy would be lost. Propagating such a change raises this error, whose
    message names what to edit instead. A subclass of ``AttributeError`` (what
    propagation raised before), so existing handlers still catch it.
    """


class GeometryValidityError(ValueError):
    """A requested configuration has no physically valid geometry.

    Raised where the model itself proves the geometry impossible, for example
    a notch stack that can no longer sit on the flat racetrack section once the
    mandrel has changed. A subclass of ``ValueError`` so existing callers that
    catch ``ValueError`` behave as before; the sweep engine uses the type to
    report such a case as ``physically_invalid`` instead of as a computation
    failure.
    """


def fit_diagnostic(
    code: str,
    component: str,
    quantity: str,
    value_mm: float,
    limit_mm: float,
) -> Optional[Dict[str, Any]]:
    """Compare an assembly extent with the cavity that has to hold it.

    Returns ``None`` when ``value_mm <= limit_mm``. Otherwise returns a
    diagnostic whose severity follows ``DIMENSION_FIT_TOLERANCE_M`` (2 mm): an
    excess of at most 2 mm is ``within_tolerance`` (reported, still counts as
    fitting), and only an excess of more than 2 mm is a ``conflict``. The 2 mm
    tolerance is the one cylindrical cells already use for their fit warnings;
    see that constant for why a strict comparison is not used.

    Parameters
    ----------
    code : str
        Stable machine-readable identifier, e.g. ``"assembly_height_exceeds_can"``.
    component : str
        Public property path of the object that is too large.
    quantity : str
        Human-readable name of the compared extent.
    value_mm, limit_mm : float
        The assembly extent and the cavity size, in mm.
    """
    value_mm, limit_mm = float(value_mm), float(limit_mm)
    excess = value_mm - limit_mm
    if excess <= 0:
        return None
    tolerance_mm = DIMENSION_FIT_TOLERANCE_M * M_TO_MM
    if excess <= tolerance_mm:
        severity = SEVERITY_WITHIN_TOLERANCE
        message = (
            f"The electrode assembly {quantity} is {value_mm:.2f} mm, "
            f"{excess:.2f} mm more than the {limit_mm:.2f} mm inside the "
            f"encapsulation; this is within the {tolerance_mm:g} mm fit "
            "tolerance, so the design is treated as fitting."
        )
    else:
        severity = SEVERITY_CONFLICT
        message = (
            f"The electrode assembly {quantity} is {value_mm:.2f} mm, "
            f"{excess:.2f} mm more than the {limit_mm:.2f} mm inside the "
            f"encapsulation (fit tolerance {tolerance_mm:g} mm). The model still "
            "computes this design, but it cannot be assembled as specified."
        )
    return {
        "code": code,
        "severity": severity,
        "component": component,
        "quantity": quantity,
        "value": value_mm,
        "limit": limit_mm,
        "tolerance": tolerance_mm,
        "unit": "mm",
        "message": message,
    }


def adjustment_diagnostic(
    code: str,
    component: str,
    quantity: str,
    value: float,
    requested: float,
    unit: str,
    message: str,
) -> Dict[str, Any]:
    """A note that the model changed part of the configuration it was given."""
    return {
        "code": code,
        "severity": SEVERITY_ADJUSTED,
        "component": component,
        "quantity": quantity,
        "value": float(value),
        "limit": float(requested),
        "tolerance": None,
        "unit": unit,
        "message": message,
    }


def capacity_diagnostic(
    component: str, reversible: float, irreversible: float
) -> Optional[Dict[str, Any]]:
    """Flag an active material whose reversible specific capacity exceeds its
    irreversible (first-charge) specific capacity, for review.

    In the model the irreversible capacity is the first-charge capacity and
    the reversible capacity what is returned on cycling, so the reversible one
    is normally the smaller. The model computes the material either way; this
    only reports it, so that the material data can be checked. Returns
    ``None`` when ``reversible <= irreversible``.

    Parameters
    ----------
    component : str
        Public property path of the active material.
    reversible, irreversible : float
        The specific capacities, in mAh/g.
    """
    reversible, irreversible = float(reversible), float(irreversible)
    if reversible <= irreversible:
        return None
    return {
        "code": "reversible_exceeds_irreversible_capacity",
        "severity": SEVERITY_REVIEW,
        "component": component,
        "quantity": "reversible specific capacity",
        "value": reversible,
        "limit": irreversible,
        "tolerance": None,
        "unit": "mAh/g",
        "message": (
            f"The reversible specific capacity, {reversible:.2f} mAh/g, is more than "
            f"the irreversible (first-charge) specific capacity, {irreversible:.2f} "
            "mAh/g, where it is normally the smaller. The model computes this "
            "material; check that the material data are as intended."
        ),
    }


def geometry_status(diagnostics: List[Dict[str, Any]]) -> str:
    """Summarize diagnostics as ``conflict``, ``adjusted`` or ``clear``.

    ``review`` diagnostics (material checks) do not affect it."""
    severities = {diagnostic["severity"] for diagnostic in diagnostics}
    if SEVERITY_CONFLICT in severities:
        return GEOMETRY_CONFLICT
    if SEVERITY_ADJUSTED in severities:
        return GEOMETRY_ADJUSTED
    return GEOMETRY_CLEAR
