"""Generate the synthetic multi-domain benchmark (documents + gold graphs).

Each process is defined once as a spec; documents are rendered from it in
different formats and writing styles, and the gold graph is derived from the
spec, never from any engine's output. All content is fictional.

    python -m benchmarks.make_bench      # writes benchmarks/data/*
"""

from __future__ import annotations

import csv
import io
import json
import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parent / "data"

# step: {"role", "task"}  or  {"role", "cond", "question", "yes": branch, "no": branch}
# branch: {"task": str (optional), "then": "next" | "end" | <step number, 1-based>}
SPECS = [
    {"id": "loan_application", "domain": "Banking", "title": "Personal Loan Application", "steps": [
        {"role": "Applicant", "task": "Submit the loan application online"},
        {"role": "Loan Officer", "task": "Verify the identity documents"},
        {"role": "Credit Analyst", "cond": "the credit score is above 650", "question": "Credit score above 650?",
         "yes": {"task": "Prepare the loan offer", "then": "next"}, "no": {"task": "Send a rejection letter", "then": "end"}},
        {"role": "Applicant", "task": "Sign the loan agreement"},
        {"role": "Operations", "task": "Disburse the funds to the applicant account"}]},
    {"id": "patient_admission", "domain": "Healthcare", "title": "Emergency Patient Admission", "steps": [
        {"role": "Triage Nurse", "task": "Record the patient vital signs"},
        {"role": "Triage Nurse", "cond": "the patient is in critical condition", "question": "Patient in critical condition?",
         "yes": {"task": "Move the patient to the resuscitation room", "then": "next"}, "no": {"task": "Assign the patient to the waiting area", "then": "next"}},
        {"role": "Physician", "task": "Examine the patient"},
        {"role": "Physician", "task": "Order the diagnostic tests"},
        {"role": "Physician", "task": "Decide on admission or discharge"}]},
    {"id": "software_release", "domain": "Software", "title": "Software Release", "steps": [
        {"role": "Developer", "task": "Merge the feature branch into main"},
        {"role": "CI Server", "task": "Run the automated test suite"},
        {"role": "CI Server", "cond": "all tests pass", "question": "All tests pass?",
         "yes": {"task": "Build the release artifact", "then": "next"}, "no": {"task": "Notify the developer about the failure", "then": 1}},
        {"role": "Release Manager", "task": "Deploy the artifact to staging"},
        {"role": "QA Engineer", "task": "Run the smoke tests on staging"},
        {"role": "Release Manager", "task": "Deploy the release to production"}]},
    {"id": "insurance_claim", "domain": "Insurance", "title": "Car Insurance Claim", "steps": [
        {"role": "Customer", "task": "Report the damage through the claims portal"},
        {"role": "Claims Handler", "task": "Check the policy coverage"},
        {"role": "Claims Handler", "cond": "the damage is covered by the policy", "question": "Damage covered by policy?",
         "yes": {"task": "Appoint an assessor", "then": "next"}, "no": {"task": "Inform the customer that the claim is declined", "then": "end"}},
        {"role": "Assessor", "task": "Inspect the vehicle"},
        {"role": "Claims Handler", "task": "Approve the repair estimate"},
        {"role": "Finance", "task": "Pay the repair shop"}]},
    {"id": "it_access_request", "domain": "IT", "title": "System Access Request", "steps": [
        {"role": "Employee", "task": "Request access in the service desk portal"},
        {"role": "Line Manager", "cond": "the manager approves the request", "question": "Manager approves request?",
         "yes": {"then": "next"}, "no": {"task": "Close the ticket as rejected", "then": "end"}},
        {"role": "IT Security", "task": "Review the requested permissions"},
        {"role": "IT Administrator", "task": "Create the user role"},
        {"role": "Service Desk", "task": "Notify the employee that access is granted"}]},
    {"id": "building_permit", "domain": "Construction", "title": "Building Permit", "steps": [
        {"role": "Architect", "task": "Prepare the construction drawings"},
        {"role": "Owner", "task": "Submit the permit application to the municipality"},
        {"role": "Plan Reviewer", "task": "Review the drawings against the building code"},
        {"role": "Plan Reviewer", "cond": "corrections are required", "question": "Corrections required?",
         "yes": {"task": "Request revised drawings from the architect", "then": 1}, "no": {"task": "Issue the building permit", "then": "next"}},
        {"role": "Inspector", "task": "Schedule the foundation inspection"}]},
    {"id": "lab_sample", "domain": "Research", "title": "Laboratory Sample Analysis", "steps": [
        {"role": "Technician", "task": "Register the sample in the LIMS"},
        {"role": "Technician", "task": "Prepare the sample for analysis"},
        {"role": "Technician", "task": "Run the HPLC measurement"},
        {"role": "Analyst", "cond": "the results are within specification", "question": "Results within specification?",
         "yes": {"task": "Release the certificate of analysis", "then": "end"}, "no": {"task": "Open an out-of-specification investigation", "then": "end"}}]},
    {"id": "customer_refund", "domain": "Retail", "title": "Customer Refund", "steps": [
        {"role": "Customer", "task": "Request a refund in the web shop"},
        {"role": "Support Agent", "task": "Check the order history"},
        {"role": "Support Agent", "cond": "the order was delivered more than 30 days ago", "question": "Delivered more than 30 days ago?",
         "yes": {"task": "Offer store credit instead of a refund", "then": "end"}, "no": {"task": "Create a return label", "then": "next"}},
        {"role": "Warehouse", "task": "Receive the returned item"},
        {"role": "Finance", "task": "Refund the payment to the customer"}]},
    {"id": "recruitment", "domain": "HR", "title": "Recruitment", "steps": [
        {"role": "Hiring Manager", "task": "Approve the job requisition"},
        {"role": "Recruiter", "task": "Publish the job advertisement"},
        {"role": "Recruiter", "task": "Screen the applications"},
        {"role": "Hiring Manager", "task": "Interview the shortlisted candidates"},
        {"role": "Hiring Manager", "cond": "a suitable candidate is found", "question": "Suitable candidate found?",
         "yes": {"task": "Send the job offer", "then": "end"}, "no": {"task": "Repost the job advertisement", "then": 3}}]},
    {"id": "maintenance_order", "domain": "Manufacturing", "title": "Corrective Maintenance Work Order", "steps": [
        {"role": "Operator", "task": "Report the machine breakdown"},
        {"role": "Maintenance Planner", "task": "Create the work order"},
        {"role": "Storekeeper", "cond": "the spare parts are in stock", "question": "Spare parts in stock?",
         "yes": {"task": "Issue the spare parts", "then": "next"}, "no": {"task": "Order the spare parts from the supplier", "then": "next"}},
        {"role": "Technician", "task": "Repair the machine"},
        {"role": "Operator", "task": "Test the machine and close the work order"}]},
]

