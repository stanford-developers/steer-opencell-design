# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Reproducible, isolated parameter sweeps over a cell design.

A sweep evaluates a cell at every combination (full factorial) of a few
parameter values and reads a fixed set of cell-level metrics from each::

    from steer_opencell_design.Utils.Sweep import SweepAxis, SweepSpec, run_sweep

    spec = SweepSpec(
        axes=(
            SweepAxis(
                "reference_electrode_assembly.layup.cathode.mass_loading",
                (16.0, 17.0, 18.0),
            ),
        ),
        metrics=("energy", "mass", "specific_energy"),
    )
    result = run_sweep(cell, spec)

How a case is evaluated
-----------------------
The baseline cell is serialized once with the package's own
``serialize(compress=False)``; those bytes are the *baseline snapshot*. The
snapshot is accepted only if deserializing and re-serializing it reproduces the
same bytes, and its SHA-256 identifies the baseline. Every case deserializes a
new cell from the snapshot with the concrete cell class, so no case shares an
object with the baseline or with another case, and the supplied cell is only
ever serialized, never changed.

Each parameter is applied through the public property setter of the object
that owns it, in the order the axes were declared, and then propagated to the
cell with that object's ``propagate_changes()`` (a cell-level property
recalculates the cell in its own setter). Before a value is set it is checked
against the owner's ``<name>_range`` when the owner defines one, using the
range of the case's cell at that moment. Propagation re-assigns each object to
its parent through the parent's setter, so the resolver checks that every
object on the path is parented to the one before it under that path segment;
a path whose parent references are missing is rejected rather than evaluated
with stale cell metrics.

Linked parameters, readouts and the container
---------------------------------------------
An axis can carry ``linked`` axes, applied with it value by value (for the two
separators of a wound layup, or two formulation weights that must sum to 100 %);
they add no cases but are part of each case's parameters and ID. ``readouts``
read further numeric properties from each evaluated case. With
``fit_to_container`` the electrode assemblies are resized to the baseline's
container after the parameters are applied (``fit_assemblies_to_container``),
filling it (a pouch cell: holding its thickness); the baseline itself is
evaluated as stored. Each is written into the specification and
the sweep's identity only when used, so a sweep without them keeps its ID.

Parameter paths
---------------
A path is a dotted chain of public property names starting at the cell, such
as ``reference_electrode_assembly.layup.cathode.mass_loading``. Each segment
must be a lowercase identifier that does not start with an underscore, every
intermediate segment must be a property holding a model component, and the
last must be a property with a setter whose current value is a real number.
Paths are resolved with ``inspect.getattr_static`` and ``getattr`` only:
nothing is evaluated, no list is indexed, and no private attribute is reached.

Canonicalization and floating point
-----------------------------------
Values are kept in the order given. Integers (including NumPy integers) stay
integers; other reals become Python ``float``; ``-0.0`` becomes ``0.0``;
booleans, strings, NaN and infinities are rejected, as are two values of one
axis that compare equal. Canonical JSON is ``json.dumps`` with sorted keys,
compact separators and ``allow_nan=False``, so a float is written as its
shortest round-tripping ``repr``, which is the same on every platform.

- ``sweep_id`` is the SHA-256 of the canonical JSON of the sweep's identity:
  schema version, cell class, baseline SHA-256, the axes in declared order
  (path, unit, values) and the metrics (name, unit).
- A ``case_id`` is the first 16 hex characters of the SHA-256 of the canonical
  JSON of the schema version, cell class, baseline SHA-256 and the case's
  ``[path, value]`` pairs in declared order. It does not depend on the
  execution order or on the other cases, so the same case has the same ID in
  any sweep over the same baseline.
- Cases are enumerated with ``itertools.product`` over the axes in declared
  order: the first axis varies slowest and the last fastest.

Warnings and geometry
----------------------
Each case records the model warnings raised while it was evaluated
(``RECORDED_WARNINGS``: ``UserWarning`` and ``RuntimeWarning``) and the
evaluated cell's ``geometry_diagnostics()``, summarized as ``geometry_status``:

- ``clear`` -- the assemblies fit (an overlap of at most 2 mm, the
  ``DIMENSION_FIT_TOLERANCE_M`` fit tolerance, is reported as a
  ``within_tolerance`` diagnostic and still counts as fitting);
- ``adjusted`` -- fits, but the model changed part of the configuration it was
  given (for example, weld tabs left out of a shortened foil);
- ``conflict`` -- an assembly is more than 2 mm larger than its
  encapsulation's cavity. The model computes such a design without error, so
  the case stays ``ok`` with its metrics, for inspection; exclude it from
  rankings and Pareto fronts with ``SweepResult.geometry_clear``;
- ``invalid`` -- the model proved the geometry impossible
  (``GeometryValidityError``, for example a notch stack that no longer fits the
  flat racetrack section); the case fails with ``physically_invalid``.

The remaining sweep continues in every case. ``SweepResult.summary()`` counts
cases by status, error category, geometry status, diagnostic and warning.

Machine-specific metadata (versions, platform, git revision, timings, how the
sweep was executed) is kept out of both fingerprints. Metrics are compared
across runs with a relative tolerance of ``1e-9`` and an absolute tolerance of
``1e-12``; on one machine and environment repeated runs are bit-identical.

Execution
---------
``workers=1`` (the default) evaluates the cases one after another in the
calling process; it is the reference implementation and starts no process. It
is also usually the faster choice: in the measured benchmark, parallel
execution beat it only for 100 cases on 4 workers (1.20x).

``workers=N`` evaluates them in ``N`` worker processes of a
``concurrent.futures.ProcessPoolExecutor`` started with ``spawn`` (or
``forkserver``; ``fork`` is refused). Each worker receives the baseline bytes,
the specification and the sweep ID once, through the pool initializer, checks
the bytes against the baseline SHA-256, and then evaluates cases with the same
function as ``workers=1``, each on its own freshly deserialized cell. Only the
case index, case ID and parameter values are sent per case, at most ``2 * N``
cases are queued at a time, and results are put back in case-index order, so
the result does not depend on which worker finishes first. On one machine the
results equal the sequential ones exactly.

A case that fails inside the model is a failed :class:`CaseResult`, whichever
mode runs it. Anything else — a worker that dies, a pool that cannot start, an
exception that escapes case evaluation — is not a case result: the sweep
raises :class:`SweepExecutionError`, which carries the cases finished so far
and the IDs of the ones that were not. There is no silent fallback to
sequential execution. The pool is shut down, and its processes joined, on
success, on error and on interruption.

Limitations
-----------
- Parallel execution pays a process start-up (interpreter, imports, baseline
  transfer) on every sweep; it helps only when the cases outweigh it.
- The container is never resized, and without ``fit_to_container`` the
  assemblies are not either: a parameter that grows an electrode assembly
  can leave it larger than the container. The model reports no error; the case
  is marked ``geometry_status="conflict"`` (prismatic and cylindrical cells,
  more than 2 mm too large). Pouch and flex-frame enclosures are sized from the
  assembly and have no such check.
- A ``<name>_range`` is checked only where the owner defines one; a later axis
  that changes an earlier axis's value fails that case (``value_not_realized``).
"""

from __future__ import annotations

import concurrent.futures
import concurrent.futures.process
import csv
import hashlib
import inspect
import io
import itertools
import json
import math
import multiprocessing
import numbers
import os
import platform
import re
import subprocess
import tempfile
import time
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from steer_core.Mixins.Propagation import PropagationMixin

from steer_opencell_design.Utils.Validation import (
    GEOMETRY_CONFLICT,
    GeometryValidityError,
)
from steer_opencell_design.Utils.Validation import geometry_status as _geometry_status

__all__ = [
    "BaselineSnapshot",
    "BaselineSnapshotError",
    "CaseResult",
    "DEFAULT_MAX_CASES",
    "DEFAULT_METRICS",
    "METRIC_UNITS",
    "PARAMETER_UNITS",
    "SWEEP_SCHEMA_VERSION",
    "SweepAxis",
    "SweepCase",
    "SweepReadout",
    "SweepExecutionError",
    "SweepResult",
    "SweepSpec",
    "SweepSpecificationError",
    "generate_cases",
    "run_sweep",
]

Number = Union[int, float]

SWEEP_SCHEMA_VERSION = 2
"""Version of the sweep specification, manifest and result layout.

