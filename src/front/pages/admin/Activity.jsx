import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { getAdminActivity } from "../../api/admin";
import { Button } from "../../components/Button";
import { FIELD } from "../../components/FormField";
import { LoadError } from "../../components/LoadError";
import { shortDateTimeText } from "../../components/admin/OrderStatus";

// Historial del panel (/admin/historial), tarea 8.9: qué cuenta hizo qué y
// cuándo. Solo se lee: nada aquí cambia ni borra renglones. Mismo patrón que
// Donativos (Donations.jsx): filtros en la dirección, 25 por página, de lo más
// reciente a lo más viejo, columnas en escritorio (xl) y tarjetas en móvil.
//
// Filtros: tipo de cambio (botones), cuenta y días (desde y hasta, en la hora
// del centro de México, como los guarda el servidor).
// /admin/historial?tipo=pedidos&cuenta=4&desde=2026-12-01&hasta=2026-12-09&pagina=2
//
// merch es una cuenta compartida: lo que se haga con ella sale como la misma
// cuenta, sin distinguir quién la usaba (lo explica el texto de arriba).

const PAGE_SIZE = 25;

// Tipo en la dirección (en español) -> parámetro de la API, con su etiqueta.
const AREAS = [
    { value: "", api: "", label: "Todo" },
    { value: "productos", api: "products", label: "Productos" },
    { value: "pedidos", api: "orders", label: "Pedidos" },
    { value: "categorias", api: "categories", label: "Categorías" },
    { value: "envios", api: "shipping", label: "Envíos" },
    { value: "campanas", api: "campaigns", label: "Campañas" },
    { value: "ajustes", api: "settings", label: "Ajustes" },
    { value: "informes", api: "reports", label: "Informes" },
    { value: "entradas", api: "sessions", label: "Entradas al panel" },
];
const AREA_BY_VALUE = Object.fromEntries(AREAS.map((area) => [area.value, area]));

const COLUMNS = "xl:grid-cols-[10rem_10rem_minmax(0,1fr)_minmax(0,1.4fr)]";
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const VISIBLE_CHANGES = 3; // con más, "Ver los N cambios"

const cache = new Map();

const readFilters = (params) => {
    const page = Number.parseInt(params.get("pagina"), 10);
    const tipo = params.get("tipo") ?? "";
    const cuenta = params.get("cuenta") ?? "";
    const desde = params.get("desde") ?? "";
    const hasta = params.get("hasta") ?? "";
    return {
        tipo: tipo in AREA_BY_VALUE ? tipo : "",
        cuenta: /^\d{1,9}$/.test(cuenta) ? cuenta : "",
        desde: DAY.test(desde) ? desde : "",
        hasta: DAY.test(hasta) ? hasta : "",
        pagina: Number.isInteger(page) && page > 1 ? page : 1,
    };
};

const apiFilters = (filters) => {
    const result = {};
    if (filters.tipo) result.area = AREA_BY_VALUE[filters.tipo].api;
    if (filters.cuenta) result.user = filters.cuenta;
    if (filters.desde) result.from = filters.desde;
    if (filters.hasta) result.to = filters.hasta;
    if (filters.pagina > 1) result.offset = String((filters.pagina - 1) * PAGE_SIZE);
    return result;
};

const EMPTY = "(vacío)";

// Un cambio en palabras. Los textos ya vienen armados del servidor; aquí solo
// se ordenan: "Precio: de $250.00 a $230.00", "Descripción: cambió".
const changeText = (change) => {
    if (change.more) return `y ${change.more} cambios más`;
    if (change.changed) return `${change.field}: cambió`;
    const hasBefore = "before" in change;
    const hasAfter = "after" in change;
    if (hasBefore && hasAfter) {
        return `${change.field}: de ${change.before ?? EMPTY} a ${change.after ?? EMPTY}`;
    }
    if (hasAfter) return change.after ? `${change.field}: ${change.after}` : change.field;
    return change.before ? `${change.field} (antes: ${change.before})` : change.field;
};

