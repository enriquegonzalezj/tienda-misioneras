"""
Informe de ventas en Excel (tarea 6.4), desde el Resumen del panel.

  POST /api/admin/reports/sales?from=AAAA-MM-DD&to=AAAA-MM-DD

Devuelve un .xlsx con el periodo que se está viendo en el Resumen (mismas
reglas de fechas: sin fechas, el mes en curso; las dos o ninguna; máximo
1,100 días). Cuatro hojas:
  Resumen    las cifras del periodo y del periodo anterior, con los avisos
  Pedidos    una fila por pedido vendido (solo el folio, sin datos de clientes)
  Productos  una fila por producto vendido (todos, no solo los 10 del Resumen)
  Donativos  una fila por donativo pagado (solo el folio)

Las cuentas salen de admin_dashboard.py (_sold_orders, _add_order, Totals,
_donations...), así el Excel cuadra con la pantalla al centavo. Los totales
del Excel son fórmulas (SUMA) y la hoja Resumen toma "Este periodo" de esos
totales: si alguien filtra o borra filas, las cuentas siguen bien. El periodo
anterior va como valor (no hay detalle de ese periodo en el archivo).

Decisiones de Enrique (10 dic): solo el folio (sin nombre, correo, teléfono ni
dirección); con costo, ganancia y margen y un aviso de archivo interno; cada
descarga deja un renglón en el historial ("report.download"). Por ese renglón
la ruta es POST (lleva la cabecera X-CSRF-TOKEN): otra página no puede provocar
una descarga con la sesión de quien administra.

Seguridad: con @admin_required. El archivo se arma en memoria y no se guarda en
el servidor; va con Content-Disposition: attachment y Cache-Control: no-store
(que ni el navegador ni un proxy guarden una copia). Todo texto (folios y
nombres de productos) se escribe como texto, nunca como fórmula, aunque empiece
por =, +, - o @ (inyección de fórmulas).
"""
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO

from flask import Blueprint, Response
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select

from api import admin_activity
from api.admin_dashboard import (
    MEXICO,
    Totals,
    _add_order,
    _donations,
    _period,
    _r,
    _refunded,
    _sold_orders,
    _start_of,
)
from api.auth import admin_required
from api.models import Donation, ProductVariant, StoreSettings, db
from api.utils import APIException

admin_reports = Blueprint("admin_reports", __name__)

XLSX_MIMETYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
AUTHOR = "Vocaciones MHPVM"  # nunca el nombre de una persona en las propiedades del archivo

MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre"]
STATUS_TEXT = {"paid": "Pagado", "shipped": "Enviado", "delivered": "Entregado"}

# Formatos de Excel.
MONEY = '"$"#,##0.00;-"$"#,##0.00'
PERCENT = "0.0%"
INTEGER = "#,##0"
DATETIME = "dd/mm/yyyy hh:mm"

# Estilo (Arial en todo el libro, colores de la marca).
FONT = Font(name="Arial", size=10)
BOLD = Font(name="Arial", size=10, bold=True)
TITLE = Font(name="Arial", size=14, bold=True, color="0C3F68")
WARNING = Font(name="Arial", size=10, bold=True, color="9C0006")
HEADER_FONT = Font(name="Arial", size=10, bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="0C3F68")
SECTION_FILL = PatternFill("solid", fgColor="F2F5F8")
WARNING_FILL = PatternFill("solid", fgColor="FFF4D6")
TOTAL_BORDER = Border(top=Side(style="thin", color="0C3F68"))
WRAP = Alignment(wrap_text=True, vertical="top")

INTERNAL_NOTICE = "Archivo interno con costos y ganancias: compártelo solo con quienes llevan el panel."


# ---------------------------------------------------------------------------
# Textos
# ---------------------------------------------------------------------------

def _day_text(day):
    return f"{day.day} de {MONTHS[day.month - 1]} de {day.year}"


def period_text(day_from, day_to):
    """'1 al 10 de diciembre de 2026', como el Resumen (Dashboard.jsx)."""
    if day_from == day_to:
        return _day_text(day_from)
    if day_from.year != day_to.year:
        return f"{_day_text(day_from)} al {_day_text(day_to)}"
    if day_from.month != day_to.month:
        return f"{day_from.day} de {MONTHS[day_from.month - 1]} al {_day_text(day_to)}"
    return f"{day_from.day} al {_day_text(day_to)}"


