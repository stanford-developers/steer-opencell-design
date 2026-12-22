# State of Charge

A design's parameters describe the cell **as built**. Electrodes then change size as the
cell charges, and an anode-free cell plates metal, so a charged cell is not the size it
was built at. `at_state_of_charge` returns a copy of the cell at the size it has at a
state of charge:

```python
import steer_opencell_design as ocd

cell = ocd.PouchCell.from_database("VW ID.3", table_name="teardowns")
layup = cell.reference_electrode_assembly.layup
layup.cathode.formulation.active_material_1.expansion_coefficient = 2.2   # %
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
curve. It is negative for a material that shrinks on charge (LFP −6.8, sulfur −79), and
+100 for a metal foil, which the first discharge uses up. In a blend, the half-cell
curves decide which material takes the charge. A material without a coefficient keeps
its size, and a warning names it.

**The coating** keeps its pore volume, so its thickness follows its solids.

!!! note "Layered oxides"
    The crystals of nickel-rich NMC and NCA shrink on charge, yet their electrodes get
    slightly *thicker*. Use a coefficient that gives the measured electrode, not the
    crystal's.

**An anode-free anode** gains the plated metal: 4.85 µm of lithium, or 8.86 µm of
sodium, on each face per mAh/cm². It is dense, and joins the interlayer if there is one.

## How the container takes it up

**Pouches** follow the assembly, uniformly. So does the film of a flex-frame, once the
stack is thicker than its frame.

**Rigid cans** do not move. The assembly uses up the room around it, and then presses on
the wall:

- *Stacks* grow to the wall, then compress.
- *Flat rolls* close the slot at their centre first, then compress.
- *Round rolls* are held by their own foils. A swelling turn has to stretch its foils to
  move outward, so it presses on the turns inside it, and much of the swelling closes
  pores instead of reaching the outside. The radii and pressures come from the balance
  between the two. If the layers shrink overall, the roll keeps its size and gaps open
  between its turns.

An assembly that is already larger than its can as built is held at its own size.

**Porous layers** give under pressure by closing their pores, by the exponential law
used for calendering:

$$ \text{strain} = \phi \left(1 - e^{-P / (E \phi)}\right) $$

with porosity $\phi$ and stiffness $E$. Foils and dense layers do not give. The
stiffnesses are `electrode.coating_stiffness` and `separator.stiffness` (MPa) and
`current_collector.material.stiffness` (GPa, along the foil).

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
| `fits` | | `False` when fitting would take more than 100 MPa |
| `unknown_materials` | | active materials without a coefficient |

## Limits

- Size changes are linear with charge. Graphite grows mostly in the second half of its
  charge, so values halfway run high.
- Pressures are good to about a factor of two. Published stiffnesses are few, and most
  were measured dry.
- The two outer faces of a stack's outermost anodes are resized like the others, though
  they face no cathode.
- Swelling that stays after the first cycle, bulging of the can, and pressure applied to
  a pouch from outside are not modelled.
- A cell is built fully discharged or fully charged. A pre-lithiated anode is neither.

## Sources

- Swelling of round cells in the can, by CT:
  [Cogswell et al. 2025](https://iopscience.iop.org/article/10.1149/1945-7111/ae24b3),
  [Spielbauer et al. 2023](https://www.mdpi.com/2313-0105/9/1/6)
- Thickness change of graphite, NMC and NCA electrodes:
  [Spingler et al. 2021](https://iopscience.iop.org/article/10.1149/1945-7111/abf262)
- Electrode stiffness over the state of charge:
  [Batteries 2025, 11, 430](https://www.mdpi.com/2313-0105/11/12/430)
- The exponential compaction law:
  [Meyer et al. 2017](https://www.sciencedirect.com/science/article/abs/pii/S0924013617302054)
