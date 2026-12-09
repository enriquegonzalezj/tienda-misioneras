"""
Acceso seguro (tarea 1.5): sesión con JWT en cookies, registro, inicio y cierre
de sesión, recuperación de contraseña y decoradores para proteger rutas por rol.
Tarea 5.2: el enlace de recuperación llega por correo (emails.py).
Tarea 4.4: crear la cuenta con los datos de un pedido (register-from-order).
Tarea 8.9: admin_required apunta qué cuenta hace cada cambio del panel y el
login de una cuenta de administración deja un renglón en el historial.

Las rutas cuelgan de /api/auth (ver app.py). Los textos que ve la persona no
marcan género: también compran hombres y puede haber administradores.
"""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    current_user,
    get_current_user,
    get_jwt,
    jwt_required,
    set_access_cookies,
    unset_jwt_cookies,
    verify_jwt_in_request,
)
from flask_jwt_extended.exceptions import JWTExtendedException
from jwt.exceptions import PyJWTError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from api import emails
from api.admin_activity import record as record_activity
from api.limiter import email_key, failed_login, limiter
from api.models import Address, Order, PasswordResetToken, User, db
from api.passwords import (
    ADMIN_MIN_LENGTH,
    CUSTOMER_MIN_LENGTH,
    MAX_LENGTH,
    hash_password,
    password_problem,
    verify_password,
)
from api.utils import APIException

auth = Blueprint("auth", __name__)
jwt = JWTManager()

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Si al token le queda menos que esto, se renueva en la respuesta (opción A).
REFRESH_WHEN_LESS_THAN = timedelta(minutes=30)
# Un enlace de recuperación vale 1 hora y una sola vez.
RESET_LINK_LIFETIME = timedelta(hours=1)
# Mismo mensaje exista o no la cuenta: así nadie averigua qué correos están registrados.
FORGOT_PASSWORD_MESSAGE = (
    "Si hay una cuenta con ese correo, te enviamos un enlace para crear una contraseña nueva. "
    "Revisa también la carpeta de spam."
)


# ---------- Cómo se relaciona el token con la cuenta ----------

def _password_fingerprint(user):
    # Huella corta del hash de la contraseña. Va dentro del token: si la contraseña
    # cambia (recuperación, paso 6), la huella ya no coincide y todas las sesiones
    # abiertas dejan de valer, sin tabla extra.
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


@jwt.user_identity_loader
def _identity(user):
    # En el token solo va el id, como texto (PyJWT exige que "sub" sea texto).
    return str(user.id)


@jwt.additional_claims_loader
def _claims(user):
    return {"pwd": _password_fingerprint(user)}


@jwt.user_lookup_loader
def _load_user(_jwt_header, jwt_data):
    # En cada petición se busca la cuenta en la base. Así, desactivar una cuenta
    # o cambiar su contraseña cierra sus sesiones al momento.
    user = db.session.get(User, int(jwt_data["sub"]))
    if user is None or not user.is_active:
        return None
    if jwt_data.get("pwd") != _password_fingerprint(user):
        return None
    return user


# ---------- Respuestas de error en español (por defecto salen en inglés) ----------

def _session_error(message="Inicia sesión para continuar."):
    response = jsonify({"message": message})
    unset_jwt_cookies(response)
    return response, 401


@jwt.unauthorized_loader
def _no_session(reason):
    if "CSRF" in reason:
        return jsonify({"message": "No se pudo confirmar la petición. Recarga la página e inténtalo de nuevo."}), 401
    return _session_error()


@jwt.invalid_token_loader
def _invalid_session(_reason):
    return _session_error()


@jwt.expired_token_loader
def _expired_session(_jwt_header, _jwt_data):
    return _session_error("Tu sesión terminó. Vuelve a iniciar sesión.")


@jwt.user_lookup_error_loader
def _account_gone(_jwt_header, _jwt_data):
    return _session_error()


# ---------- Renovación automática mientras se usa (opción A) ----------

