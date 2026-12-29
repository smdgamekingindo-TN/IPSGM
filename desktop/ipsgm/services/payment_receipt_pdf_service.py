from __future__ import annotations

from pathlib import Path
from datetime import date
import re
from tempfile import mkdtemp
from textwrap import wrap

from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from ipsgm.services.payment_service import PaymentService
from ipsgm.services.fee_acknowledgement import build_pages, draw_crest, write_pages
from ipsgm.app_settings import get_current_meet_year


class PaymentReceiptPDFService:
    """College acknowledgements and individual transaction slips."""

    @classmethod
    def export(cls, connection, payments: list[dict], destination: str | Path) -> int:
        if not payments:
            raise ValueError("No payments selected.")
        service = PaymentService(connection)
        records = [service.get_receipt(row["receipt_number"]) for row in payments]
        if any(not row or row["is_voided"] for row in records):
            raise ValueError("Payment unavailable or reversed. Refresh the receipts.")
        cls._write_slips(connection, records, destination)
        return len(records)

    @staticmethod
    def export_colleges(connection, destination, college_id=None, **options):
        pages = build_pages(connection, college_id, **options)
        write_pages(pages, destination)
        return len(pages)

    @staticmethod
    def export_separate(connection, directory, college_id=None, **options):
        pages = build_pages(connection, college_id, **options)
        folder = Path(mkdtemp(prefix=f"IPSGM-receipts-{date.today()}-", dir=directory))
        for page in pages:
            code = re.sub(r"[^A-Za-z0-9_-]", "_", page.code)[:60]
            name = f"IPSGM-{code}-{page.college_id}-{page.level}-{page.kind.replace(' ', '-')}.pdf"
            write_pages([page], folder / name)
        return folder

    @staticmethod
    def _write_slips(connection, records, destination):
        service = PaymentService(connection)
        pdf = Canvas(str(destination))
        pdf.setTitle("Andhra Polytechnic | Fee Receipt")
        year = get_current_meet_year()
        width, margin = 80 * mm, 5 * mm

        for row in records:
            college = wrap(f'{row["college_code"]} - {row["college_name"]}', 32)
            paid = row["amount_paise"]
            remaining = service.receipt_balance_paise([row])
            height = 337 + 13 * len(college)
            pdf.setPageSize((width, height))
            y = height - 73

            def center(text, size=10, font="Courier-Bold"):
                pdf.setFont(font, size)
                pdf.drawCentredString(width / 2, y, text)

            def pair(label, value, size=9, bold=False):
                font = "Courier-Bold" if bold else "Courier"
                size = min(size, (width - 2 * margin) / (0.6 * (len(label) + len(value) + 1)))
                pdf.setFont(font, size)
                pdf.drawString(margin, y, label)
                pdf.drawRightString(width - margin, y, value)

            def divider():
                pdf.setDash(3, 2)
                pdf.setLineWidth(0.65)
                pdf.line(margin, y, width - margin, y)

            draw_crest(pdf, width / 2 - 24, height - 56, 44)
            center("ANDHRA POLYTECHNIC", 14, "Helvetica-Bold")
            y -= 14
            center(f"Inter Polytechnic Sports and Games Meet {year}", 9, "Helvetica")
            y -= 15
            center("F E E   R E C E I P T", 9)
            y -= 12
            divider()
            y -= 16
            for name in college:
                center(name)
                y -= 13
            y -= 4
            pair("Receipt no.", row["receipt_number"])
            y -= 13
            pair("Paid on", row["paid_on"])
            y -= 10
            divider()
            y -= 15
            pair("FEE", "PAID (INR)", bold=True)
            y -= 15
            pair((row["level_code"] or "Institution").title(), f"{paid/100:,.2f}")
            y -= 10
            divider()
            y -= 21
            pair("TOTAL PAID", f"{paid/100:,.2f}", 13, True)
            y -= 18
            pair("COLLEGE BALANCE", f"{remaining/100:,.2f}", 10, True)
            y -= 12
            divider()
            y -= 21
            center("PAYMENT COMPLETE" if not remaining else "PARTIAL PAYMENT", 11)
            y -= 17
            center("Thank you!", 9, "Courier")
            pdf.showPage()
        pdf.save()
