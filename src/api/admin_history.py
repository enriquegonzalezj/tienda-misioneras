"""
Pantalla Historial del panel (tarea 8.9).

  GET /api/admin/activity   lista, 25 por página, de lo más reciente a lo más viejo

Lo escribe admin_activity.record() (desde cada ruta del panel y el login); aquí
solo se lee. Va en un archivo aparte de admin_activity.py porque auth.py
importa record() y este archivo importa admin_required de auth.py: juntos
serían una importación circular.

Filtros (en la dirección de la pantalla, como Pedidos y Donativos):
  user    id de una cuenta de administración
  area    products, orders, categories, shipping, campaigns, settings, reports o sessions
  from    día (AAAA-MM-DD, hora del centro de México), incluido
  to      día (AAAA-MM-DD, hora del centro de México), incluido
  offset

Nunca sale el correo de las cuentas: solo su nombre. Sin ruta para cambiar ni
borrar renglones.
"""
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request
from sqlalchemy import exists, func, or_, select

from api.auth import admin_required
from api.models import AdminActivity, Campaign, Order, Product, User, db
from api.utils import APIException

admin_history = Blueprint("admin_history", __name__)

PAGE_SIZE = 25  # como Pedidos y Donativos
MAX_OFFSET = 100_000
MEXICO = ZoneInfo("America/Mexico_City")

# Qué dice cada acción en pantalla. Una acción nueva sin texto aquí sale con su
# nombre técnico (la pantalla no se rompe).
ACTION_LABELS = {
    "session.login": "Entrada al panel",
    "product.create": "Producto creado",
    "product.update": "Producto editado",
    "product.quick_edit": "Edición rápida en el Inventario",
    "product.delete": "Producto borrado",
    "product.archive": "Producto archivado",
    "product.unarchive": "Producto desarchivado",
    "image.add": "Foto agregada",
    "image.update": "Texto alternativo de una foto",
    "image.move": "Foto cambiada de lugar",
    "image.delete": "Foto quitada",
    "category.create": "Categoría creada",
    "category.update": "Categoría editada",
    "category.move": "Categoría cambiada de lugar",
    "category.delete": "Categoría borrada",
    "category_image.set": "Imagen de la tarjeta puesta",
    "category_image.delete": "Imagen de la tarjeta quitada",
    "shipping.create": "Paquetería creada",
    "shipping.update": "Paquetería editada",
    "shipping.move": "Paquetería cambiada de lugar",
    "shipping.delete": "Paquetería borrada",
    "campaign.create": "Campaña creada",
    "campaign.update": "Campaña editada",
    "campaign.delete": "Campaña borrada",
    "order.status": "Estado del pedido",
    "order.tracking": "Número de guía",
    "order.cancel": "Pedido cancelado",
    "settings.update": "Ajustes cambiados",
    "report.download": "Informe de ventas descargado",
}

# Filtro "area" -> prefijos de acción.
AREAS = {
    "products": ("product.", "image."),
    "orders": ("order.",),
    "categories": ("category.", "category_image."),
    "shipping": ("shipping.",),
    "campaigns": ("campaign.",),
    "settings": ("settings.",),
    "reports": ("report.",),
    "sessions": ("session.",),
}
AREA_OF_PREFIX = {prefix: area for area, prefixes in AREAS.items() for prefix in prefixes}


def _area(action):
    for prefix, area in AREA_OF_PREFIX.items():
        if action.startswith(prefix):
            return area
    return None


def _account_name(user):
    name = f"{user.first_name} {user.last_name}".strip()
    return name or f"Cuenta {user.id}"


def _int_arg(name):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return None
    if not raw.isdigit() or len(raw) > 9:
        raise APIException(f"El parámetro {name} no es válido.", status_code=400)
    return int(raw)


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


def _existing(model, ids):
    if not ids:
        return set()
    return set(db.session.scalars(select(model.id).where(model.id.in_(ids))))


REPORT_PERIOD = re.compile(r"^(\d{4}-\d{2}-\d{2}) a (\d{4}-\d{2}-\d{2})$")


