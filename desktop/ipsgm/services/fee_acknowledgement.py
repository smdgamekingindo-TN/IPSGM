"""Build printable college acknowledgements from current, non-reversed payments."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen.canvas import Canvas

from ipsgm.app_settings import get_current_meet_year
from ipsgm.services.payment_service import PaymentService
from ipsgm.services.fee_calculation_service import FeeCalculationService


@dataclass(frozen=True)
class FeeLine:
    name: str
    count: int | None
    paid_count: int | None
    due: int
    paid: int

    @property
    def remaining(self):
        return max(0, self.due - self.paid)


@dataclass(frozen=True)
class Acknowledgement:
    college_id: int
    code: str
    college: str
    level: str
    kind: str
    reference: str
    lines: list[FeeLine]


def build_pages(connection, college_id=None, *, level="REGIONAL", kind="Combined",
                include_institution=False):
    level = level.upper()
    if level not in ("REGIONAL", "STATE") or kind not in (
        "Combined", "Students only", "Staff only", "Separate"
    ):
        raise ValueError("Select a competition and receipt type.")
    service = PaymentService(connection)
    student, staff, institution = f"STUDENT_{level}", "FACULTY_EVENT", "INSTITUTION_CONTRIBUTION"
    groups = defaultdict(list)
    for row in service.list_all_payments():
        if row["is_voided"] or college_id is not None and row["college_id"] != college_id:
            continue
        if row["charge_code"] == institution:
            if not include_institution:
                continue
        elif row["level_code"] != level or row["charge_code"] not in (student, staff):
            continue
        groups[row["college_id"]].append(row)

    pages = []
    for key, records in groups.items():
        by_code = defaultdict(list)
        for row in records:
            by_code[row["charge_code"]].append(row)
        categories = {
            "Combined": [student, staff], "Students only": [student], "Staff only": [staff],
        }
        selections = ["Students only", "Staff only"] if kind == "Separate" else [kind]
        selections = [name for name in selections if any(by_code[c] for c in categories[name])]
        if not selections and include_institution and by_code[institution] and kind in ("Combined", "Separate"):
            categories["Institution"] = []
            selections = ["Institution"]

        for index, name in enumerate(selections):
            codes = list(categories[name])
            if include_institution and index == 0:
                codes.append(institution)
            lines = []
            for code in codes:
                payments = by_code[code]
                paid = sum(p["amount_paise"] for p in payments)
                if code == institution:
                    due = service._current_due_paise(key, code, None)
                    lines.append(FeeLine("Institution contribution", None, None, due, paid))
                    continue
                if code == student:
                    role, label = "STUDENT", "Students"
                    ids = FeeCalculationService(connection).eligible_student_ids(key, level)
                else:
                    role, label = "STAFF", "Participating staff"
                    people = connection.execute(
                        """SELECT DISTINCT f.id FROM staff_members f
                           JOIN staff_event_assignments a ON a.staff_id=f.id
                           JOIN competition_levels l ON l.id=a.competition_level_id
                           WHERE f.college_id=? AND f.is_active=1 AND f.approval_status='APPROVED'
                             AND f.staff_category='PARTICIPATING_FACULTY' AND l.code=?""", (key, level))
                    ids = {person[0] for person in people}
                markers = {f"PERSON_PAYMENT|{role}|{person_id}|{level}" for person_id in ids}
                amounts = defaultdict(int)
                for payment in payments:
                    amounts[payment["notes"]] += payment["amount_paise"]
                rate = service._rate(code)
                due = len(markers) * rate
                settled = sum(amounts[m] >= rate for m in markers)
                # Historical college-wide payments may have no participant allocation.
                if paid >= due:
                    settled = len(markers)
                elif set(amounts) - markers:
                    settled = None
                lines.append(FeeLine(label, len(markers), settled, due, paid))
            first = records[0]
            numbers = sorted(p["receipt_number"] for c in codes for p in by_code[c])
            identity = "|".join([str(key), level, name, *codes, *numbers])
            ref = "IPSGM-" + uuid5(NAMESPACE_URL, identity).hex[:12].upper()
            pages.append(Acknowledgement(key, first["college_code"], first["college_name"],
                                         level.title(), name, ref, lines))
    if not pages:
        raise ValueError("No valid payments are available for this selection.")
    return pages


def draw_crest(pdf, x, y, height):
    # The college website's 648 x 144 banner has the crest in its left 158 pixels.
    logo = Path(__file__).resolve().parents[2] / "assets" / "andhra_polytechnic.jpg"
    pdf.saveState()
    crest = pdf.beginPath()
    crest.rect(x, y, height * 156 / 144, height)
    pdf.clipPath(crest, stroke=0)
    pdf.drawImage(str(logo), x, y, height * 648 / 144, height)
    pdf.restoreState()


def write_pages(pages, destination):
    width, height = landscape(A4)
    pdf = Canvas(str(destination), pagesize=(width, height))
    pdf.setTitle("Andhra Polytechnic | Payment Receipt")
    year = get_current_meet_year()
    navy, gold, muted = "#122D4A", "#B28940", "#475D71"
    left, right = 60, width - 60

    def text(x, y, value, size=10, font="Helvetica", color=navy, align="left", limit=None):
        value = str(value)
        if limit:
            size = min(size, size * limit / max(1, pdf.stringWidth(value, font, size)))
        pdf.setFillColor(color)
        pdf.setFont(font, size)
        draw = {"left": pdf.drawString, "center": pdf.drawCentredString, "right": pdf.drawRightString}
        draw[align](x, y, value)

    def band(y, h, color):
        pdf.setFillColor(color)
        pdf.rect(left, y, right-left, h, fill=1, stroke=0)

    for page in pages:
        for inset, color, weight in [(20, navy, 2), (26, gold, 0.9)]:
            pdf.setStrokeColor(color)
            pdf.setLineWidth(weight)
            pdf.rect(inset, inset, width-2*inset, height-2*inset)
        pdf.saveState()
        pdf.translate(width/2, height/2)
        pdf.rotate(25)
        text(0, -23, f"IPSGM {year}–{(year+1)%100:02d}", 74, "Helvetica-Bold", "#EAF0F5", "center")
        pdf.restoreState()
        draw_crest(pdf, left, 489, 60)
        text(width/2, 526, "ANDHRA POLYTECHNIC", 23, "Helvetica-Bold", align="center")
        text(width/2, 503, f"IPSGM {year}-{year+1}", 13, color=muted, align="center")
        text(right, 516, f"{page.level}   /   {date.today():%d %B %Y}", 11, color=muted, align="right")
        band(483, 1, gold)
        text(width/2, 443, "Payment Receipt", 21, "Times-Bold", align="center")
        text(width/2, 416, (f"{page.code}  ·  " if page.code else "") + page.college, 14, "Helvetica-Bold",
             align="center", limit=right-left)
        people = [line for line in page.lines if line.count is not None]
        institution = next((line for line in page.lines if line.count is None), None)
        due = sum(line.due for line in page.lines)
        paid = sum(line.paid for line in page.lines)
        balance = sum(line.remaining for line in page.lines)
        unknown = any(line.paid_count is None for line in people)
        count = sum(line.count for line in people)
        settled = sum(line.paid_count or 0 for line in people)
        subject = {"Students only": "students", "Staff only": "staff",
                   "Combined": "participants"}.get(page.kind)
        purpose = {"Students only": "student registration fees", "Staff only": "staff participation fees",
                   "Combined": "student and staff participation fees",
                   "Institution": "the institution contribution"}[page.kind]
        if page.kind == "Students only" and not unknown and settled:
            noun = "student" if settled == 1 else "students"
            purpose = f"the registration fee for {settled} {noun}"
        if institution and people:
            purpose += " and the institution contribution"

        if subject:
            counts = [(f"Total {subject}", count), (f"Paid {subject}", settled),
                      (f"Remaining {subject}", count-settled)]
            for x, (label, value) in zip((185, width/2, width-185), counts):
                text(x, 365, "—" if unknown and label != counts[0][0] else value,
                     29, "Times-Bold", align="center")
                text(x, 343, label, 12, color=muted, align="center")
        notes = []
        if unknown:
            notes.append("Payment records do not identify which participants have paid.")
        elif len(people) > 1:
            notes.append("     ·     ".join(
                f"{item.name} paid in full: {item.paid_count} of {item.count}" for item in people
            ))
        if institution:
            notes.append(f"Institution contribution received: INR {institution.paid/100:,.2f}")
        for index, note in enumerate(notes):
            text(width/2, 319-index*15, note, 10, color=muted, align="center")
        text(width/2, 274, f"Amount paid   INR {paid/100:,.2f}", 19, "Helvetica-Bold", align="center")
        text(width/2, 250, f"Total fee   INR {due/100:,.2f}      ·      Remaining balance   INR {balance/100:,.2f}",
             13, color=muted, align="center")
        text(width/2, 226, "PARTIALLY PAID" if balance else "PAYMENT COMPLETED", 11,
             "Helvetica-Bold", "#AA510E" if balance else "#116641", "center")
        amount = f"{paid/100:,.2f}" if paid % 100 else f"{paid//100:,}"
        text(width/2, 188, f"Received an amount of {amount} rupees from the Principal of {page.college}",
             14, "Times-Roman", align="center", limit=right-left)
        text(width/2, 168, f"towards {purpose} for IPSGM {year}.",
             14, "Times-Roman", align="center", limit=right-left)
        if balance and people and not unknown and settled < count:
            remaining = count - settled
            noun = {"students": "student", "staff": "staff member", "participants": "participant"}[subject]
            group = noun if count == 1 else noun + "s"
            outstanding = noun if remaining == 1 else noun + "s"
            fees_due = sum(line.remaining for line in people)
            message = (f"Fees for {settled} of {count} {group} have been paid in full. "
                       f"INR {fees_due/100:,.2f} remains due for {remaining} {outstanding}.")
            text(width/2, 146, message, 13, "Times-Bold", align="center", limit=right-left)
        pdf.line(left+26, 81, left+176, 81)
        text(left+101, 62, "Official seal", 10, color=muted, align="center")
        pdf.line(right-202, 88, right, 88)
        text(right-101, 71, "Principal's signature", 11, "Helvetica-Bold", align="center")
        text(right-101, 55, "Andhra Polytechnic, Kakinada", 10, color=muted, align="center")
        pdf.showPage()
    pdf.save()
