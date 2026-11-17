"""Validate process/*.bpmn against the OMG BPMN 2.0 XSD, then lint the model.

The XSD catches unknown elements, misplaced attributes and dangling IDREFs. The lint adds
what the XSD cannot express:
  - every flow node, sequence flow and message flow is drawn (has DI), and DI points at real elements;
  - every node is reachable from a start event and can reach an end event;
  - start events have no incoming sequence flow, end events no outgoing one;
  - every branch out of a splitting exclusive gateway is labelled;
  - every flow node sits in exactly one lane;
  - message flows cross pools, and a message start event is the target of a message flow.
The vendored XSDs are checked against the SHA-256 values in schemas/bpmn/SOURCE.md.

Usage: python scripts/validate_bpmn.py [files...]   (exit 1 on any problem)
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parents[1]
XSD_DIR = ROOT / "schemas" / "bpmn"
NS = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL", "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI"}
NODE_TAGS = ["startEvent", "endEvent", "intermediateThrowEvent", "intermediateCatchEvent", "task", "userTask",
             "serviceTask", "manualTask", "sendTask", "receiveTask", "scriptTask", "businessRuleTask",
             "exclusiveGateway", "parallelGateway", "inclusiveGateway", "eventBasedGateway", "subProcess", "callActivity"]


def check_xsd_hashes() -> list[str]:
    errs = []
    listed = re.findall(r"`([0-9a-f]{64})`\s*\|\s*`([A-Za-z0-9]+\.xsd)`", (XSD_DIR / "SOURCE.md").read_text(encoding="utf-8"))
    expected = {name: digest for digest, name in listed}
    if len(expected) != 5:
        errs.append(f"SOURCE.md lists {len(expected)} XSD hashes, expected 5")
    for xsd in sorted(XSD_DIR.glob("*.xsd")):
        got = hashlib.sha256(xsd.read_bytes()).hexdigest()
        if expected.get(xsd.name) != got:
            errs.append(f"{xsd.name}: SHA-256 {got[:12]}... does not match SOURCE.md")
    return errs


def lint(tree) -> list[str]:
    errs: list[str] = []
    root = tree.getroot()
    ids = {el.get("id") for el in root.iter() if el.get("id")}
    drawn = {el.get("bpmnElement") for tag in ("BPMNShape", "BPMNEdge") for el in root.iter(f"{{{NS['bpmndi']}}}{tag}")}
    errs += [f"DI refers to missing element {t}" for t in sorted(drawn - ids)]

    pool_of: dict[str, str] = {}
    for part in root.iterfind(".//bpmn:participant", NS):
        pool_of[part.get("id")] = part.get("id")
        if part.get("processRef"):
            pool_of[part.get("processRef")] = part.get("id")
    message_targets = {mf.get("targetRef") for mf in root.iterfind(".//bpmn:messageFlow", NS)}

    for proc in root.iterfind("bpmn:process", NS):
        pid = proc.get("id")
        nodes = {el.get("id"): (tag, el) for tag in NODE_TAGS for el in proc.iterfind(f"bpmn:{tag}", NS)}
        out_f: dict[str, list] = {n: [] for n in nodes}
        in_f: dict[str, list] = {n: [] for n in nodes}
        for f in proc.iterfind("bpmn:sequenceFlow", NS):
            fid, s, t, name = f.get("id"), f.get("sourceRef"), f.get("targetRef"), f.get("name") or ""
            if s not in nodes or t not in nodes:
                errs.append(f"{pid}/{fid}: sequence flow must connect flow nodes of the same process")
                continue
            out_f[s].append((fid, t, name))
            in_f[t].append((fid, s, name))
            if fid not in drawn:
                errs.append(f"{pid}/{fid}: sequence flow is not drawn")
        for nid, (tag, el) in nodes.items():
            label = f"{pid}/{nid} ({tag})"
            if nid not in drawn:
                errs.append(f"{label}: not drawn")
            if tag == "startEvent" and in_f[nid]:
                errs.append(f"{label}: start event has incoming flow")
            if tag == "endEvent" and out_f[nid]:
                errs.append(f"{label}: end event has outgoing flow")
            if tag != "startEvent" and not in_f[nid]:
                errs.append(f"{label}: no incoming sequence flow")
            if tag != "endEvent" and not out_f[nid]:
                errs.append(f"{label}: no outgoing sequence flow")
            if tag == "exclusiveGateway" and len(out_f[nid]) > 1:
                errs += [f"{label}: branch {fid} has no condition label" for fid, _t, name in out_f[nid] if not name.strip()]
            if tag == "startEvent" and el.find("bpmn:messageEventDefinition", NS) is not None and nid not in message_targets:
                errs.append(f"{label}: message start event is not the target of any message flow")
        starts = [n for n, (t, _) in nodes.items() if t == "startEvent"]
        ends = [n for n, (t, _) in nodes.items() if t == "endEvent"]
        if not starts or not ends:
            errs.append(f"{pid}: needs at least one start and one end event")

        def reach(frontier, edges):
            seen = set(frontier)
            while frontier:
                n = frontier.pop()
                for _f, m, _ in edges.get(n, []):
                    if m not in seen:
                        seen.add(m)
                        frontier.append(m)
            return seen

        fwd, back = reach(list(starts), out_f), reach(list(ends), in_f)
        for nid in nodes:
            if nid not in fwd:
                errs.append(f"{pid}/{nid}: not reachable from a start event")
            if nid not in back:
                errs.append(f"{pid}/{nid}: cannot reach an end event")
        lane_refs: dict[str, int] = {}
        for ref in proc.iterfind(".//bpmn:lane/bpmn:flowNodeRef", NS):
            lane_refs[ref.text] = lane_refs.get(ref.text, 0) + 1
        if proc.find(".//bpmn:lane", NS) is not None:
            errs += [f"{pid}/{nid}: in {lane_refs.get(nid, 0)} lanes, expected 1" for nid in nodes if lane_refs.get(nid, 0) != 1]
        for nid in nodes:
            pool_of[nid] = pool_of.get(pid, pid)

    for mf in root.iterfind(".//bpmn:messageFlow", NS):
        s, t = mf.get("sourceRef"), mf.get("targetRef")
        if mf.get("id") not in drawn:
            errs.append(f"{mf.get('id')}: message flow is not drawn")
        if pool_of.get(s) is not None and pool_of.get(s) == pool_of.get(t):
            errs.append(f"{mf.get('id')}: message flow must cross pools")
    return errs


def validate(files: list[Path]) -> list[str]:
    errs = check_xsd_hashes()
    schema = etree.XMLSchema(etree.parse(str(XSD_DIR / "BPMN20.xsd")))
    for f in files:
        try:
            tree = etree.parse(str(f))
        except etree.XMLSyntaxError as e:
            errs.append(f"{f.name}: not well-formed XML: {e}")
            continue
        if not schema.validate(tree):
            errs += [f"{f.name}:{e.line}: XSD: {e.message}" for e in schema.error_log]
            continue
        errs += [f"{f.name}: {m}" for m in lint(tree)]
    return errs


def main(argv: list[str]) -> int:
    files = [Path(p) for p in argv] or sorted((ROOT / "process").glob("*.bpmn"))
    errs = validate(files)
    if errs:
        print(f"FAIL BPMN: {len(errs)} problem(s)")
        for e in errs:
            print("  -", e)
        return 1
    print(f"ok BPMN: {len(files)} file(s) valid against the BPMN 2.0 XSD and lint-clean")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
