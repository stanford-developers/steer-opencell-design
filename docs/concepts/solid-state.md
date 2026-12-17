# Solid-State Cells

A solid-state cell is built from the same hierarchy as a liquid one, with four
additions: a solid electrolyte in the composite electrodes, a solid-electrolyte
separator, an optional interlayer on an anode-free anode, and no liquid
electrolyte. The example builds a sulfide (argyrodite) anode-free pouch cell.

```python
import steer_opencell_design as ocd

CATHODE_W, CATHODE_H = 77, 192   # mm
ANODE_W, ANODE_H = 79, 194       # mm: the anode covers the cathode

# materials
nmc = ocd.CathodeMaterial.from_database("NMC811")
lpscl = ocd.SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50)
carbon = ocd.ConductiveAdditive.from_database("Super P")
binder = ocd.Binder.from_database("PVDF")
silver = ocd.InterlayerMaterial(name="Silver", density=10.49, specific_cost=900)

# composite cathode: the catholyte is part of the formulation
cathode = ocd.Cathode(
    formulation=ocd.CathodeFormulation(
        active_materials={nmc: 75},
        solid_electrolytes={lpscl: 22},
        conductive_additives={carbon: 2},
        binders={binder: 1},
        basis="mass",                      # or "volume": the numbers are vol %
    ),
    current_collector=ocd.PunchedCurrentCollector(
        material=ocd.CurrentCollectorMaterial.from_database("Aluminum"),
        width=CATHODE_W, height=CATHODE_H, tab_height=10,
        tab_width=25, tab_position=CATHODE_W / 4, thickness=12,
    ),
    mass_loading=30,                       # mg/cm²
    porosity=8,                            # % (instead of calender_density)
)

# solid-electrolyte separator, coated onto the cathode
separator = ocd.SolidElectrolyteSeparator(
    solid_electrolytes={lpscl: 97},
    binders={binder: 3},
    thickness=30,                          # μm
    porosity=5,                            # %
    deposition="coated_on_cathode",
    width=CATHODE_W, length=CATHODE_H,
)

# anode-free anode with an Ag-C nucleation layer
anode = ocd.Anode(
    formulation=None,
    current_collector=ocd.PunchedCurrentCollector(
        material=ocd.CurrentCollectorMaterial.from_database("Copper"),
        width=ANODE_W, height=ANODE_H, tab_height=10,
        tab_width=25, tab_position=ANODE_W * 3 / 4, thickness=10,
    ),
    interlayer=ocd.Interlayer(
        materials={silver: 25, carbon: 68, binder: 7},
        thickness=10, porosity=40,
    ),
)

layup = ocd.MonoLayer(cathode=cathode, anode=anode, separator=separator)
stack = ocd.PunchedStack(layup=layup, n_layers=20)

aluminum = ocd.PrismaticContainerMaterial.from_database("Aluminum")
cell = ocd.PouchCell(
    reference_electrode_assembly=stack,
    n_electrode_assembly=1,
    encapsulation=ocd.PouchEncapsulation(
        top_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=150),
        bottom_laminate=ocd.LaminateSheet(areal_cost=0.06, density=1.4, thickness=150),
        cathode_terminal=ocd.PouchTerminal(material=aluminum, width=20, length=10, thickness=0.1),
        anode_terminal=ocd.PouchTerminal(material=aluminum, width=20, length=10, thickness=0.1),
    ),
    electrolyte=None,                      # no liquid
    clipped_tab_length=3,
    name="NMC811 | Li6PS5Cl | Ag-C anode-free",
)

cell.electrolyte_system                    # 'solid'
cell.ionic_pathway
# {'cathode coating': 'solid (Li6PS5Cl)', 'separator': 'solid (Li6PS5Cl)',
#  'anode coating': 'not required (anode-free)'}
cathode.formulation.volume_fractions       # {'NMC811': 53.1, ..., 'Li6PS5Cl': 41.6}
```

## Composite electrodes

A formulation's `solid_electrolytes` collection holds the catholyte (or, for a
composite anode, the anolyte) beside the active materials, binders and
conductive additives. It counts in the density, cost and breakdowns, and
dilutes the capacity like any inactive component.

The fractions are mass percentages unless the formulation is built with
`basis="volume"`: then every collection, getter and `*_weight` slot reads and
writes volume percentages, and the volume fractions are what is held when a
component's density changes. `mass_fractions` and `volume_fractions` read both
views, whatever the basis; setting `basis` re-expresses the numbers without
changing the formulation.

An electrode takes `porosity` as the alternative to `calender_density`
(`porosity = 1 - calender_density * specific volume`): give exactly one of the
two. A coating with a solid electrolyte has a soft porosity range down to 0.

## Solid-electrolyte separators

A `SolidElectrolyteSeparator` derives its material from its composition and
porosity (the solids' density by volume additivity, times `1 - porosity`), so
its mass, cost and pore volume follow as for any separator. `deposition` says
how it is made:

- `"freestanding"` (default): a sheet, sized against the anode like any separator.
- `"coated_on_cathode"`: coated onto the cathode. It is sized against the
  cathode, an anode edit does not grow it to cover the anode, and a punched
  stack lays no separator outside its outermost anodes. In a wound cell both
  separators are sized against the cathode.

Punched stacks and wound cells take a solid-electrolyte separator; a Z-fold
refuses one, because it folds a continuous separator web.

## Anode-free anodes and interlayers

An anode-free anode is a bare current collector (`formulation=None`); the
layup uses a V = 0 proxy curve, so the cell voltage is the cathode's. An
`Interlayer` on its collector, such as an Ag-C nucleation layer, is inert: it
adds mass, cost, pore volume and thickness on both faces, and is the anode's
coating geometrically (`coating_thickness`, the coating coordinates), so stacks
and rolls carry it.

## Cells without liquid electrolyte

A cell takes `electrolyte=None`: its pores stay empty and the breakdowns have
no `"Electrolyte"` entry. `FlexFrameCell` takes `electrolyte` too, `None`
by default (its old argument name, `catholyte`, still works).

`cell.ionic_pathway` says what conducts ions through each layer: a solid
electrolyte in it, the liquid electrolyte in its pores, both, or nothing
(`"none"`). An anode needs no conductor of its own when it is anode-free or
its coating is active material alone, as a metal or alloy film is. `cell.electrolyte_system` is `"liquid"`,
`"solid"`, `"hybrid"` or `"none"`, and `cell.ionic_pathway_complete` is true
when no layer reads `"none"`. A recompute that finds such a layer emits an
`IonicPathwayWarning` naming it: a warning, not an error, so a design can pass
through such a state while it is edited. Make it strict with
`warnings.simplefilter("error", ocd.IonicPathwayWarning)`.

## Not modelled

- The thickness of the plated lithium: the cell is described as built
  (discharged).
- The interlayer's alloying capacity: an Ag-C layer is mass, cost and thickness.
