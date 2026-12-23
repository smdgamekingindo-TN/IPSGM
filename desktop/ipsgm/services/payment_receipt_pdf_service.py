from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak


class PaymentReceiptPDFService:
    """Create printable, auditable IPSGM receipt PDFs from persisted records."""

    @staticmethod
    def _participant_summary(connection, college_id: int, level: str) -> dict:
        approved_student_ids = {int(row[0]) for row in connection.execute(
            "SELECT id FROM students WHERE college_id=? AND is_active=1 AND approval_status='APPROVED'",
            (college_id,),
        ).fetchall()}
        students = len(approved_student_ids)
        level_row = connection.execute(
            "SELECT id FROM competition_levels WHERE code=?", (level,),
        ).fetchone()
        approved_staff_ids = set()
        if level_row:
            approved_staff_ids = {int(row[0]) for row in connection.execute(
                """SELECT DISTINCT s.id FROM staff_members s
                   JOIN staff_event_assignments a ON a.staff_id=s.id
                   WHERE s.college_id=? AND s.is_active=1 AND s.approval_status='APPROVED'
                     AND s.staff_category='PARTICIPATING_FACULTY' AND a.competition_level_id=?""",
                (college_id, int(level_row['id'])),
            ).fetchall()}
        staff = len(approved_staff_ids)
        markers = connection.execute(
            """SELECT notes, SUM(amount_paise) AS paid FROM payment_records
               WHERE college_id=? AND level_code=? AND notes LIKE 'PERSON_PAYMENT|%'
                 AND COALESCE(is_voided,0)=0 GROUP BY notes""",
            (college_id, level),
        ).fetchall()
        paid_by_marker = {row['notes']: int(row['paid'] or 0) for row in markers}
        student_rate = int(connection.execute(
            "SELECT amount_paise FROM fee_rules WHERE charge_code=?", (f'STUDENT_{level}',),
        ).fetchone()[0])
        faculty_rate = int(connection.execute(
            "SELECT amount_paise FROM fee_rules WHERE charge_code='FACULTY_EVENT'",
        ).fetchone()[0])
        paid_students = sum(
            1 for marker, amount in paid_by_marker.items()
            if len(marker.split('|')) == 4
            and marker.split('|')[1] == 'STUDENT'
            and marker.split('|')[2].isdigit()
            and int(marker.split('|')[2]) in approved_student_ids
            and marker.split('|')[3] == level
            and amount >= student_rate
        )
        paid_staff = sum(
            1 for marker, amount in paid_by_marker.items()
            if len(marker.split('|')) == 4
            and marker.split('|')[1] == 'STAFF'
            and marker.split('|')[2].isdigit()
            and int(marker.split('|')[2]) in approved_staff_ids
            and marker.split('|')[3] == level
            and amount >= faculty_rate
        )
        paid_count = min(students, paid_students) + min(staff, paid_staff)
        total = students + staff
        return {'students': students, 'staff': staff, 'paid': paid_count,
                'unpaid': max(total - paid_count, 0)}

    @classmethod
    def export(cls, connection, payments: list[dict], destination: str | Path) -> int:
        if not payments:
            raise ValueError('There are no receipt records to export.')
        destination = Path(destination)
        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(name='IPSGMTitle', parent=styles['Title'], fontName='Helvetica-Bold',
                                  fontSize=19, leading=23, textColor=colors.HexColor('#17243A'), alignment=TA_CENTER))
        styles.add(ParagraphStyle(name='IPSGMSub', parent=styles['Normal'], fontSize=8, leading=11,
                                  textColor=colors.HexColor('#64748B'), alignment=TA_CENTER))
        styles.add(ParagraphStyle(name='IPSGMRight', parent=styles['Normal'], alignment=TA_RIGHT))
        doc = SimpleDocTemplate(str(destination), pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
                                topMargin=16*mm, bottomMargin=16*mm)
        story = []
        for index, payment in enumerate(payments):
            level = str(payment.get('level_code') or 'REGIONAL').upper()
            summary = cls._participant_summary(connection, int(payment['college_id']), level)
            from ipsgm.services.payment_service import PaymentService
            fee_summary = PaymentService(connection).college_summary(
                college_id=int(payment['college_id']), competition_level=level,
            )
            voided = bool(payment.get('is_voided'))
            story.extend([
                Paragraph('IPSGM', styles['IPSGMTitle']),
                Paragraph('INTER POLYTECHNIC SPORTS &amp; GAMES MEET', styles['IPSGMSub']),
                Paragraph('OFFICIAL PAYMENT RECEIPT', styles['Heading2']),
                Spacer(1, 5*mm),
            ])
            status = 'VOID / REVERSED' if voided else 'VALID PAYMENT'
            details = [
                ['Receipt number', payment['receipt_number'], 'Status', status],
                ['College name', payment['college_name'], 'College code', payment['college_code']],
                ['Payment date', payment['paid_on'], 'Competition', level.title()],
                ['Payment method', str(payment['payment_method']).replace('_', ' ').title(), 'Reference', payment.get('reference_number') or '—'],
                ['Fee category', payment.get('charge_description') or payment.get('charge_code'), 'Receipt amount', f"₹{int(payment['amount_paise'])/100:,.2f}"],
            ]
            table = Table(details, colWidths=[32*mm, 62*mm, 28*mm, 50*mm])
            table.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#F1F5F9')),
                ('TEXTCOLOR',(0,0),(0,-1),colors.HexColor('#475569')),
                ('TEXTCOLOR',(2,0),(2,-1),colors.HexColor('#475569')),
                ('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'), ('FONTNAME',(2,0),(2,-1),'Helvetica-Bold'),
                ('FONTNAME',(1,0),(1,-1),'Helvetica'), ('FONTNAME',(3,0),(3,-1),'Helvetica'),
                ('FONTSIZE',(0,0),(-1,-1),8), ('GRID',(0,0),(-1,-1),0.4,colors.HexColor('#CBD5E1')),
                ('VALIGN',(0,0),(-1,-1),'MIDDLE'), ('TOPPADDING',(0,0),(-1,-1),8), ('BOTTOMPADDING',(0,0),(-1,-1),8),
            ]))
            story.extend([table, Spacer(1, 7*mm), Paragraph('Participation &amp; collection summary', styles['Heading3'])])
            totals = [
                ['Approved students', 'Approved staff', 'Paid participants', 'Unpaid participants'],
                [str(summary['students']), str(summary['staff']), str(summary['paid']), str(summary['unpaid'])],
            ]
            totals_table = Table(totals, colWidths=[43*mm]*4)
            totals_table.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#17243A')), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTNAME',(0,1),(-1,1),'Helvetica-Bold'),
                ('FONTSIZE',(0,0),(-1,-1),8), ('ALIGN',(0,0),(-1,-1),'CENTER'),
                ('GRID',(0,0),(-1,-1),0.5,colors.HexColor('#CBD5E1')),
                ('TOPPADDING',(0,0),(-1,-1),9), ('BOTTOMPADDING',(0,0),(-1,-1),9),
            ]))
            money_rows = [
                ['Total due', 'Collected', 'Remaining balance'],
                [f"₹{fee_summary['total_due']:,.2f}", f"₹{fee_summary['total_paid']:,.2f}", f"₹{fee_summary['total_balance']:,.2f}"],
            ]
            money_table = Table(money_rows, colWidths=[57*mm]*3)
            money_table.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#E2E8F0')),
                ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTNAME',(0,1),(-1,1),'Helvetica-Bold'),
                ('FONTSIZE',(0,0),(-1,-1),9), ('ALIGN',(0,0),(-1,-1),'CENTER'),
                ('GRID',(0,0),(-1,-1),0.5,colors.HexColor('#CBD5E1')),
                ('TOPPADDING',(0,0),(-1,-1),9), ('BOTTOMPADDING',(0,0),(-1,-1),9),
            ]))
            story.extend([totals_table, Spacer(1, 5*mm), money_table, Spacer(1, 8*mm)])
            story.append(Paragraph(f"Notes: {payment.get('notes') or '—'}", styles['Normal']))
            if voided:
                story.append(Paragraph(f"This receipt was voided on {payment.get('voided_at') or '—'}. Reason: {payment.get('void_reason') or 'Not specified'}", styles['Normal']))
            story.extend([Spacer(1, 18*mm), Paragraph('Authorized signature: __________________________', styles['IPSGMRight']),
                          Spacer(1, 5*mm), Paragraph('Generated by IPSGM Desktop Management System · Verify the receipt number in the application.', styles['IPSGMSub'])])
            if index < len(payments) - 1:
                story.append(PageBreak())
        doc.build(story)
        return len(payments)
