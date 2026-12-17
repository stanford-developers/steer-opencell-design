# Separators

Porous separator membranes placed between electrodes. Separator pore volume contributes to the electrolyte fill calculation.

```python
separator = ocd.Separator(
    material=separator_material,
    thickness=25,    # μm
    width=310,       # mm
    length=5000,     # mm
)
```

A `SolidElectrolyteSeparator` derives its material from a composition and porosity, and says how it is made:

```python
separator = ocd.SolidElectrolyteSeparator(
    solid_electrolytes={lpscl: 97}, binders={binder: 3},
    thickness=30,                    # μm
    porosity=5,                      # %
    deposition="coated_on_cathode",  # or "freestanding" (default)
    width=77, length=192,            # mm
)
```

---

::: steer_opencell_design.Components.Separators
    options:
      members_order: source
      show_root_heading: true
