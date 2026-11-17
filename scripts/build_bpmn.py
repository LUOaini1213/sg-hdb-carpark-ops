"""Generate the As-Is and To-Be BPMN 2.0 models (semantics + diagram interchange) and SVG renders.

Models are declared below as pools, lanes, nodes on a column grid, and flows. The script writes
standard BPMN 2.0 XML with BPMNDI coordinates (opens in bpmn.io or Camunda Modeler) and a plain
SVG drawing of the same layout for the documentation. ``--check`` fails if a committed file
differs from what the generator would write.

Feed-fault models: the As-Is is ILLUSTRATIVE (an assumed generic process: no public source
describes how faults are handled today); the To-Be is the author's proposal built on the checks
in hdbcp/quality.py. Season-parking models: the As-Is follows the public HDB pages listed in
DATA_SOURCES.md (H4-H7) for what the motorist sees; back-office steps are assumptions. Nothing
here was produced with or for HDB.

Usage: python scripts/build_bpmn.py [--check]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from xml.sax.saxutils import escape as _escape

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "process"
RENDER = OUT / "rendered"

COL_W, ROW_H = 150, 110
LANE_TOP, LANE_BOTTOM = 62, 14
POOL_X, POOL_LABEL_W, LANE_LABEL_W, POOL_GAP = 20, 30, 30, 34
SIZES = {"startEvent": (36, 36), "endEvent": (36, 36), "exclusiveGateway": (50, 50), "parallelGateway": (50, 50)}
TASK = (116, 72)
TASK_KINDS = {"task", "userTask", "serviceTask", "manualTask", "sendTask", "receiveTask", "businessRuleTask"}


def esc(text: str) -> str:
    return _escape(text, {'"': "&quot;"})


# ---------------------------------------------------------------------------
# Models: nodes are (id, kind, name, lane, col, row); flows (id, source, target, label)
# ---------------------------------------------------------------------------
FEED_AS_IS = {
    "id": "feed_fault_as_is", "file": "feed-fault-as-is",
    "title": "As-Is (illustrative, assumed): a car park reports wrong availability counts",
    "pools": [
        {"id": "pool_public", "name": "Motorists and parking-app users", "collapsed": True},
        {"id": "pool_ops", "name": "Car park operations (assumed)", "process": "proc_ops",
         "lanes": [("lane_officer", "Operations officer")]},
        {"id": "pool_vendor", "name": "Counting-system vendor (assumed)", "process": "proc_vendor",
         "lanes": [("lane_vendor", "Helpdesk and field technician")]},
    ],
    "cols": 12,
    "nodes": [
        ("start", "startEvent", "Complaint: count looks wrong", "lane_officer", 0, 0),
        ("t_log", "userTask", "Log case in email or spreadsheet", "lane_officer", 1, 0),
        ("t_check", "manualTask", "Check the car park on site or by phone", "lane_officer", 2, 0),
        ("g_wrong", "exclusiveGateway", "Count really wrong?", "lane_officer", 3, 0),
        ("end_nofault", "endEvent", "Closed: no fault found", "lane_officer", 4, 1),
        ("t_email", "sendTask", "Email vendor helpdesk", "lane_officer", 4, 0),
        ("t_wait", "receiveTask", "Wait for vendor reply", "lane_officer", 8, 0),
        ("t_recheck", "manualTask", "Re-check counts on site", "lane_officer", 9, 0),
        ("g_fixed", "exclusiveGateway", "Fixed?", "lane_officer", 10, 0),
        ("t_close", "userTask", "Update case log", "lane_officer", 11, 0),
        ("end", "endEvent", "Case closed", "lane_officer", 12, 0),
        ("v_start", "startEvent", "Fault email received", "lane_vendor", 4, 0),
        ("v_schedule", "userTask", "Schedule a site visit", "lane_vendor", 5, 0),
        ("v_repair", "manualTask", "Repair or reset counter on site", "lane_vendor", 6, 0),
        ("v_reply", "sendTask", "Email operations: repaired", "lane_vendor", 7, 0),
        ("v_end", "endEvent", "Job closed", "lane_vendor", 8, 0),
    ],
    "flows": [
        ("f1", "start", "t_log", ""), ("f2", "t_log", "t_check", ""), ("f3", "t_check", "g_wrong", ""),
        ("f4", "g_wrong", "t_email", "Yes"), ("f5", "g_wrong", "end_nofault", "No"),
        ("f6", "t_email", "t_wait", ""), ("f7", "t_wait", "t_recheck", ""), ("f8", "t_recheck", "g_fixed", ""),
        ("f9", "g_fixed", "t_close", "Yes"), ("f10", "g_fixed", "t_email", "No"), ("f11", "t_close", "end", ""),
        ("v1", "v_start", "v_schedule", ""), ("v2", "v_schedule", "v_repair", ""), ("v3", "v_repair", "v_reply", ""),
        ("v4", "v_reply", "v_end", ""),
    ],
    "message_flows": [("m1", "pool_public", "start", "Complaint"), ("m2", "t_email", "v_start", "Fault report"),
                      ("m3", "v_reply", "t_wait", "Repair notice")],
    "event_defs": {"start": "message", "v_start": "message"},
    "annotations": [
        ("a1", "F1: detection waits for a complaint", "start"),
        ("a2", "F2: no shared case record", "t_log"),
        ("a3", "F3: wrong counts stay published", "t_wait"),
        ("a4", "F4: each fix needs another visit to verify", "t_recheck"),
        ("a5", "F5: no timestamps, so no MTTR", "t_close"),
    ],
}

FEED_TO_BE = {
    "id": "feed_fault_to_be", "file": "feed-fault-to-be",
    "title": "To-Be (proposal): contract checks on every snapshot, ticketed vendor work, automatic verification",
    "pools": [
        {"id": "pool_public", "name": "Data consumers (portal, apps)", "collapsed": True},
        {"id": "pool_monitor", "name": "Feed monitoring service (proposed)", "process": "proc_monitor",
         "lanes": [("lane_auto", "Automated contract checks")]},
        {"id": "pool_ops", "name": "Car park operations", "process": "proc_ops",
         "lanes": [("lane_analyst", "Operations-technology analyst")]},
        {"id": "pool_vendor", "name": "Counting-system vendor", "process": "proc_vendor",
         "lanes": [("lane_vendor", "Helpdesk and field technician")]},
    ],
    "cols": 11,
    "nodes": [
        ("m_start", "startEvent", "Every minute: new snapshot", "lane_auto", 0, 0),
        ("m_check", "serviceTask", "Run contract rules on every record", "lane_auto", 1, 0),
        ("m_publish", "serviceTask", "Publish passing records; withhold failing ones", "lane_auto", 2, 0),
        ("m_g", "exclusiveGateway", "Any rule breached?", "lane_auto", 3, 0),
        ("m_end_ok", "endEvent", "Snapshot done", "lane_auto", 4, 1),
        ("m_ticket", "serviceTask", "Open or update ticket per car park and rule", "lane_auto", 4, 0),
        ("m_end", "endEvent", "Ticket raised", "lane_auto", 5, 0),
        ("o_start", "startEvent", "Ticket received", "lane_analyst", 5, 0),
        ("o_triage", "userTask", "Triage with dashboard evidence", "lane_analyst", 6, 0),
        ("o_g", "exclusiveGateway", "Severity P1 or P2?", "lane_analyst", 7, 0),
        ("o_batch", "userTask", "Add to weekly vendor review", "lane_analyst", 7, 1),
        ("o_merge", "exclusiveGateway", "", "lane_analyst", 8, 0),
        ("o_dispatch", "sendTask", "Dispatch work order with evidence pack", "lane_analyst", 9, 0),
        ("o_wait", "receiveTask", "Receive resolution", "lane_analyst", 13, 0),
        ("o_verify", "serviceTask", "Auto-verify: counts move and pass rules for two hours", "lane_analyst", 14, 0),
        ("o_g2", "exclusiveGateway", "Verified?", "lane_analyst", 15, 0),
        ("o_close", "serviceTask", "Close ticket; record detection and repair times", "lane_analyst", 16, 0),
        ("o_end", "endEvent", "Incident closed", "lane_analyst", 17, 0),
        ("v_start", "startEvent", "Work order received", "lane_vendor", 9, 0),
        ("v_diag", "userTask", "Diagnose remotely from the evidence", "lane_vendor", 10, 0),
        ("v_g", "exclusiveGateway", "Remote fix possible?", "lane_vendor", 11, 0),
        ("v_site", "manualTask", "Site visit and repair", "lane_vendor", 12, 1),
        ("v_remote", "serviceTask", "Reset counter remotely", "lane_vendor", 12, 0),
        ("v_merge", "exclusiveGateway", "", "lane_vendor", 13, 0),
        ("v_resolve", "sendTask", "Mark resolved in ticket", "lane_vendor", 14, 0),
        ("v_end", "endEvent", "Work order closed", "lane_vendor", 15, 0),
    ],
    "flows": [
        ("f1", "m_start", "m_check", ""), ("f2", "m_check", "m_publish", ""), ("f3", "m_publish", "m_g", ""),
        ("f4", "m_g", "m_end_ok", "No"), ("f5", "m_g", "m_ticket", "Yes"), ("f6", "m_ticket", "m_end", ""),
        ("o1", "o_start", "o_triage", ""), ("o2", "o_triage", "o_g", ""), ("o3", "o_g", "o_merge", "Yes"),
        ("o4", "o_g", "o_batch", "No (P3)"), ("o5", "o_batch", "o_merge", ""), ("o6", "o_merge", "o_dispatch", ""),
        ("o7", "o_dispatch", "o_wait", ""), ("o8", "o_wait", "o_verify", ""), ("o9", "o_verify", "o_g2", ""),
        ("o10", "o_g2", "o_close", "Yes"), ("o11", "o_g2", "o_dispatch", "No: reopen"), ("o12", "o_close", "o_end", ""),
        ("v1", "v_start", "v_diag", ""), ("v2", "v_diag", "v_g", ""), ("v3", "v_g", "v_remote", "Yes"),
        ("v4", "v_g", "v_site", "No"), ("v5", "v_remote", "v_merge", ""), ("v6", "v_site", "v_merge", ""),
        ("v7", "v_merge", "v_resolve", ""), ("v8", "v_resolve", "v_end", ""),
    ],
    "message_flows": [("mf1", "m_publish", "pool_public", "Clean feed"), ("mf2", "m_end", "o_start", "Ticket"),
                      ("mf3", "o_dispatch", "v_start", "Work order"), ("mf4", "v_resolve", "o_wait", "Resolution")],
    "event_defs": {"m_start": "timer", "m_end": "message", "o_start": "message", "v_start": "message"},
    "annotations": [
        ("a1", "Automate: rules catch faults in minutes", "m_check"),
        ("a2", "Eliminate: bad counts not published", "m_publish"),
        ("a3", "Digitalise: one ticket per car park and rule", "m_ticket"),
        ("a4", "Simplify: evidence lets the vendor fix remotely", "v_diag"),
        ("a5", "Automate: no site visit to verify", "o_verify"),
    ],
}

SEASON_AS_IS = {
    "id": "season_parking_as_is", "file": "season-parking-as-is",
    "title": "As-Is: buying and keeping season parking (motorist steps from public HDB pages; back office assumed)",
    "pools": [
        {"id": "pool_bank", "name": "Bank (GIRO or card)", "collapsed": True},
        {"id": "pool_motorist", "name": "Motorist (HDB resident)", "process": "proc_motorist",
         "lanes": [("lane_m", "Motorist")]},
        {"id": "pool_hdb", "name": "HDB season parking service", "process": "proc_hdb",
         "lanes": [("lane_es", "e-Service (HDB InfoWEB, MyHDB app)"), ("lane_bo", "Back office (assumed)")]},
    ],
    "cols": 12,
    "nodes": [
        ("s_start", "startEvent", "Needs long-term parking", "lane_m", 0, 0),
        ("s_check", "userTask", "Check lot availability online", "lane_m", 1, 0),
        ("s_g_pop", "exclusiveGateway", "High-occupancy car park?", "lane_m", 2, 0),
        ("s_wait", "userTask", "Wait for own priority group's booking day (1st, 18th or 21st)", "lane_m", 3, 1),
        ("s_docs", "userTask", "Prepare supporting documents if applicable", "lane_m", 4, 1),
        ("s_merge", "exclusiveGateway", "", "lane_m", 5, 0),
        ("s_buy", "sendTask", "Buy online: card or direct debit, first come first served", "lane_m", 6, 0),
        ("s_reply", "receiveTask", "Receive outcome", "lane_m", 9, 0),
        ("s_g_ok", "exclusiveGateway", "Lot allocated?", "lane_m", 10, 0),
        ("s_other", "userTask", "Look for another car park in the group", "lane_m", 10, 1),
        ("s_g_renew", "exclusiveGateway", "Set up auto-renewal?", "lane_m", 11, 0),
        ("s_giro", "sendTask", "Apply for GIRO or card auto-renewal (one application per record)", "lane_m", 12, 0),
        ("s_manual", "userTask", "Renew manually every month before expiry (e-Service or AXS)", "lane_m", 12, 1),
        ("s_merge2", "exclusiveGateway", "", "lane_m", 13, 0),
        ("s_end", "endEvent", "Season parking in force", "lane_m", 14, 0),
        ("h_start", "startEvent", "Purchase request", "lane_es", 6, 0),
        ("h_check", "serviceTask", "Check eligibility and lots left at point of purchase", "lane_es", 7, 0),
        ("h_g_docs", "exclusiveGateway", "Documents needed?", "lane_es", 8, 0),
        ("h_verify", "userTask", "Verify supporting documents", "lane_bo", 8, 0),
        ("h_merge", "exclusiveGateway", "", "lane_es", 9, 0),
        ("h_issue", "sendTask", "Issue season parking or decline", "lane_es", 10, 0),
        ("h_end", "endEvent", "Sale recorded", "lane_es", 11, 0),
    ],
    "flows": [
        ("f1", "s_start", "s_check", ""), ("f2", "s_check", "s_g_pop", ""), ("f3", "s_g_pop", "s_merge", "No"),
        ("f4", "s_g_pop", "s_wait", "Yes"), ("f5", "s_wait", "s_docs", ""), ("f6", "s_docs", "s_merge", ""),
        ("f7", "s_merge", "s_buy", ""), ("f8", "s_buy", "s_reply", ""), ("f9", "s_reply", "s_g_ok", ""),
        ("f10", "s_g_ok", "s_g_renew", "Yes"), ("f11", "s_g_ok", "s_other", "No"), ("f12", "s_other", "s_check", ""),
        ("f13", "s_g_renew", "s_giro", "Yes"), ("f14", "s_g_renew", "s_manual", "No"), ("f15", "s_giro", "s_merge2", ""),
        ("f16", "s_manual", "s_merge2", ""), ("f17", "s_merge2", "s_end", ""),
        ("h1", "h_start", "h_check", ""), ("h2", "h_check", "h_g_docs", ""), ("h3", "h_g_docs", "h_verify", "Yes"),
        ("h4", "h_g_docs", "h_merge", "No"), ("h5", "h_verify", "h_merge", ""), ("h6", "h_merge", "h_issue", ""),
        ("h7", "h_issue", "h_end", ""),
    ],
    "message_flows": [("m1", "s_buy", "h_start", "Purchase and payment"), ("m2", "h_issue", "s_reply", "Outcome"),
                      ("m3", "s_giro", "pool_bank", "GIRO or card mandate")],
    "event_defs": {"h_start": "message"},
    "annotations": [
        ("a1", "S1: sales open on fixed days; first come, first served", "s_wait"),
        ("a2", "S2: documents checked separately", "h_verify", "right"),
        ("a3", "S3: renewal set up per record, separately", "s_giro"),
        ("a4", "S4: a lapse means short-term charges", "s_manual", "right"),
        ("a5", "S5: allocation ignores observed occupancy", "h_check"),
    ],
}

SEASON_TO_BE = {
    "id": "season_parking_to_be", "file": "season-parking-to-be",
    "title": "To-Be (proposal): one application with renewal consent, waitlist instead of booking-day rush",
    "pools": [
        {"id": "pool_motorist", "name": "Motorist (HDB resident)", "process": "proc_motorist",
         "lanes": [("lane_m", "Motorist")]},
        {"id": "pool_hdb", "name": "HDB season parking service", "process": "proc_hdb",
         "lanes": [("lane_es", "e-Service (proposed changes)"), ("lane_bo", "Back office")]},
    ],
    "cols": 10,
    "nodes": [
        ("t_start", "startEvent", "Needs long-term parking", "lane_m", 0, 0),
        ("t_apply", "sendTask", "Apply once: car park, vehicle, renewal consent", "lane_m", 1, 0),
        ("t_reply", "receiveTask", "Receive offer or waitlist place", "lane_m", 6, 0),
        ("t_g", "exclusiveGateway", "Offer made?", "lane_m", 7, 0),
        ("t_notify", "receiveTask", "Notified when a lot is released", "lane_m", 7, 1),
        ("t_merge", "exclusiveGateway", "", "lane_m", 8, 0),
        ("t_accept", "userTask", "Accept offer in the app", "lane_m", 9, 0),
        ("t_end", "endEvent", "Season parking in force, renewing automatically", "lane_m", 10, 0),
        ("h_start", "startEvent", "Application received", "lane_es", 1, 0),
        ("h_verify", "serviceTask", "Check eligibility and documents against records", "lane_es", 2, 0),
        ("h_g_auto", "exclusiveGateway", "Verified automatically?", "lane_es", 3, 0),
        ("h_exception", "userTask", "Handle exceptions only", "lane_bo", 3, 0),
        ("h_merge", "exclusiveGateway", "", "lane_es", 4, 0),
        ("h_quota", "businessRuleTask", "Apply car park quota set from observed night occupancy", "lane_es", 5, 0),
        ("h_reply", "sendTask", "Send offer, or waitlist place and notify on release", "lane_es", 6, 0),
        ("h_end", "endEvent", "Application settled", "lane_es", 7, 0),
    ],
    "flows": [
        ("f1", "t_start", "t_apply", ""), ("f2", "t_apply", "t_reply", ""), ("f3", "t_reply", "t_g", ""),
        ("f4", "t_g", "t_merge", "Yes"), ("f5", "t_g", "t_notify", "No: waitlisted"), ("f6", "t_notify", "t_merge", ""),
        ("f7", "t_merge", "t_accept", ""), ("f8", "t_accept", "t_end", ""),
        ("h1", "h_start", "h_verify", ""), ("h2", "h_verify", "h_g_auto", ""), ("h3", "h_g_auto", "h_merge", "Yes"),
        ("h4", "h_g_auto", "h_exception", "No"), ("h5", "h_exception", "h_merge", ""), ("h6", "h_merge", "h_quota", ""),
        ("h7", "h_quota", "h_reply", ""), ("h8", "h_reply", "h_end", ""),
    ],
    "message_flows": [("m1", "t_apply", "h_start", "Application and mandate"), ("m2", "h_reply", "t_reply", "Offer or waitlist")],
    "event_defs": {"h_start": "message"},
    "annotations": [
        ("a1", "Simplify: one consent covers renewal", "t_apply"),
        ("a2", "Automate: record checks, people see exceptions", "h_verify"),
        ("a3", "Data: quota from observed occupancy", "h_quota"),
        ("a4", "Eliminate: no booking-day rush (waitlist)", "t_notify", "right"),
    ],
}

MODELS = [FEED_AS_IS, FEED_TO_BE, SEASON_AS_IS, SEASON_TO_BE]


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------
def size(kind: str) -> tuple[int, int]:
    return SIZES.get(kind, TASK)


def layout(model):
    """Pool, lane and node bounds as (x, y, w, h)."""
    pools, lanes, nodes = {}, {}, {}
    max_col = max(n[4] for n in model["nodes"])
    x0 = POOL_X + POOL_LABEL_W + LANE_LABEL_W
    width = POOL_LABEL_W + LANE_LABEL_W + (max_col + 1) * COL_W + 30
    by_lane: dict[str, list] = {}
    for n in model["nodes"]:
        by_lane.setdefault(n[3], []).append(n)
    y = 20
    for pool in model["pools"]:
        if pool.get("collapsed"):
            pools[pool["id"]] = (POOL_X, y, width, 50)
            y += 50 + POOL_GAP
            continue
        top = y
        for lane_id, _ in pool["lanes"]:
            rows = max((n[5] for n in by_lane.get(lane_id, [])), default=0) + 1
            h = LANE_TOP + rows * ROW_H + LANE_BOTTOM
            lanes[lane_id] = (POOL_X + POOL_LABEL_W, y, width - POOL_LABEL_W, h)
            for nid, kind, _nm, _l, col, row in by_lane.get(lane_id, []):
                w, hh = size(kind)
                cx = x0 + 15 + col * COL_W + TASK[0] / 2
                cy = y + LANE_TOP + row * ROW_H + TASK[1] / 2
                nodes[nid] = (cx - w / 2, cy - hh / 2, w, hh)
            y += h
        pools[pool["id"]] = (POOL_X, top, width, y - top)
        y += POOL_GAP
    return pools, lanes, nodes


def _c(b):
    return b[0] + b[2] / 2, b[1] + b[3] / 2


def route(src, tgt, skind, tkind):
    sx, sy, sw, sh = src
    tx, ty, tw, th = tgt
    scx, scy = _c(src)
    tcx, tcy = _c(tgt)
    if tx >= sx + sw - 1:                      # forward
        if abs(scy - tcy) < 1:
            return [(sx + sw, scy), (tx, tcy)]
        if skind.endswith("Gateway"):
            return [(scx, sy + sh if tcy > scy else sy), (scx, tcy), (tx, tcy)]
        if tkind.endswith("Gateway"):
            return [(sx + sw, scy), (tcx, scy), (tcx, ty + th if scy > tcy else ty)]
        mid = (sx + sw + tx) / 2
        return [(sx + sw, scy), (mid, scy), (mid, tcy), (tx, tcy)]
    if abs(scx - tcx) < 1:                     # same column
        return [(scx, sy + sh), (tcx, ty)] if tcy > scy else [(scx, sy), (tcx, ty + th)]
    if tcy < scy - 1:                          # backward and up: go under the source row first
        low = sy + sh + 18
        return [(scx, sy + sh), (scx, low), (tcx, low), (tcx, ty + th)]
    if tcy > scy + 1:                          # backward and down
        return [(sx, scy), (tcx, scy), (tcx, ty)]
    low = max(sy + sh, ty + th) + 22           # backward on the same row: loop underneath
    return [(scx, sy + sh), (scx, low), (tcx, low), (tcx, ty + th)]


def message_route(src, tgt, collapsed_target: bool, collapsed_source: bool):
    scx, scy = _c(src)
    tcx, tcy = _c(tgt)
    if collapsed_target:
        tcx = scx
    if collapsed_source:
        scx = tcx
    if tcy > scy:
        start, end = (scx, src[1] + src[3]), (tcx, tgt[1])
    else:
        start, end = (scx, src[1]), (tcx, tgt[1] + tgt[3])
    if abs(scx - tcx) < 1:
        return [start, end]
    midy = (start[1] + end[1]) / 2
    return [start, (scx, midy), (tcx, midy), end]


def annotations(model):
    """(id, text, target, placement); placement is 'above' (default) or 'right'."""
    return [(a[0], a[1], a[2], a[3] if len(a) > 3 else "above") for a in model["annotations"]]


def annotation_bounds(model, nodes):
    out = {}
    for aid, _text, target, where in annotations(model):
        x, y, w, h = nodes[target]
        out[aid] = (x + w + 14, y + h / 2 + 10, 128, 38) if where == "right" else (x + w / 2 + 6, y - 54, 132, 38)
    return out


def association_points(bounds, node, where):
    """'right' annotations sit below the outgoing flow, so they never sit on it."""
    ax, ay, aw, ah = bounds
    x, y, w, h = node
    return [(ax, ay + ah / 2), (x + w, y + h * 0.8)] if where == "right" else [(ax, ay + ah), (ax, y)]


# ---------------------------------------------------------------------------
# BPMN XML
# ---------------------------------------------------------------------------
def to_xml(model) -> str:
    pools, lanes, nodes = layout(model)
    kinds = {n[0]: n[1] for n in model["nodes"]}
    lane_of = {n[0]: n[3] for n in model["nodes"]}
    pool_of_lane = {lid: p["id"] for p in model["pools"] for lid, _ in p.get("lanes", [])}
    collapsed = {p["id"] for p in model["pools"] if p.get("collapsed")}
    incoming: dict[str, list] = {}
    outgoing: dict[str, list] = {}
    for fid, s, t, _ in model["flows"]:
        outgoing.setdefault(s, []).append(fid)
        incoming.setdefault(t, []).append(fid)
    L = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"',
         '                  xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI"',
         '                  xmlns:dc="http://www.omg.org/spec/DD/20100524/DC"',
         '                  xmlns:di="http://www.omg.org/spec/DD/20100524/DI"',
         '                  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
         f'                  id="defs_{model["id"]}" targetNamespace="https://github.com/LUOaini1213/sg-hdb-carpark-ops"',
         '                  exporter="scripts/build_bpmn.py" exporterVersion="1.0">']
    L.append(f'  <bpmn:collaboration id="collab_{model["id"]}">')
    L.append(f'    <bpmn:documentation>{esc(model["title"])}. Independent desk-study model; not produced with or for HDB.</bpmn:documentation>')
    for p in model["pools"]:
        ref = "" if p.get("collapsed") else f' processRef="{p["process"]}"'
        L.append(f'    <bpmn:participant id="{p["id"]}" name="{esc(p["name"])}"{ref}/>')
    for mid, s, t, name in model["message_flows"]:
        L.append(f'    <bpmn:messageFlow id="{mid}" name="{esc(name)}" sourceRef="{s}" targetRef="{t}"/>')
    L.append('  </bpmn:collaboration>')
    for p in model["pools"]:
        if p.get("collapsed"):
            continue
        L.append(f'  <bpmn:process id="{p["process"]}" name="{esc(p["name"])}" isExecutable="false">')
        L.append(f'    <bpmn:laneSet id="ls_{p["process"]}">')
        for lid, lname in p["lanes"]:
            L.append(f'      <bpmn:lane id="{lid}" name="{esc(lname)}">')
            L.extend(f'        <bpmn:flowNodeRef>{n[0]}</bpmn:flowNodeRef>' for n in model["nodes"] if n[3] == lid)
            L.append('      </bpmn:lane>')
        L.append('    </bpmn:laneSet>')
        for nid, kind, name, lane, _c1, _r in model["nodes"]:
            if pool_of_lane[lane] != p["id"]:
                continue
            attrs = f' id="{nid}"' + (f' name="{esc(name)}"' if name else "")
            L.append(f'    <bpmn:{kind}{attrs}>')
            L.extend(f'      <bpmn:incoming>{f}</bpmn:incoming>' for f in incoming.get(nid, []))
            L.extend(f'      <bpmn:outgoing>{f}</bpmn:outgoing>' for f in outgoing.get(nid, []))
            ed = model.get("event_defs", {}).get(nid)
            if ed == "message":
                L.append(f'      <bpmn:messageEventDefinition id="med_{nid}"/>')
            elif ed == "timer":
                L.append(f'      <bpmn:timerEventDefinition id="ted_{nid}">')
                L.append('        <bpmn:timeCycle xsi:type="bpmn:tFormalExpression">R/PT1M</bpmn:timeCycle>')
                L.append('      </bpmn:timerEventDefinition>')
            L.append(f'    </bpmn:{kind}>')
        for fid, s, t, name in model["flows"]:
            if pool_of_lane[lane_of[s]] != p["id"]:
                continue
            nm = f' name="{esc(name)}"' if name else ""
            L.append(f'    <bpmn:sequenceFlow id="{fid}"{nm} sourceRef="{s}" targetRef="{t}"/>')
        for aid, text, target, _w in annotations(model):
            if pool_of_lane[lane_of[target]] != p["id"]:
                continue
            L.append(f'    <bpmn:textAnnotation id="{aid}"><bpmn:text>{esc(text)}</bpmn:text></bpmn:textAnnotation>')
            L.append(f'    <bpmn:association id="as_{aid}" sourceRef="{aid}" targetRef="{target}"/>')
        L.append('  </bpmn:process>')

    L.append(f'  <bpmndi:BPMNDiagram id="dia_{model["id"]}" name="{esc(model["title"])}">')
    L.append(f'    <bpmndi:BPMNPlane id="plane_{model["id"]}" bpmnElement="collab_{model["id"]}">')

    def shape(el, b, extra=""):
        x, y, w, h = b
        L.append(f'      <bpmndi:BPMNShape id="{el}_di" bpmnElement="{el}"{extra}>'
                 f'<dc:Bounds x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}"/></bpmndi:BPMNShape>')

    def edge(el, pts):
        L.append(f'      <bpmndi:BPMNEdge id="{el}_di" bpmnElement="{el}">')
        L.extend(f'        <di:waypoint x="{x:g}" y="{y:g}"/>' for x, y in pts)
        L.append('      </bpmndi:BPMNEdge>')

    for pid, b in pools.items():
        shape(pid, b, ' isHorizontal="true"')
    for lid, b in lanes.items():
        shape(lid, b, ' isHorizontal="true"')
    for nid, b in nodes.items():
        shape(nid, b, ' isMarkerVisible="true"' if kinds[nid] == "exclusiveGateway" else "")
    ab = annotation_bounds(model, nodes)
    for aid, b in ab.items():
        shape(aid, b)
    for fid, s, t, _ in model["flows"]:
        edge(fid, route(nodes[s], nodes[t], kinds[s], kinds[t]))
    for mid, s, t, _ in model["message_flows"]:
        edge(mid, message_route(nodes.get(s) or pools[s], nodes.get(t) or pools[t], t in collapsed, s in collapsed))
    for aid, _text, target, where in annotations(model):
        edge(f"as_{aid}", association_points(ab[aid], nodes[target], where))
    L.append('    </bpmndi:BPMNPlane>')
    L.append('  </bpmndi:BPMNDiagram>')
    L.append('</bpmn:definitions>')
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# SVG render (same geometry as the DI)
# ---------------------------------------------------------------------------
INK, MUTED, LINE, FILL, NOTE = "#0b0b0b", "#52514e", "#898781", "#fcfcfb", "#256abf"


def wrap(text: str, width_chars: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width_chars:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


def _text(x, y, lines, size=11, anchor="middle", color=INK, weight="normal"):
    lh = size + 2
    y0 = y - (len(lines) - 1) * lh / 2
    tsp = "".join(f'<tspan x="{x:g}" y="{y0 + i * lh + size * 0.35:g}">{esc(t)}</tspan>' for i, t in enumerate(lines))
    return f'<text font-size="{size}" text-anchor="{anchor}" fill="{color}" font-weight="{weight}">{tsp}</text>'


def to_svg(model) -> str:
    pools, lanes, nodes = layout(model)
    kinds = {n[0]: n[1] for n in model["nodes"]}
    names = {n[0]: n[2] for n in model["nodes"]}
    collapsed = {p["id"] for p in model["pools"] if p.get("collapsed")}
    W = max(x + w for x, y, w, h in pools.values()) + 20
    H = max(y + h for x, y, w, h in pools.values()) + 20
    S = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:g} {H:g}" width="{W:g}" height="{H:g}" '
         'font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
         '<defs><marker id="arr" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" orient="auto">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker>'
         '<marker id="open" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="9" markerHeight="9" orient="auto">'
         f'<path d="M0,0 L10,5 L0,10 z" fill="#ffffff" stroke="{MUTED}"/></marker></defs>',
         f'<rect width="{W:g}" height="{H:g}" fill="#ffffff"/>']
    for p in model["pools"]:
        x, y, w, h = pools[p["id"]]
        S.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{FILL}" stroke="{LINE}"/>')
        if p.get("collapsed"):
            S.append(_text(x + w / 2, y + h / 2, [p["name"]], 12, color=MUTED))
            continue
        S.append(f'<line x1="{x + POOL_LABEL_W:g}" y1="{y:g}" x2="{x + POOL_LABEL_W:g}" y2="{y + h:g}" stroke="{LINE}"/>')
        S.append(f'<g transform="translate({x + POOL_LABEL_W / 2:g},{y + h / 2:g}) rotate(-90)">'
                 + _text(0, 0, wrap(p["name"], max(10, int(h / 7))), 11, weight="600") + '</g>')
        for lid, lname in p["lanes"]:
            lx, ly, lw, lh = lanes[lid]
            S.append(f'<rect x="{lx:g}" y="{ly:g}" width="{lw:g}" height="{lh:g}" fill="none" stroke="{LINE}"/>')
            S.append(f'<line x1="{lx + LANE_LABEL_W:g}" y1="{ly:g}" x2="{lx + LANE_LABEL_W:g}" y2="{ly + lh:g}" stroke="{LINE}"/>')
            S.append(f'<g transform="translate({lx + LANE_LABEL_W / 2:g},{ly + lh / 2:g}) rotate(-90)">'
                     + _text(0, 0, wrap(lname, max(10, int(lh / 7))), 10, color=MUTED) + '</g>')
    for fid, s, t, label in model["flows"]:
        pts = route(nodes[s], nodes[t], kinds[s], kinds[t])
        d = " ".join(f"{x:g},{y:g}" for x, y in pts)
        S.append(f'<polyline points="{d}" fill="none" stroke="{INK}" stroke-width="1.2" marker-end="url(#arr)"/>')
        if label:
            (x1, y1), (x2, y2) = pts[0], pts[1]
            S.append(_text((x1 + x2) / 2 + 4, (y1 + y2) / 2 - 7, [label], 10, anchor="start", color=MUTED))
    for mid, s, t, label in model["message_flows"]:
        pts = message_route(nodes.get(s) or pools[s], nodes.get(t) or pools[t], t in collapsed, s in collapsed)
        d = " ".join(f"{x:g},{y:g}" for x, y in pts)
        S.append(f'<polyline points="{d}" fill="none" stroke="{MUTED}" stroke-width="1.2" stroke-dasharray="6 4" '
                 'marker-end="url(#open)"/>')
        S.append(f'<circle cx="{pts[0][0]:g}" cy="{pts[0][1]:g}" r="3.5" fill="#ffffff" stroke="{MUTED}"/>')
        if len(pts) > 2:
            mx, my = pts[1]
            S.append(_text(mx + 5, my - 8, [label], 10, anchor="start", color=MUTED))
        else:                                   # straight vertical: label on the left of the line
            mx, my = (pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2
            S.append(_text(mx - 6, my, [label], 10, anchor="end", color=MUTED))
    for nid, (x, y, w, h) in nodes.items():
        k = kinds[nid]
        cx, cy = x + w / 2, y + h / 2
        if k in ("startEvent", "endEvent"):
            sw = 3 if k == "endEvent" else 1.5
            S.append(f'<circle cx="{cx:g}" cy="{cy:g}" r="{w / 2:g}" fill="#ffffff" stroke="{INK}" stroke-width="{sw}"/>')
            ed = model.get("event_defs", {}).get(nid)
            if ed == "message":
                S.append(f'<rect x="{cx - 9:g}" y="{cy - 6:g}" width="18" height="12" fill="{INK if k == "endEvent" else "#ffffff"}" stroke="{INK}"/>'
                         f'<polyline points="{cx - 9:g},{cy - 6:g} {cx:g},{cy + 1:g} {cx + 9:g},{cy - 6:g}" fill="none" stroke="{"#ffffff" if k == "endEvent" else INK}"/>')
            elif ed == "timer":
                S.append(f'<circle cx="{cx:g}" cy="{cy:g}" r="11" fill="none" stroke="{INK}"/>'
                         f'<polyline points="{cx:g},{cy - 8:g} {cx:g},{cy:g} {cx + 6:g},{cy:g}" fill="none" stroke="{INK}"/>')
            S.append(_text(cx, y + h + 14, wrap(names[nid], 22), 10, color=MUTED))
        elif k.endswith("Gateway"):
            S.append(f'<polygon points="{cx:g},{y:g} {x + w:g},{cy:g} {cx:g},{y + h:g} {x:g},{cy:g}" fill="#ffffff" stroke="{INK}" stroke-width="1.5"/>')
            mark = "+" if k == "parallelGateway" else "×"
            S.append(_text(cx, cy, [mark], 20, weight="bold"))
            if names[nid]:
                S.append(_text(cx, y - 14, wrap(names[nid], 24), 10, color=MUTED))
        else:
            S.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="9" fill="#ffffff" stroke="{INK}" stroke-width="1.5"/>')
            tag = {"userTask": "user", "serviceTask": "system", "manualTask": "manual", "sendTask": "send",
                   "receiveTask": "receive", "businessRuleTask": "rule"}.get(k, "")
            S.append(_text(x + 6, y + 9, [tag], 8, anchor="start", color=MUTED))
            S.append(_text(cx, cy + 4, wrap(names[nid], 19)[:4], 10))
    ab = annotation_bounds(model, nodes)
    for aid, text, target, where in annotations(model):
        ax, ay, aw, ah = ab[aid]
        S.append(f'<path d="M{ax + 10:g},{ay:g} L{ax:g},{ay:g} L{ax:g},{ay + ah:g} L{ax + 10:g},{ay + ah:g}" fill="none" stroke="{NOTE}"/>')
        (x1, y1), (x2, y2) = association_points(ab[aid], nodes[target], where)
        S.append(f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{NOTE}" stroke-dasharray="2 3"/>')
        S.append(_text(ax + 5, ay + ah / 2, wrap(text, 24), 9, anchor="start", color=NOTE))
    S.append(_text(20, H - 6, [model["title"]], 11, anchor="start", color=MUTED))
    S.append('</svg>')
    return "\n".join(S) + "\n"


def outputs() -> dict[Path, str]:
    out = {}
    for m in MODELS:
        out[OUT / f"{m['file']}.bpmn"] = to_xml(m)
        out[RENDER / f"{m['file']}.svg"] = to_svg(m)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    stale = []
    for path, text in outputs().items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print("wrote", path.relative_to(ROOT))
    if stale:
        print("FAIL stale (run python scripts/build_bpmn.py):", ", ".join(stale))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
