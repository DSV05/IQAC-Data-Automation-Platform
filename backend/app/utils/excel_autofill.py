"""
Module 9 — Excel Auto-Fill
============================
Loads an uploaded .xlsx template with openpyxl (preserving every style,
merged cell, column width, and formula that isn't itself a placeholder),
finds every {{token}} in every cell across every sheet, and replaces it
with the matching value from the token registry.

Two replacement modes, chosen automatically per cell:
  - Whole-cell match ("{{nirf.faculty_total}}" and nothing else): the
    cell's value is replaced directly, preserving its native type (int/
    float) so existing number formatting (e.g. "#,##0" or "0.0%") still
    applies correctly.
  - Embedded match ("Total: {{nirf.faculty_total}} faculty"): the token
    is substituted as text within the larger string.

Unknown tokens are left in place (untouched, visible as {{...}}) and
reported back so the person filling the template knows what wasn't found.

A third kind of placeholder, {{table:name.field}}, handles roster-style
sheets (a growing list of rows — faculty, placements — rather than a single
value). Put {{table:faculty_list.full_name}}, {{table:faculty_list.gender}}
etc. across one row; expand_tables() finds that row per table name, and for
a list of N records duplicates it (copying cell style the same way the old
per-framework generators did by hand) into N rows, one record per row, then
fills each {{table:...}} placeholder from that record. Call this BEFORE
fill_template() — the two placeholder syntaxes don't overlap (a colon isn't
a valid token character) so order between them only matters because
expand_tables() changes row numbers that fill_template() then reads.
"""
import io
import re
from copy import copy

TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
TABLE_TOKEN_RE = re.compile(r"\{\{\s*table:([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)\s*\}\}")


class ExcelAutoFillError(Exception):
    pass


def _format_value(value: object) -> object:
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float):
        return round(value, 2)
    return value


def _copy_row_style(ws, source_row: int, target_row: int, columns: int) -> None:
    for column in range(1, columns + 1):
        src, target = ws.cell(source_row, column), ws.cell(target_row, column)
        if src.has_style:
            target._style = copy(src._style)
        if src.number_format:
            target.number_format = src.number_format
        if src.alignment:
            target.alignment = copy(src.alignment)


def find_table_names(file_bytes: bytes) -> set[str]:
    """Every distinct {{table:name.field}} table name referenced anywhere in the workbook."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ExcelAutoFillError(f"Could not read this file as an Excel workbook: {exc}") from exc

    found: set[str] = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    found.update(name for name, _field in TABLE_TOKEN_RE.findall(cell.value))
    return found


def expand_tables(wb, table_values: dict[str, list[dict]]) -> None:
    """Mutates `wb` in place: duplicates each {{table:name.field}} row once
    per record in table_values[name], filling the placeholders as it goes.
    A table name with no data leaves a single row behind with its
    placeholders cleared, rather than an empty spreadsheet gap.
    """
    for ws in wb.worksheets:
        table_rows: dict[str, int] = {}
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    match = TABLE_TOKEN_RE.search(cell.value)
                    if match:
                        table_rows.setdefault(match.group(1), cell.row)

        # Bottom-most template row first, so inserting rows below one table's
        # marker row never shifts a still-unprocessed marker row above it.
        for table_name, template_row in sorted(table_rows.items(), key=lambda kv: -kv[1]):
            records = table_values.get(table_name) or []
            max_col = ws.max_column

            if not records:
                for cell in ws[template_row]:
                    if isinstance(cell.value, str):
                        cell.value = TABLE_TOKEN_RE.sub("", cell.value) or None
                continue

            if len(records) > 1:
                ws.insert_rows(template_row + 1, len(records) - 1)
                for offset in range(1, len(records)):
                    _copy_row_style(ws, template_row, template_row + offset, max_col)
                    # insert_rows() leaves the new rows empty — copy over the
                    # {{table:...}} placeholder text itself, not just style,
                    # so there's something for the substitution loop below to
                    # replace on every duplicated row, not just the first.
                    for column in range(1, max_col + 1):
                        src = ws.cell(template_row, column)
                        if isinstance(src.value, str):
                            ws.cell(template_row + offset, column).value = src.value

            for offset, record in enumerate(records):
                target_row = template_row + offset
                for cell in ws[target_row]:
                    if isinstance(cell.value, str) and TABLE_TOKEN_RE.search(cell.value):
                        def _replace(m: re.Match, record=record) -> str:
                            value = record.get(m.group(2), "")
                            return "" if value is None else str(_format_value(value))
                        cell.value = TABLE_TOKEN_RE.sub(_replace, cell.value)


def fill_template_full(
    file_bytes: bytes, token_values: dict[str, object], table_values: dict[str, list[dict]] | None = None,
) -> tuple[bytes, int, list[str]]:
    """expand_tables() + fill_template() in one pass — what report generation
    should call; plain fill_template() alone is still fine for templates with
    no {{table:...}} rosters (the common Excel Auto-Fill case).
    """
    from openpyxl import load_workbook

    if not table_values:
        return fill_template(file_bytes, token_values)

    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ExcelAutoFillError(f"Could not read this file as an Excel workbook: {exc}") from exc

    expand_tables(wb, table_values)
    output = io.BytesIO()
    wb.save(output)
    return fill_template(output.getvalue(), token_values)


def find_tokens(file_bytes: bytes) -> set[str]:
    """Returns every distinct {{token}} name referenced anywhere in the workbook."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ExcelAutoFillError(f"Could not read this file as an Excel workbook: {exc}") from exc

    found: set[str] = set()
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    found.update(TOKEN_RE.findall(cell.value))
    return found


def fill_template(file_bytes: bytes, token_values: dict[str, object]) -> tuple[bytes, int, list[str]]:
    """
    Returns (filled_workbook_bytes, tokens_filled_count, missing_token_names).
    A token counts as "filled" once per cell it appears in, not per occurrence
    within a cell's text.
    """
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(file_bytes), data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ExcelAutoFillError(f"Could not read this file as an Excel workbook: {exc}") from exc

    filled_count = 0
    missing: set[str] = set()

    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if not isinstance(cell.value, str):
                    continue
                matches = TOKEN_RE.findall(cell.value)
                if not matches:
                    continue

                whole_cell_match = TOKEN_RE.fullmatch(cell.value.strip())
                cell_had_known_token = False

                if whole_cell_match:
                    token_name = whole_cell_match.group(1)
                    if token_name in token_values:
                        cell.value = _format_value(token_values[token_name])
                        cell_had_known_token = True
                    else:
                        missing.add(token_name)
                else:
                    new_text = cell.value
                    for token_name in matches:
                        if token_name in token_values:
                            new_text = new_text.replace(
                                f"{{{{{token_name}}}}}", str(_format_value(token_values[token_name]))
                            )
                            cell_had_known_token = True
                        else:
                            missing.add(token_name)
                    cell.value = new_text

                if cell_had_known_token:
                    filled_count += 1

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue(), filled_count, sorted(missing)