const Changes = ({ changes }) => {
    const [open, setOpen] = useState(false);
    if (changes.length === 0) return null;
    const shown = open ? changes : changes.slice(0, VISIBLE_CHANGES);
    const hidden = changes.length - shown.length;
    return (
        <div className="text-sm">
            <ul className="space-y-0.5">
                {shown.map((change, index) => (
                    <li key={index} className="wrap-break-word">
                        {changeText(change)}
                    </li>
                ))}
            </ul>
            {(hidden > 0 || open) && changes.length > VISIBLE_CHANGES && (
                <button
                    type="button"
                    aria-expanded={open}
                    onClick={() => setOpen((value) => !value)}
                    className="mt-1 font-semibold underline underline-offset-2 hover:no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                >
                    {open ? "Ver menos" : `Ver los ${changes.length} cambios`}
                </button>
            )}
        </div>
    );
};

const Target = ({ item }) => {
    if (!item.target_label) return null;
    if (!item.link) return <span className="block wrap-break-word text-muted">{item.target_label}</span>;
    return (
        <Link
            to={item.link}
            className="block font-normal underline underline-offset-2 wrap-break-word hover:no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
            {item.target_label}
        </Link>
    );
};

const ActivityRow = ({ item }) => (
    <li className={`grid grid-cols-1 gap-x-3 gap-y-1.5 px-4 py-3.5 xl:items-start ${COLUMNS}`}>
        <span className="text-sm text-muted xl:text-primary">{shortDateTimeText(item.created_at)}</span>
        <span className="text-sm">
            <span className="text-muted xl:sr-only">Cuenta: </span>
            <span className="font-semibold">{item.account.name}</span>
        </span>
        <span className="min-w-0">
            <span className="block font-semibold">{item.action_label}</span>
            <Target item={item} />
        </span>
        <div className="min-w-0">
            <Changes changes={item.details} />
        </div>
    </li>
);