2 added per-case ``warnings``, ``geometry_status`` and ``diagnostics`` and the
``physically_invalid`` error category. Results written by version 1 still load
(the new fields are empty), but sweep and case IDs differ between versions."""

DEFAULT_MAX_CASES = 1000
"""Largest case count a specification accepts unless ``max_cases`` is raised."""

CASE_ID_LENGTH = 16
RTOL = 1e-9
ATOL = 1e-12

STATUS_OK = "ok"
STATUS_FAILED = "failed"

# Error categories of a failed case.
RECONSTRUCTION_ERROR = "reconstruction_error"
RESOLUTION_ERROR = "resolution_error"
CONSTRAINT_VIOLATION = "constraint_violation"
CONSTRAINT_ERROR = "constraint_error"
SETTER_ERROR = "setter_error"
PROPAGATION_ERROR = "propagation_error"
VALUE_NOT_REALIZED = "value_not_realized"
METRIC_ERROR = "metric_error"
NON_FINITE_METRIC = "non_finite_metric"
PHYSICALLY_INVALID = "physically_invalid"
GEOMETRY_CHECK_ERROR = "geometry_check_error"
CONTAINER_FIT_ERROR = "container_fit_error"

INVALID_GEOMETRY_STATUS = "invalid"
"""``geometry_status`` of a case that failed with ``physically_invalid``."""

RECORDED_WARNINGS: Tuple[type, ...] = (UserWarning, RuntimeWarning)
"""Warning classes recorded with each case: the model's own ``UserWarning``
(for example a cylindrical cell's "Assembly height ... exceeds ..." or an
electrode's "Negative porosity ... Clamping to 0") and numerical
``RuntimeWarning``. Deprecation and similar library-maintenance warnings are
not results and are left out."""

ERROR_KINDS: Dict[str, str] = {
    CONSTRAINT_VIOLATION: "invalid_parameters",
    RESOLUTION_ERROR: "invalid_parameters",
    VALUE_NOT_REALIZED: "invalid_parameters",
    CONSTRAINT_ERROR: "model_evaluation",
    SETTER_ERROR: "model_evaluation",
    PROPAGATION_ERROR: "model_evaluation",
    METRIC_ERROR: "model_evaluation",
    NON_FINITE_METRIC: "model_evaluation",
    RECONSTRUCTION_ERROR: "serialization",
    PHYSICALLY_INVALID: "physically_invalid",
    GEOMETRY_CHECK_ERROR: "model_evaluation",
    CONTAINER_FIT_ERROR: "model_evaluation",
}
"""The kind of each error category: an invalid parameter combination, a
configuration the model proves geometrically impossible (``physically_invalid``,
raised as ``GeometryValidityError``), a failure inside the model, or a baseline
that could not be rebuilt. Infrastructure
failures are never case results; they raise :class:`SweepExecutionError`."""

START_METHODS = ("spawn", "forkserver")
"""Process start methods a parallel sweep accepts (``fork`` is refused)."""

_IN_FLIGHT_PER_WORKER = 2

METRIC_UNITS: Dict[str, str] = {
    "reversible_capacity": "Ah",
    "irreversible_capacity": "Ah",
    "energy": "Wh",
    "mass": "g",
    "cost": "$",
    "volume": "L",
    "specific_energy": "Wh/kg",
    "volumetric_energy": "Wh/L",
    "cost_per_energy": "$/kWh",
    "minimum_operating_voltage": "V",
    "maximum_operating_voltage": "V",
}
"""Cell properties a sweep may read, with the units they return."""

DEFAULT_METRICS: Tuple[str, ...] = tuple(METRIC_UNITS)

PARAMETER_UNITS: Dict[str, str] = {
    "mass_loading": "mg/cm²",
    "calender_density": "g/cm³",
    "coating_thickness": "µm",
    "porosity": "%",
    "electrolyte_overfill": "%",
}
"""Documented units of common parameters, keyed by the last path segment.

An axis whose last segment is not listed has no unit unless one is given.
"""

_SEGMENT = re.compile(r"[a-z][a-z0-9_]*\Z")
_INTEGER_TEXT = re.compile(r"-?\d+\Z")

_DEPENDENCIES = (
    "steer-opencell-design",
    "steer-core",
    "steer-materials",
    "steer-opencell-data",
    "numpy",
    "numba",
    "scipy",
    "pandas",
    "msgpack",
    "msgpack-numpy",
    "lz4",
)


class SweepSpecificationError(ValueError):
    """A sweep specification is invalid, or does not apply to the baseline cell."""


class BaselineSnapshotError(ValueError):
    """A baseline cell cannot be snapshotted reproducibly."""


class SweepExecutionError(RuntimeError):
    """The sweep could not be carried out (not a failure of one case's model).

    Raised when a worker process dies, the process pool cannot start, or an
    exception escapes case evaluation. The cause is chained (``__cause__``),
    including the worker's traceback for an exception raised in a worker.

    Attributes
    ----------
    partial : SweepResult
        The manifest and the cases that finished, in case-index order.
    unfinished_case_ids : tuple of str
        IDs of every case without a result, in case-index order.
    in_flight_case_ids : tuple of str
        IDs of the cases that were running or queued when the failure
        happened; a case that crashed its worker is among them.
    """

    def __init__(
        self,
        message: str,
        partial: "SweepResult",
        unfinished_case_ids: Sequence[str],
        in_flight_case_ids: Sequence[str],
    ) -> None:
        super().__init__(message)
        self.partial = partial
        self.unfinished_case_ids = tuple(unfinished_case_ids)
        self.in_flight_case_ids = tuple(in_flight_case_ids)


# ---------------------------------------------------------------------------
# Canonical forms
# ---------------------------------------------------------------------------


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_number(value: Any, where: str) -> Number:
    """Return ``value`` as a finite ``int`` or ``float``, or raise."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise SweepSpecificationError(
            f"{where}: expected a finite real number, got {type(value).__name__} {value!r}."
        )
    if isinstance(value, numbers.Integral):
        return int(value)
    number = float(value)
    if not math.isfinite(number):
        raise SweepSpecificationError(
            f"{where}: expected a finite number, got {number!r}."
        )
    return number + 0.0  # -0.0 -> 0.0


def _is_real(value: Any) -> bool:
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def _parse_path(path: Any) -> Tuple[str, ...]:
    if not isinstance(path, str) or not path:
        raise SweepSpecificationError(
            f"A parameter path must be a non-empty string, got {path!r}."
        )
    segments = tuple(path.split("."))
    for segment in segments:
        if not _SEGMENT.match(segment):
            raise SweepSpecificationError(
                f"Parameter path {path!r}: segment {segment!r} is not a public property "
                "name (lowercase letters, digits and underscores, not starting with '_')."
            )
    return segments


# ---------------------------------------------------------------------------
# Specification
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SweepAxis:
    """One swept parameter: a property path and the values it takes, in order.

    Parameters
    ----------
    path : str
        Dotted public property path from the cell, e.g.
        ``"reference_electrode_assembly.layup.cathode.mass_loading"``.
    values : sequence of real numbers
        The values, in the order they are enumerated; finite, distinct and at
        least one. They are in the property's public units.
    unit : str, optional
        Unit of the values, recorded with the results. Defaults to the entry of
        ``PARAMETER_UNITS`` for the path's last segment, if any.
    linked : sequence of SweepAxis, optional
        Parameters that move together with this one: each has as many values
        as this axis, and its ``i``-th value is applied with this axis's
        ``i``-th value, right after it, in the order given. They do not add
        cases. Use them for two settings that must change together, such as
        the top and bottom separators of a wound layup, or two formulation
        weights whose sum stays fixed. A linked axis cannot have links itself.
    """

    path: str
    values: Tuple[Number, ...]
    unit: Optional[str] = None
    linked: Tuple["SweepAxis", ...] = ()

    def __post_init__(self) -> None:
        segments = _parse_path(self.path)
        if isinstance(self.values, (str, bytes)) or not isinstance(
            self.values, Iterable
        ):
            raise SweepSpecificationError(
                f"Axis {self.path!r}: values must be a sequence of numbers, got {self.values!r}."
            )
        values = tuple(
            _canonical_number(value, f"Axis {self.path!r} value {index}")
            for index, value in enumerate(self.values)
        )
        if not values:
            raise SweepSpecificationError(f"Axis {self.path!r} has no values.")
        seen: Dict[float, Number] = {}
        for value in values:
            if float(value) in seen:
                raise SweepSpecificationError(
                    f"Axis {self.path!r} lists the value {value!r} more than once."
                )
            seen[float(value)] = value
        unit = self.unit if self.unit is not None else PARAMETER_UNITS.get(segments[-1])
        if unit is not None and not isinstance(unit, str):
            raise SweepSpecificationError(
                f"Axis {self.path!r}: unit must be a string or None."
            )
        if isinstance(self.linked, (str, bytes, Mapping)) or not isinstance(
            self.linked, Iterable
        ):
            raise SweepSpecificationError(
                f"Axis {self.path!r}: linked must be a sequence of SweepAxis."
            )
        linked = tuple(self.linked)
        paths = {self.path}
        for other in linked:
            if not isinstance(other, SweepAxis):
                raise SweepSpecificationError(
                    f"Axis {self.path!r}: a linked parameter must be a SweepAxis, got {other!r}."
                )
            if other.linked:
                raise SweepSpecificationError(
                    f"Axis {self.path!r}: the linked parameter {other.path!r} has links of its own."
                )
            if len(other.values) != len(values):
                raise SweepSpecificationError(
                    f"Axis {self.path!r} has {len(values)} values but its linked parameter "
                    f"{other.path!r} has {len(other.values)}; they must have as many."
                )
            if other.path in paths:
                raise SweepSpecificationError(
                    f"Axis {self.path!r}: {other.path!r} is linked more than once or to itself."
                )
            paths.add(other.path)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "linked", linked)

    @property
    def segments(self) -> Tuple[str, ...]:
        """The path split into property names."""
        return tuple(self.path.split("."))

    @property
    def applied(self) -> Tuple["SweepAxis", ...]:
        """This axis and its linked parameters, in the order they are applied."""
        return (self,) + self.linked

    def to_dict(self) -> Dict[str, Any]:
        """JSON-compatible form, read back by :meth:`from_dict`.

        ``linked`` is written only when there are links, so an axis without
        them has the same form (and the same sweep ID) as before links existed.
        """
        data = {"path": self.path, "values": list(self.values), "unit": self.unit}
        if self.linked:
            data["linked"] = [other.to_dict() for other in self.linked]
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SweepAxis":
        """Build an axis from :meth:`to_dict` output."""
        if not isinstance(data, Mapping) or set(data) - {
            "path",
            "values",
            "unit",
            "linked",
        }:
            raise SweepSpecificationError(f"Not a sweep axis: {data!r}.")
        linked = data.get("linked", [])
        if not isinstance(linked, list):
            raise SweepSpecificationError(
                f"Axis {data.get('path')!r}: linked must be a list."
            )
        return cls(
            path=data.get("path"),
            values=data.get("values"),
            unit=data.get("unit"),
            linked=tuple(cls.from_dict(other) for other in linked),
        )