def filename(day_from, day_to):
    """Solo letras, números y guiones: informe-ventas-2026-12-01-al-2026-12-10.xlsx"""
    return f"informe-ventas-{day_from.isoformat()}-al-{day_to.isoformat()}.xlsx"


def _mexico_naive(moment):
    """Excel no guarda zona horaria: la hora del centro de México, sin zona."""
    return moment.astimezone(MEXICO).replace(tzinfo=None, microsecond=0)


def _folio_order(order):
    return f"MHP-{order.id:06d}"


def _folio_donation(donation_id):
    return f"DON-{donation_id:06d}"


# ---------------------------------------------------------------------------
# Celdas
# ---------------------------------------------------------------------------

def _text(ws, row, col, value, font=FONT):
    """Texto que nunca se vuelve fórmula (inyección de fórmulas): se guarda como
    cadena aunque empiece por =, +, - o @. Sin caracteres de control (openpyxl
    no los acepta)."""
    cell = ws.cell(row=row, column=col)
    cell.value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    cell.data_type = "s"
    cell.font = font
    return cell


def _num(ws, row, col, value, number_format, font=FONT):
    """Número (o fórmula escrita por nosotros, que empieza por =)."""
    cell = ws.cell(row=row, column=col)
    if isinstance(value, Decimal):
        value = float(value)  # sin redondear: la SUMA cuadra con las cuentas del Resumen
    cell.value = value
    cell.number_format = number_format
    cell.font = font
    return cell


