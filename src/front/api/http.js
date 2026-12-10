// Peticiones a la API que usan la sesión (panel de administración y, más
// adelante, cuenta y carrito). El catálogo público tiene las suyas en catalog.js.
//
//   const data = await apiRequest("/api/auth/login", { method: "POST", body: { email, password } });
//
// `body` puede ser un objeto (va como JSON) o un FormData (para subir fotos,
// tarea 2.1, paso 8). Con FormData no se pone Content-Type: lo pone el
// navegador, con el separador (boundary) que necesita el servidor para leerlo.
//
// Siempre rutas relativas /api (ver CLAUDE.md): la cookie de sesión viaja sola
// porque la página y la API están en la misma dirección.

// Métodos que cambian datos: el servidor exige la cabecera X-CSRF-TOKEN (tarea 1.5).
const CHANGES_DATA = new Set(["POST", "PUT", "PATCH", "DELETE"]);

// Lee una cookie que el navegador sí deja leer. La de sesión es httpOnly y no se
// puede leer desde JavaScript (así un script malicioso no la roba); la de CSRF
// está hecha para leerse y copiarse en la cabecera.
const readCookie = (name) => {
    const prefix = `${name}=`;
    const found = document.cookie.split("; ").find((cookie) => cookie.startsWith(prefix));
    return found ? decodeURIComponent(found.slice(prefix.length)) : null;
};

// Error de la API con lo que la pantalla necesita para explicarlo:
//   status      código HTTP (0 si no hubo conexión)
//   message     texto en español que manda el servidor
//   errors      errores por campo ({ email: "..." }), si los hay
//   retryAfter  segundos que faltan para reintentar tras demasiados intentos (429)
//   data        la respuesta completa, por si trae algo más (por ejemplo, los
//               `conflicts` del Inventario cuando algo cambió mientras se editaba)
export class ApiError extends Error {
    constructor(message, { status, errors = {}, retryAfter = null, data = null }) {
        super(message);
        this.name = "ApiError";
        this.status = status;
        this.errors = errors;
        this.retryAfter = retryAfter;
        this.data = data;
    }
}

// Hace la petición con la sesión (y la cabecera CSRF si cambia datos). Devuelve la
// respuesta tal cual; quien llama decide si la lee como JSON o como archivo.
const send = async (path, { method, body, signal, accept }) => {
    const headers = { Accept: accept };
    const isForm = body instanceof FormData;
    if (body !== undefined && !isForm) headers["Content-Type"] = "application/json";
    if (CHANGES_DATA.has(method)) {
        const csrfToken = readCookie("csrf_access_token");
        if (csrfToken) headers["X-CSRF-TOKEN"] = csrfToken;
    }

    try {
        return await fetch(path, {
            method,
            headers,
            body: body === undefined || isForm ? body : JSON.stringify(body),
            signal,
            credentials: "same-origin",
        });
    } catch (error) {
        // Una petición cancelada (al salir de la página) no es un error que mostrar.
        if (error.name === "AbortError") throw error;
        throw new ApiError("No pudimos conectar con el servidor. Revisa tu conexión e inténtalo de nuevo.", {
            status: 0,
        });
    }
};

// El ApiError de una respuesta que no salió bien.
const errorFrom = (response, data) => {
    const retryAfter = Number(response.headers.get("Retry-After"));
    return new ApiError(data?.message ?? "Algo salió mal. Inténtalo de nuevo.", {
        status: response.status,
        errors: data?.errors ?? {},
        retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
        data,
    });
};

export const apiRequest = async (path, { method = "GET", body, signal } = {}) => {
    const response = await send(path, { method, body, signal, accept: "application/json" });
    // Algunas respuestas de error pueden no traer JSON (por ejemplo, un fallo del proxy).
    const data = await response.json().catch(() => null);
    if (!response.ok) throw errorFrom(response, data);
    return data;
};

// Descarga un archivo del panel (tarea 6.4, el informe en Excel). Devuelve
// { blob, filename }; los errores llegan como ApiError, igual que apiRequest
// (el servidor los manda en JSON). El nombre solo se acepta si trae letras,
// números, puntos, guiones y guiones bajos (nada de rutas ni caracteres raros).
const SAFE_FILENAME = /filename="([A-Za-z0-9._-]{1,120})"/;

export const apiDownload = async (path, { method = "POST", signal } = {}) => {
    const response = await send(path, { method, signal, accept: "application/octet-stream, application/json" });
    if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw errorFrom(response, data);
    }
    const blob = await response.blob();
    const match = SAFE_FILENAME.exec(response.headers.get("Content-Disposition") ?? "");
    return { blob, filename: match ? match[1] : null };
};