@dataclass(frozen=True)
class SweepReadout:
    """A model property read from every evaluated case, for plotting or export.

    Parameters
    ----------
    path : str
        Dotted public property path from the cell, resolved like a parameter
        path (each component on it must be parented to the one before it), but
        the property may be read-only; its value must be a real number, e.g.
        ``"reference_electrode_assembly.layup.anode.thickness"``.
    unit : str, optional
        Unit of the value, recorded with the results. Defaults to the entry of
        ``PARAMETER_UNITS`` for the path's last segment, if any.
    """

    path: str
    unit: Optional[str] = None

    def __post_init__(self) -> None:
        segments = _parse_path(self.path)
        unit = self.unit if self.unit is not None else PARAMETER_UNITS.get(segments[-1])
        if unit is not None and not isinstance(unit, str):
            raise SweepSpecificationError(
                f"Readout {self.path!r}: unit must be a string or None."
            )
        object.__setattr__(self, "unit", unit)

    def to_dict(self) -> Dict[str, Any]:
        """JSON-compatible form, read back by :meth:`from_dict`."""
        return {"path": self.path, "unit": self.unit}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SweepReadout":
        """Build a readout from :meth:`to_dict` output."""
        if not isinstance(data, Mapping) or set(data) - {"path", "unit"}:
            raise SweepSpecificationError(f"Not a sweep readout: {data!r}.")
        return cls(path=data.get("path"), unit=data.get("unit"))


@dataclass(frozen=True)
class SweepSpec:
    """What a sweep varies and what it measures.

    Parameters
    ----------
    axes : sequence of SweepAxis
        The swept parameters, applied to each case in this order. Paths must be
        distinct.
    metrics : sequence of str
        Cell metrics to read, from ``METRIC_UNITS``. Defaults to all of them.
    max_cases : int
        Upper bound on the number of cases (the product of the axis lengths).
        Raise it explicitly to run a larger sweep.
    schema_version : int
        Sweep schema version; only ``SWEEP_SCHEMA_VERSION`` is accepted.
    readouts : sequence of SweepReadout or str, optional
        Further model properties to read from every evaluated case (a string
        is a path with its default unit). Recorded in ``CaseResult.readouts``.
    fit_to_container : bool, optional
        Keep the baseline's container: after every parameter is applied, the
        electrode assemblies are resized to it with the cell's
        ``fit_assemblies_to_container``, filling the can with no clearance (a
        pouch cell: holding its thickness). The baseline's metrics are those of
        the stored design, not refitted. Cylindrical, prismatic and pouch cells.
    """

    axes: Tuple[SweepAxis, ...]
    metrics: Tuple[str, ...] = DEFAULT_METRICS
    max_cases: int = DEFAULT_MAX_CASES
    schema_version: int = SWEEP_SCHEMA_VERSION
    readouts: Tuple[SweepReadout, ...] = ()
    fit_to_container: bool = False

    def __post_init__(self) -> None:
        if self.schema_version != SWEEP_SCHEMA_VERSION or isinstance(
            self.schema_version, bool
        ):
            raise SweepSpecificationError(
                f"Unsupported sweep schema version {self.schema_version!r}; "
                f"this version reads {SWEEP_SCHEMA_VERSION}."
            )
        if isinstance(self.axes, (str, bytes)) or not isinstance(self.axes, Iterable):
            raise SweepSpecificationError("axes must be a sequence of SweepAxis.")
        axes = tuple(self.axes)
        if not axes:
            raise SweepSpecificationError("A sweep needs at least one axis.")
        paths = set()
        for axis in axes:
            if not isinstance(axis, SweepAxis):
                raise SweepSpecificationError(f"Not a SweepAxis: {axis!r}.")
            for applied in axis.applied:
                if applied.path in paths:
                    raise SweepSpecificationError(
                        f"The parameter {applied.path!r} is swept twice."
                    )
                paths.add(applied.path)

        if isinstance(self.readouts, (str, bytes, Mapping)) or not isinstance(
            self.readouts, Iterable
        ):
            raise SweepSpecificationError(
                "readouts must be a sequence of SweepReadout."
            )
        readouts = tuple(
            SweepReadout(item) if isinstance(item, str) else item
            for item in self.readouts
        )
        seen_readouts = set()
        for readout in readouts:
            if not isinstance(readout, SweepReadout):
                raise SweepSpecificationError(f"Not a SweepReadout: {readout!r}.")
            if readout.path in seen_readouts:
                raise SweepSpecificationError(
                    f"The readout {readout.path!r} is requested more than once."
                )
            seen_readouts.add(readout.path)
        if not isinstance(self.fit_to_container, bool):
            raise SweepSpecificationError(
                f"fit_to_container must be True or False, got {self.fit_to_container!r}."
            )

        if isinstance(self.metrics, (str, bytes)) or not isinstance(
            self.metrics, Iterable
        ):
            raise SweepSpecificationError("metrics must be a sequence of metric names.")
        metrics = tuple(self.metrics)
        if not metrics:
            raise SweepSpecificationError("A sweep needs at least one metric.")
        for name in metrics:
            if not isinstance(name, str) or name not in METRIC_UNITS:
                raise SweepSpecificationError(
                    f"Unknown metric {name!r}; supported metrics are {sorted(METRIC_UNITS)}."
                )
        if len(set(metrics)) != len(metrics):
            raise SweepSpecificationError("A metric is requested more than once.")

        if (
            isinstance(self.max_cases, bool)
            or not isinstance(self.max_cases, int)
            or self.max_cases < 1
        ):
            raise SweepSpecificationError(
                f"max_cases must be a positive integer, got {self.max_cases!r}."
            )
        count = math.prod(len(axis.values) for axis in axes)
        if count > self.max_cases:
            raise SweepSpecificationError(
                f"The sweep has {count} cases, more than max_cases={self.max_cases}. "
                "Pass a larger max_cases to run it."
            )
        object.__setattr__(self, "axes", axes)
        object.__setattr__(self, "metrics", metrics)
        object.__setattr__(self, "readouts", readouts)

    @property
    def case_count(self) -> int:
        """Number of cases: the product of the axis lengths."""
        return math.prod(len(axis.values) for axis in self.axes)

    @property
    def parameter_order(self) -> Tuple[str, ...]:
        """Parameter paths in the order they are applied: each axis, then its
        linked parameters. Without links, the axis paths in declared order."""
        return tuple(applied.path for axis in self.axes for applied in axis.applied)

    @property
    def parameter_units(self) -> Dict[str, Optional[str]]:
        """The unit of every applied parameter, linked ones included."""
        return {
            applied.path: applied.unit for axis in self.axes for applied in axis.applied
        }

    def to_dict(self) -> Dict[str, Any]:
        """JSON-compatible form, read back by :meth:`from_dict`.

        ``readouts`` and ``fit_to_container`` are written only when used, so a
        specification without them has the same form as before they existed.
        """
        data = {
            "schema_version": self.schema_version,
            "axes": [axis.to_dict() for axis in self.axes],
            "metrics": list(self.metrics),
            "max_cases": self.max_cases,
        }
        if self.readouts:
            data["readouts"] = [readout.to_dict() for readout in self.readouts]
        if self.fit_to_container:
            data["fit_to_container"] = True
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SweepSpec":
        """Build a specification from :meth:`to_dict` output."""
        allowed = {
            "schema_version",
            "axes",
            "metrics",
            "max_cases",
            "readouts",
            "fit_to_container",
        }
        if not isinstance(data, Mapping) or set(data) - allowed or "axes" not in data:
            raise SweepSpecificationError(f"Not a sweep specification: {data!r}.")
        axes = data["axes"]
        if not isinstance(axes, list):
            raise SweepSpecificationError("axes must be a list.")
        readouts = data.get("readouts", [])
        if not isinstance(readouts, list):
            raise SweepSpecificationError("readouts must be a list.")
        return cls(
            axes=tuple(SweepAxis.from_dict(axis) for axis in axes),
            metrics=tuple(data.get("metrics", DEFAULT_METRICS)),
            max_cases=data.get("max_cases", DEFAULT_MAX_CASES),
            schema_version=data.get("schema_version", SWEEP_SCHEMA_VERSION),
            readouts=tuple(SweepReadout.from_dict(item) for item in readouts),
            fit_to_container=data.get("fit_to_container", False),
        )