@auth.after_app_request
def refresh_expiring_session(response):
    # Patrón documentado de flask-jwt-extended: si la petición traía una sesión
    # válida y le queda poco, se manda una cookie nueva con otra hora.
    # Tras 1 h sin peticiones, la sesión caduca y hay que volver a entrar.
    try:
        expires_at = get_jwt()["exp"]
    except (RuntimeError, KeyError):
        return response  # la petición no traía sesión (o es logout)
    if current_user is None:
        return response
    if datetime.now(timezone.utc) + REFRESH_WHEN_LESS_THAN > datetime.fromtimestamp(expires_at, timezone.utc):
        set_access_cookies(response, create_access_token(identity=current_user))
    return response


# ---------- Decoradores para proteger rutas ----------

def admin_required(fn):
    """La ruta exige sesión con rol de administración."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        verify_jwt_in_request()
        if current_user.role != "admin":
            raise APIException("No tienes permiso para hacer esto.", status_code=403)
        # Para el historial (tarea 8.9): se guarda el id ahora porque algunas
        # rutas hacen rollback a mitad (las fotos) y current_user tendría que
        # volver a la base para leerlo.
        g.admin_user_id = current_user.id
        return fn(*args, **kwargs)
    return wrapper


def customer_required(fn):
    """La ruta exige sesión de cliente. Cada ruta devuelve solo los datos de
    current_user, nunca los de un id que llegue en la URL."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        verify_jwt_in_request()
        if current_user.role != "customer":
            raise APIException("Esta sección es solo para cuentas de cliente.", status_code=403)
        return fn(*args, **kwargs)
    return wrapper


def optional_customer():
    """La cuenta de cliente con sesión, o None, para las rutas públicas que
    cambian algo si hay cuenta (pagar, y los precios de las campañas "Solo
    clientas con cuenta"). Nunca exige sesión: una cookie vencida, sin CSRF o
    de una cuenta cuya contraseña cambió no da error, se trata como invitada.
    Una sesión de administración también cuenta como invitada."""
    try:
        if verify_jwt_in_request(optional=True) is None:
            return None  # sin cookie de sesión
    except (JWTExtendedException, PyJWTError):
        return None
    # get_current_user y no current_user: current_user es un intermediario
    # (proxy) que nunca es None aunque no haya cuenta detrás.
    user = get_current_user()
    if user is None or user.role != "customer":
        return None
    return user


# ---------- Utilidades de las rutas ----------

def _json_body():
    # Solo se acepta JSON: un formulario de otra web no puede mandarlo sin permiso.
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIException("Faltan los datos de la petición.", status_code=400)
    return data


def _text(data, field):
    value = data.get(field)
    return value.strip() if isinstance(value, str) else ""


def _user_json(user):
    # Nunca se devuelve password_hash.
    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": user.phone,
        "role": user.role,
    }


# ---------- Rutas ----------

