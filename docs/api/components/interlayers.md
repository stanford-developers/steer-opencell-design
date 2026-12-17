# Interlayers

An inert layer on both faces of an anode-free anode's current collector, such as an Ag-C nucleation layer. It adds mass, cost and thickness, and holds no charge: the anode keeps the anode-free V = 0 proxy curve.

```python
silver = ocd.InterlayerMaterial(name="Silver", density=10.49, specific_cost=900)
anode = ocd.Anode(
    formulation=None,
    current_collector=anode_cc,
    interlayer=ocd.Interlayer(
        materials={silver: 25, carbon_black: 68, pvdf: 7},  # mass %
        thickness=10,                                        # μm, each face
        porosity=40,                                         # %
    ),
)
```

---

::: steer_opencell_design.Components.Interlayers
    options:
      members_order: source
      show_root_heading: true
