# SPDX-FileCopyrightText: 2024-2026 Stanford University
# SPDX-License-Identifier: AGPL-3.0-or-later

"""
STEER OpenCell Design — A Python package for designing and modeling battery cells.

This package provides a hierarchical, composable API for building virtual battery
cells from raw materials up to complete cell assemblies. The modeling hierarchy is::

    Materials → Formulations → Electrodes → Layups → Assemblies → Cells

Supported cell formats:
    - Cylindrical (e.g., 18650, 21700, 4680)
    - Prismatic (hard-case)
    - Pouch (soft-pack)
    - Flex-frame (solid-state)

All public classes are re-exported from this top-level namespace for convenience::

    import steer_opencell_design as ocd
    cell = ocd.CylindricalCell(...)

Unit and curve contract
-----------------------
Values are stored internally in SI base units and converted to more
convenient industry units at the public API boundary.

**Internal SI storage:**

- Charge: ampere-seconds (A·s).
- Mass: kilograms (kg).
- Length, area, volume: metres (m, m², m³).
- Voltage: volts (V, referenced to Li/Li+ for half-cell curves).
- Specific cost: $/kg.

**Public-API units:**

- Capacity properties (e.g. ``cell.irreversible_capacity``) return
  ampere-hours (Ah); DataFrame columns are labelled ``"Capacity (Ah)"``.
- Densities / loadings in the Dash UI are exposed in g/cm³, mg/cm², etc.

**Curve ndarray layout** (applies to ``_specific_capacity_curve`` and
``_areal_capacity_curve`` on active materials, formulations, electrodes,
layups, assemblies and cells):

- Column 0: charge (A·s/kg for specific, A·s/m² for areal, A·s for full-cell).
- Column 1: voltage (V vs Li/Li+ for half-cell curves; full-cell OCV for cells).
- Column 2: direction flag, ``+1`` for charge and ``-1`` for discharge.

**N/P ratio (``layup.np_ratio``):** ratio of the maximum areal capacity of
the anode to the maximum areal capacity of the cathode (i.e. ratio of the
max x-axis values on the paired areal-capacity curves; see
``steer_core.CurveComposition``). This is *not* a textbook
reversible-capacity N/P unless the two Q_max points correspond to the same
SOC window.

**Full-cell OCV construction:** the full-cell capacity curve is
``V_full = V_cathode − V_anode`` at matched areal capacity; the full-cell
capacity axis is the intersection of the two electrode areal-capacity
ranges.

**Anode-free convention:** anode-free designs use
``Anode(formulation=None, ...)`` with a ``V = 0`` voltage proxy and
``layup.np_ratio = inf``.  ``mass_loading`` and ``calender_density`` describe a
coating, so they must be omitted when ``formulation`` is None and are required
when it is not (``porosity`` may stand in for ``calender_density``: give one of
the two).  Only an ``Anode`` may be formulation-free.  An anode-free anode may
carry an inert ``Interlayer`` (e.g. an Ag-C nucleation layer): it adds mass,
cost and thickness and is the anode's coating geometrically.

**Solid-state convention:** a composite electrode carries its solid electrolyte
in its formulation (``solid_electrolytes={...}``, as mass or, with
``basis="volume"``, volume percentages); the separator is a
``SolidElectrolyteSeparator`` (``deposition="freestanding"``, ``"coated_on_cathode"``
or ``"coated_on_anode"``; a coated one takes its electrode's footprint); and a cell
without liquid takes ``electrolyte=None``.
``cell.ionic_pathway`` says what conducts ions through each layer, and an
``IonicPathwayWarning`` names any layer with nothing to (a warning, not an
error, so a design can pass through such a state while it is edited).

**Built-charged convention:** a cell is built discharged unless its cathode is made
charged: ``made_charged = True`` on an active material marks one that goes in without
the lithium or sodium it cycles (sulfur) or full of it (a metal foil anode). The
electrodes are paired where they were made: at zero capacity, or at the charge of the
materials made charged, so that a cell built charged starts at the charged end of its
curve and its ``cell.built_state_of_charge`` is 100 %. A ``LithiumInventoryWarning``
says when neither electrode brings the lithium. Engines before 1.10.0 refuse to load
such a cell.

**State of charge:** a design's parameters are the cell as built.
``cell.at_state_of_charge(percent)`` returns a copy with the size the cell has at a state
of charge, from its active materials' ``expansion_coefficient`` and the room its
container leaves, and never changes the cell itself.
"""

__version__ = "1.10.1"

# Register OpenCell domain tables with the base DataManager so
# that URL routing (materials/ vs cells/) works for any DataManager instance.
from steer_opencell_design.Data.OpenCellDataManager import register_opencell_tables as _register_tables  # noqa: E402
_register_tables()

# import materials
from .Materials.ActiveMaterials import CathodeMaterial, AnodeMaterial
from .Materials.Binders import Binder
from .Materials.ConductiveAdditives import ConductiveAdditive
from .Materials.Electrolytes import Electrolyte, SolidElectrolyte
from .Materials.Other import TapeMaterial, SeparatorMaterial, CurrentCollectorMaterial, PrismaticContainerMaterial, LaminateMaterial, InsulationMaterial, FlexFrameMaterial, InterlayerMaterial

# import formulations
from .Materials.Formulations import AnodeFormulation, CathodeFormulation

# import current collectors
from .Components.CurrentCollectors.Notched import NotchedCurrentCollector
from .Components.CurrentCollectors.Tabbed import TabWeldedCurrentCollector, WeldTab
from .Components.CurrentCollectors.Punched import PunchedCurrentCollector
from .Components.CurrentCollectors.Tabless import TablessCurrentCollector

# import electrodes
from .Components.Electrodes import Cathode, Anode
from .Components.Interlayers import Interlayer
from .Components.Separators import Separator, SolidElectrolyteSeparator

# import layups
from .Constructions.Layups.Base import NPRatioControlMode
from .Constructions.Layups.OverhangUtils import OverhangControlMode
from .Constructions.Layups.Laminate import Laminate
from .Constructions.Layups.MonoLayers import ZFoldMonoLayer, MonoLayer

# import electrode assemblies
from .Constructions.ElectrodeAssemblies.Tape import Tape
from .Constructions.ElectrodeAssemblies.JellyRolls import WoundJellyRoll, FlatWoundJellyRoll
from .Constructions.ElectrodeAssemblies.Stacks import ZFoldStack, PunchedStack
from .Constructions.ElectrodeAssemblies.WindingEquipment import RoundMandrel, FlatMandrel

# import containers
from .Components.Containers.Cylindrical import CylindricalCanister, CylindricalEncapsulation, CylindricalLidAssembly, CylindricalTerminalConnector
from .Components.Containers.Pouch import PouchEncapsulation, LaminateSheet, PouchTerminal
from .Components.Containers.Prismatic import PrismaticCanister, PrismaticEncapsulation, PrismaticLidAssembly, PrismaticTerminalConnector
from .Components.Containers.Flexframe import FlexFrame, FlexFrameEncapsulation

# import cells
from .Constructions.Cells.CylindricalCell import CylindricalCell
from .Constructions.Cells.PrismaticCell import PrismaticCell
from .Constructions.Cells.PouchCell import PouchCell
from .Constructions.Cells.FlexFrameCell import FlexFrameCell
from .Constructions.Cells.Base import IonicPathwayWarning, LithiumInventoryWarning







