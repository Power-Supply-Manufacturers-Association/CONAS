#!/usr/bin/env python3
"""Validate CONAS schemas + example against the PSMA cross-repo registry.

Three gates, all of which FAIL loudly (a gate that cannot run is an error, never a skip):
  1. every schema meta-validates and EVERY $ref in it resolves through the registry
  2. every example validates against CONAS.json
  3. citizenship: every example is also a valid PEAS document (connector branch)
plus the registry-data gate (4) and the accessory-housing negative cases (5).
  8. dataInterface frequencyCurves (PEAS frequencyCurve, RJ45 magnetic jacks only).
  9. one list of connector families; schemaVersion on the root.
 10. objects built on a PEAS base: unknown and forbidden keys rejected; aecQualification inherited.
 11. electrical.contactGroups: rated or marked ratingsNotPublished with provenance, never both or neither.
 12. cableAssembly family: both ends stated, one electrical statement, one home per fact.
"""
import glob
import json
import os
import sys

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PSMA = os.path.dirname(HERE)

# PEAS's oneOf reaches every family: all siblings must be in the registry or
# gate 3 cannot run (and failing to run is a FAILURE, not a skip).
REPOS = ("PEAS", "MAS", "CAS", "SAS", "RAS", "CTAS", "CONAS", "AAS", "TDAS", "EMAS", "TMAS", "FAS", "RFAS", "TAS", "CIAS", "COAS")


def load_all():
    resources = []
    for repo in REPOS:
        for f in glob.glob(os.path.join(PSMA, repo, "schemas", "**", "*.json"), recursive=True):
            try:
                doc = json.load(open(f))
            except (json.JSONDecodeError, OSError):
                continue
            if "$id" in doc:
                resources.append((doc["$id"], Resource.from_contents(doc)))
    return Registry().with_resources(resources)


def iter_refs(node):
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"]
        for v in node.values():
            yield from iter_refs(v)
    elif isinstance(node, list):
        for v in node:
            yield from iter_refs(v)


