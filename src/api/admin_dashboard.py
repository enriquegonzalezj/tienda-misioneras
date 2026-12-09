"""
Resumen del panel (tarea 6.3): ventas, costo y margen por periodo.

  GET /api/admin/dashboard?from=AAAA-MM-DD&to=AAAA-MM-DD

Es lo primero que se ve al entrar al panel (/admin). Solo lee: no cambia nada
ni deja renglones en el historial. Con @admin_required, porque lleva costos y
márgenes (nunca salen en la API pública).

Qué cuenta como venta: pedidos pagados, enviados o entregados, por la fecha
del pago (paid_at, días en hora del centro de México) y sin reembolso. Los
cancelados con reembolso (desde el panel o por pago tardío) y el caso raro de
un pedido pagado reembolsado a mano en Mercado Pago (refunded_at con estado
pagado) quedan fuera: solo se cuentan en el aviso "reembolsados".

Las cuentas (decisiones de Enrique, 9 dic), con el IVA de Ajustes:
  ventas de productos = suma de unit_price × cantidad (ya con campañas, con IVA);
                        el envío va aparte ("Envío cobrado")
  IVA                 = ventas − ventas / (1 + IVA)
  comisión            = mp_fee real del pedido, entera contra los productos y
                        repartida entre sus renglones según lo que vende cada
                        uno; si mp_fee está vacío, se estima con la fórmula de
                        Ajustes ((total × % + cuota) × 1.16) y se avisa
  ganancia            = ingreso sin IVA − costo − comisión
  margen              = ganancia / ingreso sin IVA
Los renglones sin costo (unit_cost vacío) cuentan en ventas y piezas, pero no
en costo, ganancia ni margen: salen como "Sin costo". Así el margen sale un
poco más bajo que el real, nunca más alto.

Los donativos van aparte (recibido, comisión, neto y cuántos), sin margen.

Las cuentas se hacen aquí, con Decimal, y no en el navegador: son de lo ya
vendido y no cambian mientras se escribe (utils/margin.js es la calculadora
de precios, que sí cambia al escribir).
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request
from sqlalchemy import and_, exists, func, select
from sqlalchemy.orm import selectinload

from api.admin_products import _money
from api.auth import admin_required
from api.models import Donation, Order, Product, ProductVariant, StoreSettings, db
from api.pricing import today_in_mexico
from api.utils import APIException

admin_dashboard = Blueprint("admin_dashboard", __name__)

MEXICO = ZoneInfo("America/Mexico_City")
SOLD_STATUSES = ("paid", "shipped", "delivered")
MP_VAT = Decimal("1.16")  # IVA que Mercado Pago cobra sobre su comisión (como utils/margin.js)
MAX_DAYS = 1100  # unos 3 años: un periodo más largo es un error de dedo
TOP_PRODUCTS = 10
ZERO = Decimal("0")
CENT = Decimal("0.01")


# ---------------------------------------------------------------------------
# Periodo
# ---------------------------------------------------------------------------

def _day_arg(name):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise APIException("La fecha no es válida.", status_code=400) from None


def _start_of(day):
    """00:00 de ese día en la hora del centro de México."""
    return datetime.combine(day, time.min, tzinfo=MEXICO)


def _period():
    """(desde, hasta), días incluidos. Sin fechas: el mes en curso hasta hoy."""
    today = today_in_mexico()
    day_from = _day_arg("from")
    day_to = _day_arg("to")
    if day_from is None and day_to is None:
        return today.replace(day=1), today
    if day_from is None or day_to is None:
        raise APIException("Faltan las dos fechas del periodo.", status_code=400)
    if day_to < day_from:
        raise APIException("La fecha final es anterior a la inicial.", status_code=400)
    if (day_to - day_from).days + 1 > MAX_DAYS:
        raise APIException("El periodo es demasiado largo (máximo 3 años).", status_code=400)
    return day_from, day_to


def _granularity(day_from, day_to):
    days = (day_to - day_from).days + 1
    if days <= 31:
        return "day"
    if days <= 186:
        return "week"
    return "month"


def _bucket_start(day, granularity):
    if granularity == "day":
        return day
    if granularity == "week":
        return day - timedelta(days=day.weekday())  # semanas de lunes a domingo
    return day.replace(day=1)


def _bucket_starts(day_from, day_to, granularity):
    """Inicio de cada cubeta del periodo, en orden (la primera puede empezar
    antes de day_from: semana o mes que ya había empezado)."""
    starts = []
    current = _bucket_start(day_from, granularity)
    while current <= day_to:
        starts.append(current)
        if granularity == "day":
            current += timedelta(days=1)
        elif granularity == "week":
            current += timedelta(days=7)
        else:
            current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    return starts


def _bucket_end(start, granularity, day_to):
    if granularity == "day":
        end = start
    elif granularity == "week":
        end = start + timedelta(days=6)
    else:
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return min(end, day_to)


# ---------------------------------------------------------------------------
# Cuentas
# ---------------------------------------------------------------------------

@dataclass
class Totals:
    """Lo vendido en un periodo o una cubeta. Todo con IVA salvo `net_costed`."""
    orders: int = 0
    pieces: int = 0
    sales: Decimal = ZERO            # ventas de productos (con IVA)
    order_totals: Decimal = ZERO     # lo pagado (productos + envío), para el ticket
    shipping: Decimal = ZERO         # envío cobrado (con su descuento)
    discounts: Decimal = ZERO        # descuentos de campañas (productos + envío)
    fee: Decimal = ZERO              # comisión de todos los pedidos
    # Solo de los renglones con costo:
    costed_sales: Decimal = ZERO
    net_costed: Decimal = ZERO       # ingreso sin IVA
    vat_costed: Decimal = ZERO
    cost: Decimal = ZERO
    fee_costed: Decimal = ZERO
    # Renglones sin costo:
    uncosted_sales: Decimal = ZERO
    uncosted_pieces: int = 0
    estimated_fees: int = 0          # pedidos con la comisión estimada

    @property
    def profit(self):
        return self.net_costed - self.cost - self.fee_costed

    @property
    def margin(self):
        if self.net_costed <= 0:
            return None
        return self.profit / self.net_costed


def _r(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _order_fee(order, settings):
    """Comisión del pedido: la real o, si falta, la estimada con Ajustes."""
    if order.mp_fee is not None:
        return order.mp_fee, False
    fee = (order.total * settings.mp_fee_percent / 100 + settings.mp_fee_fixed) * MP_VAT
    return _r(fee), True


def _add_order(totals, order, settings, vat_factor, product_of=None, per_product=None):
    """Suma un pedido a `totals` (y, si se pide, a cada producto de per_product)."""
    lines = [(item, item.unit_price * item.quantity) for item in order.items]
    sales = sum((amount for _, amount in lines), ZERO)
    fee, estimated = _order_fee(order, settings)

    totals.orders += 1
    totals.sales += sales
    totals.order_totals += order.total
    totals.shipping += order.shipping_cost - order.shipping_discount_amount
    totals.discounts += order.discount_amount + order.shipping_discount_amount
    totals.fee += fee
    totals.estimated_fees += int(estimated)

    for item, amount in lines:
        # La comisión del pedido, repartida entre sus renglones por lo que vende cada uno.
        line_fee = fee * amount / sales if sales > 0 else ZERO
        targets = [totals]
        if per_product is not None:
            product_id = product_of.get(item.variant_id)
            entry = per_product[product_id]
            entry["name"] = item.product_name  # el nombre del pedido más reciente que pase por aquí
            entry["totals"].sales += amount  # el total general ya sumó sus ventas arriba
            targets.append(entry["totals"])
        for target in targets:
            target.pieces += item.quantity
            if item.unit_cost is None:
                target.uncosted_sales += amount
                target.uncosted_pieces += item.quantity
                continue
            net = amount / vat_factor
            target.costed_sales += amount
            target.net_costed += net
            target.vat_costed += amount - net
            target.cost += item.unit_cost * item.quantity
            target.fee_costed += line_fee


def _summary(totals):
    margin = totals.margin
    return {
        "orders": totals.orders,
        "pieces": totals.pieces,
        "sales": _money(_r(totals.sales)),
        "shipping": _money(_r(totals.shipping)),
        "discounts": _money(_r(totals.discounts)),
        "fee": _money(_r(totals.fee)),
        "average_ticket": _money(_r(totals.order_totals / totals.orders)) if totals.orders else None,
        "costed_sales": _money(_r(totals.costed_sales)),
        "vat": _money(_r(totals.vat_costed)),
        "cost": _money(_r(totals.cost)),
        "fee_costed": _money(_r(totals.fee_costed)),
        "profit": _money(_r(totals.profit)),
        # De 0 a 1 como texto con 4 decimales ("0.3254"), o null sin renglones con costo.
        "margin": f"{margin:.4f}" if margin is not None else None,
        "uncosted_sales": _money(_r(totals.uncosted_sales)),
        "uncosted_pieces": totals.uncosted_pieces,
        "estimated_fees": totals.estimated_fees,
    }


def _sold_orders(start, end):
    """Pedidos vendidos (sin reembolso) con paid_at entre start (incluido) y end."""
    return db.session.scalars(
        select(Order)
        .where(
            Order.status.in_(SOLD_STATUSES),
            Order.refunded_at.is_(None),
            Order.paid_at >= start,
            Order.paid_at < end,
        )
        .options(selectinload(Order.items))
        .order_by(Order.paid_at, Order.id)
    ).all()


def _refunded(start, end):
    """Pedidos pagados en el periodo y reembolsados después (o cancelados con reembolso)."""
    count, amount = db.session.execute(
        select(func.count(), func.coalesce(func.sum(Order.total), 0)).where(
            Order.refunded_at.is_not(None),
            Order.paid_at >= start,
            Order.paid_at < end,
        )
    ).one()
    return {"count": count, "amount": _money(_r(Decimal(amount)))}


def _donations(start, end):
    rows = db.session.execute(
        select(Donation.amount, Donation.mp_fee).where(
            Donation.status == "paid",
            Donation.mp_status.not_in(("refunded", "charged_back")) | Donation.mp_status.is_(None),
            Donation.paid_at >= start,
            Donation.paid_at < end,
        )
    ).all()
    received = sum((amount for amount, _ in rows), ZERO)
    fee = sum((fee for _, fee in rows if fee is not None), ZERO)
    missing_fee = sum(1 for _, fee in rows if fee is None)
    return {
        "count": len(rows),
        "received": _money(_r(received)),
        "fee": _money(_r(fee)),
        "net": _money(_r(received - fee)),
        "missing_fee": missing_fee,
    }


def _to_attend():
    """Bloque "Para atender": no depende del periodo."""
    to_ship = db.session.scalar(
        select(func.count()).select_from(Order).where(Order.status == "paid", Order.refunded_at.is_(None))
    )
    active_variant = and_(ProductVariant.product_id == Product.id, ProductVariant.is_active.is_(True))
    sold_out, without_cost = db.session.execute(
        select(
            func.count().filter(exists().where(active_variant, ProductVariant.stock <= 0)),
            func.count().filter(exists().where(active_variant, ProductVariant.cost.is_(None))),
        )
        .select_from(Product)
        .where(Product.archived_at.is_(None))
    ).one()
    return {"to_ship": to_ship, "sold_out": sold_out, "without_cost": without_cost}


# ---------------------------------------------------------------------------
# Ruta
# ---------------------------------------------------------------------------

@admin_dashboard.route("/dashboard", methods=["GET"])
@admin_required
def dashboard():
    day_from, day_to = _period()
    length = (day_to - day_from).days + 1
    prev_to = day_from - timedelta(days=1)
    prev_from = prev_to - timedelta(days=length - 1)

    settings = db.session.get(StoreSettings, 1)
    if settings is None:
        raise APIException("Faltan los ajustes de la tienda.", status_code=500)
    vat_factor = 1 + settings.vat_rate / 100

    start, end = _start_of(day_from), _start_of(day_to + timedelta(days=1))
    prev_start = _start_of(prev_from)

    orders = _sold_orders(start, end)
    previous_orders = _sold_orders(prev_start, start)

    # Producto de cada variante vendida (para juntar las variantes de un producto).
    variant_ids = {item.variant_id for order in orders for item in order.items}
    product_of = dict(
        db.session.execute(
            select(ProductVariant.id, ProductVariant.product_id).where(ProductVariant.id.in_(variant_ids))
        ).all()
    ) if variant_ids else {}

    granularity = _granularity(day_from, day_to)
    starts = _bucket_starts(day_from, day_to, granularity)
    buckets = {s: Totals() for s in starts}
    current = Totals()
    per_product = defaultdict(lambda: {"name": "", "totals": Totals()})

    for order in orders:
        paid_day = order.paid_at.astimezone(MEXICO).date()
        _add_order(current, order, settings, vat_factor, product_of, per_product)
        _add_order(buckets[_bucket_start(paid_day, granularity)], order, settings, vat_factor)

    previous = Totals()
    for order in previous_orders:
        _add_order(previous, order, settings, vat_factor)

    top = sorted(
        per_product.items(),
        key=lambda pair: (-pair[1]["totals"].sales, pair[1]["name"]),
    )[:TOP_PRODUCTS]

    return jsonify({
        "from": day_from.isoformat(),
        "to": day_to.isoformat(),
        "previous": {"from": prev_from.isoformat(), "to": prev_to.isoformat(), **_summary(previous)},
        "today": today_in_mexico().isoformat(),
        "granularity": granularity,
        "settings": {
            "vat_rate": f"{settings.vat_rate:.2f}",
            "vat_confirmed": settings.vat_confirmed,
            "min_margin": settings.min_margin,
        },
        "summary": _summary(current),
        "buckets": [
            {"start": s.isoformat(), "end": _bucket_end(s, granularity, day_to).isoformat(), **_summary(buckets[s])}
            for s in starts
        ],
        "top_products": [
            {
                "id": product_id,
                "name": entry["name"],
                "pieces": entry["totals"].pieces,
                "sales": _money(_r(entry["totals"].sales)),
                "margin": f"{entry['totals'].margin:.4f}" if entry["totals"].margin is not None else None,
                "uncosted_pieces": entry["totals"].uncosted_pieces,
            }
            for product_id, entry in top
        ],
        "refunded": _refunded(start, end),
        "donations": _donations(start, end),
        "previous_donations": _donations(prev_start, start),
        "to_attend": _to_attend(),
    })