# which formats each process is rendered in (rotated so every format covers several domains)
FORMATS = {
    "loan_application": ["sop.docx", "routes.csv", "flow.png"],
    "patient_admission": ["sop.pdf", "prose.txt", "flow.png"],
    "software_release": ["sop.txt", "routes.csv", "prose.txt"],
    "insurance_claim": ["sop.docx", "flow.png", "prose.txt"],
    "it_access_request": ["sop.pdf", "routes.csv"],
    "building_permit": ["sop.txt", "flow.png", "prose.txt"],
    "lab_sample": ["sop.docx", "routes.csv"],
    "customer_refund": ["sop.pdf", "flow.png", "prose.txt"],
    "recruitment": ["sop.txt", "routes.csv", "prose.txt"],
    "maintenance_order": ["sop.docx", "flow.png"],
}


# ---- gold graph from spec ---------------------------------------------------------

def gold(spec: dict) -> dict:
    acts, decs, edges = [], [], []
    first = []  # first node of each step
    for st in spec["steps"]:
        first.append(st["question"] if "cond" in st else st["task"])

    def target(then, i):
        if then == "end":
            return None
        if then == "next":
            return first[i + 1] if i + 1 < len(first) else None
        return first[int(then) - 1]

    for i, st in enumerate(spec["steps"]):
        if "cond" not in st:
            acts.append(st["task"])
            nxt = first[i + 1] if i + 1 < len(first) else None
            if nxt:
                edges.append([st["task"], nxt, ""])
            continue
        decs.append(st["question"])
        for label in ("yes", "no"):
            br = st[label]
            tgt = target(br["then"], i)
            if br.get("task"):
                acts.append(br["task"])
                edges.append([st["question"], br["task"], label])
                if tgt:
                    edges.append([br["task"], tgt, ""])
            elif tgt:
                edges.append([st["question"], tgt, label])
    return {"file": None, "domain": spec["domain"], "start": first[0], "activities": acts, "decisions": decs, "edges": edges}


# ---- renderers --------------------------------------------------------------------

def _branch_text(br: dict, spec: dict, i: int) -> str:
    then = br["then"]
    txt = br.get("task", "")
    txt = txt[0].lower() + txt[1:] if txt else ""
    if then == "end":
        return f"{txt} and end the process" if txt else "end the process"
    if then == "next":
        return txt or "continue with the next step"
    return f"{txt} and return to step {then}" if txt else f"return to step {then}"


def sop_lines(spec: dict, variant: int) -> list[str]:
    lines = []
    for i, st in enumerate(spec["steps"], start=1):
        if "cond" not in st:
            lines.append(f"{i}. {st['role']}: {st['task']}.")
            continue
        yes, no = _branch_text(st["yes"], spec, i), _branch_text(st["no"], spec, i)
        if variant % 2 == 0:
            lines.append(f"{i}. {st['role']}: Check whether {st['cond']}. If {st['cond']}, {yes}. Otherwise, {no}.")
        else:
            lines.append(f"{i}. {st['role']}: Determine whether {st['cond']}. If {st['cond']}, {yes}. If not, {no}.")
    return lines


