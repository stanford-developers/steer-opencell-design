# Electrolytes

Liquid electrolyte materials used to fill electrode assemblies. The electrolyte fills the pore volume of the assembly plus an overfill percentage. A cell without liquid electrolyte takes `electrolyte=None`.

`SolidElectrolyte` is a solid ion conductor: the catholyte of a composite electrode (a formulation's `solid_electrolytes`) or the body of a `SolidElectrolyteSeparator`.

```python
lpscl = ocd.SolidElectrolyte(name="Li6PS5Cl", density=1.8, specific_cost=50.0)
```

```python
electrolyte = ocd.Electrolyte(
    name="1M LiPF6 in EC:DMC (1:1)",
    density=1.2, specific_cost=15.0, color="#00FF00",
)
```

---

::: steer_opencell_design.Materials.Electrolytes
    options:
      members_order: source
      show_root_heading: true