def _report_link(item):
    """Informe descargado (tarea 6.4): el Resumen con el mismo periodo."""
    for change in item.details or []:
        match = REPORT_PERIOD.match(str(change.get("after", ""))) if isinstance(change, dict) else None
        if match:
            return f"/admin?desde={match[1]}&hasta={match[2]}"
    return "/admin"


def _links(items):
    """Enlace al panel de lo que todavía existe (un producto borrado no lleva)."""
    wanted = {"product": set(), "campaign": set(), "order": set()}
    for item in items:
        if item.target_type in wanted and item.target_id is not None:
            wanted[item.target_type].add(item.target_id)
    alive = {
        "product": _existing(Product, wanted["product"]),
        "campaign": _existing(Campaign, wanted["campaign"]),
        "order": _existing(Order, wanted["order"]),
    }
    links = {}
    for item in items:
        if item.target_type == "product" and item.target_id in alive["product"]:
            links[item.id] = f"/admin/productos/{item.target_id}"
        elif item.target_type == "campaign" and item.target_id in alive["campaign"]:
            links[item.id] = f"/admin/campanas/{item.target_id}"
        elif item.target_type == "order" and item.target_id in alive["order"]:
            links[item.id] = f"/admin/pedidos/{item.target_id}"
        elif item.target_type == "category" and not item.action.endswith(".delete"):
            links[item.id] = "/admin/categorias"
        elif item.target_type == "shipping_method" and not item.action.endswith(".delete"):
            links[item.id] = "/admin/envios"
        elif item.action.startswith("settings."):
            links[item.id] = "/admin/ajustes"
        elif item.action.startswith("report."):
            links[item.id] = _report_link(item)
    return links


@admin_history.route("/activity", methods=["GET"])
@admin_required
def list_activity():
    conditions = []
    user_id = _int_arg("user")
    if user_id is not None:
        conditions.append(AdminActivity.user_id == user_id)
    area = request.args.get("area") or ""
    if area:
        if area not in AREAS:
            raise APIException("El tipo de cambio no es válido.", status_code=400)
        conditions.append(or_(*(AdminActivity.action.startswith(p) for p in AREAS[area])))
    day_from = _day_arg("from")
    day_to = _day_arg("to")
    if day_from and day_to and day_to < day_from:
        raise APIException("La fecha final es anterior a la inicial.", status_code=400)
    if day_from:
        conditions.append(AdminActivity.created_at >= _start_of(day_from))
    if day_to:
        conditions.append(AdminActivity.created_at < _start_of(day_to + timedelta(days=1)))
    offset = _int_arg("offset") or 0
    if offset > MAX_OFFSET:
        raise APIException("El parámetro offset no es válido.", status_code=400)

    total = db.session.scalar(select(func.count()).select_from(AdminActivity).where(*conditions))
    items = db.session.scalars(
        select(AdminActivity)
        .where(*conditions)
        .order_by(AdminActivity.created_at.desc(), AdminActivity.id.desc())
        .limit(PAGE_SIZE)
        .offset(offset)
    ).all()

    # Para el filtro: las cuentas de administración (también las desactivadas
    # que tienen renglones, para poder ver lo que hicieron).
    accounts = db.session.scalars(
        select(User)
        .where(or_(
            (User.role == "admin") & User.is_active.is_(True),
            exists().where(AdminActivity.user_id == User.id),
        ))
        .order_by(User.id)
    ).all()
    names = {user.id: _account_name(user) for user in accounts}

    links = _links(items)
    return jsonify({
        "total": total,
        "limit": PAGE_SIZE,
        "offset": offset,
        "accounts": [{"id": u.id, "name": names[u.id], "is_active": u.is_active} for u in accounts],
        "items": [
            {
                "id": item.id,
                "created_at": item.created_at.isoformat(),
                "account": {"id": item.user_id, "name": names.get(item.user_id, f"Cuenta {item.user_id}")},
                "action": item.action,
                "action_label": ACTION_LABELS.get(item.action, item.action),
                "area": _area(item.action),
                "target_label": item.target_label,
                "link": links.get(item.id),
                "details": item.details or [],
            }
            for item in items
        ],
    })
