from decimal import Decimal

import xlwt
from django.http import HttpResponse


XLS_MAX_ROWS = 65536
MAX_XLS_SALES = 5000
COLUMNS = (
    ("Cliente", 32), ("Empreendimento", 32), ("Unidade", 24),
    ("Corretor", 26), ("Data da Venda", 22), ("Valor Total", 20),
    ("% Total (Comissão)", 22), ("Valor Total (Comissão)", 26),
    ("Status", 22), ("Equipe", 26), ("Gestor", 26),
)


def build_sales_xls_response(sales, month, development_id):
    workbook = xlwt.Workbook(encoding="utf-8")
    header_style = xlwt.easyxf(
        "font: bold on, colour white; pattern: pattern solid, fore_colour teal;"
    )
    date_style = xlwt.easyxf(num_format_str="DD/MM/YYYY HH:MM")
    money_style = xlwt.easyxf(num_format_str='"R$" #,##0.00')
    percent_style = xlwt.easyxf(num_format_str="0.00%")
    default_style = xlwt.easyxf()
    sheet = None

    for index, sale in enumerate(sales):
        if index % (XLS_MAX_ROWS - 1) == 0:
            number = index // (XLS_MAX_ROWS - 1) + 1
            title = "Vendas" if number == 1 else f"Vendas {number}"
            sheet = workbook.add_sheet(title)
            sheet.set_panes_frozen(True)
            sheet.set_horz_split_pos(1)
            for column, (label, width) in enumerate(COLUMNS):
                sheet.write(0, column, label, header_style)
                sheet.col(column).width = width * 256

        unit = "Sem unidade Reservada"
        if sale["type"] == "contract" or sale.get("reservation_id"):
            unit = f'{sale.get("unit_name") or ""} - Nº {sale.get("unit_number") or ""}'
        manager = next(
            (
                item["first_name"] for item in sale.get("team_managers", [])
                if item["id"] == sale.get("selected_manager_id")
            ),
            sale.get("sale_manager_name") or "",
        )
        percent = sale.get("sale_commission_percent")
        values = (
            sale["lead_name"], sale["empreendimento"], unit,
            sale["responsible"], sale["sale_date"], sale.get("sale_value"),
            Decimal(str(percent)) / 100 if percent is not None else None,
            sale.get("sale_commission_value"), sale["sale_status_display"],
            sale.get("company_name") or "", manager,
        )
        row = index % (XLS_MAX_ROWS - 1) + 1
        for column, value in enumerate(values):
            style = default_style
            if column == 4:
                style = date_style
            elif column in (5, 7):
                style = money_style
            elif column == 6:
                style = percent_style
            if value is None:
                value = ""
            elif isinstance(value, Decimal):
                value = float(value)
            elif isinstance(value, str):
                value = value[:32767]
            sheet.write(row, column, value, style)

    if sheet is None:
        sheet = workbook.add_sheet("Vendas")
        for column, (label, width) in enumerate(COLUMNS):
            sheet.write(0, column, label, header_style)
            sheet.col(column).width = width * 256

    response = HttpResponse(content_type="application/vnd.ms-excel")
    filename = f"vendas_{month}_empreendimento_{development_id}.xls"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    workbook.save(response)
    return response