def prose(spec: dict) -> str:
    parts = [f"{spec['title']}.", ""]
    connectors = ["First,", "Next,", "After that,", "Then", "Subsequently,", "Finally,"]
    for i, st in enumerate(spec["steps"]):
        c = connectors[min(i, len(connectors) - 1)] if i < len(spec["steps"]) - 1 else "Finally,"
        role = f"the {st['role'].lower()}"
        if "cond" not in st:
            t = st["task"]
            parts.append(f"{c} {role} will {t[0].lower() + t[1:]}.")
        else:
            yes = st["yes"].get("task", "continue")
            no = st["no"].get("task", "stop")
            parts.append(f"{c} {role} looks at whether {st['cond']}: in that case they {yes[0].lower() + yes[1:]}, "
                         f"while in the other case they {no[0].lower() + no[1:]}.")
    return " ".join(parts) + "\n"


def routes_csv(spec: dict) -> str:
    ids, n = {}, 0
    nodes = []  # (id, label, role)
    for st in spec["steps"]:
        n += 1
        ids[id(st)] = str(n)
        nodes.append((str(n), st["question"] if "cond" in st else st["task"], st["role"]))
    extra = {}
    for st in spec["steps"]:
        if "cond" in st:
            for label in ("yes", "no"):
                if st[label].get("task"):
                    n += 1
                    extra[(id(st), label)] = str(n)
                    nodes.append((str(n), st[label]["task"], st["role"]))
    steps = spec["steps"]

    def tgt(then, i):
        if then == "end":
            return "end"
        if then == "next":
            return ids[id(steps[i + 1])] if i + 1 < len(steps) else "end"
        return ids[id(steps[int(then) - 1])]

    nexts = {}
    for i, st in enumerate(steps):
        sid = ids[id(st)]
        if "cond" not in st:
            nexts[sid] = tgt("next", i)
            continue
        outs = []
        for label in ("yes", "no"):
            br = st[label]
            t = tgt(br["then"], i)
            if br.get("task"):
                bid = extra[(id(st), label)]
                outs.append(f"{bid} ({label})")
                nexts[bid] = t
            else:
                outs.append(f"{t} ({label})")
        nexts[sid] = "; ".join(outs)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Step", "Activity", "Role", "Next"])
    for sid, label, role in nodes:
        w.writerow([sid, label, role, nexts.get(sid, "end")])
    return buf.getvalue()


def flow_png(spec: dict) -> bytes:
    g = gold(spec)
    q = lambda s: '"' + s.replace('"', '\\"') + '"'  # noqa: E731
    lines = ['digraph G { rankdir=TB; nodesep=0.4; node [fontname="Helvetica", fontsize=12, shape=box, style=rounded];',
             'S [label="Start", shape=oval]; E [label="End", shape=oval];']
    for a in g["activities"]:
        lines.append(f"{q(a)};")
    for d in g["decisions"]:
        lines.append(f"{q(d)} [shape=diamond, style=solid];")
    sources = {e[0] for e in g["edges"]}
    allnodes = g["activities"] + g["decisions"]
    root = g["start"]
    lines.append(f"S -> {q(root)};")
    for a, b, c in g["edges"]:
        lines.append(f"{q(a)} -> {q(b)}" + (f" [label={q(c)}]" if c else "") + ";")
    for x in allnodes:
        if x not in sources:
            lines.append(f"{q(x)} -> E;")
    lines.append("}")
    return subprocess.run(["dot", "-Tpng", "-Gdpi=110"], input="\n".join(lines).encode(), capture_output=True, check=True).stdout


def write_docx(path: Path, title: str, lines: list[str]) -> None:
    import docx

    d = docx.Document()
    d.add_heading(title, level=1)
    for ln in lines:
        d.add_paragraph(ln)
    d.save(str(path))


def write_pdf(path: Path, title: str, lines: list[str]) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    ss = getSampleStyleSheet()
    story = [Paragraph(title, ss["Heading2"])]
    for ln in lines:
        story += [Paragraph(ln, ss["BodyText"]), Spacer(1, 4)]
    SimpleDocTemplate(str(path), pagesize=A4, title=title).build(story)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    index = []
    for v, spec in enumerate(SPECS):
        gd = gold(spec)
        for fmt in FORMATS[spec["id"]]:
            kind, ext = fmt.split(".")
            name = f"{spec['id']}_{kind}.{ext}"
            path = OUT / name
            if kind == "sop":
                lines = sop_lines(spec, v)
                if ext == "docx":
                    write_docx(path, spec["title"], lines)
                elif ext == "pdf":
                    write_pdf(path, spec["title"], lines)
                else:
                    path.write_text(spec["title"] + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
            elif kind == "prose":
                path.write_text(prose(spec), encoding="utf-8")
            elif kind == "routes":
                path.write_text(routes_csv(spec), encoding="utf-8")
            elif kind == "flow":
                path.write_bytes(flow_png(spec))
            index.append({"file": name, "process": spec["id"], "domain": spec["domain"], "format": fmt})
        (OUT / f"{spec['id']}.gold.json").write_text(json.dumps({**gd, "file": None, "title": spec["title"]}, indent=1))
    (OUT / "index.json").write_text(json.dumps(index, indent=1))
    print(f"wrote {len(index)} documents for {len(SPECS)} processes to {OUT}")


if __name__ == "__main__":
    main()
