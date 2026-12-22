# State of Charge

A design's parameters describe the cell **as built**. Electrodes then change size as the
cell charges, and an anode-free cell plates metal, so a charged cell is not the size it
was built at. `at_state_of_charge` returns a copy of the cell at the size it has at a
state of charge:

```python
import steer_opencell_design as ocd

cell = ocd.PouchCell.from_database("VW ID.3", table_name="teardowns")
layup = cell.reference_electrode_assembly.layup
layup.cathode.formulation.active_material_1.expansion_coefficient = 1.4   # %
layup.anode.formulation.active_material_1.expansion_coefficient = 13

charged = cell.at_state_of_charge(100)
print(charged.volumetric_energy, charged.reference_electrode_assembly.thickness)
print(charged.swelling_report)
charged.plot_capacity_curve().show()   # with a line at the state of charge
```

The cell itself never changes. Edit it, then ask for a state of charge again: every edit
applies to the cell as built, and the state of charge goes on top. The copy is for
looking at. All views and properties work on it, but editing it would treat its size as
the one it was built with.

Capacity, energy, mass, cost and electrolyte stay as built. Dimensions, volume and
volumetric energy follow the state of charge.

## What the percentages mean

| | 0 % | 100 % |
|---|---|---|
| **Built discharged** (NMC, LFP, Li₂S) | as built, before the first charge | the maximum operating voltage, on the first charge |
| **Built charged** (sulfur with a lithium foil) | the minimum operating voltage, on the first discharge | as built |

`cell.built_state_of_charge` says which one a cell is. Its cathode decides: a cell is
built charged when the cathode's active materials are `made_charged`, that is, made
without the lithium or sodium they cycle. The anode then has to bring it:

```python
sulfur.made_charged = True      # a cathode material with no lithium in it
lithium.made_charged = True     # a foil: an anode material full of it
```

The electrodes of such a cell are paired at their charged ends, and the smaller one
limits the first discharge. A foil facing a cathode that brings its own lithium does not
limit the cell: what arrives is plated on top. If neither electrode brings any, a
`LithiumInventoryWarning` says so.

## How the electrodes change size

**Active materials** grow or shrink in proportion to the charge they take part in:

```python
material.expansion_coefficient = 13   # graphite: 13 % bigger charged than discharged
```

It is a percentage of the material's as-made volume, at the end of its longest measured
curve. It is negative for a material that shrinks on charge (LFP −6.5, sulfur −79), and
+100 for a metal foil, which the first discharge uses up. In a blend, the half-cell
curves decide which material takes the charge. A material without a coefficient keeps
its size, and a warning names it.

**The coating** keeps its pore volume, so its thickness follows its solids.

!!! note "Use what the electrode does, not only the crystal"
    A graphite coating grows by what its crystals do. Others do not: the crystals of
    nickel-rich NMC and NCA shrink by about 5 % on charge, yet their coatings end it
    between 0.6 % thicker and 2.6 % thinner than they started. And a coating with much
    silicon opens new pores: with 15 % of it, and almost no load, it grew twice as much as
    its crystals. Where a dilatometer has measured the coating, use the coefficient that
    gives its result: the change in thickness, over the share of the coating that is active
    material by volume.

**An anode-free anode** gains the plated metal: 4.85 µm of lithium, or 8.86 µm of
sodium, on each face per mAh/cm². It is dense, and grows on the foil: under the
interlayer (a silver-carbon coating, say) if there is one, which keeps its own thickness.

**Only where the electrodes face each other.** A coating with no electrode opposite takes
no charge, so it stays as built, and no metal plates there:

- the outer face of the anode at each end of a stack;
- in a roll, the stretches where the anode is wound further than the cathode, and the
  outside of the last turn.

The thicknesses in the report, and of the electrodes in the layup, are those of the
coatings that do face each other.

## How the container takes it up

**Pouches** follow the assembly, uniformly. So does the film of a flex-frame, once the
stack is thicker than its frame.

**Rigid cans** do not move. The assembly uses up the room around it, and then presses on
the wall:

- *Stacks* grow to the wall, then compress.
- *Flat rolls* use the slot at their centre first: it closes when the can's thickness is
  the limit, and opens when its width is. Then they compress.
