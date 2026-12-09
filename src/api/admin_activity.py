"""
Historial del panel (tarea 8.9): qué cuenta hizo qué y cuándo.

Cada ruta del panel que cambia algo llama a record() justo antes de su commit,
así el renglón se guarda en la misma transacción que el cambio: si el cambio
falla, no queda un renglón falso, y si se guarda, el renglón también. Entrar al
panel deja un renglón "session.login" (auth.py).

Decisiones de Enrique (9 dic):
- Se guarda para siempre y el panel solo lo lee: no hay ninguna ruta que lo
  cambie o lo borre.
- Cada renglón dice qué cambió, con el antes y el después (precio, existencias,
  estado...). Del texto de las descripciones, la guía de un pedido o los colores
  de muestra solo queda que cambiaron, sin su contenido.
- Nunca datos de clientes: de un pedido, solo el folio. Nunca contraseñas.
- Las cuentas se identifican por su id (y en pantalla por su nombre), nunca por
  el correo. merch es una cuenta compartida: lo que se haga con ella sale como
  la misma cuenta, sin distinguir quién la usaba.

Las fotos (snapshots) de cada cosa son diccionarios ordenados
{clave: (etiqueta, valor, oculto)}; diff() compara dos y arma la lista de
cambios. Los productos traen además sus variantes por id, para decir "variante
nueva" o "variante quitada" en lugar de un cambio por cada campo.
"""
from flask import g
from sqlalchemy.exc import IntegrityError

from api.models import AdminActivity, Category, db
from api.utils import APIException

MAX_DETAILS = 40  # cambios por renglón; si hay más, se anota cuántos faltan
LABEL_MAX = 200  # el largo de la columna target_label

BUSY = "No se pudo guardar porque otro cambio se hizo al mismo tiempo. Recarga la página e inténtalo de nuevo."


# ---------------------------------------------------------------------------
# Formato de los valores (texto: así se ve igual en el panel que en la base)
# ---------------------------------------------------------------------------

def money(value):
    return None if value is None else f"${value:,.2f}"


def yes_no(value):
    return "Sí" if value else "No"


