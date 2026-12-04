from datetime import datetime

import xlwt
from django.http import HttpResponse
from django.utils import timezone


XLS_MAX_ROWS = 65536
COLUMNS = (
    ('Data da exclusão', 23),
    ('Central', 28),
    ('Empresa', 28),
    ('Lead', 35),
    ('Telefone', 22),
    ('E-mail', 35),
    ('Responsável no momento', 32),
    ('Excluído por', 32),
    ('Login de quem excluiu', 28),
    ('Origem', 22),
    ('ID do lead', 15),
    ('ID do log', 15),
)


def deletion_export_rows(queryset):
    for log in queryset.iterator(chunk_size=500):
        timestamp = log.created_date
        if timezone.is_aware(timestamp):
            timestamp = timezone.make_naive(timezone.localtime(timestamp))
        yield (
            timestamp,
            log.central_name,
            log.company_name,
            log.lead_name,
            log.phone,
            log.email,
            log.responsible_name,
            log.deleted_by_name,
            log.deleted_by_username,
            log.get_source_display(),
            log.lead_id_snapshot,
            log.pk,
        )


def build_lead_deletion_xls(queryset):
    workbook = xlwt.Workbook(encoding='utf-8')
    header_style = xlwt.easyxf('font: bold on;')
    date_style = xlwt.easyxf(num_format_str='DD/MM/YYYY HH:MM:SS')
    sheet_number = 0

    def new_sheet():
        nonlocal sheet_number
        sheet_number += 1
        sheet = workbook.add_sheet(
            'Exclusões' if sheet_number == 1 else 'Exclusões {}'.format(sheet_number)
        )
        sheet.set_panes_frozen(True)
        sheet.set_horz_split_pos(1)
        for column, (label, width) in enumerate(COLUMNS):
            sheet.write(0, column, label, header_style)
            sheet.col(column).width = width * 256
        return sheet

    sheet = new_sheet()
    row_number = 1
    for values in deletion_export_rows(queryset):
        if row_number >= XLS_MAX_ROWS:
            sheet = new_sheet()
            row_number = 1
        for column, value in enumerate(values):
            if isinstance(value, datetime):
                sheet.write(row_number, column, value, date_style)
            else:
                sheet.write(row_number, column, value)
        row_number += 1

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="exclusoes-leads.xls"'
    workbook.save(response)
    return response
