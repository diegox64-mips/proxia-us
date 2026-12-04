from datetime import datetime

import xlwt
from django.http import HttpResponse


XLS_MAX_ROWS = 65536
COLUMNS = (
    ("Empresa", 28), ("Lead", 35), ("Telefone", 22),
    ("Corretor 01", 30), ("Corretor 02", 30), ("Corretor 03", 30),
    ("Entrega 01", 23), ("Entrega 02", 23), ("Entrega 03", 23),
    ("Início", 23), ("Encerramento", 23), ("Situação", 25),
    ("Motivo", 70), ("ID do lead", 15), ("Ciclo", 40),
)


def operator_label(audit, number):
    delivery = audit.deliveries.get(str(number), {})
    label = delivery.get("name", "")
    if label and delivery.get("inherited"):
        return "{} (responsavel herdado)".format(label)
    return label


def delivery_time(audit, number):
    value = audit.deliveries.get(str(number), {}).get("at")
    return datetime.fromisoformat(value) if value else ""


def ta_export_rows(queryset):
    for audit in queryset.iterator(chunk_size=500):
        yield (
            audit.company_name, audit.lead_name, audit.phone,
            *(operator_label(audit, number) for number in (1, 2, 3)),
            *(delivery_time(audit, number) for number in (1, 2, 3)),
            audit.started_at, audit.closed_at or "",
            audit.get_status_display(), audit.closure_reason,
            audit.lead_id_snapshot, str(audit.cycle_id),
        )


def build_ta_audit_xls(queryset):
    workbook = xlwt.Workbook(encoding="utf-8")
    header_style = xlwt.easyxf("font: bold on;")
    date_style = xlwt.easyxf(num_format_str="DD/MM/YYYY HH:MM:SS")
    sheet_number = 0

    def new_sheet():
        nonlocal sheet_number
        sheet_number += 1
        sheet = workbook.add_sheet("TA {}".format(sheet_number))
        sheet.set_panes_frozen(True)
        sheet.set_horz_split_pos(1)
        for column, (label, width) in enumerate(COLUMNS):
            sheet.write(0, column, label, header_style)
            sheet.col(column).width = width * 256
        return sheet

    sheet = new_sheet()
    row_number = 1
    for values in ta_export_rows(queryset):
        if row_number >= XLS_MAX_ROWS:
            sheet = new_sheet()
            row_number = 1
        for column, value in enumerate(values):
            if isinstance(value, datetime):
                sheet.write(row_number, column, value, date_style)
            else:
                sheet.write(row_number, column, value)
        row_number += 1

    response = HttpResponse(content_type="application/vnd.ms-excel")
    response["Content-Disposition"] = (
        'attachment; filename="historico-ta.xls"'
    )
    workbook.save(response)
    return response
