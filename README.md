# CONAS — Connector Agnostic Structure

Vendor-neutral JSON Schema (draft 2020-12) data model for electrical/electronic **connectors** and the **accessories** that belong to a connector system, part of the OpenConverters / PEAS family. A CONAS document is `{ inputs, outputs }` plus exactly one component — `connector` **or** `connectorAccessory` — and is also a valid PEAS document.

- **Tier 1 (catalog):** `connector.datasheetInfo` — parametric data with a family-discriminated union (`familyDetails`) covering pin headers, board-to-board, wire-to-board, wire-to-wire, terminal blocks, FFC/FPC, card edge, circular, RF, standardized data interfaces, power connectors, busbars, IEC 60320 AC inlets, bare solder pads, and finished cable assemblies.
- **Tier 2 (simulation):** optional `geometry` (parametric body + external CAD refs + PCB footprint) and `contactSystem` (per-contact geometry, net map, mating interface) for 3D / FEA / thermal.
- **`connectorAccessory`** — the second component branch: real, orderable connector-system parts that are **not** mated connectors (backshells, bare crimp/solder contacts, hoods, caps, marker cards, TPA retainers, glands, seals, mounting hardware, jumper bars, splices, contact inserts, transceiver cages, RF adapters, tooling, coding keys, EMI shields, LED holders, sealing plugs, IC sockets, bare connector housings). They cannot use `connector.json`, which requires `part` + `mechanical` + `familyDetails` and, off the `rf` branch, `electrical`: measured over 18,995 such parts, 80% carry an empty `electrical`, 84% an empty `mechanical` and 100% have no connector family. `accessoryDetails` is a three-branch `oneOf` — one shared shape whose `kind` enumerates the twenty classes with a common field profile, plus distinct `contact` and `housing` branches: bare contacts carry real ratings; bare housings are position-counted mating halves that carry no current rating of their own (a housing whose vendor publishes a per-contact current is described as the connector it forms, in `connector.json`).
- **`conas-materials`** — shared general-purpose material registry (NDJSON), referenced by id, so electrical/thermal/mechanical/environmental/cost properties live once and are reused across datasheet, selection, SPICE and simulation.

See [`docs/schema.md`](docs/schema.md) for the at-a-glance structure diagram and the full field-by-field reference.

## Repository layout

```
schemas/
  CONAS.json               top-level container: { inputs, outputs } + oneOf[ connector | connectorAccessory ]
  connector.json          the connector component (Tier-1 datasheetInfo + Tier-2 geometry/contactSystem)
  connectorAccessory.json  the accessory component (identity + hostSystem + accessoryDetails oneOf)
  utils.json              shared defs: mechanical, deratingCurve (PEAS type, at most 1), familyDetails (oneOf), geometry, contactSystem
  conas-materials.json     one general-purpose material record (conductor/plating/dielectric/elastomer)
  inputs.json             operatingPoints[] + designRequirements
  inputs/
    designRequirements.json
  outputs.json            per-operating-point results (losses, thermal, derating, SI, life)
data/
  conas-materials.ndjson   material registry, one JSON record per line, referenced by id
examples/
  pin-header-2x5-254.json          worked WR-PHD doc exercising both tiers
  wire-to-wire-minifit-jr-6.json   Molex Mini-Fit Jr. 5557 receptacle (wireToWire)
  rack-and-panel-edac-516-038-540-101.json  EDAC 516 38-contact wire-wrap plug, hermaphroditic contacts (rackAndPanel)
  busbar-littelfuse-880118.json    Littelfuse 250 A stud busbar (busbar)
  ac-inlet-schurter-6100-4115.json SCHURTER IEC C14 snap-in inlet (acInlet)
  backshell-molex-2047230010.json  Molex Mini-Fit Jr. hermaphroditic backshell (accessory, kind backshell)
  contact-molex-1727040142.json    Molex FCT high-power crimp contact (accessory, kind contact)
  housing-te-1969604-6.json        TE VAL-U-LOK 6-position plug housing (accessory, kind housing)
  housing-te-2306868-1.json        TE MATE-AX Mini FAKRA 2-position housing, code A (accessory, kind housing)
  housing-te-172198-1.json         TE Econoseal 2-position automotive housing (accessory, kind housing)
  rf-plug-hirose-kma01-1s-ha-b.json Hirose KMA01 50 Ohm plug (rf, no electrical block)
  circular-amphenol-d38999-20fe2pc.json MIL-DTL-38999 17-2 insert, 38 x 22D + 1 x 8TX twinax (no per-contact current printed)
  cable-assembly-amphenol-095-850-164-024.json Belden 1855A jumper, BNC plug to BNC plug, 75 Ohm (cableAssembly)
  cable-assembly-amphenol-095-850-234-012.json BNC bulkhead jack pigtail, second end unterminated (cableAssembly)
  cable-assembly-amphenol-095-902-466-001.json SMA test cable to 20 GHz with insertion loss and VSWR (cableAssembly)
  circular-ittcannon-d38999-20fj8an.json ITT Cannon 38999-Style 25-8 insert, 8 twinax (one contact group, ratings not published)
  circular-amphenol-d38999-20fj8ae.json MIL-DTL-38999 25-8 insert, 8 twinax rated 500 V by the maker's contact guide (one contact group)
  circular-ittcannon-d38999-20fj46pn.json ITT Cannon 38999-Style 25-46 insert, 40 x 20 + 4 x 16 rated + 2 twinax not published (three contact groups)
  circular-amphenol-d38999-20fj7aa.json MIL-DTL-38999 25-7 insert, 97 x 22D + 2 twinax rated 500 V by the maker's contact guide (two contact groups)
  circular-amphenol-tv06qdt-17-2-p.json MIL-DTL-38999 17-2 plug, 38 x 22D + 1 quadrax, each group rated (two contact groups)
docs/
  schema.md               structure diagram + field reference
scripts/
  validate.py             meta-validates schemas, resolves cross-refs, validates examples + PEAS citizenship, housing negative cases
```