@auth.route("/register", methods=["POST"])
# Por IP y contando todos los intentos: frena la creación masiva de cuentas y a
# quien use el aviso de correo repetido para averiguar qué correos existen.
# 20 por hora deja registrarse a un grupo que comparte la wifi de un evento.
@limiter.limit("20 per hour")
def register():
    """Crea una cuenta de cliente y deja la sesión iniciada. El rol siempre es
    customer, aunque el navegador mande otro."""
    data = _json_body()
    email = _text(data, "email").lower()
    first_name = _text(data, "first_name")
    last_name = _text(data, "last_name")
    phone = re.sub(r"[\s\-().]", "", _text(data, "phone"))
    password = data.get("password") if isinstance(data.get("password"), str) else ""

    errors = {}
    if not EMAIL_PATTERN.match(email) or len(email) > 254:
        errors["email"] = "Escribe un correo válido."
    if not first_name or len(first_name) > 80:
        errors["first_name"] = "Escribe tu nombre (hasta 80 caracteres)."
    if not last_name or len(last_name) > 80:
        errors["last_name"] = "Escribe tus apellidos (hasta 80 caracteres)."
    if phone and not re.fullmatch(r"[0-9]{10}", phone):
        errors["phone"] = "El teléfono debe tener 10 dígitos."
    problem = password_problem(password, CUSTOMER_MIN_LENGTH, email=email)
    if problem:
        errors["password"] = problem
    if data.get("privacy_accepted") is not True:
        errors["privacy_accepted"] = "Para crear la cuenta hay que aceptar el aviso de privacidad."
    if errors:
        raise APIException("Revisa los datos marcados.", status_code=400, payload={"errors": errors})

    if db.session.scalar(select(User).where(User.email == email)):
        raise APIException(
            "Ya existe una cuenta con ese correo. Inicia sesión o recupera tu contraseña.",
            status_code=409,
        )

    user = User(
        email=email,
        password_hash=hash_password(password),
        role="customer",
        first_name=first_name,
        last_name=last_name,
        phone=phone or None,
        is_active=True,
        privacy_accepted_at=datetime.now(timezone.utc),
    )
    db.session.add(user)
    db.session.commit()

    response = jsonify({"user": _user_json(user)})
    set_access_cookies(response, create_access_token(identity=user))
    return response, 201


@auth.route("/register-from-order", methods=["POST"])
# Mismo límite que el registro normal, por IP y contando todos los intentos.
@limiter.limit("20 per hour")
def register_from_order():
    """Crea la cuenta al final del pago (tarea 4.4) con los datos del pedido más
    una contraseña, enlaza ese pedido y deja la sesión iniciada.

    Nombre, correo, teléfono y dirección salen del pedido, nunca del navegador:
    quien tiene el enlace del pedido es quien escribió esos datos. Se enlaza solo
    ese pedido; los pedidos viejos con el mismo correo no, porque el correo no
    está verificado y alguien podría quedarse con pedidos ajenos."""
    data = _json_body()
    token = data.get("token") if isinstance(data.get("token"), str) else ""
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    not_found = APIException("Pedido no encontrado.", status_code=404)

    if not token or len(token) > 64:
        raise not_found
    # Bloqueado: si llegan dos peticiones a la vez, la segunda ya lo ve enlazado.
    order = db.session.scalar(select(Order).where(Order.access_token == token).with_for_update())
    if order is None:
        raise not_found
    if order.user_id is not None:
        db.session.rollback()
        raise APIException("Este pedido ya está en una cuenta. Inicia sesión para verlo.", status_code=409)
    if db.session.scalar(select(User.id).where(User.email == order.email)) is not None:
        db.session.rollback()
        raise APIException(
            "Ya existe una cuenta con ese correo. Inicia sesión o recupera tu contraseña.",
            status_code=409,
        )

    errors = {}
    problem = password_problem(password, CUSTOMER_MIN_LENGTH, email=order.email)
    if problem:
        errors["password"] = problem
    if data.get("privacy_accepted") is not True:
        errors["privacy_accepted"] = "Para crear la cuenta hay que aceptar el aviso de privacidad."
    if errors:
        db.session.rollback()
        raise APIException("Revisa los datos marcados.", status_code=400, payload={"errors": errors})

    user = User(
        email=order.email,
        password_hash=hash_password(password),
        role="customer",
        first_name=order.first_name,
        last_name=order.last_name,
        phone=order.phone,
        is_active=True,
        privacy_accepted_at=datetime.now(timezone.utc),
    )
    # Si en el pedido recibía la misma persona con su teléfono, la dirección
    # guardada queda "la recibe la titular" (quien recibe vacío; ver Address).
    same_person = (
        order.shipping_recipient_name == f"{order.first_name} {order.last_name}"
        and order.shipping_phone == order.phone
    )
    user.address = Address(
        recipient_name=None if same_person else order.shipping_recipient_name,
        recipient_phone=None if same_person else order.shipping_phone,
        street=order.shipping_street,
        exterior_number=order.shipping_exterior_number,
        interior_number=order.shipping_interior_number,
        neighborhood=order.shipping_neighborhood,
        postal_code=order.shipping_postal_code,
        municipality=order.shipping_municipality,
        state=order.shipping_state,
        delivery_references=order.shipping_references,
    )
    db.session.add(user)
    order.user = user
    try:
        db.session.commit()
    except IntegrityError:
        # Otra petición creó la cuenta con ese correo justo ahora.
        db.session.rollback()
        raise APIException(
            "Ya existe una cuenta con ese correo. Inicia sesión o recupera tu contraseña.",
            status_code=409,
        )

    response = jsonify({"user": _user_json(user)})
    set_access_cookies(response, create_access_token(identity=user))
    return response, 201