# ---------------------------------------------------------------------------
# Baseline snapshot
# ---------------------------------------------------------------------------


def _cell_base() -> type:
    from steer_opencell_design.Constructions.Cells.Base import _Cell

    return _Cell


def _class_path(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


@dataclass(frozen=True)
class BaselineSnapshot:
    """The serialized baseline cell every case is rebuilt from.

    Build one with :meth:`from_cell` (or :meth:`load` / :meth:`from_bytes`);
    construction checks that the bytes are canonical, i.e. that deserializing
    and re-serializing them reproduces them exactly.
    """

    payload: bytes = field(repr=False)
    sha256: str
    cell_class: str
    _cls: type = field(repr=False, compare=False)

    @classmethod
    def from_cell(cls, cell: Any) -> "BaselineSnapshot":
        """Snapshot ``cell`` without modifying it (it is only serialized)."""
        if not isinstance(cell, _cell_base()):
            raise BaselineSnapshotError(
                f"A sweep baseline must be a cell, got {type(cell).__name__}."
            )
        return cls._verified(cell.serialize(compress=False), type(cell))

    @classmethod
    def from_bytes(
        cls, payload: bytes, expected_sha256: Optional[str] = None
    ) -> "BaselineSnapshot":
        """Snapshot from bytes written by :meth:`save`, optionally checking their SHA-256."""
        if not isinstance(payload, (bytes, bytearray)):
            raise BaselineSnapshotError("A baseline snapshot payload must be bytes.")
        payload = bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        if expected_sha256 is not None and digest != expected_sha256:
            raise BaselineSnapshotError(
                f"Baseline SHA-256 is {digest}, expected {expected_sha256}."
            )
        from steer_core.Mixins.Serializer import SerializerMixin

        cell = SerializerMixin.deserialize(payload)
        if not isinstance(cell, _cell_base()):
            raise BaselineSnapshotError(
                f"The payload holds a {type(cell).__name__}, not a cell."
            )
        return cls._verified(payload, type(cell))

    @classmethod
    def load(
        cls, path: Union[str, os.PathLike], expected_sha256: Optional[str] = None
    ) -> "BaselineSnapshot":
        """Read a snapshot written by :meth:`save`."""
        return cls.from_bytes(Path(path).read_bytes(), expected_sha256=expected_sha256)

    def save(self, path: Union[str, os.PathLike]) -> None:
        """Write the snapshot bytes to ``path``."""
        Path(path).write_bytes(self.payload)

    @classmethod
    def _verified(cls, payload: bytes, cell_cls: type) -> "BaselineSnapshot":
        rebuilt = cell_cls.deserialize(payload)
        if type(rebuilt) is not cell_cls:
            raise BaselineSnapshotError(
                f"Deserializing the baseline gave a {type(rebuilt).__name__}, "
                f"not a {cell_cls.__name__}."
            )
        if rebuilt.serialize(compress=False) != payload:
            raise BaselineSnapshotError(
                "The baseline does not serialize reproducibly: deserializing and "
                "re-serializing it changes its bytes, so its cases would not start "
                "from the baseline."
            )
        return cls(
            payload=payload,
            sha256=hashlib.sha256(payload).hexdigest(),
            cell_class=_class_path(cell_cls),
            _cls=cell_cls,
        )

    def new_cell(self) -> Any:
        """A new, independent cell deserialized from the snapshot."""
        cell = self._cls.deserialize(self.payload)
        if type(cell) is not self._cls:
            raise BaselineSnapshotError(
                f"Deserializing the baseline gave a {type(cell).__name__}, "
                f"not a {self._cls.__name__}."
            )
        return cell


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SweepCase:
    """One combination of parameter values."""

    index: int
    case_id: str
    parameters: Tuple[Tuple[str, Number], ...]


def _case_id(
    snapshot: BaselineSnapshot, parameters: Sequence[Tuple[str, Number]]
) -> str:
    identity = {
        "schema_version": SWEEP_SCHEMA_VERSION,
        "cell_class": snapshot.cell_class,
        "baseline_sha256": snapshot.sha256,
        "parameters": [[path, value] for path, value in parameters],
    }
    return _sha256(_canonical_json(identity))[:CASE_ID_LENGTH]


def generate_cases(spec: SweepSpec, snapshot: BaselineSnapshot) -> List[SweepCase]:
    """Enumerate the full-factorial cases of ``spec`` (first axis slowest).

    Each case's parameters are, axis by axis, the axis's value followed by the
    values its linked parameters take with it."""
    cases = []
    for index, positions in enumerate(
        itertools.product(*(range(len(axis.values)) for axis in spec.axes))
    ):
        parameters = tuple(
            (applied.path, applied.values[position])
            for axis, position in zip(spec.axes, positions)
            for applied in axis.applied
        )
        cases.append(
            SweepCase(
                index=index,
                case_id=_case_id(snapshot, parameters),
                parameters=parameters,
            )
        )
    return cases


# ---------------------------------------------------------------------------
# Applying parameters
# ---------------------------------------------------------------------------


def _resolve(cell: Any, path: str, settable: bool = True) -> Tuple[Any, str]:
    """Return ``(owner, name)`` for a settable numeric property path on ``cell``.

    Raises SweepSpecificationError when the path does not name one, or when an
    object on it is not parented to the one before it (so that a change would
    not propagate to the cell). With ``settable=False`` (a readout) the last
    property may be read-only.
    """
    segments = _parse_path(path)
    kind = "Parameter" if settable else "Readout"
    owner = cell
    for depth, name in enumerate(segments):
        attribute = inspect.getattr_static(type(owner), name, None)
        if not isinstance(attribute, property):
            raise SweepSpecificationError(
                f"{kind} path {path!r}: {type(owner).__name__} has no public property {name!r}."
            )
        if depth == len(segments) - 1:
            if settable and attribute.fset is None:
                raise SweepSpecificationError(
                    f"Parameter path {path!r}: {type(owner).__name__}.{name} is read-only."
                )
            current = getattr(owner, name)
            if not _is_real(current):
                raise SweepSpecificationError(
                    f"{kind} path {path!r}: {type(owner).__name__}.{name} is "
                    f"{type(current).__name__}, not a number."
                )
            return owner, name
        child = getattr(owner, name)
        if not isinstance(child, PropagationMixin):
            raise SweepSpecificationError(
                f"{kind} path {path!r}: {type(owner).__name__}.{name} is "
                f"{type(child).__name__}, not a model component."
            )
        if (
            child._get_parent() is not owner
            or getattr(child, "_parent_attr_name", None) != name
        ):
            raise SweepSpecificationError(
                f"{kind} path {path!r}: {type(child).__name__} is not parented to "
                f"{type(owner).__name__} as {name!r}, so a change would not reach the cell."
            )
        owner = child
    raise AssertionError("unreachable")  # pragma: no cover


def _allowed_range(owner: Any, name: str) -> Optional[Tuple[float, float]]:
    attribute = inspect.getattr_static(type(owner), f"{name}_range", None)
    if not isinstance(attribute, property):
        return None
    bounds = getattr(owner, f"{name}_range")
    low, high = bounds
    return (
        float(low) if low is not None else -math.inf,
        float(high) if high is not None else math.inf,
    )


class _CaseFailure(Exception):
    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.message = message


def _describe(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def _failure_category(exc: BaseException, default: str) -> str:
    """``physically_invalid`` for a geometry the model proves impossible."""
    return PHYSICALLY_INVALID if isinstance(exc, GeometryValidityError) else default


def _read_diagnostics(cell: Any) -> List[Dict[str, Any]]:
    """The cell's geometry diagnostics, then its material diagnostics."""
    try:
        return list(cell.geometry_diagnostics()) + list(cell.material_diagnostics())
    except Exception as exc:
        raise _CaseFailure(GEOMETRY_CHECK_ERROR, _describe(exc)) from exc


def _read_readouts(cell: Any, readouts: Sequence[SweepReadout]) -> Dict[str, float]:
    values = {}
    for readout in readouts:
        try:
            owner, name = _resolve(cell, readout.path, settable=False)
            value = float(getattr(owner, name))
        except Exception as exc:
            raise _CaseFailure(
                METRIC_ERROR, f"readout {readout.path}: {_describe(exc)}"
            ) from exc
        if not math.isfinite(value):
            raise _CaseFailure(
                NON_FINITE_METRIC, f"readout {readout.path} is {value!r}."
            )
        values[readout.path] = value
    return values


def _supports_container_fit(cell: Any) -> bool:
    return (
        type(cell).fit_assemblies_to_container
        is not _cell_base().fit_assemblies_to_container
    )


def _recorded(caught: Sequence[warnings.WarningMessage]) -> Tuple[Dict[str, str], ...]:
    """The recorded warnings, de-duplicated, in the order first raised."""
    seen = set()
    recorded = []
    for item in caught:
        if not issubclass(item.category, RECORDED_WARNINGS):
            continue
        key = (item.category.__name__, str(item.message))
        if key in seen:
            continue
        seen.add(key)
        recorded.append({"category": key[0], "message": key[1]})
    return tuple(recorded)


def _read_metrics(cell: Any, metrics: Sequence[str]) -> Dict[str, float]:
    values = {}
    for name in metrics:
        try:
            value = float(getattr(cell, name))
        except Exception as exc:
            raise _CaseFailure(METRIC_ERROR, f"{name}: {_describe(exc)}") from exc
        if not math.isfinite(value):
            raise _CaseFailure(NON_FINITE_METRIC, f"{name} is {value!r}.")
        values[name] = value
    return values


def _apply_one(
    cell: Any, path: str, value: Number, units: Mapping[str, Optional[str]]
) -> None:
    """Set one parameter through its owner's public setter and propagate it."""
    try:
        owner, name = _resolve(cell, path)
    except SweepSpecificationError as exc:
        raise _CaseFailure(RESOLUTION_ERROR, str(exc)) from exc
    try:
        bounds = _allowed_range(owner, name)
    except Exception as exc:
        raise _CaseFailure(CONSTRAINT_ERROR, f"{path}_range: {_describe(exc)}") from exc
    if bounds is not None and not bounds[0] <= value <= bounds[1]:
        unit = f" {units[path]}" if units[path] else ""
        raise _CaseFailure(
            CONSTRAINT_VIOLATION,
            f"{path} = {value!r} is outside its allowed range "
            f"[{bounds[0]!r}, {bounds[1]!r}]{unit}.",
        )
    try:
        setattr(owner, name, value)
    except Exception as exc:
        raise _CaseFailure(
            _failure_category(exc, SETTER_ERROR),
            f"{path} = {value!r}: {_describe(exc)}",
        ) from exc
    if owner is not cell:
        try:
            owner.propagate_changes()
        except Exception as exc:
            raise _CaseFailure(
                _failure_category(exc, PROPAGATION_ERROR),
                f"{path}: {_describe(exc)}",
            ) from exc


def _apply(
    cell: Any,
    spec: SweepSpec,
    parameters: Sequence[Tuple[str, Number]],
    container: Any = None,
) -> Tuple[Dict[str, float], Tuple[Dict[str, Any], ...]]:
    """Apply the case's parameters, fit the container if asked, and check that
    every parameter still has its value. Returns the realized parameters and
    the container-fit records (empty without ``fit_to_container``);
    ``container`` is the baseline's ``_container_reference()``."""
    units = spec.parameter_units
    # The last parameter of each axis's linked group: warnings raised before it
    # describe a state (one weight changed, its partner not yet) the case never
    # has, so they are discarded; the last one recalculates the model, and any
    # warning that still applies is raised (and recorded) again then.
    group_ends = set(itertools.accumulate(len(axis.applied) for axis in spec.axes))
    for position, (path, value) in enumerate(parameters, start=1):
        if position in group_ends:
            _apply_one(cell, path, value, units)
        else:
            with warnings.catch_warnings(record=True):
                warnings.simplefilter("always")
                _apply_one(cell, path, value, units)

    fit: Tuple[Dict[str, Any], ...] = ()
    if spec.fit_to_container:
        try:
            fit = tuple(
                dict(record) for record in cell.fit_assemblies_to_container(container)
            )
        except Exception as exc:
            raise _CaseFailure(
                _failure_category(exc, CONTAINER_FIT_ERROR),
                f"fitting the assemblies to the container: {_describe(exc)}",
            ) from exc

    realized = {}
    for path, value in parameters:
        try:
            owner, name = _resolve(cell, path)
            actual = float(getattr(owner, name))
        except Exception as exc:
            raise _CaseFailure(
                RESOLUTION_ERROR, f"{path} cannot be read back: {_describe(exc)}"
            ) from exc
        if not math.isclose(actual, value, rel_tol=RTOL, abs_tol=ATOL):
            raise _CaseFailure(
                VALUE_NOT_REALIZED,
                f"{path} was set to {value!r} but is {actual!r} after all parameters were applied"
                + (
                    " and the assemblies were fitted to the container."
                    if spec.fit_to_container
                    else "."
                ),
            )
        realized[path] = actual
    return realized, fit


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CaseResult:
    """The outcome of one case.

    ``metrics`` and ``realized_parameters`` are empty when ``status`` is
    ``"failed"``; ``error_category`` and ``error_message`` then say why.
    ``elapsed_s`` is wall time and is not part of any comparison.

    ``warnings`` are the model warnings raised while the case was evaluated
    (see ``RECORDED_WARNINGS``), each ``{"category", "message"}``.
    ``geometry_status`` is the cell's ``geometry_status`` for an evaluated case
    (``"clear"``, ``"adjusted"`` or ``"conflict"``), ``"invalid"`` for a
    ``physically_invalid`` failure, and ``None`` for other failures;
    ``diagnostics`` are the cell's ``geometry_diagnostics()``. A ``conflict``
    case keeps ``status == "ok"`` and its metrics -- the model computed them --
    so it can be inspected, but its assembly is more than the 2 mm fit
    tolerance larger than its encapsulation: exclude it from rankings and
    Pareto fronts (``SweepResult.geometry_clear``). ``diagnostics`` also hold
    the cell's ``material_diagnostics()`` (severity ``review``), which do
    not affect ``geometry_status``.

    ``readouts`` are the values of the specification's readouts, and
    ``container_fit`` the records of ``fit_assemblies_to_container`` (each
    ``{"quantity", "value", "limit", "cavity", "unit"}``); both are empty when
    not requested or when the case failed.
    """

    sweep_id: str
    case_id: str
    case_index: int
    parameters: Tuple[Tuple[str, Number], ...]
    parameter_units: Dict[str, Optional[str]]
    realized_parameters: Dict[str, float]
    metrics: Dict[str, float]
    metric_units: Dict[str, str]
    status: str
    error_category: Optional[str]
    error_message: Optional[str]
    elapsed_s: float
    warnings: Tuple[Dict[str, str], ...] = ()
    geometry_status: Optional[str] = None
    diagnostics: Tuple[Dict[str, Any], ...] = ()
    readouts: Dict[str, float] = field(default_factory=dict)
    container_fit: Tuple[Dict[str, Any], ...] = ()

    @property
    def ok(self) -> bool:
        """Whether the case was evaluated."""
        return self.status == STATUS_OK

    @property
    def error_kind(self) -> Optional[str]:
        """``"invalid_parameters"``, ``"model_evaluation"`` or ``"serialization"``
        for a failed case (see ``ERROR_KINDS``); ``None`` for one that succeeded."""
        return ERROR_KINDS.get(self.error_category)

    def to_dict(self) -> Dict[str, Any]:
        """JSON-compatible form, read back by :meth:`from_dict`."""
        return {
            "sweep_id": self.sweep_id,
            "case_id": self.case_id,
            "case_index": self.case_index,
            "parameters": [[path, value] for path, value in self.parameters],
            "parameter_units": dict(self.parameter_units),
            "realized_parameters": dict(self.realized_parameters),
            "metrics": dict(self.metrics),
            "metric_units": dict(self.metric_units),
            "status": self.status,
            "error_category": self.error_category,
            "error_message": self.error_message,
            "elapsed_s": self.elapsed_s,
            "warnings": [dict(item) for item in self.warnings],
            "geometry_status": self.geometry_status,
            "diagnostics": [dict(item) for item in self.diagnostics],
            "readouts": dict(self.readouts),
            "container_fit": [dict(item) for item in self.container_fit],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CaseResult":
        """Build a result from :meth:`to_dict` output (schema 1 or 2)."""
        values = dict(data)
        values["parameters"] = tuple(
            (path, value) for path, value in values["parameters"]
        )
        values["warnings"] = tuple(dict(item) for item in values.get("warnings", ()))
        values["diagnostics"] = tuple(
            dict(item) for item in values.get("diagnostics", ())
        )
        values["readouts"] = dict(values.get("readouts", {}))
        values["container_fit"] = tuple(
            dict(item) for item in values.get("container_fit", ())
        )
        return cls(**values)


def _environment() -> Dict[str, Any]:
    import steer_opencell_design

    versions = {}
    for name in _DEPENDENCIES:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return {
        "package_version": steer_opencell_design.__version__,
        "dependencies": versions,
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "git": _git_state(),
        "opencell_env": os.environ.get("OPENCELL_ENV", "development"),
    }


def _git_state() -> Optional[Dict[str, Any]]:
    """The revision of the source checkout this package runs from, if any."""
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists():
        return None
    try:
        revision = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return {"revision": revision, "dirty": bool(status.strip())}


def _build_manifest(
    spec: SweepSpec,
    snapshot: BaselineSnapshot,
    baseline_metrics: Dict[str, float],
    execution: Dict[str, Any],
    baseline_diagnostics: Optional[List[Dict[str, Any]]] = None,
    baseline_readouts: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    canonical = {
        "schema_version": spec.schema_version,
        "cell_class": snapshot.cell_class,
        "baseline_sha256": snapshot.sha256,
        "parameter_order": list(spec.parameter_order),
        "parameters": [axis.to_dict() for axis in spec.axes],
        "metrics": [
            {"name": name, "unit": METRIC_UNITS[name]} for name in spec.metrics
        ],
        "case_count": spec.case_count,
        "enumeration": "full-factorial, first axis slowest",
    }
    # Written only when used, so a sweep without them keeps its sweep ID.
    if spec.readouts:
        canonical["readouts"] = [readout.to_dict() for readout in spec.readouts]
    if spec.fit_to_container:
        canonical["fit_to_container"] = "fill"
    return {
        "schema_version": spec.schema_version,
        "sweep_id": _sha256(_canonical_json(canonical)),
        "canonical": canonical,
        "specification": spec.to_dict(),
        "baseline": {
            "sha256": snapshot.sha256,
            "cell_class": snapshot.cell_class,
            "payload_bytes": len(snapshot.payload),
            "metrics": baseline_metrics,
            "geometry_status": (
                None
                if baseline_diagnostics is None
                else _geometry_status(baseline_diagnostics)
            ),
            "diagnostics": baseline_diagnostics,
            "readouts": baseline_readouts or {},
        },
        "environment": _environment(),
        "execution": execution,
    }


def _csv_header(name: str, unit: Optional[str]) -> str:
    return f"{name}[{unit}]" if unit else name


def _csv_value(text: str) -> Any:
    if text == "":
        return None
    if _INTEGER_TEXT.match(text):
        return int(text)
    return float(text)


@dataclass(frozen=True)
class SweepResult:
    """A sweep's manifest and its case results, in case-index order."""

    manifest: Dict[str, Any]
    results: Tuple[CaseResult, ...]

    @property
    def sweep_id(self) -> str:
        """SHA-256 of the sweep's canonical identity (see the module docs)."""
        return self.manifest["sweep_id"]

    @property
    def succeeded(self) -> Tuple[CaseResult, ...]:
        """Results whose case was evaluated."""
        return tuple(result for result in self.results if result.ok)

    @property
    def failed(self) -> Tuple[CaseResult, ...]:
        """Results whose case failed."""
        return tuple(result for result in self.results if not result.ok)

    @property
    def geometry_clear(self) -> Tuple[CaseResult, ...]:
        """Evaluated cases without a geometry conflict.

        The set to rank, screen or build a Pareto front from: a conflict case
        has metrics, but for an assembly more than the 2 mm fit tolerance
        larger than its encapsulation.
        """
        return tuple(
            result
            for result in self.results
            if result.ok and result.geometry_status != GEOMETRY_CONFLICT
        )

    @property
    def geometry_conflicts(self) -> Tuple[CaseResult, ...]:
        """Evaluated cases whose assembly does not fit its encapsulation."""
        return tuple(
            result
            for result in self.results
            if result.ok and result.geometry_status == GEOMETRY_CONFLICT
        )

    def summary(self) -> Dict[str, Any]:
        """Counts of the cases by status, error category, geometry status,
        diagnostic code and warning, for reporting a sweep at a glance."""

        def count(values: Iterable[Any]) -> Dict[str, int]:
            counts: Dict[str, int] = {}
            for value in values:
                counts[value] = counts.get(value, 0) + 1
            return dict(sorted(counts.items()))

        return {
            "cases": len(self.results),
            "status": count(result.status for result in self.results),
            "error_category": count(
                result.error_category
                for result in self.results
                if result.error_category
            ),
            "geometry_status": count(
                result.geometry_status
                for result in self.results
                if result.geometry_status
            ),
            "diagnostic_codes": count(
                f"{item['code']} ({item['severity']})"
                for result in self.results
                for item in result.diagnostics
            ),
            "warnings": count(
                f"{item['category']}: {item['message']}"
                for result in self.results
                for item in result.warnings
            ),
        }

    def to_dict(self) -> Dict[str, Any]:
        """JSON-compatible form, read back by :meth:`from_dict`."""
        return {
            "manifest": self.manifest,
            "results": [result.to_dict() for result in self.results],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SweepResult":
        """Build a result from :meth:`to_dict` output."""
        return cls(
            manifest=dict(data["manifest"]),
            results=tuple(CaseResult.from_dict(result) for result in data["results"]),
        )

    def to_json(self, path: Union[str, os.PathLike, None] = None) -> str:
        """Return the result as JSON, and write it to ``path`` if given."""
        text = json.dumps(self.to_dict(), sort_keys=True, indent=2, allow_nan=False)
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    @classmethod
    def from_json(cls, path: Union[str, os.PathLike]) -> "SweepResult":
        """Read a result from a file written by :meth:`to_json`."""
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_rows(self) -> List[Dict[str, Any]]:
        """One flat dict per case, keyed by the CSV column names."""
        canonical = self.manifest["canonical"]
        rows = []
        for result in self.results:
            row: Dict[str, Any] = {
                "sweep_id": result.sweep_id,
                "case_index": result.case_index,
                "case_id": result.case_id,
                "status": result.status,
                "error_category": result.error_category,
                "error_message": result.error_message,
                "elapsed_s": result.elapsed_s,
                "geometry_status": result.geometry_status,
                "diagnostics": "; ".join(
                    f"{item['code']} ({item['severity']})"
                    for item in result.diagnostics
                )
                or None,
                "warnings": " | ".join(
                    f"{item['category']}: {item['message']}" for item in result.warnings
                )
                or None,
            }
            if canonical.get("fit_to_container"):
                row["container_fit"] = (
                    "; ".join(
                        f"{item['quantity']} {item['value']!r} of {item['limit']!r} {item['unit']}"
                        for item in result.container_fit
                    )
                    or None
                )
            parameters = dict(result.parameters)
            for axis in canonical["parameters"]:
                for applied in [axis] + list(axis.get("linked", [])):
                    path, unit = applied["path"], applied["unit"]
                    row[_csv_header(f"param:{path}", unit)] = parameters[path]
                    row[_csv_header(f"realized:{path}", unit)] = (
                        result.realized_parameters.get(path)
                    )
            for metric in canonical["metrics"]:
                row[_csv_header(f"metric:{metric['name']}", metric["unit"])] = (
                    result.metrics.get(metric["name"])
                )
            for readout in canonical.get("readouts", []):
                row[_csv_header(f"readout:{readout['path']}", readout["unit"])] = (
                    result.readouts.get(readout["path"])
                )
            rows.append(row)
        return rows

    def to_csv(self, path: Union[str, os.PathLike, None] = None) -> str:
        """Return the results as CSV, and write them to ``path`` if given.

        Floats are written as their ``repr``, so :meth:`read_csv` reads back
        exactly the values of :meth:`to_rows`. Units are in the column names.
        """
        rows = self.to_rows()
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer, fieldnames=list(rows[0]) if rows else [], lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: (
                        ""
                        if value is None
                        else repr(value) if isinstance(value, float) else value
                    )
                    for key, value in row.items()
                }
            )
        text = buffer.getvalue()
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text

    @staticmethod
    def read_csv(path: Union[str, os.PathLike]) -> List[Dict[str, Any]]:
        """Read rows written by :meth:`to_csv`, typed as in :meth:`to_rows`."""
        text_columns = {
            "sweep_id",
            "case_id",
            "status",
            "error_category",
            "error_message",
            "geometry_status",
            "diagnostics",
            "warnings",
            "container_fit",
        }
        with open(path, newline="", encoding="utf-8") as handle:
            rows = []
            for raw in csv.DictReader(handle):
                rows.append(
                    {
                        key: (
                            (value or None)
                            if key in text_columns
                            else _csv_value(value)
                        )
                        for key, value in raw.items()
                    }
                )
        return rows

    def matches(
        self, other: "SweepResult", rtol: float = RTOL, atol: float = ATOL
    ) -> List[str]:
        """Differences from ``other``; empty when the two sweeps agree.

        Compares the sweep ID, the baseline SHA-256, the cases in order (ID,
        parameters, status, error category, metric units, geometry status, the
        code and severity of each diagnostic, and the class of each warning)
        and every metric, realized parameter, readout and container-fit extent
        within ``rtol`` / ``atol``.
        Warning and diagnostic message text is not compared: it quotes values
        that may differ in the last digits between machines. Timings, the
        environment and how the sweep was executed are ignored.
        """
        problems = []
        if self.sweep_id != other.sweep_id:
            problems.append(f"sweep_id {self.sweep_id} != {other.sweep_id}")
        mine_sha = self.manifest.get("baseline", {}).get("sha256")
        theirs_sha = other.manifest.get("baseline", {}).get("sha256")
        if mine_sha != theirs_sha:
            problems.append(f"baseline sha256 {mine_sha} != {theirs_sha}")
        if len(self.results) != len(other.results):
            problems.append(f"{len(self.results)} cases != {len(other.results)} cases")
        for mine, theirs in zip(self.results, other.results):
            label = f"case {mine.case_index}"
            for name in (
                "case_id",
                "case_index",
                "parameters",
                "status",
                "error_category",
                "metric_units",
                "geometry_status",
            ):
                if getattr(mine, name) != getattr(theirs, name):
                    problems.append(
                        f"{label}: {name} {getattr(mine, name)!r} != {getattr(theirs, name)!r}"
                    )
            for name, fields in (
                ("diagnostics", ("code", "severity")),
                ("warnings", ("category",)),
            ):
                a = [tuple(item[f] for f in fields) for item in getattr(mine, name)]
                b = [tuple(item[f] for f in fields) for item in getattr(theirs, name)]
                if a != b:
                    problems.append(f"{label}: {name} {a!r} != {b!r}")
            for kind in ("metrics", "realized_parameters", "readouts"):
                a, b = getattr(mine, kind), getattr(theirs, kind)
                if set(a) != set(b):
                    problems.append(f"{label}: {kind} keys differ")
                    continue
                for key in a:
                    if not math.isclose(a[key], b[key], rel_tol=rtol, abs_tol=atol):
                        problems.append(f"{label}: {key} {a[key]!r} != {b[key]!r}")
            a_fit = [
                (item["quantity"], item["value"], item["limit"])
                for item in mine.container_fit
            ]
            b_fit = [
                (item["quantity"], item["value"], item["limit"])
                for item in theirs.container_fit
            ]
            if [q for q, _, _ in a_fit] != [q for q, _, _ in b_fit] or any(
                not math.isclose(x, y, rel_tol=rtol, abs_tol=atol)
                for (_, *xs), (_, *ys) in zip(a_fit, b_fit)
                for x, y in zip(xs, ys)
            ):
                problems.append(f"{label}: container_fit {a_fit!r} != {b_fit!r}")
        return problems


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------


def _evaluate(
    snapshot: BaselineSnapshot, spec: SweepSpec, case: SweepCase, sweep_id: str
) -> CaseResult:
    started = time.perf_counter()
    realized: Dict[str, float] = {}
    metrics: Dict[str, float] = {}
    readouts: Dict[str, float] = {}
    fit: Tuple[Dict[str, Any], ...] = ()
    diagnostics: List[Dict[str, Any]] = []
    category = message = None
    # Record the model's warnings for this case instead of letting them reach
    # the console (or vanish in a worker). ``catch_warnings`` changes
    # process-global state and is not thread-safe: a sweep evaluates one case
    # at a time per process, but two sweeps run concurrently in threads of one
    # process could record each other's warnings.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            try:
                cell = snapshot.new_cell()
            except Exception as exc:
                raise _CaseFailure(RECONSTRUCTION_ERROR, _describe(exc)) from exc
            container = None
            if spec.fit_to_container:
                try:
                    container = cell._container_reference()
                except Exception as exc:
                    raise _CaseFailure(CONTAINER_FIT_ERROR, _describe(exc)) from exc
            realized, fit = _apply(cell, spec, case.parameters, container)
            metrics = _read_metrics(cell, spec.metrics)
            readouts = _read_readouts(cell, spec.readouts)
            diagnostics = _read_diagnostics(cell)
        except _CaseFailure as failure:
            realized, metrics, readouts, fit, diagnostics = {}, {}, {}, (), []
            category, message = failure.category, failure.message
    if category is None:
        geometry = _geometry_status(diagnostics)
    elif category == PHYSICALLY_INVALID:
        geometry = INVALID_GEOMETRY_STATUS
    else:
        geometry = None
    return CaseResult(
        sweep_id=sweep_id,
        case_id=case.case_id,
        case_index=case.index,
        parameters=case.parameters,
        parameter_units=spec.parameter_units,
        realized_parameters=realized,
        metrics=metrics,
        metric_units={name: METRIC_UNITS[name] for name in spec.metrics},
        status=STATUS_OK if category is None else STATUS_FAILED,
        error_category=category,
        error_message=message,
        elapsed_s=time.perf_counter() - started,
        warnings=_recorded(caught),
        geometry_status=geometry,
        diagnostics=tuple(diagnostics),
        readouts=readouts,
        container_fit=fit,
    )


def _usable_cpus() -> int:
    """CPUs this process may run on."""
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:  # macOS, Windows
        return os.cpu_count() or 1


def _validate_execution(workers: Any, start_method: Any) -> Tuple[int, str]:
    if (
        isinstance(workers, bool)
        or not isinstance(workers, numbers.Integral)
        or workers < 1
    ):
        raise SweepSpecificationError(
            f"workers must be a positive integer, got {workers!r}."
        )
    workers = int(workers)
    available = _usable_cpus()
    if workers > available:
        raise SweepSpecificationError(
            f"workers={workers} is more than the {available} CPUs available to "
            "this process."
        )
    if start_method is None:
        start_method = "spawn"
    if start_method not in START_METHODS:
        raise SweepSpecificationError(
            f"start_method must be one of {START_METHODS}, got {start_method!r}."
        )
    if start_method not in multiprocessing.get_all_start_methods():
        raise SweepSpecificationError(
            f"The {start_method!r} start method is not available on this platform."
        )
    return workers, start_method


class _ExecutionFailure(Exception):
    def __init__(self, message: str, in_flight: Iterable[SweepCase]) -> None:
        super().__init__(message)
        self.in_flight = sorted(in_flight, key=lambda case: case.index)


# State of a worker process, set once by ``_worker_init``.
_WORKER_STATE: Optional[Tuple[BaselineSnapshot, SweepSpec, str]] = None


def _worker_init(path: str, sha256: str, spec: SweepSpec, sweep_id: str) -> None:
    """Pool initializer: load and check the baseline snapshot in this worker."""
    global _WORKER_STATE
    snapshot = BaselineSnapshot.load(path, expected_sha256=sha256)
    _WORKER_STATE = (snapshot, spec, sweep_id)


def _worker_run(
    index: int, case_id: str, parameters: Tuple[Tuple[str, Number], ...]
) -> CaseResult:
    """Evaluate one case in a worker, exactly as ``workers=1`` does."""
    if _WORKER_STATE is None:
        raise RuntimeError("The sweep worker was not initialized.")
    snapshot, spec, sweep_id = _WORKER_STATE
    if _case_id(snapshot, parameters) != case_id:
        raise RuntimeError(
            f"Case {index}: the worker derives a different case ID than {case_id}."
        )
    case = SweepCase(index=index, case_id=case_id, parameters=tuple(parameters))
    return _evaluate(snapshot, spec, case, sweep_id)


def _run_sequential(
    snapshot: BaselineSnapshot,
    spec: SweepSpec,
    cases: Sequence[SweepCase],
    sweep_id: str,
    done: Dict[int, CaseResult],
) -> None:
    for case in cases:
        try:
            done[case.index] = _evaluate(snapshot, spec, case, sweep_id)
        except Exception as exc:
            raise _ExecutionFailure(
                f"Case {case.index} ({case.case_id}) raised outside case "
                f"evaluation: {_describe(exc)}",
                in_flight=(case,),
            ) from exc


def _run_parallel(
    snapshot: BaselineSnapshot,
    spec: SweepSpec,
    cases: Sequence[SweepCase],
    sweep_id: str,
    processes: int,
    start_method: str,
    done: Dict[int, CaseResult],
) -> None:
    # The baseline goes to the workers through a private temporary file, not
    # the initializer arguments: with spawn, those are written into each new
    # worker's bootstrap pipe, and a payload larger than the pipe buffer blocks
    # the parent until that worker has imported the package and read it, which
    # serializes worker start-up. The directory is removed once the pool is
    # shut down.
    with tempfile.TemporaryDirectory(prefix="opencell-sweep-") as folder:
        baseline_path = os.path.join(folder, "baseline.bin")
        snapshot.save(baseline_path)
        executor = concurrent.futures.ProcessPoolExecutor(
            max_workers=processes,
            mp_context=multiprocessing.get_context(start_method),
            initializer=_worker_init,
            initargs=(baseline_path, snapshot.sha256, spec, sweep_id),
        )
        pending: Dict[concurrent.futures.Future, SweepCase] = {}
        queue = iter(cases)
        limit = processes * _IN_FLIGHT_PER_WORKER
        try:
            while True:
                for case in itertools.islice(queue, limit - len(pending)):
                    try:
                        future = executor.submit(
                            _worker_run, case.index, case.case_id, case.parameters
                        )
                    except Exception as exc:
                        raise _ExecutionFailure(
                            f"The worker process pool cannot accept cases: {_describe(exc)}",
                            in_flight=(case, *pending.values()),
                        ) from exc
                    pending[future] = case
                if not pending:
                    return
                finished, _ = concurrent.futures.wait(
                    pending, return_when=concurrent.futures.FIRST_COMPLETED
                )
                failure = None
                for future in sorted(finished, key=lambda f: pending[f].index):
                    case = pending[future]
                    exc = future.exception()
                    if exc is None:
                        result = future.result()
                        if (result.case_index, result.case_id) != (
                            case.index,
                            case.case_id,
                        ):
                            exc = RuntimeError(
                                f"A worker returned case {result.case_index} "
                                f"({result.case_id}) for case {case.index} ({case.case_id})."
                            )
                        else:
                            del pending[future]
                            done[case.index] = result
                            continue
                    if failure is None:
                        failure = (case, exc)
                if failure is not None:
                    case, exc = failure
                    if isinstance(exc, concurrent.futures.process.BrokenProcessPool):
                        message = (
                            "The worker process pool broke: a worker process died or "
                            f"could not start ({_describe(exc)})"
                        )
                    else:
                        message = (
                            f"Case {case.index} ({case.case_id}) raised in its worker "
                            f"outside case evaluation: {_describe(exc)}"
                        )
                    raise _ExecutionFailure(
                        message, in_flight=pending.values()
                    ) from exc
        finally:
            executor.shutdown(wait=True, cancel_futures=True)


def run_sweep(
    baseline: Any,
    spec: SweepSpec,
    *,
    workers: int = 1,
    start_method: Optional[str] = None,
) -> SweepResult:
    """Evaluate every case of ``spec`` on ``baseline``.

    Parameters
    ----------
    baseline : cell or BaselineSnapshot
        The cell to sweep (it is serialized once and never modified), or a
        snapshot of one, e.g. loaded with :meth:`BaselineSnapshot.load` to
        replay a sweep.
    spec : SweepSpec
        What to vary and what to measure.
    workers : int
        ``1`` (the default) evaluates the cases one after another in this
        process. ``N > 1`` evaluates them in up to ``N`` worker processes (no
        more than there are cases); ``N`` may not exceed the CPUs available
        to this process. The results are the same either way. Each parallel
        sweep pays a start-up of about a second, so ``1`` is usually faster:
        for the LFP flat-wound prismatic reference cell on an Apple M1, only
        100 cases on 4 workers beat sequential (1.20x, 2.85 s vs 3.42 s);
        10 and 50 cases, and 8 workers, were slower (see the Parameter Sweeps
        guide).
    start_method : {"spawn", "forkserver"}, optional
        How worker processes are started; ``"spawn"`` when omitted. ``"fork"``
        is refused. A script that runs a parallel sweep must guard its entry
        point with ``if __name__ == "__main__":``.

    Returns
    -------
    SweepResult
        The manifest and one result per case, in case-index order. A case that
        fails is reported in its result and does not stop the others.

    Raises
    ------
    SweepSpecificationError
        If a path or metric does not apply to the baseline cell, or the
        execution options are invalid; nothing is evaluated then.
    BaselineSnapshotError
        If the baseline cannot be snapshotted reproducibly.
    SweepExecutionError
        If the sweep cannot be carried out: a worker process dies, the pool
        cannot start, or an exception escapes case evaluation. It carries the
        finished cases and the IDs of the unfinished ones.
    """
    if not isinstance(spec, SweepSpec):
        raise SweepSpecificationError(
            f"spec must be a SweepSpec, got {type(spec).__name__}."
        )
    workers, start_method = _validate_execution(workers, start_method)
    snapshot = (
        baseline
        if isinstance(baseline, BaselineSnapshot)
        else BaselineSnapshot.from_cell(baseline)
    )

    probe = snapshot.new_cell()
    for axis in spec.axes:
        for applied in axis.applied:
            _resolve(probe, applied.path)
    for readout in spec.readouts:
        _resolve(probe, readout.path, settable=False)
    if spec.fit_to_container and not _supports_container_fit(probe):
        raise SweepSpecificationError(
            f"fit_to_container: {type(probe).__name__} has no container to fit its "
            "electrode assemblies to (cylindrical, prismatic and pouch cells do)."
        )
    for name in spec.metrics:
        if not isinstance(inspect.getattr_static(type(probe), name, None), property):
            raise SweepSpecificationError(
                f"{type(probe).__name__} has no metric {name!r}."
            )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            baseline_metrics = _read_metrics(probe, spec.metrics)
            baseline_readouts = _read_readouts(probe, spec.readouts)
            baseline_diagnostics = _read_diagnostics(probe)
        except _CaseFailure as failure:
            raise BaselineSnapshotError(
                f"The baseline's metrics cannot be read: {failure.message}"
            ) from failure

    cases = generate_cases(spec, snapshot)
    processes = min(workers, len(cases))
    parallel = processes > 1
    execution = {
        "mode": "process_pool" if parallel else "sequential",
        "workers": workers,
        "processes": processes if parallel else 0,
        "start_method": start_method if parallel else None,
    }
    manifest = _build_manifest(
        spec,
        snapshot,
        baseline_metrics,
        execution,
        baseline_diagnostics,
        baseline_readouts,
    )
    sweep_id = manifest["sweep_id"]

    done: Dict[int, CaseResult] = {}
    try:
        if parallel:
            _run_parallel(
                snapshot, spec, cases, sweep_id, processes, start_method, done
            )
        else:
            _run_sequential(snapshot, spec, cases, sweep_id, done)
    except _ExecutionFailure as failure:
        partial = SweepResult(
            manifest=manifest, results=tuple(done[i] for i in sorted(done))
        )
        unfinished = [case.case_id for case in cases if case.index not in done]
        raise SweepExecutionError(
            f"{failure} {len(done)} of {len(cases)} cases finished.",
            partial=partial,
            unfinished_case_ids=unfinished,
            in_flight_case_ids=[case.case_id for case in failure.in_flight],
        ) from failure.__cause__
    return SweepResult(
        manifest=manifest, results=tuple(done[case.index] for case in cases)
    )
