"""
Module 9 — Excel Auto-Fill
============================
Builds the flat {{token}} -> value vocabulary that templates can use.
Reuses the exact same aggregation queries as Module 8's report generator
(app/utils/report_data.py) so both features report identical numbers —
there's only one source of truth for "how many faculty" etc.

A token like {{nirf.faculty_total}} in an uploaded template cell gets
replaced with the corresponding value. Only scalar leaves are exposed as
tokens; list-of-dict sections (e.g. faculty_by_department) aren't
individually addressable — those are better suited to Module 8's report
tables directly.
"""
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils import report_data


def _flatten(prefix: str, value, out: dict[str, object]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}.{k}", v, out)
    elif isinstance(value, list):
        # Lists (e.g. faculty_by_department) aren't flattened into individual
        # tokens — expose only a count, which is still useful in a template.
        out[f"{prefix}_count"] = len(value)
    else:
        out[prefix] = value


async def build_token_registry(db: AsyncSession, academic_year: str | None) -> dict[str, object]:
    """Returns a flat dict of every available {{token}} -> current value."""
    nirf = await report_data.get_nirf_data(db, academic_year)
    naac = await report_data.get_naac_data(db, academic_year)
    aishe = await report_data.get_aishe_data(db, academic_year)

    tokens: dict[str, object] = {}
    _flatten("nirf", nirf, tokens)
    _flatten("naac", naac, tokens)
    _flatten("aishe", aishe, tokens)
    tokens["academic_year"] = academic_year or "All years"
    return tokens


async def build_table_registry(db: AsyncSession, academic_year: str | None) -> dict[str, list[dict]]:
    """Returns {{table:name}} data — row lists for roster-style sheets, kept
    separate from the flat {{token}} dict since these fill a growing block
    of rows, not one cell. See app/utils/excel_autofill.py's expand_tables().
    """
    return await report_data.get_nirf_rosters(db, academic_year)


def describe_tokens(tokens: dict[str, object]) -> list[dict]:
    """Turns the flat token dict into a reference list for the frontend (name + sample value)."""
    return [
        {"token": f"{{{{{name}}}}}", "sample_value": value, "group": name.split(".")[0]}
        for name, value in sorted(tokens.items())
    ]


# The field list per {{table:name}} — kept explicit (rather than inferred
# from whatever records happen to exist) so the token reference stays
# complete even in a fresh/empty database with zero faculty or placements
# on file yet. Keep this in sync with report_data.get_nirf_rosters()'s
# per-record dict keys whenever a table's fields change.
TABLE_FIELDS: dict[str, list[str]] = {
    "faculty_list": [
        "employee_id", "institute", "department", "full_name", "designation",
        "gender", "qualification", "date_of_joining", "employment_type",
    ],
    "placement_by_company": [
        "company_name", "academic_year", "students_placed",
        "maximum_salary_inr", "minimum_salary_inr", "median_salary_inr",
    ],
}


def describe_table_tokens(tables: dict[str, list[dict]]) -> list[dict]:
    """Reference list for {{table:name.field}} row-expansion tokens — one
    entry per known field of each table, with a live sample value pulled
    from the first row when the table has data on file.
    """
    entries: list[dict] = []
    for table_name, fields in sorted(TABLE_FIELDS.items()):
        records = tables.get(table_name) or []
        sample_row = records[0] if records else {}
        for field in fields:
            entries.append({
                "token": f"{{{{table:{table_name}.{field}}}}}",
                "sample_value": sample_row.get(field, ""),
                "group": f"table:{table_name}",
            })
    return entries