@auth.route("/login", methods=["POST"])
# Dos límites, solo con intentos fallidos: por IP (alguien probando muchas cuentas)
# y por correo (alguien probando muchas contraseñas contra una cuenta). Si una
# cuenta se bloquea por intentos ajenos, se libera sola a los 15 minutos.
@limiter.limit("20 per 15 minutes", deduct_when=failed_login)
@limiter.limit("5 per 15 minutes", key_func=email_key, deduct_when=failed_login)
def login():
    data = _json_body()
    email = _text(data, "email").lower()
    password = data.get("password") if isinstance(data.get("password"), str) else ""

    user = None
    if email and 0 < len(password) <= MAX_LENGTH:
        user = db.session.scalar(select(User).where(User.email == email))
    # Mismo mensaje si el correo no existe, la contraseña falla o la cuenta está
    # desactivada: no se le dice a nadie cuál de las tres cosas pasó.
    if user is None or not user.is_active or not verify_password(user.password_hash, password):
        raise APIException("Correo o contraseña incorrectos.", status_code=401)

    if user.role == "admin":
        # Historial del panel (tarea 8.9): solo las entradas correctas; los
        # intentos fallidos no, porque pondrían en la base correos de cualquiera.
        # Si no se puede guardar, se entra igual y se anota en el registro.
        try:
            record_activity("session.login", user=user)
            db.session.commit()
        except Exception:
            db.session.rollback()
            current_app.logger.warning("No se pudo guardar en el historial la entrada de la cuenta %s", user.id)

    response = jsonify({"user": _user_json(user)})
    set_access_cookies(response, create_access_token(identity=user))
    return response, 200


@auth.route("/logout", methods=["POST"])
def logout():
    # No exige sesión: cerrar sesión tiene que funcionar siempre, aunque ya
    # haya caducado. Borra las dos cookies (token y CSRF).
    response = jsonify({"message": "Sesión cerrada."})
    unset_jwt_cookies(response)
    return response, 200


@auth.route("/me", methods=["GET"])
@jwt_required()
def me():
    """Datos de la cuenta con sesión iniciada. El frontend lo usa al cargar
    para saber si hay sesión y de qué rol."""
    return jsonify({"user": _user_json(current_user)}), 200


# ---------- Recuperación de contraseña ----------

def _token_hash(token):
    # SHA-256 basta: el token es aleatorio de 256 bits, imposible de adivinar.
    # (Las contraseñas usan scrypt, lento, porque una contraseña puede ser débil.)
    return hashlib.sha256(token.encode()).hexdigest()