def text(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


# ---------------------------------------------------------------------------
# Escribir un renglón
# ---------------------------------------------------------------------------

def record(action, target_type=None, target=None, label=None, details=None, user=None):
    """Añade un renglón a la sesión (no hace commit: lo hace la ruta).

    target es el objeto (producto, pedido...). Si todavía no tiene id (se acaba
    de crear), se hace flush para conocerlo; si la base lo rechaza (dos guardados
    a la vez con el mismo nombre), 409 como en el resto del panel.
    user: la cuenta que entra al panel (login); en las demás rutas, la que guardó
    admin_required en g.
    """
    user_id = user.id if user is not None else g.admin_user_id
    target_id = None
    if target is not None:
        target_id = target.id
        if target_id is None:
            try:
                db.session.flush()
            except IntegrityError:
                db.session.rollback()
                raise APIException(BUSY, status_code=409) from None
            target_id = target.id
    if details is not None and len(details) > MAX_DETAILS:
        details = details[:MAX_DETAILS] + [{"more": len(details) - MAX_DETAILS}]
    db.session.add(AdminActivity(
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        target_label=label[:LABEL_MAX] if label else None,
        details=details or None,
    ))


# ---------------------------------------------------------------------------
# Comparar
# ---------------------------------------------------------------------------

def diff(before, after):
    """Lista de cambios entre dos fotos {clave: (etiqueta, valor, oculto)}.
    Las claves que solo están en una foto (una opción que aparece) cuentan como
    cambio de vacío a valor."""
    changes = []
    for key in list(before) + [k for k in after if k not in before]:
        label, old, hidden = before.get(key, (None, None, False))
        new_label, new, new_hidden = after.get(key, (label, None, hidden))
        if old == new:
            continue
        label = new_label or label
        if hidden or new_hidden:
            changes.append({"field": label, "changed": True})
        else:
            changes.append({"field": label, "before": old, "after": new})
    return changes


# ---------------------------------------------------------------------------
# Productos
# ---------------------------------------------------------------------------

def _variant_label(product, variant):
    """SKU y valores en el orden de las opciones: "1004-01 (Azul / M)"."""
    position = {option.id: option.position for option in product.options}
    values = sorted(variant.option_values, key=lambda v: (position.get(v.option_id, 0), v.option_id))
    names = " / ".join(v.value for v in values)
    return f"{variant.sku} ({names})" if names else variant.sku


def product_snapshot(product):
    """(campos, variantes) del producto tal como está en la sesión."""
    category = db.session.get(Category, product.category_id) if product.category_id else None
    options = " · ".join(
        f"{option.name}: {', '.join(v.value for v in option.values)}" for option in product.options
    )
    # Solo los valores con color: agregar una talla no cuenta como cambio de color.
    swatches = tuple(
        (v.value, v.swatch_hex) for option in product.options for v in option.values if v.swatch_hex
    )
    fields = {
        "name": ("Nombre", text(product.name), False),
        "slug": ("Dirección", text(product.slug), False),
        "subtitle": ("Subtítulo", text(product.subtitle), False),
        "card_subtitle": ("Subtítulo de la tarjeta", text(product.card_subtitle), False),
        "description": ("Descripción", text(product.description), True),
        "seo_description": ("Descripción para Google", text(product.seo_description), True),
        "category": ("Categoría", category.name if category else None, False),
        "is_active": ("Activo", yes_no(product.is_active), False),
        "is_featured": ("Destacado", yes_no(product.is_featured), False),
        "options": ("Opciones", options or None, False),
        "swatches": ("Colores de muestra", swatches, True),
    }
    variants = {}
    for variant in product.variants:
        variants[variant.id] = (_variant_label(product, variant), {
            "sku": ("SKU", text(variant.sku), False),
            "price": ("Precio", money(variant.price), False),
            "cost": ("Costo", money(variant.cost), False),
            "stock": ("Existencias", str(variant.stock), False),
            "is_active": ("Activa", yes_no(variant.is_active), False),
        })
    return fields, variants


def _variant_summary(fields):
    return ", ".join(
        f"{label.lower()} {value}" for key, (label, value, _hidden) in fields.items()
        if key in ("price", "stock") and value is not None
    )


def product_diff(before, after):
    """Cambios del producto: primero sus campos y después variante por variante."""
    before_fields, before_variants = before
    after_fields, after_variants = after
    changes = diff(before_fields, after_fields)
    for variant_id, (label, fields) in after_variants.items():
        if variant_id not in before_variants:
            changes.append({"field": f"Variante nueva {label}", "after": _variant_summary(fields)})
            continue
        old_label, old_fields = before_variants[variant_id]
        for change in diff(old_fields, fields):
            change["field"] = f"{old_label} · {change['field']}"
            changes.append(change)
    for variant_id, (label, fields) in before_variants.items():
        if variant_id not in after_variants:
            changes.append({"field": f"Variante quitada {label}", "before": _variant_summary(fields)})
    return changes


def product_created(product):
    """Resumen al crear: categoría y cuántas variantes (no la lista entera)."""
    fields, variants = product_snapshot(product)
    return [
        {"field": "Categoría", "after": fields["category"][1]},
        {"field": "Variantes", "after": str(len(variants))},
    ]


# ---------------------------------------------------------------------------
# Categorías, paqueterías y campañas
# ---------------------------------------------------------------------------

def category_snapshot(category):
    parent = db.session.get(Category, category.parent_id) if category.parent_id else None
    return {
        "name": ("Nombre", text(category.name), False),
        "slug": ("Dirección", text(category.slug), False),
        "parent": ("Categoría principal", parent.name if parent else None, False),
        "card_text": ("Texto de la tarjeta", text(category.card_text), False),
        "seo_description": ("Descripción para Google", text(category.seo_description), True),
    }


def shipping_snapshot(method):
    return {
        "name": ("Nombre", text(method.name), False),
        "price": ("Precio", money(method.price), False),
        "delivery_time": ("Plazo estimado", text(method.delivery_time), False),
        "is_active": ("Activa", yes_no(method.is_active), False),
    }


def percent(value):
    """16.00 -> "16 %"; 3.49 -> "3.49 %" (sin ceros de sobra)."""
    if value is None:
        return None
    number = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{number} %"


def settings_snapshot(settings):
    """Ajustes de la tienda (tarea 6.1): IVA, comisión de Mercado Pago y margen mínimo."""
    return {
        "vat_rate": ("Tasa de IVA", percent(settings.vat_rate), False),
        "vat_confirmed": ("Tasa de IVA confirmada", yes_no(settings.vat_confirmed), False),
        "mp_fee_percent": ("Comisión de Mercado Pago", percent(settings.mp_fee_percent), False),
        "mp_fee_fixed": ("Cuota fija de Mercado Pago", money(settings.mp_fee_fixed), False),
        "min_margin": ("Margen mínimo", percent(settings.min_margin), False),
    }


AUDIENCE_WORDS = {"customers": "Solo con cuenta", "everyone": "Todo el público"}
SCOPE_WORDS = {"store": "Toda la tienda", "selected": "Productos seleccionados"}


MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
          "septiembre", "octubre", "noviembre", "diciembre")


def _percent(value):
    return None if value is None else f"{value} %"


def _date(value):
    return None if value is None else f"{value.day} de {MONTHS[value.month - 1]} de {value.year}"


def campaign_snapshot(campaign):
    items = list(campaign.items)
    fixed = sorted((item.variant_id, str(item.fixed_price)) for item in items if item.fixed_price is not None)
    return {
        "name": ("Nombre", text(campaign.name), False),
        "start_date": ("Inicio", _date(campaign.start_date), False),
        "end_date": ("Fin", _date(campaign.end_date), False),
        "audience": ("Público", AUDIENCE_WORDS.get(campaign.audience), False),
        "scope": ("Alcance", SCOPE_WORDS.get(campaign.scope), False),
        "discount_percent": ("Descuento en productos", _percent(campaign.discount_percent), False),
        "shipping_discount_percent": ("Descuento en el envío", _percent(campaign.shipping_discount_percent), False),
        "is_active": ("Activa", yes_no(campaign.is_active), False),
        "variant_count": ("Variantes incluidas", str(len(items)), False),
        "variants": ("Variantes incluidas", tuple(sorted(item.variant_id for item in items)), True),
        "fixed_prices": ("Precios fijos", tuple(fixed), True),
    }


def campaign_diff(before, after):
    changes = diff(before, after)
    # Si cambió cuántas variantes entran, ya se ve el número: sobra el "cambió".
    if before["variant_count"][1] != after["variant_count"][1]:
        changes = [c for c in changes if not (c["field"] == "Variantes incluidas" and c.get("changed"))]
    return changes