- *Round rolls* are held by their own foils. A swelling turn has to stretch its foils to
  move outward, so it presses on the turns inside it, and much of the swelling closes
  pores instead of reaching the outside. The radii and pressures come from the balance
  between the two. If the layers shrink overall, the roll keeps its size and gaps open
  between its turns.

An assembly that is already larger than its can as built is held at its own size.

**Porous layers** give under pressure by closing their pores, by the exponential law
used for calendering:

```text
strain = φ · (1 − exp(−P / (E · φ)))
```

at pressure P, with porosity φ and stiffness E. Foils and dense layers do not give. The
stiffnesses can be set, and have these defaults:

| | Default | From |
|---|---|---|
| `cathode.coating_stiffness` | 120 MPa | a commercial LCO/NCA cathode, soaked in solvent, on its first loading to 5 MPa |
| `anode.coating_stiffness` | 70 MPa | the graphite anode of the same study |
| `separator.stiffness` | 80 MPa | between two studies of soaked polypropylene: about 30, and 210 to 263 |
| `current_collector.material.stiffness` | 70 GPa | aluminium, along the foil: tensile tests of a battery electrode's |
| | 110 GPa | copper, along the foil: tensile tests of a battery's; another study measured 50 to 70 |

## The report

`charged.swelling_report` says how the change was taken up. A cell as built has one too,
with the gap it starts with:

| Key | Unit | |
|---|---|---|
| `state_of_charge`, `capacity`, `voltage` | %, Ah, V | the point on the capacity curve |
| `plated_thickness` | µm | metal on each face of an anode-free anode |
| `gap` | mm | room left in a rigid can (on the radius of a round roll) |
| `turn_gap` | µm | space between the turns of a roll that came loose |
| `pressure`, `can_pressure` | MPa | the highest between the layers, and on the can |
| `pore_volume_change` | % | of the whole assembly |
| `fits` | | `False` when it fills its can and its layers would have to take more than 100 MPa |
| `unknown_materials` | | active materials without a coefficient |

## Limits

- Size changes are linear with charge, so the end of the charge is right and the middle
  approximate. Graphite grows mostly in the second half of its charge, and NMC and NCA
  electrodes thicken by 1 to 2 % up to about 4.05 V before they shrink back.
- Pressures are good to about a factor of two. Published stiffnesses differ by several
  times, with the electrode, the liquid and above all the loads it has already seen: an
  electrode that has been pressed ten times is far stiffer.
- A flat roll that fills its can exactly depends on where its tabs lie: its pressure can
  jump by 1 to 2 MPa where one passes the bend as the slot moves.
- An anode is a little wider than its cathode. That edge is resized with the rest of the
  coating, though it faces nothing.
- Swelling that stays after the first cycle, bulging of the can, and pressure applied to
  a pouch from outside are not modelled.
- A cell is built fully discharged or fully charged. A pre-lithiated anode is neither.

## Sources

- Swelling of round cells in the can, by CT:
  [Cogswell et al. 2025](https://iopscience.iop.org/article/10.1149/1945-7111/ae24b3),
  [Spielbauer et al. 2023](https://www.mdpi.com/2313-0105/9/1/6)
- Thickness change of coatings:
  [Spingler et al. 2021](https://doi.org/10.1149/1945-7111/abf262) (NMC, NCA, graphite),
  [Moyassari et al. 2023](https://doi.org/10.1149/1945-7111/acd2fe) (graphite, silicon-graphite, LNMO)
- Stiffness of soaked electrodes and separators:
  [Spingler et al. 2021](https://doi.org/10.1149/1945-7111/ac33e1),
  [Cannarella et al. 2014](https://doi.org/10.1149/2.0191411jes)
- Stiffness of foils: [Gupta et al. 2023](https://doi.org/10.3390/batteries9120575)
  (aluminium), [Tao et al. 2021](https://doi.org/10.1007/s10338-020-00213-9) and
  [Zhu et al. 2014](https://doi.org/10.1039/c4ra07675c) (copper)
- The exponential compaction law:
  [Meyer et al. 2017](https://www.sciencedirect.com/science/article/abs/pii/S0924013617302054)