def _print_setup(ws):
    """Al imprimir: horizontal y todas las columnas en una hoja de ancho."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "6:6"


def _header(ws, row, titles, widths):
    for col, (title, width) in enumerate(zip(titles, widths), start=1):
        cell = _text(ws, row, col, title, HEADER_FONT)
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.row_dimensions[row].height = 42


def _sheet_top(ws, title, subtitle):
    _text(ws, 1, 1, title, TITLE)
    _text(ws, 2, 1, subtitle)
    cell = _text(ws, 3, 1, INTERNAL_NOTICE, WARNING)
    cell.fill = WARNING_FILL


def _total_row(ws, row, first, last, columns, label="Total"):
    """Fila de totales: SUMA de cada columna de dinero o piezas."""
    _text(ws, row, 1, label, BOLD).border = TOTAL_BORDER
    for col, number_format in columns.items():
        letter = get_column_letter(col)
        formula = f"=SUM({letter}{first}:{letter}{last})" if last >= first else 0
        _num(ws, row, col, formula, number_format, BOLD).border = TOTAL_BORDER


# ---------------------------------------------------------------------------
# Hojas
# ---------------------------------------------------------------------------

# Columnas de la hoja Pedidos (la hoja Resumen las usa por su letra).
ORDER_COLUMNS = [
    ("Folio", 13),
    ("Fecha de pago (hora del centro de México)", 19),
    ("Estado", 11),
    ("Piezas", 8),
    ("Ventas de productos (con IVA)", 15),
    ("Envío cobrado", 12),
    ("Descuentos de campañas", 13),
    ("Total pagado", 13),
    ("Comisión de Mercado Pago", 13),
    ("Comisión estimada", 11),
    ("Ingreso sin IVA (piezas con costo)", 15),
    ("IVA (piezas con costo)", 13),
    ("Costo", 13),
    ("Comisión (piezas con costo)", 14),
    ("Ganancia", 13),
    ("Margen", 9),
    ("Piezas sin costo", 9),
    ("Ventas sin costo (con IVA)", 14),
]
O_PIECES, O_SALES, O_SHIPPING, O_DISCOUNTS, O_TOTAL, O_FEE = "D", "E", "F", "G", "H", "I"
O_NET, O_VAT, O_COST, O_FEE_COSTED, O_PROFIT, O_MARGIN = "K", "L", "M", "N", "O", "P"
O_UNCOSTED_PIECES, O_UNCOSTED_SALES = "Q", "R"


def _orders_sheet(wb, orders, settings, vat_factor, subtitle):
    ws = wb.create_sheet("Pedidos")
    _sheet_top(ws, "Pedidos vendidos", subtitle)
    _text(ws, 4, 1, "Sin datos de clientes: busca el folio en Pedidos del panel. Fuera, los pedidos reembolsados.")
    head = 6
    _header(ws, head, [t for t, _ in ORDER_COLUMNS], [w for _, w in ORDER_COLUMNS])
    row = head
    for order in orders:
        row += 1
        t = Totals()
        _add_order(t, order, settings, vat_factor)
        _text(ws, row, 1, _folio_order(order))
        _num(ws, row, 2, _mexico_naive(order.paid_at), DATETIME)
        _text(ws, row, 3, STATUS_TEXT.get(order.status, order.status))
        _num(ws, row, 4, t.pieces, INTEGER)
        _num(ws, row, 5, t.sales, MONEY)
        _num(ws, row, 6, t.shipping, MONEY)
        _num(ws, row, 7, t.discounts, MONEY)
        _num(ws, row, 8, t.order_totals, MONEY)
        _num(ws, row, 9, t.fee, MONEY)
        _text(ws, row, 10, "Sí" if t.estimated_fees else "No")
        _num(ws, row, 11, t.net_costed, MONEY)
        _num(ws, row, 12, t.vat_costed, MONEY)
        _num(ws, row, 13, t.cost, MONEY)
        _num(ws, row, 14, t.fee_costed, MONEY)
        _num(ws, row, 15, f"={O_NET}{row}-{O_COST}{row}-{O_FEE_COSTED}{row}", MONEY)
        _num(ws, row, 16, f'=IF({O_NET}{row}>0,{O_PROFIT}{row}/{O_NET}{row},"")', PERCENT)
        _num(ws, row, 17, t.uncosted_pieces, INTEGER)
        _num(ws, row, 18, t.uncosted_sales, MONEY)
    first, last = head + 1, row
    total = row + 1
    money = {c: MONEY for c in (5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 18)}
    _total_row(ws, total, first, last, {4: INTEGER, 17: INTEGER, **money})
    _num(ws, total, 16, f'=IF({O_NET}{total}>0,{O_PROFIT}{total}/{O_NET}{total},"")', PERCENT, BOLD).border = TOTAL_BORDER
    ws.freeze_panes = ws.cell(row=head + 1, column=2)
    _print_setup(ws)
    if last >= first:
        ws.auto_filter.ref = f"A{head}:{get_column_letter(len(ORDER_COLUMNS))}{last}"
    return {"total_row": total, "count": len(orders), "first": first, "last": last}


PRODUCT_COLUMNS = [
    ("Producto", 40),
    ("Piezas", 8),
    ("Ventas de productos (con IVA)", 15),
    ("Ingreso sin IVA (piezas con costo)", 15),
    ("Costo", 13),
    ("Comisión (piezas con costo)", 14),
    ("Ganancia", 13),
    ("Margen", 9),
    ("Piezas sin costo", 9),
    ("Ventas sin costo (con IVA)", 14),
]


def _products_sheet(wb, orders, settings, vat_factor, subtitle):
    ws = wb.create_sheet("Productos")
    _sheet_top(ws, "Productos vendidos", subtitle)
    _text(ws, 4, 1, "Todas las variantes de cada producto juntas, de más a menos vendido.")

    variant_ids = {item.variant_id for order in orders for item in order.items}
    product_of = dict(
        db.session.execute(
            select(ProductVariant.id, ProductVariant.product_id).where(ProductVariant.id.in_(variant_ids))
        ).all()
    ) if variant_ids else {}
    per_product = defaultdict(lambda: {"name": "", "totals": Totals()})
    scratch = Totals()  # _add_order suma también aquí; no se usa
    for order in orders:
        _add_order(scratch, order, settings, vat_factor, product_of, per_product)
    rows = sorted(per_product.values(), key=lambda e: (-e["totals"].sales, e["name"]))

    head = 6
    _header(ws, head, [t for t, _ in PRODUCT_COLUMNS], [w for _, w in PRODUCT_COLUMNS])
    row = head
    for entry in rows:
        row += 1
        t = entry["totals"]
        _text(ws, row, 1, entry["name"])
        _num(ws, row, 2, t.pieces, INTEGER)
        _num(ws, row, 3, t.sales, MONEY)
        _num(ws, row, 4, t.net_costed, MONEY)
        _num(ws, row, 5, t.cost, MONEY)
        _num(ws, row, 6, t.fee_costed, MONEY)
        _num(ws, row, 7, f"=D{row}-E{row}-F{row}", MONEY)
        _num(ws, row, 8, f'=IF(D{row}>0,G{row}/D{row},"")', PERCENT)
        _num(ws, row, 9, t.uncosted_pieces, INTEGER)
        _num(ws, row, 10, t.uncosted_sales, MONEY)
    first, last = head + 1, row
    total = row + 1
    _total_row(ws, total, first, last, {2: INTEGER, 9: INTEGER, **{c: MONEY for c in (3, 4, 5, 6, 7, 10)}})
    _num(ws, total, 8, f'=IF(D{total}>0,G{total}/D{total},"")', PERCENT, BOLD).border = TOTAL_BORDER
    ws.freeze_panes = ws.cell(row=head + 1, column=2)
    _print_setup(ws)
    if last >= first:
        ws.auto_filter.ref = f"A{head}:{get_column_letter(len(PRODUCT_COLUMNS))}{last}"


def _donation_rows(start, end):
    """Los mismos donativos que _donations() de admin_dashboard.py."""
    return db.session.execute(
        select(Donation.id, Donation.paid_at, Donation.amount, Donation.mp_fee)
        .where(
            Donation.status == "paid",
            Donation.mp_status.not_in(("refunded", "charged_back")) | Donation.mp_status.is_(None),
            Donation.paid_at >= start,
            Donation.paid_at < end,
        )
        .order_by(Donation.paid_at, Donation.id)
    ).all()


def _donations_sheet(wb, rows, subtitle):
    ws = wb.create_sheet("Donativos")
    _sheet_top(ws, "Donativos pagados", subtitle)
    _text(ws, 4, 1, "Sin datos de quien dona: busca el folio en Donativos del panel. Van aparte de las ventas.")
    head = 6
    _header(ws, head, ["Folio", "Fecha de pago (hora del centro de México)", "Monto", "Comisión de Mercado Pago", "Neto"],
            [13, 19, 13, 13, 13])
    row = head
    for donation_id, paid_at, amount, fee in rows:
        row += 1
        _text(ws, row, 1, _folio_donation(donation_id))
        _num(ws, row, 2, _mexico_naive(paid_at), DATETIME)
        _num(ws, row, 3, amount, MONEY)
        if fee is None:
            _text(ws, row, 4, "Sin dato")
        else:
            _num(ws, row, 4, fee, MONEY)
        _num(ws, row, 5, f"=C{row}-N(D{row})", MONEY)
    first, last = head + 1, row
    total = row + 1
    _total_row(ws, total, first, last, {3: MONEY, 4: MONEY, 5: MONEY})
    ws.freeze_panes = ws.cell(row=head + 1, column=2)
    _print_setup(ws)
    if last >= first:
        ws.auto_filter.ref = f"A{head}:E{last}"
    return {"total_row": total, "count": len(rows), "missing_fee": sum(1 for r in rows if r[3] is None)}


def _summary_sheet(ws, ctx):
    """Hoja Resumen: 'Este periodo' con fórmulas a los totales de Pedidos y
    Donativos; 'Periodo anterior' como valores."""
    p = ctx["previous"]
    pt = ctx["orders_info"]["total_row"]
    dt = ctx["donations_info"]["total_row"]
    ws.title = "Resumen"
    _text(ws, 1, 1, "Informe de ventas · Tienda Vocaciones MHPVM", TITLE)
    _text(ws, 2, 1, f"Periodo: {ctx['period']} (días en hora del centro de México)")
    _text(ws, 3, 1, INTERNAL_NOTICE, WARNING).fill = WARNING_FILL
    _text(ws, 4, 1, f"Generado el {ctx['generated']} (hora del centro de México).")
    ws.column_dimensions["A"].width = 46
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 60

    head = 6
    _text(ws, 5, 1, f"Periodo anterior (para comparar): {ctx['previous_period']}.")
    _header(ws, head, ["Concepto", "Este periodo", "Periodo anterior", "Cómo se calcula"], [46, 18, 18, 60])
    rows = []  # (concepto, fórmula de este periodo, valor anterior, formato, nota) o ("section", título)

    def ped(col):
        return f"=Pedidos!{col}{pt}"

    rows += [
        ("section", "Ventas"),
        ("Pedidos", f"=COUNTA(Pedidos!A{ctx['orders_info']['first']}:A{ctx['orders_info']['last']})"
         if ctx["orders_info"]["count"] else 0, p.orders, INTEGER,
         "Pagados, enviados o entregados, por fecha de pago. Sin los reembolsados."),
        ("Piezas", ped(O_PIECES), p.pieces, INTEGER, ""),
        ("Ventas de productos (con IVA)", ped(O_SALES), p.sales, MONEY, "Precio cobrado × piezas, ya con campañas. Sin envío."),
        ("Envío cobrado", ped(O_SHIPPING), p.shipping, MONEY, "Lo que se cobró de envío, con su descuento."),
        ("Descuentos de campañas", ped(O_DISCOUNTS), p.discounts, MONEY, "En productos y en envío."),
        ("Comisión de Mercado Pago", ped(O_FEE), p.fee, MONEY, "Real de cada pedido; estimada con Ajustes si falta."),
        ("Ticket promedio", "=IF(B{orders}>0,Pedidos!{t}{r}/B{orders},\"\")", (p.order_totals / p.orders) if p.orders else None,
         MONEY, "Total pagado (con envío) entre pedidos."),
        ("section", "Margen (solo piezas con costo capturado)"),
        ("Ingreso sin IVA", ped(O_NET), p.net_costed, MONEY, f"Ventas con costo / (1 + IVA). IVA usado: {ctx['vat_text']}."),
        ("IVA", ped(O_VAT), p.vat_costed, MONEY, "Ventas con costo − ingreso sin IVA."),
        ("Costo", ped(O_COST), p.cost, MONEY, "Costo de cada pieza al momento de venderla."),
        ("Comisión (piezas con costo)", ped(O_FEE_COSTED), p.fee_costed, MONEY, "La del pedido, repartida por lo que vende cada renglón."),
        ("Ganancia", "=B{net}-B{cost}-B{fee_c}", p.profit, MONEY, "Ingreso sin IVA − costo − comisión."),
        ("Margen", "=IF(B{net}>0,B{profit}/B{net},\"\")", p.margin, PERCENT, "Ganancia / ingreso sin IVA."),
        ("Piezas sin costo", ped(O_UNCOSTED_PIECES), p.uncosted_pieces, INTEGER,
         "Cuentan en ventas, no en el margen: captura su costo en el producto."),
        ("Ventas sin costo (con IVA)", ped(O_UNCOSTED_SALES), p.uncosted_sales, MONEY, ""),
        ("Pedidos con comisión estimada", f'=COUNTIF(Pedidos!J{ctx["orders_info"]["first"]}:J{ctx["orders_info"]["last"]},"Sí")'
         if ctx["orders_info"]["count"] else 0, p.estimated_fees, INTEGER, "Mercado Pago no dio la comisión; se calculó con Ajustes."),
        ("section", "Reembolsados (fuera de las ventas)"),
        ("Pedidos reembolsados", ctx["refunded"]["count"], ctx["previous_refunded"]["count"], INTEGER,
         "Pagados en el periodo y reembolsados después."),
        ("Importe reembolsado", Decimal(ctx["refunded"]["amount"]), Decimal(ctx["previous_refunded"]["amount"]), MONEY, ""),
        ("section", "Donativos (aparte, sin margen)"),
        ("Donativos", ctx["donations_info"]["count"], ctx["previous_donations"]["count"], INTEGER, ""),
        ("Recibido", f"=Donativos!C{dt}", Decimal(ctx["previous_donations"]["received"]), MONEY, ""),
        ("Comisión de los donativos", f"=Donativos!D{dt}", Decimal(ctx["previous_donations"]["fee"]), MONEY, ""),
        ("Neto", f"=Donativos!E{dt}", Decimal(ctx["previous_donations"]["net"]), MONEY, "Recibido − comisión."),
        ("Donativos sin comisión registrada", ctx["donations_info"]["missing_fee"], ctx["previous_donations"]["missing_fee"],
         INTEGER, "Su neto puede ser menor."),
    ]

    # Filas donde quedan algunas cifras, para las fórmulas que se refieren a ellas.
    row = head
    where = {}
    for entry in rows:
        row += 1
        if entry[0] != "section":
            where[entry[0]] = row
    refs = {
        "orders": where["Pedidos"], "t": O_TOTAL, "r": pt,
        "net": where["Ingreso sin IVA"], "cost": where["Costo"],
        "fee_c": where["Comisión (piezas con costo)"], "profit": where["Ganancia"],
    }

    row = head
    for entry in rows:
        row += 1
        if entry[0] == "section":
            for col in range(1, 5):
                ws.cell(row=row, column=col).fill = SECTION_FILL
            _text(ws, row, 1, entry[1], BOLD)
            continue
        concept, current, previous, number_format, note = entry
        _text(ws, row, 1, concept)
        if isinstance(current, str):
            current = current.format(**refs)
        _num(ws, row, 2, current, number_format, BOLD)
        if previous is None:
            _text(ws, row, 3, "")
        else:
            _num(ws, row, 3, _r(previous) if isinstance(previous, Decimal) and number_format == MONEY else previous,
                 number_format)
        if note:
            _text(ws, row, 4, note).alignment = WRAP

    row += 2
    for line in ctx["warnings"]:
        _text(ws, row, 1, line).fill = WARNING_FILL
        row += 1
    ws.freeze_panes = ws.cell(row=head + 1, column=1)
    _print_setup(ws)
    ws.page_setup.fitToHeight = 1  # el Resumen cabe en una hoja


# ---------------------------------------------------------------------------
# Libro
# ---------------------------------------------------------------------------

def build_workbook(day_from, day_to, settings, now):
    """El libro completo, en bytes. now: hora de la descarga (con zona)."""
    vat_factor = 1 + settings.vat_rate / 100
    length = (day_to - day_from).days + 1
    prev_to = day_from - timedelta(days=1)
    prev_from = prev_to - timedelta(days=length - 1)
    start, end = _start_of(day_from), _start_of(day_to + timedelta(days=1))
    prev_start = _start_of(prev_from)

    orders = _sold_orders(start, end)
    previous = Totals()
    for order in _sold_orders(prev_start, start):
        _add_order(previous, order, settings, vat_factor)

    vat_text = f"{settings.vat_rate.normalize():f} %" + ("" if settings.vat_confirmed else " (por confirmar)")
    period = period_text(day_from, day_to)
    subtitle = f"Periodo: {period} (hora del centro de México)"

    wb = Workbook()
    wb.properties.creator = AUTHOR
    wb.properties.lastModifiedBy = AUTHOR
    wb.properties.title = f"Informe de ventas {period}"
    summary_ws = wb.active

    orders_info = _orders_sheet(wb, orders, settings, vat_factor, subtitle)
    _products_sheet(wb, orders, settings, vat_factor, subtitle)
    donations_info = _donations_sheet(wb, _donation_rows(start, end), subtitle)

    current = Totals()
    for order in orders:
        _add_order(current, order, settings, vat_factor)
    warnings = []
    if not settings.vat_confirmed:
        warnings.append(f"El IVA usado ({vat_text}) está por confirmar con la congregación; se cambia en Ajustes.")
    if current.uncosted_pieces:
        warnings.append(f"{current.uncosted_pieces} piezas vendidas no tienen costo: no entran en el margen.")
    if current.estimated_fees:
        warnings.append(f"{current.estimated_fees} pedidos tienen la comisión estimada (Mercado Pago no la dio).")

    _summary_sheet(summary_ws, {
        "period": period,
        "previous_period": period_text(prev_from, prev_to),
        "generated": f"{_day_text(now.astimezone(MEXICO).date())}, {now.astimezone(MEXICO):%H:%M}",
        "vat_text": vat_text,
        "previous": previous,
        "orders_info": orders_info,
        "donations_info": donations_info,
        "refunded": _refunded(start, end),
        "previous_refunded": _refunded(prev_start, start),
        "previous_donations": _donations(prev_start, start),
        "warnings": warnings,
    })

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Ruta
# ---------------------------------------------------------------------------

@admin_reports.route("/reports/sales", methods=["POST"])
@admin_required
def sales_report():
    day_from, day_to = _period()
    settings = db.session.get(StoreSettings, 1)
    if settings is None:
        raise APIException("Faltan los ajustes de la tienda.", status_code=500)

    now = datetime.now(MEXICO)
    content = build_workbook(day_from, day_to, settings, now)

    # El renglón del historial, después de armar el archivo (si falla, no queda
    # renglón) y antes de entregarlo (si no se puede guardar, no se entrega).
    admin_activity.record(
        "report.download",
        label=f"Informe de ventas del {period_text(day_from, day_to)}",
        details=[{"field": "Periodo", "after": f"{day_from.isoformat()} a {day_to.isoformat()}"}],
    )
    db.session.commit()

    response = Response(content, mimetype=XLSX_MIMETYPE)
    response.headers["Content-Disposition"] = f'attachment; filename="{filename(day_from, day_to)}"'
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
