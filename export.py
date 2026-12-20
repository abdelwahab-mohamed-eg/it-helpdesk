"""Excel export of the asset register.

An .xlsx file is a zip of XML parts, so the app can write one with the standard
library. Nothing is added to the image for this: no spreadsheet package, no
template file to keep in sync.

Two sheets are written: one row per device, and one row per disk volume so a PC
with a second disk keeps everything it reported. The sheets are right-to-left
and the sizes are real numbers in GB with the unit in the cell format, so the
columns sort and total in Excel instead of being text.
"""

import io
import zipfile
from datetime import datetime

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Cell style indexes into xl/styles.xml below.
STYLE_HEADER = 1
STYLE_TEXT = 2
STYLE_GB = 3
STYLE_PERCENT = 4
STYLE_NUMBER = 5

# Everything Excel needs to accept the file: the parts, their types and the
# relationships between them.
_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
{sheets}
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>
"""

_SHEET_OVERRIDE = (
    '<Override PartName="/xl/worksheets/sheet{n}.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
)

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>
"""

_WORKBOOK_HEAD = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets>
"""

_WORKBOOK_SHEET = '<sheet name="{name}" sheetId="{n}" r:id="rId{n}"/>'

_WORKBOOK_TAIL = """</sheets>
</workbook>
"""

_WORKBOOK_REL = (
    '<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{n}.xml"/>'
)

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="2">
<numFmt numFmtId="164" formatCode="#,##0&quot; GB&quot;"/>
<numFmt numFmtId="165" formatCode="0.0&quot;%&quot;"/>
</numFmts>
<fonts count="2">
<font><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
</fonts>
<fills count="3">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF16233B"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border>
<left style="thin"><color rgb="FFD7DCE6"/></left>
<right style="thin"><color rgb="FFD7DCE6"/></right>
<top style="thin"><color rgb="FFD7DCE6"/></top>
<bottom style="thin"><color rgb="FFD7DCE6"/></bottom>
<diagonal/>
</border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="6">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left"/></xf>
<xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="left"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>
"""