export const Activity = () => {
    const navigate = useNavigate();
    const [searchParams, setSearchParams] = useSearchParams();
    const filters = readFilters(searchParams);
    const key = JSON.stringify(apiFilters(filters));

    const [list, setList] = useState(() =>
        cache.has(key) ? { status: "ready", data: cache.get(key) } : { status: "loading", data: null }
    );

    useEffect(() => {
        const controller = new AbortController();
        const cached = cache.get(key);
        setList((previous) => {
            if (cached) return { status: "ready", data: cached, refreshing: true };
            if (previous.data) return { ...previous, refreshing: true };
            return { status: "loading", data: null };
        });
        getAdminActivity(JSON.parse(key), controller.signal)
            .then((data) => {
                cache.set(key, data);
                setList({ status: "ready", data });
            })
            .catch((error) => {
                if (controller.signal.aborted) return;
                if (error.status === 401) {
                    navigate("/admin/entrar", { replace: true });
                    return;
                }
                setList({ status: "error", data: null, error });
            });
        return () => controller.abort();
    }, [key, navigate]);

    // Cambiar filtros o página (la página vuelve a 1 salvo que se indique).
    const updateFilters = (changes) => {
        const next = new URLSearchParams(searchParams);
        for (const [name, value] of Object.entries({ pagina: null, ...changes })) {
            if (value === null || value === "") next.delete(name);
            else next.set(name, String(value));
        }
        setSearchParams(next);
    };

    const data = list.data;
    const items = data?.items ?? [];
    const lastShown = data ? data.offset + items.length : 0;
    const hasFilters = Boolean(filters.tipo || filters.cuenta || filters.desde || filters.hasta);
    const datesWrong = Boolean(filters.desde && filters.hasta && filters.hasta < filters.desde);

    return (
        <div>
            <h1 className="text-3xl font-semibold uppercase lg:text-4xl">Historial</h1>
            <p className="mt-1 max-w-3xl text-muted">
                Qué cuenta hizo cada cambio en el panel y cuándo. Una cuenta compartida (por ejemplo, la del correo
                de la tienda) sale siempre igual: para saber quién hizo qué, cada persona necesita su propia cuenta.
            </p>

            <div className="-mx-4 mt-5 overflow-x-auto px-4 sm:mx-0 sm:px-0">
                <div role="group" aria-label="Filtrar por tipo de cambio" className="flex w-max gap-2 sm:w-auto sm:flex-wrap">
                    {AREAS.map((area) => {
                        const active = filters.tipo === area.value;
                        return (
                            <button
                                key={area.value || "todo"}
                                type="button"
                                aria-pressed={active}
                                onClick={() => updateFilters({ tipo: area.value })}
                                className={`inline-flex items-center whitespace-nowrap rounded-full border-2 px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
                                    active ? "border-primary bg-primary text-surface" : "border-line bg-surface hover:border-primary"
                                }`}
                            >
                                {area.label}
                            </button>
                        );
                    })}
                </div>
            </div>

            <div className="mt-4 grid gap-4 rounded-xl border border-line bg-surface p-4 sm:grid-cols-3">
                <div>
                    <label htmlFor="activity-account" className="mb-1.5 block text-sm font-semibold">
                        Cuenta
                    </label>
                    <select
                        id="activity-account"
                        value={filters.cuenta}
                        onChange={(event) => updateFilters({ cuenta: event.target.value })}
                        className={FIELD}
                    >
                        <option value="">Todas las cuentas</option>
                        {(data?.accounts ?? []).map((account) => (
                            <option key={account.id} value={String(account.id)}>
                                {account.name}
                                {account.is_active ? "" : " (desactivada)"}
                            </option>
                        ))}
                    </select>
                </div>
                <div>
                    <label htmlFor="activity-from" className="mb-1.5 block text-sm font-semibold">
                        Desde
                    </label>
                    <input
                        id="activity-from"
                        type="date"
                        value={filters.desde}
                        max={filters.hasta || undefined}
                        onChange={(event) => updateFilters({ desde: event.target.value })}
                        className={FIELD}
                    />
                </div>
                <div>
                    <label htmlFor="activity-to" className="mb-1.5 block text-sm font-semibold">
                        Hasta
                    </label>
                    <input
                        id="activity-to"
                        type="date"
                        value={filters.hasta}
                        min={filters.desde || undefined}
                        onChange={(event) => updateFilters({ hasta: event.target.value })}
                        className={FIELD}
                    />
                </div>
            </div>

            {datesWrong && (
                <p role="status" className="mt-4 rounded-lg border border-alert bg-alert-soft px-4 py-3 text-sm">
                    La fecha final es anterior a la inicial.
                </p>
            )}
            {list.status === "loading" && (
                <p role="status" className="mt-6 text-muted">
                    Cargando el historial…
                </p>
            )}
            {list.status === "error" && !datesWrong && <LoadError what="el historial" />}

            {data && (
                <section
                    aria-label="Cambios del panel"
                    aria-busy={list.refreshing ? true : undefined}
                    className={`mt-4 overflow-hidden rounded-xl border border-line bg-surface transition-opacity ${
                        list.refreshing ? "opacity-60" : ""
                    }`}
                >
                    {items.length > 0 ? (
                        <>
                            <div
                                className={`hidden gap-x-3 px-4 py-3 text-xs font-bold uppercase tracking-wider text-muted xl:grid ${COLUMNS}`}
                                aria-hidden="true"
                            >
                                <span>Fecha</span>
                                <span>Cuenta</span>
                                <span>Qué se hizo</span>
                                <span>Cambios</span>
                            </div>
                            <ul className="divide-y divide-line border-line xl:border-t">
                                {items.map((item) => (
                                    <ActivityRow key={item.id} item={item} />
                                ))}
                            </ul>
                            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-4 py-3.5">
                                <span className="text-sm text-muted">
                                    Mostrando {data.offset + 1} a {lastShown} de {data.total}
                                </span>
                                {data.total > PAGE_SIZE && (
                                    <div className="flex gap-2">
                                        <Button
                                            variant="outline"
                                            disabled={filters.pagina === 1}
                                            onClick={() => updateFilters({ pagina: filters.pagina - 1 })}
                                        >
                                            Anterior
                                        </Button>
                                        <Button
                                            variant="outline"
                                            disabled={lastShown >= data.total}
                                            onClick={() => updateFilters({ pagina: filters.pagina + 1 })}
                                        >
                                            Siguiente
                                        </Button>
                                    </div>
                                )}
                            </div>
                        </>
                    ) : (
                        <div className="px-4 py-10 text-center">
                            <p className="text-muted">
                                {data.total > 0
                                    ? "Esta página no tiene cambios."
                                    : hasFilters
                                      ? "No hay cambios con estos filtros."
                                      : "Todavía no hay cambios en el historial."}
                            </p>
                            {data.total > 0 ? (
                                <Button variant="outline" className="mt-4" onClick={() => updateFilters({})}>
                                    Ir a la primera página
                                </Button>
                            ) : (
                                hasFilters && (
                                    <Button variant="outline" className="mt-4" onClick={() => setSearchParams(new URLSearchParams())}>
                                        Quitar filtros
                                    </Button>
                                )
                            )}
                        </div>
                    )}
                </section>
            )}
        </div>
    );
};