def _send_reset_link(user, token, reset_id):
    """Manda el enlace por correo con Resend (tarea 5.2), en segundo plano.

    Sin RESEND_API_KEY: en local (modo debug) el enlace se muestra en la consola
    para poder probar; en producción no se escribe nunca en los registros.
    """
    # La dirección sale del .env, nunca de la petición: si se armara con la
    # cabecera Host, alguien podría hacer que el enlace apunte a su propia web.
    # El token va tras "#": el navegador no lo manda al servidor ni queda en registros.
    link = f"{current_app.config['PUBLIC_BASE_URL']}/restablecer-contrasena#token={token}"
    if emails.is_configured():
        emails.send(
            user.email,
            "Crea una contraseña nueva",
            "password_reset",
            {"link": link, "minutes": int(RESET_LINK_LIFETIME.total_seconds() // 60)},
            log_ref=f"recuperación, cuenta {user.id}",
            idempotency_key=f"password-reset/{reset_id}",
        )
    elif current_app.debug:
        current_app.logger.warning("Enlace de recuperación para %s (solo en local): %s", user.email, link)
    else:
        current_app.logger.error(
            "Envío de correo sin configurar: no se mandó el enlace de recuperación (cuenta %s).", user.id
        )


@auth.route("/forgot-password", methods=["POST"])
# Por IP y por correo, contando todos los intentos: evita llenar de correos
# a una persona y que alguien use esta ruta para averiguar cuentas.
@limiter.limit("10 per hour")
@limiter.limit("3 per hour", key_func=email_key)
def forgot_password():
    data = _json_body()
    email = _text(data, "email").lower()
    if not EMAIL_PATTERN.match(email) or len(email) > 254:
        raise APIException("Revisa los datos marcados.", status_code=400,
                           payload={"errors": {"email": "Escribe un correo válido."}})

    user = db.session.scalar(select(User).where(User.email == email))
    if user is not None and user.is_active:
        now = datetime.now(timezone.utc)
        # Solo vale el último enlace pedido: los anteriores sin usar se anulan.
        db.session.execute(
            update(PasswordResetToken)
            .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
            .values(used_at=now)
        )
        token = secrets.token_urlsafe(32)
        reset = PasswordResetToken(
            user_id=user.id, token_hash=_token_hash(token), expires_at=now + RESET_LINK_LIFETIME
        )
        db.session.add(reset)
        db.session.commit()
        # El correo sale después del commit: si la base fallara, no llega un
        # enlace que no sirve. Se manda en segundo plano (emails.py), así que
        # la respuesta tarda lo mismo exista o no la cuenta.
        _send_reset_link(user, token, reset.id)

    return jsonify({"message": FORGOT_PASSWORD_MESSAGE}), 200


@auth.route("/reset-password", methods=["POST"])
@limiter.limit("10 per 15 minutes")
def reset_password():
    """Cambia la contraseña con el token del enlace. No inicia sesión: la persona
    entra con la nueva (así el gestor de contraseñas la guarda)."""
    data = _json_body()
    token = data.get("token") if isinstance(data.get("token"), str) else ""
    password = data.get("password") if isinstance(data.get("password"), str) else ""
    invalid_link = APIException("El enlace no es válido o ya caducó. Pide uno nuevo.", status_code=400)

    if not token or len(token) > 100:
        raise invalid_link
    # with_for_update bloquea la fila: si llegan dos peticiones con el mismo enlace
    # a la vez, la segunda espera y ya lo encuentra usado.
    reset = db.session.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == _token_hash(token))
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if reset is None or reset.used_at is not None or reset.expires_at <= now:
        raise invalid_link
    user = db.session.get(User, reset.user_id)
    if user is None or not user.is_active:
        raise invalid_link

    min_length = ADMIN_MIN_LENGTH if user.role == "admin" else CUSTOMER_MIN_LENGTH
    problem = password_problem(password, min_length, email=user.email)
    if problem:
        # El enlace no se gasta: la persona puede corregir y volver a enviar.
        db.session.rollback()
        raise APIException("Revisa los datos marcados.", status_code=400,
                           payload={"errors": {"password": problem}})

    user.password_hash = hash_password(password)
    # Se gastan este enlace y cualquier otro pendiente de la cuenta.
    db.session.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    db.session.commit()

    # Al cambiar el hash, todas las sesiones abiertas dejan de valer (ver _password_fingerprint).
    response = jsonify({"message": "Contraseña actualizada. Ya puedes iniciar sesión con la nueva."})
    unset_jwt_cookies(response)
    return response, 200
