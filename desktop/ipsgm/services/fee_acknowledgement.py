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
    pdf.setTitle("Andhra Polytechnic | Fee Payment Acknowledgement")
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
        draw_crest(pdf, left, 489, 60)
        text(137, 526, "ANDHRA POLYTECHNIC", 23, "Helvetica-Bold")
        text(137, 504, f"Inter Polytechnic Sports and Games Meet {year}", 13, color=muted)
        text(right, 526, page.reference, 11, "Helvetica-Bold", align="right")
        text(right, 505, f"{page.level}   /   {date.today():%d %B %Y}", 11, color=muted, align="right")
        band(483, 1, gold)
        text(width/2, 443, "Fee Payment Acknowledgement", 21, "Times-Bold", align="center")
        text(width/2, 416, f"{page.code}  ·  {page.college}", 14, "Helvetica-Bold",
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
        if institution and people:
            purpose += " and the institution contribution"

        text(width/2, 375, f"We acknowledge receipt of INR {paid/100:,.2f} from the above college",
             16, "Times-Roman", align="center")
        text(width/2, 353, f"towards {purpose} for the {page.level} Meet.",
             16, "Times-Roman", align="center", limit=right-left)
        if subject:
            counts = [(f"Total {subject}", count), (f"Paid {subject}", settled),
                      (f"Remaining {subject}", count-settled)]
            for x, (label, value) in zip((185, width/2, width-185), counts):
                text(x, 295, "—" if unknown and label != counts[0][0] else value,
                     29, "Times-Bold", align="center")
                text(x, 274, label, 12, color=muted, align="center")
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
            text(width/2, 250-index*15, note, 10, color=muted, align="center")
        text(width/2, 198, f"Amount paid   INR {paid/100:,.2f}", 19, "Helvetica-Bold", align="center")
        text(width/2, 171, f"Total fee   INR {due/100:,.2f}      ·      Remaining balance   INR {balance/100:,.2f}",
             13, color=muted, align="center")
        text(width/2, 139, "PARTIALLY PAID" if balance else "PAYMENT COMPLETED", 11,
             "Helvetica-Bold", "#AA510E" if balance else "#116641", "center")
        for x, label in [(166, "Authorized signature"), (width-166, "Official seal")]:
            pdf.line(x-84, 80, x+84, 80)
            text(x, 62, label, 10, color=muted, align="center")
        pdf.showPage()
    pdf.save()