_SHEET_HEAD = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>
<dimension ref="{dimension}"/>
<sheetViews><sheetView rightToLeft="1"{selected} workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>
<sheetFormatPr defaultRowHeight="16"/>
<cols>{cols}</cols>
<sheetData>
"""

_SHEET_TAIL = """</sheetData>
<autoFilter ref="{filter}"/>
<pageMargins left="0.3" right="0.3" top="0.4" bottom="0.4" header="0.3" footer="0.3"/>
<pageSetup orientation="landscape" paperSize="9" fitToWidth="1" fitToHeight="0"/>
</worksheet>
"""


class Num:
    """A numeric cell: written as a number so Excel can sort and sum it."""

    __slots__ = ("value", "style")

    def __init__(self, value, style=STYLE_GB):
        self.value = value
        self.style = style


class Sheet:
    """One sheet: a name, its columns and its rows.

    columns is a list of (header, width). rows is a list of lists of cells,
    where a cell is text, a Num, or None for an empty cell.
    """

    def __init__(self, name, columns, rows):
        self.name = name
        self.columns = columns
        self.rows = rows


def _escape(text):
    """XML-safe text, with the characters XML 1.0 refuses dropped."""
    out = []
    for char in str(text):
        if char in "&<>":
            out.append({"&": "&amp;", "<": "&lt;", ">": "&gt;"}[char])
        elif ord(char) < 32 and char not in "\t\n\r":
            continue
        else:
            out.append(char)
    return "".join(out)


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "0"
    if number.is_integer():
        return str(int(number))
    return f"{number:.6f}".rstrip("0").rstrip(".")


def _column_name(index):
    """1 -> A, 26 -> Z, 27 -> AA."""
    name = ""
    while index > 0:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _cell(ref, value):
    if value is None:
        return ""
    if isinstance(value, Num):
        return f'<c r="{ref}" s="{value.style}"><v>{_number(value.value)}</v></c>'
    text = str(value)
    if not text:
        return ""
    return f'<c r="{ref}" s="{STYLE_TEXT}" t="inlineStr"><is><t xml:space="preserve">{_escape(text)}</t></is></c>'


def _sheet_xml(sheet, first):
    width = max(len(sheet.columns), 1)
    last_row = len(sheet.rows) + 1
    dimension = f"A1:{_column_name(width)}{max(last_row, 1)}"
    cols = "".join(
        f'<col min="{index}" max="{index}" width="{size}" customWidth="1"/>'
        for index, (_, size) in enumerate(sheet.columns, start=1)
    )
    header = "".join(
        _cell(f"{_column_name(index)}1", header_text) for index, (header_text, _) in enumerate(sheet.columns, start=1)
    )
    # The header cells are styled as a header, not as body text.
    header = header.replace(f's="{STYLE_TEXT}"', f's="{STYLE_HEADER}"')
    body = []
    for row_number, row in enumerate(sheet.rows, start=2):
        cells = "".join(
            _cell(f"{_column_name(index)}{row_number}", value) for index, value in enumerate(row, start=1)
        )
        # A fixed height of two lines: a wrapped value has room to show, and
        # the sheet keeps the same row rhythm whichever app opens it.
        body.append(f'<row r="{row_number}" ht="30" customHeight="1">{cells}</row>')
    return (
        _SHEET_HEAD.format(
            dimension=dimension,
            cols=cols,
            selected=' tabSelected="1"' if first else "",
        )
        + f'<row r="1" ht="34" customHeight="1">{header}</row>'
        + "".join(body)
        + _SHEET_TAIL.format(filter=f"A1:{_column_name(width)}1")
    )


def build_workbook(sheets):
    """The bytes of an .xlsx file holding the given sheets, in order."""
    sheets = list(sheets)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            _CONTENT_TYPES.format(
                sheets="".join(_SHEET_OVERRIDE.format(n=index) for index in range(1, len(sheets) + 1))
            ),
        )
        archive.writestr("_rels/.rels", _ROOT_RELS)
        workbook = _WORKBOOK_HEAD + "".join(
            _WORKBOOK_SHEET.format(name=_escape(sheet.name), n=index)
            for index, sheet in enumerate(sheets, start=1)
        ) + _WORKBOOK_TAIL
        archive.writestr("xl/workbook.xml", workbook)
        rels = "".join(
            _WORKBOOK_REL.format(n=index) for index in range(1, len(sheets) + 1)
        )
        rels += (
            f'<Relationship Id="rId{len(sheets) + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + rels
            + "</Relationships>",
        )
        archive.writestr("xl/styles.xml", _STYLES)
        for index, sheet in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _sheet_xml(sheet, first=(index == 1)))
    return buffer.getvalue()


def _used_percent(size, free):
    """How much of a volume is used, as a number for the percent format."""
    try:
        size = float(size or 0)
        free = float(free or 0)
    except (TypeError, ValueError):
        return None
    if size <= 0:
        return None
    used = max(0.0, min(size, size - free))
    return round(used / size * 100, 1)


# The columns of the device sheet: (header, width, how to read the value).
DEVICE_COLUMNS = (
    ("كود الجهاز", 15),
    ("اسم الجهاز", 26),
    ("النوع", 14),
    ("الحالة", 14),
    ("الشركة المصنعة", 18),
    ("الموديل", 22),
    ("السيريال", 20),
    ("المعالج", 30),
    ("الرام", 11),
    ("سعة الهاردات الكلية", 18),
    ("نظام التشغيل", 24),
    ("IP", 15),
    ("MAC", 19),
    ("المستخدم الحالي", 18),
    ("تاريخ الشراء", 13),
    ("الموظف", 22),
    ("الإدارة", 18),
    ("تاريخ التسليم", 13),
    ("حالة التسليم", 14),
    ("الموقع", 16),
    ("اسم الجهاز في الشبكة", 20),
    ("آخر تقرير من الجهاز", 18),
    ("أضيف في", 18),
    ("آخر تعديل", 18),
)

# The storage sheet reads disk by disk: a row for the physical disk with its own
# capacity, then a row for each partition inside it. The two size columns are
# separate on purpose - a 500 GB disk holding a 476 GB partition only makes
# sense when it is clear which number is which.
STORAGE_COLUMNS = (
    ("كود الجهاز", 15),
    ("اسم الجهاز", 24),
    ("النوع", 14),
    ("رقم الهارد", 11),
    ("الموديل", 30),
    ("الوسيط", 11),
    ("الواجهة", 10),
    ("الحرف", 8),
    ("اسم القسم", 16),
    ("نظام الملفات", 13),
    ("سعة الهارد", 13),
    ("مساحة القسم", 13),
    ("المتاح", 12),
    ("المستخدم", 11),
)

# One row per physical disk across the whole fleet, the same rows the disks page
# shows: the count of disks and how many of them are SSD or HDD is the point.
FLEET_COLUMNS = (
    ("كود الجهاز", 15),
    ("اسم الجهاز", 24),
    ("الموظف", 22),
    ("الإدارة", 16),
    ("الموديل", 30),
    ("الوسيط", 11),
    ("الواجهة", 10),
    ("سعة الهارد", 13),
    ("عدد الأقسام", 11),
    ("الأقسام", 18),
    ("المتاح", 12),
)

DISK_KIND = "هارد فيزيكال"
PARTITION_KIND = "قسم"
UNKNOWN_MEDIA = "غير معروف"


def _row(asset):
    return [
        asset["asset_tag"],
        asset["name"],
        asset["type_label"],
        asset["status_label"],
        asset["manufacturer"],
        asset["model"],
        asset["serial"],
        asset["cpu"],
        Num(asset["ram_gb"]) if asset["ram_gb"] else None,
        Num(asset.get("total_disk_gb") or asset["disk_gb"])
        if (asset.get("total_disk_gb") or asset["disk_gb"])
        else None,
        asset["os_name"],
        asset["ip_address"],
        asset["mac_address"],
        asset["current_user"],
        asset["purchase_date"],
        asset["employee_name"],
        asset["department"],
        asset["delivered_at"],
        asset["handover_label"],
        asset["location"],
        asset["hostname"],
        asset["last_report_at"],
        asset["created_at"],
        asset["updated_at"],
    ]


def _storage_row(row):
    """One line of the storage sheet: a physical disk, or one of its partitions."""
    disk = row["kind"] == "disk"
    return [
        row["asset_tag"],
        row["asset_name"],
        DISK_KIND if disk else PARTITION_KIND,
        Num(row["index"] + 1, STYLE_NUMBER) if row["index"] is not None else None,
        row["model"],
        (row.get("media_type") or UNKNOWN_MEDIA) if disk else None,
        row["interface"],
        row["letter"],
        row["label"],
        row["filesystem"],
        Num(row["capacity"]) if row["capacity"] else None,
        Num(row["size"]) if row["size"] else None,
        Num(row["free"]) if row["free"] is not None else None,
        Num(row["used"], STYLE_PERCENT) if row["used"] is not None else None,
    ]


def _fleet_row(disk):
    return [
        disk["asset_tag"],
        disk["asset_name"],
        disk["employee_name"],
        disk["department"],
        disk["model"],
        disk["media_type"] or UNKNOWN_MEDIA,
        disk["interface"],
        Num(disk["size_gb"]) if disk["size_gb"] else None,
        Num(disk["partition_count"], STYLE_NUMBER)
        if disk["partition_count"] is not None
        else None,
        disk["letters"],
        Num(disk["free_gb"]) if disk["free_gb"] is not None else None,
    ]


def fleet_rows(disks):
    """The fleet sheet's rows, ready for the workbook."""
    return [_fleet_row(disk) for disk in disks]


def assets_workbook(assets, storage, fleet=None):
    """The .xlsx bytes: devices, their disks and partitions, and the whole fleet."""
    sheets = [
        Sheet("الأجهزة", DEVICE_COLUMNS, [_row(asset) for asset in assets]),
        Sheet("الهاردات", STORAGE_COLUMNS, [_storage_row(row) for row in storage]),
    ]
    if fleet is not None:
        sheets.append(Sheet("كل الهاردات", FLEET_COLUMNS, fleet))
    return build_workbook(sheets)


def export_name(prefix, moment=None):
    """A file name with the day it was made: devices-2026-12-20.xlsx."""
    moment = moment or datetime.now()
    return f"{prefix}-{moment:%Y-%m-%d}"
