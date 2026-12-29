from __future__ import annotations

import sqlite3
import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from ipsgm.services.fee_calculation_service import FeeCalculationService


class PaymentService:
    """Records actual college fee collections separately from calculated dues."""

    CHARGE_LABELS = {
        "STUDENT_REGIONAL": "Student participation fee - Regional",
        "STUDENT_STATE": "Student participation fee - State",
        "FACULTY_EVENT": "Participating faculty fee (one-time per person)",
        "INSTITUTION_CONTRIBUTION": "Institution contribution",
    }
    METHODS = ("CASH", "BANK_TRANSFER", "UPI", "CHEQUE", "OTHER")

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    @staticmethod
    def _amount_to_paise(amount) -> int:
        try:
            value = Decimal(str(amount))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("Payment amount must be a valid number.") from exc
        if not value.is_finite() or value <= 0:
            raise ValueError("Payment amount must be greater than zero.")
        paise = value * 100
        if paise != paise.to_integral_value():
            raise ValueError("Payment amount cannot have fractions of a paisa.")
        return int(paise)

    def record_payment(
        self, *, college_id: int, charge_code: str, amount,
        paid_on: str | None = None, payment_method: str = "CASH",
        level_code: str | None = None, reference_number: str | None = None,
        notes: str | None = None,
    ) -> dict:
        if charge_code not in self.CHARGE_LABELS:
            raise ValueError("Select a supported college fee charge.")
        charge_level = None if charge_code == "INSTITUTION_CONTRIBUTION" else str(level_code or "").strip().upper()
        if charge_code == "INSTITUTION_CONTRIBUTION":
            if level_code not in (None, ""):
                raise ValueError("Institution contribution is a one-time, level-independent charge.")
        elif charge_level not in ("REGIONAL", "STATE"):
            raise ValueError("Select Regional or State for this payment.")
        method = str(payment_method or "").strip().upper()
        if method not in self.METHODS:
            raise ValueError("Select a valid payment method.")
        try:
            payment_date = date.fromisoformat(paid_on).isoformat() if paid_on else date.today().isoformat()
        except (TypeError, ValueError) as exc:
            raise ValueError("Payment date must use YYYY-MM-DD.") from exc
        amount_paise = self._amount_to_paise(amount)

        college = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (college_id,)
        ).fetchone()
        if college is None:
            raise ValueError("Active college not found.")

        with self.connection:
            # Serialize balance validation and insertion to avoid concurrent over-collection.
            self.connection.execute("UPDATE colleges SET updated_at=updated_at WHERE id=?", (college_id,))
            if charge_code.startswith("STUDENT_") and (notes or "").startswith("PERSON_PAYMENT|STUDENT|"):
                parts = notes.split("|")
                eligible = FeeCalculationService(self.connection).eligible_student_ids(college_id, charge_level)
                if (len(parts) != 4 or not parts[2].isdigit() or int(parts[2]) not in eligible
                        or parts[3] != charge_level or charge_code != f"STUDENT_{charge_level}"):
                    raise ValueError("Check approval and assign or match an active event for this student.")
                already_paid = self.connection.execute(
                    """SELECT COALESCE(SUM(amount_paise),0) FROM payment_records
                       WHERE college_id=? AND charge_code=? AND notes=? AND COALESCE(is_voided,0)=0""",
                    (college_id, charge_code, notes),
                ).fetchone()[0]
                if amount_paise + already_paid > self._rate(charge_code):
                    raise ValueError("Payment exceeds this student's balance. Refresh the calculator.")
            due = self._current_due_paise(college_id, charge_code, charge_level)
            paid = self._paid_paise(college_id, charge_code, charge_level)
            outstanding = due - paid
            if amount_paise > outstanding:
                raise ValueError(
                    f"Payment exceeds the current outstanding balance of ₹{max(outstanding, 0) / 100:,.2f}."
                )
            receipt = "IPSGM-" + uuid.uuid4().hex[:12].upper()
            cursor = self.connection.execute(
                """INSERT INTO payment_records
                   (receipt_number,college_id,charge_code,level_code,amount_paise,
                    paid_on,payment_method,reference_number,notes)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    receipt, college_id, charge_code, charge_level, amount_paise,
                    payment_date, method, (reference_number or "").strip() or None,
                    (notes or "").strip() or None,
                ),
            )
            payment_id = int(cursor.lastrowid)
        return {
            "id": payment_id, "receipt_number": receipt,
            "amount": amount_paise / 100, "paid_on": payment_date,
        }

    def college_summary(self, *, college_id: int, competition_level: str) -> dict:
        fees = FeeCalculationService(self.connection).calculate_college(
            college_id=college_id, competition_level=competition_level,
        )
        level = competition_level.strip().upper()
        dues = {
            f"STUDENT_{level}": int(round(fees["participant_count"] * self._rate(f"STUDENT_{level}"))),
            "FACULTY_EVENT": int(round(fees["faculty_count"] * self._rate("FACULTY_EVENT"))),
        }
        institution = fees["institution_contribution"]
        if institution is not None:
            dues["INSTITUTION_CONTRIBUTION"] = int(round(institution * 100))
        payments = self.list_payments(college_id=college_id, competition_level=level)
        paid_by_charge = {}
        for row in payments:
            if not row.get("is_voided"):
                paid_by_charge[row["charge_code"]] = paid_by_charge.get(row["charge_code"], 0) + row["amount_paise"]
        lines = []
        for code, due_paise in dues.items():
            paid_paise = paid_by_charge.get(code, 0)
            lines.append({
                "charge_code": code, "description": self.CHARGE_LABELS[code],
                "due": due_paise / 100, "paid": paid_paise / 100,
                "balance": (due_paise - paid_paise) / 100,
            })
        return {
            "college_name": fees["college_name"], "competition_level": level.title(),
            "complete": fees["complete"], "lines": lines,
            "total_due": sum(dues.values()) / 100,
            "total_paid": sum(paid_by_charge.get(code, 0) for code in dues) / 100,
            "total_balance": (
                sum(dues.values()) - sum(paid_by_charge.get(code, 0) for code in dues)
            ) / 100,
            "payments": payments,
        }

    def list_payments(self, *, college_id: int, competition_level: str | None = None) -> list[dict]:
        params = [college_id]
        level_filter = ""
        if competition_level:
            level = competition_level.strip().upper()
            if level not in ("REGIONAL", "STATE"):
                raise ValueError("Competition level must be Regional or State.")
            level_filter = " AND (p.level_code=? OR p.level_code IS NULL)"
            params.append(level)
        rows = self.connection.execute(
            f"""SELECT p.*, c.college_code, c.name AS college_name,
                       fr.description AS charge_description
                FROM payment_records p
                JOIN colleges c ON c.id=p.college_id
                JOIN fee_rules fr ON fr.charge_code=p.charge_code
                WHERE p.college_id=?{level_filter}
                ORDER BY p.paid_on DESC, p.id DESC""",
            params,
        ).fetchall()
        return [dict(row) for row in rows]


    _RECEIPT_SQL = """SELECT p.*, c.college_code, c.name AS college_name,
                      fr.description AS charge_description,
                      COALESCE(s.pin_number || ' · ' || s.participant_name,
                               COALESCE(f.staff_code,'STAFF-'||f.id) || ' · ' || f.full_name) AS participant
               FROM payment_records p
               JOIN colleges c ON c.id=p.college_id
               JOIN fee_rules fr ON fr.charge_code=p.charge_code
               LEFT JOIN students s ON s.college_id=p.college_id
                 AND s.id=CAST(substr(p.notes,length('PERSON_PAYMENT|STUDENT|')+1) AS INTEGER)
                 AND p.notes='PERSON_PAYMENT|STUDENT|'||s.id||'|'||p.level_code
               LEFT JOIN staff_members f ON f.college_id=p.college_id
                 AND f.id=CAST(substr(p.notes,length('PERSON_PAYMENT|STAFF|')+1) AS INTEGER)
                 AND p.notes='PERSON_PAYMENT|STAFF|'||f.id||'|'||p.level_code
               """

    def get_receipt(self, receipt_number: str) -> dict | None:
        """Return a receipt record joined to its college, or None if unknown."""
        receipt = str(receipt_number or "").strip().upper()
        if not receipt:
            return None
        row = self.connection.execute(
            self._RECEIPT_SQL + "WHERE upper(p.receipt_number)=?",
            (receipt,),
        ).fetchone()
        return dict(row) if row else None

    def list_all_payments(self) -> list[dict]:
        """Return receipt records for all colleges, including voided audit history."""
        rows = self.connection.execute(
            self._RECEIPT_SQL + "ORDER BY c.college_code, p.paid_on, p.id"
        ).fetchall()
        return [dict(row) for row in rows]

    def mark_person_unpaid(self, college_id: int, marker: str) -> int:
        """Void a person's active payment rows without deleting receipt history."""
        if not str(marker or "").startswith("PERSON_PAYMENT|"):
            raise ValueError("A valid individual payment marker is required.")
        with self.connection:
            cursor = self.connection.execute(
                """UPDATE payment_records
                   SET is_voided=1, voided_at=CURRENT_TIMESTAMP,
                       void_reason='Individual payment status reset to unpaid'
                   WHERE college_id=? AND notes=? AND COALESCE(is_voided,0)=0""",
                (int(college_id), str(marker)),
            )
        return int(cursor.rowcount)

    def receipt_balance_paise(self, payments: list[dict]) -> int:
        """Match the calculator's approved student roster for the levels on the receipt."""
        college_id = payments[0]["college_id"]
        levels = {row["level_code"] for row in payments}
        remaining = 0
        for level in levels - {None}:
            code = f"STUDENT_{level}"
            due = self._current_due_paise(college_id, code, level)
            remaining += max(0, due - self._paid_paise(college_id, code, level))
            faculty = self._current_due_paise(college_id, "FACULTY_EVENT", level)
            remaining += max(0, faculty - self._paid_paise(college_id, "FACULTY_EVENT", level))
        if None in levels:
            code = "INSTITUTION_CONTRIBUTION"
            due = self._current_due_paise(college_id, code, None)
            remaining += max(0, due - self._paid_paise(college_id, code, None))
        return remaining

    def _current_due_paise(self, college_id: int, charge_code: str, level_code: str | None) -> int:
        if charge_code == "INSTITUTION_CONTRIBUTION":
            row = self.connection.execute(
                "SELECT student_strength FROM colleges WHERE id=?", (college_id,)
            ).fetchone()
            if row["student_strength"] is None:
                raise ValueError("Enter the college's total student strength before recording this contribution.")
            rate, minimum = self._rule(charge_code)
            return max(int(row["student_strength"]) * rate, minimum)
        fees = FeeCalculationService(self.connection).calculate_college(
            college_id=college_id, competition_level=level_code,
        )
        if charge_code.startswith("STUDENT_"):
            return int(round(fees["participant_count"] * self._rate(charge_code)))
        return int(round(fees["faculty_count"] * self._rate(charge_code)))

    def _paid_paise(self, college_id: int, charge_code: str, level_code: str | None) -> int:
        row = self.connection.execute(
            """SELECT COALESCE(SUM(amount_paise),0) AS total
               FROM payment_records
               WHERE college_id=? AND charge_code=? AND level_code IS ? AND COALESCE(is_voided,0)=0""",
            (college_id, charge_code, level_code),
        ).fetchone()
        return int(row["total"])

    def _rate(self, charge_code: str) -> int:
        return self._rule(charge_code)[0]

    def _rule(self, charge_code: str) -> tuple[int, int]:
        row = self.connection.execute(
            "SELECT amount_paise,minimum_amount_paise FROM fee_rules WHERE charge_code=?",
            (charge_code,),
        ).fetchone()
        if row is None:
            raise RuntimeError(f"Required fee rule is missing: {charge_code}.")
        return int(row["amount_paise"]), int(row["minimum_amount_paise"])
