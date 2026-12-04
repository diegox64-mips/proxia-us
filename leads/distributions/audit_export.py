import xlwt

from django.http import HttpResponse
from django.utils import timezone

from .roulette_audit import actor_label, describe_event, source_label


XLS_MAX_ROWS = 65536
COLUMNS = (
    ('Data e hora', 23),
    ('Central', 28),
    ('Equipe', 28),
    ('Quem alterou', 35),
    ('Ação', 28),
    ('Detalhe', 80),
    ('Origem', 20),
    ('Versão', 12),
    ('ID do evento', 15),
)


def audit_export_rows(events):
    for event in events.iterator(chunk_size=500):
        timestamp = event.created_at
        if timezone.is_aware(timestamp):
            timestamp = timezone.make_naive(timezone.localtime(timestamp))
        company = event.roulette.company
        for detail in describe_event(event):
            yield (
                timestamp,
                event.central_name or company.central.name,
                event.company_name or company.name,
                actor_label(event),
                event.get_action_display(),
                detail,
                source_label(event),
                event.version,
                event.pk,
            )


def build_roulette_audit_xls(events):
    workbook = xlwt.Workbook(encoding='utf-8')
    header_style = xlwt.easyxf('font: bold on;')
    date_style = xlwt.easyxf(num_format_str='DD/MM/YYYY HH:MM:SS')
    sheet = None
    row_number = XLS_MAX_ROWS
    sheet_number = 0

    def new_sheet():
        nonlocal sheet, row_number, sheet_number
        sheet_number += 1
        sheet = workbook.add_sheet('Roleta' if sheet_number == 1 else 'Roleta {}'.format(sheet_number))
        sheet.set_panes_frozen(True)
        sheet.set_horz_split_pos(1)
        for index, (label, width) in enumerate(COLUMNS):
            sheet.write(0, index, label, header_style)
            sheet.col(index).width = width * 256
        row_number = 1

    new_sheet()
    for row in audit_export_rows(events):
        if row_number >= XLS_MAX_ROWS:
            new_sheet()
        for index, value in enumerate(row):
            if index == 0:
                sheet.write(row_number, index, value, date_style)
            else:
                sheet.write(row_number, index, value)
        row_number += 1

    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="historico-roleta.xls"'
    workbook.save(response)
    return response
