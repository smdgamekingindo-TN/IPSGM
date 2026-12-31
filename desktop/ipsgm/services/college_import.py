from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService


def _value(record, *names):
    # Accept both human-readable headers and canonical snake_case mapping keys.
    for name in names:
        key = name.casefold()
        for candidate in (key, key.replace(" ", "_"), key.replace("_", " ")):
            if candidate in record and record[candidate] not in (None, ""):
                return record[candidate]
    return None


def import_colleges(records):
    service = CollegeService()
    imported = skipped = 0
    for row_number, row in enumerate(records, start=2):
        code = _value(row, "college code", "code")
        name = _value(row, "college name", "name", "institution")
        if not code or not name:
            raise ValueError(f"Row {row_number}: College Code and College Name are required.")
        existing = service.list_colleges(str(code).strip())
        if any(str(item["college_code"]).casefold() == str(code).strip().casefold() for item in existing):
            skipped += 1
            continue
        service.create_college({
            "college_code": str(code).strip(),
            "name": str(name).strip(),
            "district": _value(row, "district"),
            "student_strength": _value(row, "student strength", "total student strength"),
            "contact_person": _value(
                row, "contact person", "coordinator", "coordinator name",
                "principal", "in-charge",
            ),
        })
        imported += 1
    return {"imported": imported, "skipped": skipped}


def college_reference(code=None, name=None, connection=None, create_if_missing=False, district=None):
    code = str(code or "").strip()
    name = " ".join(str(name or "").split())
    if connection is None:
        with get_connection() as owned_connection:
            return college_reference(
                code, name, owned_connection, create_if_missing=create_if_missing, district=district)
    if code:
        row = connection.execute(
            "SELECT id, college_code, name FROM colleges WHERE upper(trim(college_code))=upper(?) AND is_active=1",
            (code,),
        ).fetchone()
        if row is not None:
            if name and " ".join(str(row["name"]).split()).casefold() != name.casefold():
                raise ValueError(
                    f"College Code '{code}' belongs to '{row['name']}', not Excel College Name '{name}'.")
            if district and not connection.execute("SELECT district FROM colleges WHERE id=?", (row["id"],)).fetchone()["district"]:
                connection.execute("UPDATE colleges SET district=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (str(district).strip(), row["id"]))
            return row
    if name:
        matches = connection.execute(
            "SELECT id, college_code, name FROM colleges WHERE lower(trim(name))=lower(?) AND is_active=1",
            (name,),
        ).fetchall()
        if len(matches) > 1:
            raise ValueError(f"College Name '{name}' matches multiple active colleges. Add College Code.")
        if matches:
            if code and str(matches[0]["college_code"]).casefold() != code.casefold():
                raise ValueError(
                    f"College Name '{name}' already belongs to college code "
                    f"'{matches[0]['college_code']}', not '{code}'.")
            if district and not connection.execute("SELECT district FROM colleges WHERE id=?", (matches[0]["id"],)).fetchone()["district"]:
                connection.execute("UPDATE colleges SET district=?, updated_at=CURRENT_TIMESTAMP WHERE id=?", (str(district).strip(), matches[0]["id"]))
            return matches[0]
    if create_if_missing and code and name:
        from ipsgm.repositories.college_repository import CollegeRepository
        college_id = CollegeRepository(connection).create({
            "college_code": code.upper(),
            "name": name,
            "district": str(district).strip() if district else None,
            "address": None,
            "contact_person": None,
            "contact_phone": None,
            "contact_email": None,
            "student_strength": None,
        })
        return connection.execute(
            "SELECT id, college_code, name FROM colleges WHERE id=?", (college_id,)
        ).fetchone()
    return None