## Validate

```bash
pip install jsonschema referencing
python3 scripts/validate.py
```

Runs three gates: every schema meta-validates and its `$ref`s resolve; each `examples/*.json` validates against `CONAS.json`; and each example is confirmed to be a valid **PEAS** document (the `connector` / `connectorAccessory` branch).

## A cable assembly

A finished cable is one part with two ends. Each end states its own interface, mating half and sealing:

```json
"familyDetails": {
  "family": "cableAssembly",
  "ends": [
    {"kind": "connector", "interface": "BNC", "housingStyle": "receptacle", "bulkhead": true},
    {"kind": "unterminated"}],
  "length": {"nominal": 0.3048},
  "cable": {"type": "Conformable 0.085 inch"},
  "characteristicImpedance": 50.0
}
```

See [Cable assemblies](docs/schema.md#cable-assemblies-familydetailsfamily-cableassembly) for the rules.

## Conventions

- JSON Schema **draft 2020-12**; `$id`s under `https://psma.com/conas/`.
- **Closed objects** (`additionalProperties: false`) everywhere; **complete discriminated unions** (`oneOf` with a `family` const) on every type break.
- **A required object must carry something**: `required` alone is satisfied by the key being present, so required blocks that would otherwise accept `{}` also declare `minProperties: 1` (`connector.datasheetInfo.electrical`, `connector.datasheetInfo.mechanical`). `connector.datasheetInfo.electrical` is required off the `rf` and `cableAssembly` branches only; where present it must be populated. `mechanical` is required off the `cableAssembly` branch only. `electrical.ratedCurrentPerContact` is optional on the `circular` family (required on the others off `rf` and `cableAssembly`): carried whenever the vendor prints it, never derived from another contact's rating. Empty *arrays* are left alone — an empty list can be a real statement. A hybrid connector (power and signal contacts in one housing) states each contact type's rating in `electrical.ratedCurrentByContactType[]`; an insert whose groups of contacts are rated separately, or not at all, states them in `electrical.contactGroups[]`, where every group carries a rating or `ratingsNotPublished: true` with provenance; a circular connector names its standard in `familyDetails.interfaceStandard`. `connectorAccessory` carries **no** such guard, and needs none: its `electrical` and `mechanical` blocks are optional, so the family never asks for an empty object and never has to reject one.
- **No derived/computed values** in the datasheet layer — extracted model parameters are simulation *outputs*, not catalog inputs.
- **Material properties live once** on the referenced `conas-materials` record, never copied onto the part.
- Three orthogonal attachment axes kept separate: `mechanical.mountingStyle` (board attach), `environmental.solderProcess` (solder), family-specific wire-side `termination`.

> Requires the sibling PEAS repo checked out alongside this one (cross-repo `$ref`s resolve by absolute `https://psma.com/...` `$id`).
