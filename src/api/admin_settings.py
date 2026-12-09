"""
Ajustes de la tienda en el panel (tarea 6.1): /admin/ajustes.

  GET /api/admin/settings   los ajustes
  PUT /api/admin/settings   guardarlos (todos juntos)

Son los datos de la calculadora de precio y margen: la tasa de IVA (los
precios de la tienda ya la incluyen), la comisión de Mercado Pago (porcentaje
y cuota fija; Mercado Pago cobra además IVA sobre su comisión) y el margen
mínimo, por debajo del cual el panel marca el margen como bajo. No cambian lo
que se cobra: el margen se calcula en el navegador del panel con estos datos
(utils/margin.js), porque se actualiza mientras se escribe el precio o el costo.

Con @admin_required (sesión de administración y, en PUT, la cabecera
X-CSRF-TOKEN), solo JSON. Cada cambio deja su renglón en el historial del
panel ("settings.update"), en la misma transacción (admin_activity.record).
"""
from decimal import Decimal, InvalidOperation

from flask import Blueprint, jsonify, request
from sqlalchemy import select

from api import admin_activity
from api.auth import admin_required
from api.models import StoreSettings, db
from api.utils import APIException

admin_settings = Blueprint("admin_settings", __name__)

SETTINGS_ID = 1  # una sola fila (CHECK single_row)

# Límites, los mismos que los CHECK de models.py.
VAT_MAX = Decimal("100")
FEE_PERCENT_MAX = Decimal("20")
FEE_FIXED_MAX = Decimal("1000")
MIN_MARGIN_MAX = 90

INVALID_DATA = "Revisa los datos marcados."


def _json_body():
    # Solo JSON, como en el resto del panel: un formulario de otra web no puede mandarlo.
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIException("Faltan los datos de la petición.", status_code=400)
    return data


def _decimal(raw, maximum):
    """Número de 0 a `maximum` con 2 decimales como máximo (texto o número), o None."""
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        return None
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or value > maximum or value.as_tuple().exponent < -2:
        return None
    return value.quantize(Decimal("0.01"))


def _whole(raw, maximum):
    """Entero de 0 a `maximum` (número o texto de dígitos), o None."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, str) and raw.strip().isdigit() and len(raw.strip()) <= 3:
        raw = int(raw.strip())
    if not isinstance(raw, int) or raw < 0 or raw > maximum:
        return None
    return raw


def _settings(lock=False):
    """La fila de ajustes. La crea la migración; si faltara (una base hecha sin
    migraciones), se crea con los valores de inicio."""
    query = select(StoreSettings).where(StoreSettings.id == SETTINGS_ID)
    if lock:
        query = query.with_for_update()
    settings = db.session.scalar(query)
    if settings is None:
        settings = StoreSettings(
            id=SETTINGS_ID,
            vat_rate=Decimal("16.00"),
            vat_confirmed=False,
            mp_fee_percent=Decimal("3.49"),
            mp_fee_fixed=Decimal("4.00"),
            min_margin=20,
        )
        db.session.add(settings)
        db.session.flush()
    return settings


def settings_json(settings):
    # Importes y porcentajes como texto, como el resto del panel (sin perder centavos).
    return {
        "vat_rate": f"{settings.vat_rate:.2f}",
        "vat_confirmed": settings.vat_confirmed,
        "mp_fee_percent": f"{settings.mp_fee_percent:.2f}",
        "mp_fee_fixed": f"{settings.mp_fee_fixed:.2f}",
        "min_margin": settings.min_margin,
        "updated_at": settings.updated_at.isoformat() if settings.updated_at else None,
    }


@admin_settings.route("/settings", methods=["GET"])
@admin_required
def get_settings():
    settings = _settings()
    db.session.commit()  # por si se acaba de crear la fila
    return jsonify({"settings": settings_json(settings)})


def _validated(data):
    errors = {}
    vat_rate = _decimal(data.get("vat_rate"), VAT_MAX)
    if vat_rate is None:
        errors["vat_rate"] = "Escribe una tasa de 0 a 100, con 2 decimales como máximo (16 = 16 %)."
    vat_confirmed = data.get("vat_confirmed")
    if not isinstance(vat_confirmed, bool):
        errors["vat_confirmed"] = "Este dato no es válido."
    mp_fee_percent = _decimal(data.get("mp_fee_percent"), FEE_PERCENT_MAX)
    if mp_fee_percent is None:
        errors["mp_fee_percent"] = "Escribe un porcentaje de 0 a 20, con 2 decimales como máximo."
    mp_fee_fixed = _decimal(data.get("mp_fee_fixed"), FEE_FIXED_MAX)
    if mp_fee_fixed is None:
        errors["mp_fee_fixed"] = "Escribe una cuota de 0 a 1,000.00, con 2 decimales como máximo."
    min_margin = _whole(data.get("min_margin"), MIN_MARGIN_MAX)
    if min_margin is None:
        errors["min_margin"] = "Escribe un número entero de 0 a 90."
    if errors:
        raise APIException(INVALID_DATA, status_code=400, payload={"errors": errors})
    return {
        "vat_rate": vat_rate,
        "vat_confirmed": vat_confirmed,
        "mp_fee_percent": mp_fee_percent,
        "mp_fee_fixed": mp_fee_fixed,
        "min_margin": min_margin,
    }


@admin_settings.route("/settings", methods=["PUT"])
@admin_required
def update_settings():
    fields = _validated(_json_body())
    # Fila bloqueada: si dos cuentas guardan a la vez, cada renglón del
    # historial tiene el antes y el después correctos.
    settings = _settings(lock=True)
    before = admin_activity.settings_snapshot(settings)
    for key, value in fields.items():
        setattr(settings, key, value)
    changes = admin_activity.diff(before, admin_activity.settings_snapshot(settings))
    if changes:  # guardar sin cambiar nada no deja renglón
        admin_activity.record("settings.update", None, None, "Ajustes", changes)
    db.session.commit()
    db.session.refresh(settings)
    return jsonify({
        "settings": settings_json(settings),
        "message": "Ajustes guardados." if changes else "No había cambios que guardar.",
    })