def main():
    registry = load_all()
    errors = 0

    # 1. every schema meta-validates and every $ref resolves (draft 2020-12 refs are
    #    lazy, so we walk and look each one up explicitly instead of trusting a no-op).
    for f in glob.glob(os.path.join(HERE, "schemas", "**", "*.json"), recursive=True):
        doc = json.load(open(f))
        Draft202012Validator.check_schema(doc)
        resolver = registry.resolver(base_uri=doc.get("$id", ""))
        bad = []
        for ref in iter_refs(doc):
            try:
                resolver.lookup(ref)
            except Exception as exc:
                bad.append((ref, exc))
        if bad:
            errors += len(bad)
            print(f"\nFAIL refs in {os.path.relpath(f, HERE)}:")
            for ref, exc in bad:
                print(f"    {ref} -> {exc}")
        else:
            print(f"  schema OK (meta + {sum(1 for _ in iter_refs(doc))} refs): {os.path.relpath(f, HERE)}")

    # 2. examples validate against CONAS.json
    conas = registry.get_or_retrieve("https://psma.com/conas/CONAS.json").value.contents
    validator = Draft202012Validator(conas, registry=registry)
    for f in glob.glob(os.path.join(HERE, "examples", "*.json")):
        inst = json.load(open(f))
        errs = sorted(validator.iter_errors(inst), key=lambda e: e.path)
        if errs:
            errors += len(errs)
            print(f"\nFAIL {os.path.basename(f)}:")
            for e in errs[:20]:
                print("   ", list(e.path), "->", e.message)
        else:
            print(f"  example OK: {os.path.basename(f)}")

    # 3. citizenship — a gate that cannot run is a FAILURE, not a skip.
    try:
        peas = registry.get_or_retrieve("https://psma.com/peas/peas.json").value.contents
        peas_validator = Draft202012Validator(peas, registry=registry)
    except Exception as exc:
        errors += 1
        print(f"\nFAIL: citizenship gate cannot run (PEAS not resolvable): {exc}")
    else:
        for f in glob.glob(os.path.join(HERE, "examples", "*.json")):
            inst = json.load(open(f))
            errs = sorted(peas_validator.iter_errors(inst), key=lambda e: e.path)
            if errs:
                errors += len(errs)
                print(f"\nCITIZENSHIP FAIL {os.path.basename(f)}:")
                for e in errs[:20]:
                    print("   ", list(e.path), "->", e.message)
            else:
                print(f"  citizenship OK (valid PEAS): {os.path.basename(f)}")

    # 4. registry NDJSON data validates against its registry schema, line by line.
    #    A gate that cannot run FAILS (missing schema or unreadable data is an error).
    for data_name, schema_id in (
        ("conas-materials.ndjson", "https://psma.com/conas/conas-materials.json"),
        ("conas-mated-pairs.ndjson", "https://psma.com/conas/conas-matedPair.json"),
    ):
        path = os.path.join(HERE, "data", data_name)
        if not os.path.exists(path):
            errors += 1
            print(f"\nFAIL: registry data missing: data/{data_name}")
            continue
        try:
            schema = registry.get_or_retrieve(schema_id).value.contents
        except Exception as exc:
            errors += 1
            print(f"\nFAIL: registry gate cannot run ({schema_id} not resolvable): {exc}")
            continue
        v = Draft202012Validator(schema, registry=registry)
        n = bad = 0
        for lineno, line in enumerate(open(path), 1):
            line = line.strip()
            if not line:
                continue
            n += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                errors += 1
                bad += 1
                print(f"\nFAIL {data_name}:{lineno}: not JSON: {exc}")
                continue
            errs = list(v.iter_errors(rec))
            if errs:
                errors += len(errs)
                bad += 1
                print(f"\nFAIL {data_name}:{lineno}:")
                for e in errs[:10]:
                    print("   ", list(e.path), "->", e.message)
        print(f"  registry OK ({n} records, {bad} bad): data/{data_name}")

    # 5. negative cases for the accessory housing branch: each mutation of a valid
    #    housing example MUST be rejected, and the seed / non-housing cases MUST still pass.
    #    A missing base example is a FAILURE, not a skip.
    base_path = os.path.join(HERE, "examples", "housing-te-1969604-6.json")
    if not os.path.exists(base_path):
        errors += 1
        print("\nFAIL: housing negative gate cannot run (examples/housing-te-1969604-6.json missing)")
    else:
        import copy
        base = json.load(open(base_path))

        def ds(doc):
            return doc["connectorAccessory"]["manufacturerInfo"]["datasheetInfo"]

        def mutate(fn):
            doc = copy.deepcopy(base)
            fn(doc)
            return doc

        cases = [
            ("housing without mechanical.positions", False,
             lambda d: ds(d)["mechanical"].pop("positions")),
            ("housing without mechanical block", False,
             lambda d: ds(d).pop("mechanical")),
            ("housing with ratedCurrentPerContact", False,
             lambda d: ds(d)["electrical"].update(ratedCurrentPerContact=7.0)),
            ("housing carrying generic-only shellSize", False,
             lambda d: ds(d)["accessoryDetails"].update(shellSize="A")),
            ("housing terminalGender hermaphroditic", False,
             lambda d: ds(d)["accessoryDetails"].update(terminalGender="hermaphroditic")),
            ("housing flammabilityRating 'V0'", False,
             lambda d: ds(d)["accessoryDetails"].update(flammabilityRating="V0")),
            ("housing contactTermination 'glue'", False,
             lambda d: ds(d)["accessoryDetails"].update(contactTermination="glue")),
            ("backshell carrying housing-only terminalGender", False,
             lambda d: ds(d).update(accessoryDetails={"kind": "backshell", "terminalGender": "female"})),
            ("non-housing kind needs no positions", True,
             lambda d: (ds(d).pop("mechanical"), ds(d).update(accessoryDetails={"kind": "capCover"}))),
            ("empty seed {connectorAccessory: {}}", True,
             lambda d: d.update(connectorAccessory={})),
        ]
        for label, expect_valid, fn in cases:
            ok = validator.is_valid(mutate(fn))
            if ok != expect_valid:
                errors += 1
                print(f"\nFAIL housing case '{label}': {'valid' if ok else 'invalid'}, expected "
                      f"{'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  housing case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 6. circular interfaceStandard and hybrid per-contact-type current: valid forms are
    #    accepted, malformed ones rejected. A missing base example is a FAILURE, not a skip.
    cbase_path = os.path.join(HERE, "examples", "circular-amphenol-d38999-20fe2pc.json")
    if not os.path.exists(cbase_path):
        errors += 1
        print("\nFAIL: circular gate cannot run (examples/circular-amphenol-d38999-20fe2pc.json missing)")
    else:
        import copy
        cbase = json.load(open(cbase_path))

        def cds(doc):
            return doc["connector"]["manufacturerInfo"]["datasheetInfo"]

        def cmut(fn):
            doc = copy.deepcopy(cbase)
            fn(doc)
            return doc

        hybrid = [{"contactType": "power", "positions": 4, "ratedCurrentPerContact": 130.0},
                  {"contactType": "signal", "positions": 30}]
        ccases = [
            ("circular with interfaceStandard", True, lambda d: None),
            ("circular interfaceStandard not a string", False,
             lambda d: cds(d)["familyDetails"].update(interfaceStandard=38999)),
            ("hybrid power + signal ratings", True,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=copy.deepcopy(hybrid))),
            ("ratedCurrentByContactType with one entry", False,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=copy.deepcopy(hybrid[:1]))),
            ("ratedCurrentByContactType unknown contactType", False,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=[hybrid[0], {"contactType": "fiber"}])),
            ("ratedCurrentByContactType entry without contactType", False,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=[hybrid[0], {"positions": 3}])),
            ("ratedCurrentByContactType extra key", False,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=[hybrid[0], dict(hybrid[1], voltage=600)])),
            ("ratedCurrentByContactType negative current", False,
             lambda d: cds(d)["electrical"].update(ratedCurrentByContactType=[hybrid[0], dict(hybrid[1], ratedCurrentPerContact=-1)])),
            # RJ45 modular jacks may omit ratedCurrentPerContact (Alf approved 2026-12-22); other
            # dataInterface connectors (and non-circular families) still must state it.
            ("RJ45 jack without ratedCurrentPerContact", True,
             lambda d: (cds(d).update(familyDetails={"family": "dataInterface", "interfaceStandard": "RJ45"}),
                        cds(d)["electrical"].pop("ratedCurrentPerContact", None))),
            ("RJ45 jack with ratedCurrentPerContact", True,
             lambda d: (cds(d).update(familyDetails={"family": "dataInterface", "interfaceStandard": "RJ45"}),
                        cds(d)["electrical"].update(ratedCurrentPerContact=1.5))),
            ("USB dataInterface without ratedCurrentPerContact", False,
             lambda d: (cds(d).update(familyDetails={"family": "dataInterface", "interfaceStandard": "USB"}),
                        cds(d)["electrical"].pop("ratedCurrentPerContact", None))),
            ("dataInterface without interfaceStandard or ratedCurrentPerContact", False,
             lambda d: (cds(d).update(familyDetails={"family": "dataInterface"}),
                        cds(d)["electrical"].pop("ratedCurrentPerContact", None))),
        ]
        for label, expect_valid, fn in ccases:
            ok = validator.is_valid(cmut(fn))
            if ok != expect_valid:
                errors += 1
                print(f"\nFAIL circular case '{label}': {'valid' if ok else 'invalid'}, expected "
                      f"{'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  circular case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 7. rackAndPanel family (Alf approved 2026-12-07): the EDAC 516 example is accepted, its
    #    termination vocabulary and closed shape are enforced, and the PCB-tail form (no
    #    termination, mountingStyle tht) is accepted. A missing base example is a FAILURE.
    rbase_path = os.path.join(HERE, "examples", "rack-and-panel-edac-516-038-540-101.json")
    if not os.path.exists(rbase_path):
        errors += 1
        print("\nFAIL: rackAndPanel gate cannot run (examples/rack-and-panel-edac-516-038-540-101.json missing)")
    else:
        import copy
        rbase = json.load(open(rbase_path))

        def rfd(doc):
            return doc["connector"]["manufacturerInfo"]["datasheetInfo"]["familyDetails"]

        def rmut(fn):
            doc = copy.deepcopy(rbase)
            fn(doc)
            return doc

        def pc_tail(d):
            rfd(d).pop("termination")
            d["connector"]["manufacturerInfo"]["datasheetInfo"]["mechanical"]["mountingStyle"] = "tht"

        rcases = [
            ("EDAC 516 wire-wrap plug", True, lambda d: None),
            ("PCB-tail form (no termination, mountingStyle tht)", True, pc_tail),
            ("blindMate stated", True, lambda d: rfd(d).update(blindMate=True)),
            ("unknown termination", False, lambda d: rfd(d).update(termination="pcTail")),
            ("unknown housingStyle", False, lambda d: rfd(d).update(housingStyle="drawer")),
            ("extra key on the closed variant", False, lambda d: rfd(d).update(cover="metalSideEntry")),
            ("blindMate not a boolean", False, lambda d: rfd(d).update(blindMate="yes")),
        ]
        for label, expect_valid, fn in rcases:
            ok = validator.is_valid(rmut(fn))
            if ok != expect_valid:
                errors += 1
                print(f"\nFAIL rackAndPanel case '{label}': {'valid' if ok else 'invalid'}, expected "
                      f"{'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  rackAndPanel case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 8. frequencyCurves on familyDataInterface (PEAS frequencyCurve): allowed only on an RJ45
    #    jack with integrated magnetics, with the LAN quantities. Base = the circular example
    #    turned into an RJ45 magnetic jack; a missing base example is a FAILURE.
    if not os.path.exists(cbase_path):
        errors += 1
        print("\nFAIL: frequencyCurves gate cannot run (examples/circular-amphenol-d38999-20fe2pc.json missing)")
    else:
        import copy

        def lan(**kw):
            c = {"quantity": "insertionLoss", "unit": "dB", "basis": "typical",
                 "excitationPort": "TD", "responsePort": "J1-J2",
                 "conditions": {"referenceImpedance": 100.0},
                 "xData": [1.0e6, 1.0e7, 1.0e8], "yData": [0.6, 0.4, 1.0]}
            c.update(kw)
            return {k: v for k, v in c.items() if v is not None}

        def jack(curves, **family):
            doc = copy.deepcopy(cbase)
            fd = {"family": "dataInterface", "interfaceStandard": "RJ45", "integratedMagnetics": True,
                  "frequencyCurves": curves}
            fd.update(family)
            doc["connector"]["manufacturerInfo"]["datasheetInfo"]["familyDetails"] = {k: v for k, v in fd.items() if v is not None}
            return doc

        no_ref = lan(conditions={"temperature": 25.0})
        fcases = [
            ("RJ45 magnetic jack, insertion loss", True, jack([lan()])),
            ("RJ45 magnetic jack, return loss + crosstalk + CMRR", True,
             jack([lan(quantity="returnLoss", responsePort=None),
                   lan(quantity="crosstalk", excitationPort="TX", responsePort="RX", yData=[50.0, 45.0, 35.0]),
                   lan(quantity="commonModeRejection", yData=[45.0, 40.0, 30.0])])),
            ("impedance is not a LAN-jack quantity", False,
             jack([lan(quantity="impedance", unit="Ohm", responsePort=None)])),
            ("unknown quantity 'next'", False, jack([lan(quantity="next")])),
            ("curves on a USB dataInterface", False, jack([lan()], interfaceStandard="USB-C")),
            ("curves on an RJ45 jack without integratedMagnetics", False, jack([lan()], integratedMagnetics=None)),
            ("curves on an RJ45 jack with integratedMagnetics false", False, jack([lan()], integratedMagnetics=False)),
            ("insertion loss in Ohm", False, jack([lan(unit="Ohm")])),
            ("dB curve without referenceImpedance", False, jack([no_ref])),
            ("crosstalk without responsePort", False, jack([lan(quantity="crosstalk", responsePort=None)])),
            ("empty frequencyCurves array", False, jack([])),
            ("RJ45 magnetic jack without curves (existing records)", True, jack(None)),
        ]
        for label, expect_valid, doc in fcases:
            ok = validator.is_valid(doc)
            if ok != expect_valid:
                errors += 1
                print(f"\nFAIL frequencyCurves case '{label}': {'valid' if ok else 'invalid'}, expected "
                      f"{'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  frequencyCurves case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 9. utils.json#/$defs/connectorFamily is the same list as the `family` constants of the
    #    familyDetails variants, the requirement side reads it, and the root takes schemaVersion.
    defs = registry.get_or_retrieve("https://psma.com/conas/utils.json").value.contents["$defs"]
    consts = [defs[b["$ref"].rsplit("/", 1)[1]]["properties"]["family"]["const"]
              for b in defs["familyDetails"]["oneOf"]]
    if defs["connectorFamily"]["enum"] != consts:
        errors += 1
        print(f"\nFAIL: connectorFamily {defs['connectorFamily']['enum']} differs from the family constants {consts}")
    else:
        print(f"  connectorFamily OK: {len(consts)} families, same list as the familyDetails variants")
    base9 = json.load(open(os.path.join(HERE, "examples", "pin-header-2x5-254.json")))
    for label, expect_valid, version, family in (
        ("schemaVersion 1.0.0, family rackAndPanel", True, "1.0.0", "rackAndPanel"),
        ("schemaVersion '1.0'", False, "1.0", "rackAndPanel"),
        ("required family unknown", False, "1.0.0", "header"),
    ):
        doc = json.loads(json.dumps(base9))
        doc["schemaVersion"] = version
        doc["inputs"]["designRequirements"]["connectorFamily"] = family
        if validator.is_valid(doc) != expect_valid:
            errors += 1
            print(f"\nFAIL root case '{label}': expected {'valid' if expect_valid else 'invalid'}")
        else:
            print(f"  root case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 10. manufacturerInfo, part and mechanical extend a PEAS base: an unknown key and the PEAS
    #     keys that have another home in CONAS are rejected; an inherited key is accepted.
    for example, comp in (("pin-header-2x5-254.json", "connector"), ("housing-te-1969604-6.json", "connectorAccessory")):
        good_aec = {"standard": "Q200", "grade": 1}
        for block, key, value, expect_valid in (
            ("mi", "notAField", 1, False), ("mi", "series", "X", False), ("mi", "spiceModel", {}, False),
            ("mi", "provenance", [{"source": "manufacturerDatasheet"}], False),
            ("part", "notAField", 1, False), ("part", "aecQualification", good_aec, True),
            ("part", "aecQualification", {"grade": 1}, False), ("part", "aecQualification", "AEC-Q200", False),
            ("mechanical", "notAField", 1, False), ("mechanical", "weight", 0.001, True),
            ("mechanical", "pinout", [{"pin": "1", "function": "passive"}], False),
            ("mechanical", "landPattern", {}, False),
        ):
            doc = json.load(open(os.path.join(HERE, "examples", example)))
            mi = doc[comp]["manufacturerInfo"]
            (mi if block == "mi" else mi["datasheetInfo"][block])[key] = value
            if validator.is_valid(doc) != expect_valid:
                errors += 1
                print(f"\nFAIL base case {comp}.{block}.{key}={value}: expected {'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  base case OK ({'accepted' if expect_valid else 'rejected'}): {comp}.{block}.{key}")

    # 11. electrical.contactGroups (mixed inserts): every group is rated or marked
    #     ratingsNotPublished, never both or neither; the marker needs maker's evidence; a
    #     record with no ratings and no marker is still refused. A missing base is a FAILURE.
    def gdoc(name):
        return json.load(open(os.path.join(HERE, "examples", name)))

    def gds(doc):
        return doc["connector"]["manufacturerInfo"]["datasheetInfo"]

    def evidence(**kw):
        def fn(d):
            for e in gds(d)["provenance"]:
                if "electrical.contactGroups" in e["fields"]:
                    e.update(kw)
        return fn

    def group(i, drop=(), **kw):
        def fn(d):
            g = gds(d)["electrical"]["contactGroups"][i]
            for k in drop:
                g.pop(k)
            g.update(kw)
        return fn

    def no_evidence(d):
        gds(d)["provenance"] = [e for e in gds(d)["provenance"] if "electrical.contactGroups" not in e["fields"]]

    # The marker's bases are two ITT Cannon inserts with no rating printed for their twinax contacts
    # in the maker's catalogues: 25-8 (all twinax) and 25-46 (mixed). The Amphenol 25-8 and 25-7
    # inserts are rated by Amphenol's contact guide.
    allTwinax, mixed = (f"circular-ittcannon-{n}.json" for n in ("d38999-20fj8an", "d38999-20fj46pn"))
    rated258, rated257, quadrax = (f"circular-amphenol-{n}.json" for n in ("d38999-20fj8ae", "d38999-20fj7aa", "tv06qdt-17-2-p"))
    byType = [{"contactType": "signal", "ratedCurrentPerContact": 5.0}, {"contactType": "coaxial"}]
    RATED = ("ratedCurrentPerContact", "ratedVoltage", "dielectricWithstandingVoltage")
    gcases = [
        ("ITT Cannon 25-8, one unrated group with evidence", True, allTwinax, lambda d: None),
        ("Amphenol 25-8, one group rated by the contact guide", True, rated258, lambda d: None),
        ("ITT Cannon 25-46, two rated groups and one unrated group", True, mixed, lambda d: None),
        ("Amphenol 25-7, two rated groups", True, rated257, lambda d: None),
        ("quadrax 17-2, two rated groups", True, quadrax, lambda d: None),
        ("rated groups need no marker evidence", True, quadrax, no_evidence),
        ("groups beside a whole-connector voltage", True, quadrax, lambda d: gds(d)["electrical"].update(ratedVoltage=400.0)),
        ("evidence explicitly not retracted", True, allTwinax, evidence(retracted=False)),
        ("electrical left out", False, allTwinax, lambda d: gds(d).pop("electrical")),
        ("electrical {}", False, allTwinax, lambda d: gds(d).update(electrical={})),
        ("contactGroups []", False, allTwinax, lambda d: gds(d)["electrical"].update(contactGroups=[])),
        ("group with neither rating nor marker", False, allTwinax, group(0, drop=("ratingsNotPublished",))),
        ("group with a voltage and the marker", False, allTwinax, group(0, ratedVoltage=500.0)),
        ("group with a current and the marker", False, allTwinax, group(0, ratedCurrentPerContact=1.0)),
        ("group with a proof voltage and the marker", False, allTwinax, group(0, dielectricWithstandingVoltage=1000.0)),
        ("ratingsNotPublished false", False, allTwinax, group(0, ratingsNotPublished=False)),
        ("ratingsNotPublished false beside a rating", False, quadrax, group(0, ratingsNotPublished=False)),
        ("rated group stripped of its ratings", False, rated257, group(0, drop=RATED)),
        ("group without positions", False, allTwinax, group(0, drop=("positions",))),
        ("group naming neither type nor size", False, allTwinax, group(0, drop=("contactType", "contactSize"))),
        ("unknown contactType", False, allTwinax, group(0, contactType="triaxial")),
        ("extra key in a group", False, quadrax, group(0, contactResistance=0.01)),
        ("group rated 0 V", False, quadrax, group(1, ratedVoltage=0)),
        ("marker without its evidence entry", False, allTwinax, no_evidence),
        ("marker without provenance", False, allTwinax, lambda d: gds(d).pop("provenance")),
        ("marker, evidence notAttempted", False, allTwinax, evidence(verification="notAttempted")),
        ("marker, evidence retracted", False, allTwinax, evidence(retracted=True, retractionReason="superseded")),
        ("marker, evidence from a distributor", False, allTwinax, evidence(source="distributor")),
        ("contactGroups beside ratedCurrentByContactType", False, quadrax,
         lambda d: gds(d)["electrical"].update(ratedCurrentByContactType=byType)),
        ("ratedCurrentByContactType alone (existing records)", True, quadrax,
         lambda d: gds(d).update(electrical={"ratedCurrentByContactType": byType})),
        ("wireToBoard with groups but no ratedCurrentPerContact", False, quadrax,
         lambda d: gds(d).update(familyDetails={"family": "wireToBoard"})),
        ("wireToBoard with groups and ratedCurrentPerContact", True, quadrax,
         lambda d: (gds(d).update(familyDetails={"family": "wireToBoard"}), gds(d)["electrical"].update(ratedCurrentPerContact=5.0))),
    ]
    for label, expect_valid, example, fn in gcases:
        doc = gdoc(example)
        fn(doc)
        ok = validator.is_valid(doc)
        if ok != expect_valid:
            errors += 1
            print(f"\nFAIL contactGroups case '{label}': {'valid' if ok else 'invalid'}, expected "
                  f"{'valid' if expect_valid else 'invalid'}")
        else:
            print(f"  contactGroups case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 12. derating.currentVsAmbient is the PEAS deratingCurve with CONAS's own limit of 1.
    curve = {"temperature": [20, 85, 105], "amplitude": [1.0, 0.5, 0.0]}
    for label, expect_valid, change in (
        ("full rating to zero", True, {}),
        ("amplitude above 1", False, {"amplitude": [1.01, 0.5, 0.0]}),
        ("amplitude in percent", False, {"amplitude": [100, 50, 0]}),
        ("negative amplitude", False, {"amplitude": [1.0, 0.5, -0.1]}),
        ("one point", False, {"temperature": [20], "amplitude": [1.0]}),
        ("no temperature", False, {"temperature": None}),
        ("unknown key", False, {"unit": "%"}),
    ):
        doc = gdoc("pin-header-2x5-254.json")
        gds(doc)["derating"]["currentVsAmbient"] = {k: v for k, v in {**curve, **change}.items() if v is not None}
        if validator.is_valid(doc) != expect_valid:
            errors += 1
            print(f"\nFAIL derating case '{label}': expected {'valid' if expect_valid else 'invalid'}")
        else:
            print(f"  derating case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    # 13. cableAssembly family: valid forms accepted, malformed ones rejected. Bases = the BNC
    #     pigtail and the SMA test cable; a missing base example is a FAILURE, not a skip.
    pig_name = "cable-assembly-amphenol-095-850-234-012.json"
    test_name = "cable-assembly-amphenol-095-902-466-001.json"
    missing = [n for n in (pig_name, test_name) if not os.path.exists(os.path.join(HERE, "examples", n))]
    if missing:
        errors += 1
        print(f"\nFAIL: cableAssembly gate cannot run (missing examples: {missing})")
    else:
        def ads(doc):
            return doc["connector"]["manufacturerInfo"]["datasheetInfo"]

        def afd(doc):
            return ads(doc)["familyDetails"]

        def end(d, **kw):
            afd(d)["ends"][0].update(kw)

        def cable(d, **kw):
            afd(d)["cable"].update(kw)

        def band(d, **kw):
            afd(d)["bands"][0].update(kw)

        def only_impedance(d):
            ads(d).pop("electrical")
            ads(d).pop("mechanical")

        def no_statement(d):
            ads(d).pop("electrical")
            afd(d).pop("characteristicImpedance")

        def as_rf(d):
            ads(d)["familyDetails"] = {"family": "rf", "characteristicImpedance": 50.0}

        def as_circular_without_electrical(d):
            ads(d)["familyDetails"] = {"family": "circular"}
            ads(d).pop("electrical")

        def bare_band(d):
            for k in ("insertionLoss", "vswr"):
                afd(d)["bands"][0].pop(k)

        def one_figure(key):
            def fn(d):
                bare_band(d)
                band(d, **{key: {"maximum": 1.5}})
            return fn

        # (label, base example, expected valid, mutation)
        acases = [
            ("pigtail as printed", pig_name, True, lambda d: None),
            ("test cable as printed", test_name, True, lambda d: None),
            ("impedance only: no electrical, no mechanical", pig_name, True, only_impedance),
            ("electrical only: no impedance", pig_name, True, lambda d: afd(d).pop("characteristicImpedance")),
            ("neither electrical nor impedance", pig_name, False, no_statement),
            ("empty electrical beside an impedance", pig_name, False, lambda d: ads(d).update(electrical={})),
            ("empty mechanical", pig_name, False, lambda d: ads(d).update(mechanical={})),
            ("rf connector without mechanical", pig_name, False, lambda d: (as_rf(d), ads(d).pop("mechanical"))),
            ("rf connector with matingPolarity and length", pig_name, True,
             lambda d: (as_rf(d), ads(d)["part"].update(matingPolarity="male"),
                        ads(d)["mechanical"].update(length={"nominal": 0.02}))),
            ("circular connector without electrical", pig_name, False, as_circular_without_electrical),
            ("part.matingPolarity", pig_name, False, lambda d: ads(d)["part"].update(matingPolarity="male")),
            ("mechanical.length", pig_name, False, lambda d: ads(d)["mechanical"].update(length={"nominal": 0.3})),
            ("no ends", pig_name, False, lambda d: afd(d).pop("ends")),
            ("no length", pig_name, False, lambda d: afd(d).pop("length")),
            ("no cable", pig_name, False, lambda d: afd(d).pop("cable")),
            ("length as a bare number", pig_name, False, lambda d: afd(d).update(length=0.3048)),
            ("extra key on the family (maxVswr)", pig_name, False, lambda d: afd(d).update(maxVswr=1.3)),
            ("zero impedance", pig_name, False, lambda d: afd(d).update(characteristicImpedance=0)),
            ("frequencyRange without maximum", pig_name, False, lambda d: afd(d)["frequencyRange"].pop("maximum")),
            ("one end only", pig_name, False, lambda d: afd(d)["ends"].pop()),
            ("three ends", pig_name, True, lambda d: afd(d)["ends"].append({"kind": "unterminated"})),
            ("two unterminated ends", pig_name, False, lambda d: afd(d).update(ends=[{"kind": "unterminated"}] * 2)),
            ("end of unknown kind", pig_name, False, lambda d: afd(d)["ends"].append({"kind": "tinned"})),
            ("end without kind", pig_name, False, lambda d: afd(d)["ends"].append({"interface": "BNC"})),
            ("empty end", pig_name, False, lambda d: afd(d)["ends"].append({})),
            ("unterminated end with an interface", pig_name, False, lambda d: afd(d)["ends"][1].update(interface="BNC")),
            ("connector end without interface", pig_name, False, lambda d: afd(d)["ends"][0].pop("interface")),
            ("connector end with an empty interface", pig_name, False, lambda d: end(d, interface="")),
            ("connector end with an extra key", pig_name, False, lambda d: end(d, gender="female")),
            ("connector end, every optional field", pig_name, True,
             lambda d: end(d, matingPolarity="female", codingPosition="Z", ipRating="IP67", connectorPartNumber="112955-11")),
            ("housingStyle 'jack'", pig_name, False, lambda d: end(d, housingStyle="jack")),
            ("matingPolarity 'plug'", pig_name, False, lambda d: end(d, matingPolarity="plug")),
            ("cableExit 'bent'", pig_name, False, lambda d: end(d, cableExit="bent")),
            ("bulkhead not a boolean", pig_name, False, lambda d: end(d, bulkhead="front")),
            ("codingPosition not a string", pig_name, False, lambda d: end(d, codingPosition=1)),
            ("ipRating not a string", pig_name, False, lambda d: end(d, ipRating=67)),
            ("empty interfaceStandard", pig_name, False, lambda d: end(d, interfaceStandard="")),
            ("empty connectorPartNumber", pig_name, False, lambda d: end(d, connectorPartNumber="")),
            ("cable without type", pig_name, False, lambda d: afd(d)["cable"].pop("type")),
            ("cable with an empty type", pig_name, False, lambda d: cable(d, type="")),
            ("cable with a bend radius", pig_name, True, lambda d: cable(d, minimumBendRadius=0.025)),
            ("cable with a zero bend radius", pig_name, False, lambda d: cable(d, minimumBendRadius=0)),
            ("cable armored not a boolean", pig_name, False, lambda d: cable(d, armored="Without Armor")),
            ("cable with an extra key", pig_name, False, lambda d: cable(d, jacket="PVC")),
            ("empty bands", test_name, False, lambda d: afd(d).update(bands=[])),
            ("band without a figure", test_name, False, bare_band),
            ("band with insertionLoss only", test_name, True, one_figure("insertionLoss")),
            ("band with returnLoss only", test_name, True, one_figure("returnLoss")),
            ("band with vswr only", test_name, True, one_figure("vswr")),
            ("band without frequency", test_name, False, lambda d: afd(d)["bands"][0].pop("frequency")),
            ("band with an extra key", test_name, False, lambda d: band(d, phaseStability=5.0)),
        ]
        for label, name, expect_valid, fn in acases:
            doc = json.load(open(os.path.join(HERE, "examples", name)))
            fn(doc)
            if validator.is_valid(doc) != expect_valid:
                errors += 1
                print(f"\nFAIL cableAssembly case '{label}': expected {'valid' if expect_valid else 'invalid'}")
            else:
                print(f"  cableAssembly case OK ({'accepted' if expect_valid else 'rejected'}): {label}")

    print("\n" + ("PASS" if errors == 0 else f"FAIL ({errors} errors)"))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
