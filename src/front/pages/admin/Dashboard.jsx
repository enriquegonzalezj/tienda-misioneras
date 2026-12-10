import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { downloadSalesReport, getAdminDashboard } from "../../api/admin";
import { FIELD } from "../../components/FormField";
import { LoadError } from "../../components/LoadError";
import { SalesColumns, ShareBar, TopProducts } from "../../components/admin/DashboardCharts";
import { MarginValue } from "../../components/admin/Margin";
import { plural } from "../../components/admin/OrderStatus";
import { apiErrorText } from "../../utils/apiErrorText";
import { formatPrice } from "../../utils/formatPrice";

// Resumen del panel (/admin), tarea 6.3. Lo primero que se ve al entrar
// (decisiones de Enrique, 9 dic):
//   - "Para atender": pedidos por enviar, productos con algo agotado y
//     productos sin costo, con enlace a cada lista (no dependen del periodo).
//   - Periodo con atajos (Este mes, Mes pasado, Últimos 3 meses, Este año) o
//     rango libre, comparado siempre con el periodo anterior del mismo largo.
//   - Tarjetas: ventas de productos (el envío va aparte), ganancia, margen,
//     pedidos y ticket promedio.
//   - Gráficas: ventas por día, semana o mes con a dónde se va cada peso;
//     la barra del periodo al 100 %; productos más vendidos.
//   - Donativos en su propia tarjeta, fuera del margen.
//   - "Descargar Excel" (tarea 6.4): el informe del periodo que se está viendo
//     (ver DownloadReport).
//
// Todas las cuentas las hace el servidor (GET /api/admin/dashboard, solo
// panel). Los renglones sin costo cuentan en ventas, no en el margen.
//
// El periodo va en la dirección (/admin?periodo=mes-pasado o
// /admin?desde=2026-11-01&hasta=2026-11-30), así sirve Atrás y se puede guardar.

const PRESETS = [
    { value: "", label: "Este mes" },
    { value: "mes-pasado", label: "Mes pasado" },
    { value: "3-meses", label: "Últimos 3 meses" },
    { value: "este-anio", label: "Este año" },
];

// Hoy en la hora del centro de México (la de la congregación), como AAAA-MM-DD.
const mexicoToday = () =>
    new Intl.DateTimeFormat("en-CA", { timeZone: "America/Mexico_City" }).format(new Date());

const iso = (y, m, d) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);

const presetRange = (preset) => {
    const today = mexicoToday();
    const [y, m] = today.split("-").map(Number);
    if (preset === "mes-pasado") return { from: iso(y, m - 2, 1), to: iso(y, m - 1, 0) };
    if (preset === "3-meses") return { from: iso(y, m - 3, 1), to: today };
    if (preset === "este-anio") return { from: iso(y, 0, 1), to: today };
    return { from: iso(y, m - 1, 1), to: today };
};

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const readPeriod = (params) => {
    const desde = params.get("desde") ?? "";
    const hasta = params.get("hasta") ?? "";
    if (DATE_RE.test(desde) && DATE_RE.test(hasta) && desde <= hasta) {
        return { custom: true, preset: null, from: desde, to: hasta };
    }
    const value = params.get("periodo") ?? "";
    const preset = PRESETS.some((p) => p.value === value) ? value : "";
    return { custom: false, preset, ...presetRange(preset) };
};

// ---------------------------------------------------------------------------
// Textos de fechas (los días llegan como AAAA-MM-DD, sin hora)
// ---------------------------------------------------------------------------

const MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

const parts = (day) => {
    const [y, m, d] = day.split("-").map(Number);
    return { y, m: m - 1, d };
};

// "1 al 30 de noviembre de 2026", "28 de noviembre al 9 de diciembre de 2026".
const periodText = (from, to) => {
    const a = parts(from);
    const b = parts(to);
    if (from === to) return `${a.d} de ${MONTHS[a.m]} de ${a.y}`;
    if (a.y !== b.y) return `${a.d} de ${MONTHS[a.m]} de ${a.y} al ${b.d} de ${MONTHS[b.m]} de ${b.y}`;
    if (a.m !== b.m) return `${a.d} de ${MONTHS[a.m]} al ${b.d} de ${MONTHS[b.m]} de ${b.y}`;
    return `${a.d} al ${b.d} de ${MONTHS[b.m]} de ${b.y}`;
};

// Nombre de cada columna de la gráfica. short: debajo de la columna.
const makeBucketLabel = (granularity, period) => (row, short = false) => {
    const a = parts(row.start < period.from ? period.from : row.start);
    if (granularity === "day") return short ? `${a.d} ${SHORT[a.m]}` : `${a.d} de ${MONTHS[a.m]} de ${a.y}`;
    if (granularity === "week") {
        return short ? `${a.d} ${SHORT[a.m]}` : `Semana del ${periodText(row.start < period.from ? period.from : row.start, row.end)}`;
    }
    return short ? `${SHORT[a.m]} ${String(a.y).slice(2)}` : `${MONTHS[a.m]} de ${a.y}`;
};

// ---------------------------------------------------------------------------
// Piezas
// ---------------------------------------------------------------------------

const CARD = "rounded-xl border border-line bg-surface p-4";
const H2 = "font-display text-xl font-semibold uppercase";
const LINK = "rounded-sm font-semibold text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

// Cambio contra el periodo anterior: flecha y texto (no solo color).
const Delta = ({ current, previous, points = false }) => {
    if (current === null || previous === null) return <span className="text-muted">Sin comparación</span>;
    if (points) {
        const diff = (current - previous) * 100;
        if (Math.abs(diff) < 0.05) return <span className="text-muted">Igual que el periodo anterior</span>;
        return (
            <span>
                <span aria-hidden="true">{diff > 0 ? "▲ " : "▼ "}</span>
                {diff > 0 ? "+" : "−"}
                {Math.abs(diff).toFixed(1)} puntos
            </span>
        );
    }
    if (previous === 0) return <span className="text-muted">{current === 0 ? "Igual que el periodo anterior" : "Sin datos en el periodo anterior"}</span>;
    const change = ((current - previous) / Math.abs(previous)) * 100;
    if (Math.abs(change) < 0.5) return <span className="text-muted">Igual que el periodo anterior</span>;
    return (
        <span>
            <span aria-hidden="true">{change > 0 ? "▲ " : "▼ "}</span>
            {change > 0 ? "Sube" : "Baja"} {Math.abs(change).toFixed(0)} %
        </span>
    );
};

const Tile = ({ label, value, delta, detail }) => (
    <div className={CARD}>
        <p className="text-sm font-semibold text-muted">{label}</p>
        <p className="mt-1 text-3xl font-semibold">{value}</p>
        {delta && <p className="mt-1 text-sm">{delta}</p>}
        {detail && <p className="mt-1 text-sm text-muted">{detail}</p>}
    </div>
);

const AttendLink = ({ to, count, singular, pluralForm, note }) => (
    <Link
        to={to}
        className={`flex items-center justify-between gap-3 rounded-xl border-2 px-4 py-3 hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
            count > 0 ? "border-primary/40 bg-surface" : "border-line bg-surface-alt"
        }`}
    >
        <span>
            <span className="block text-2xl font-semibold">{count}</span>
            <span className="block text-sm font-semibold">{count === 1 ? singular : pluralForm}</span>
            {note && <span className="block text-xs text-muted">{note}</span>}
        </span>
        <span aria-hidden="true" className="text-xl text-muted">›</span>
    </Link>
);

const ToAttend = ({ data }) => (
    <section aria-labelledby="attend-title" className="mt-6">
        <h2 id="attend-title" className={H2}>Para atender</h2>
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
            <AttendLink to="/admin/pedidos?estado=por-enviar" count={data.to_ship} singular="pedido por enviar" pluralForm="pedidos por enviar" />
            <AttendLink to="/admin/inventario?agotado=1" count={data.sold_out} singular="producto con algo agotado" pluralForm="productos con algo agotado" />
            <AttendLink
                to="/admin/inventario"
                count={data.without_cost}
                singular="producto sin costo"
                pluralForm="productos sin costo"
                note="Sin costo no entran en el margen"
            />
        </div>
    </section>
);

const Notices = ({ data }) => {
    const { summary, refunded, settings } = data;
    const items = [];
    if (!settings.vat_confirmed) {
        items.push(
            <>
                La tasa de IVA ({Number(settings.vat_rate)} %) está por confirmar: el margen puede salir más bajo que el real.{" "}
                <Link to="/admin/ajustes" className={LINK}>Ir a Ajustes</Link>
            </>
        );
    }
    if (summary.uncosted_pieces > 0) {
        items.push(
            <>
                {plural(summary.uncosted_pieces, "pieza vendida", "piezas vendidas")} ({formatPrice(summary.uncosted_sales)}) sin costo
                capturado: cuentan en ventas, pero no en el margen.
            </>
        );
    }
    if (summary.estimated_fees > 0) {
        items.push(
            <>
                En {plural(summary.estimated_fees, "pedido", "pedidos")} la comisión de Mercado Pago es estimada con Ajustes (no se pudo
                consultar la real).
            </>
        );
    }
    if (refunded.count > 0) {
        items.push(
            <>
                {plural(refunded.count, "pedido reembolsado", "pedidos reembolsados")} ({formatPrice(refunded.amount)}) no cuentan como venta.
            </>
        );
    }
    if (!items.length) return null;
    return (
        <ul className="mt-4 space-y-1.5 rounded-xl bg-highlight-soft px-4 py-3 text-sm">
            {items.map((item, index) => (
                <li key={index} className="flex gap-2">
                    <span className="mt-1.5 size-2 shrink-0 rounded-full bg-highlight ring-1 ring-primary" aria-hidden="true" />
                    <span>{item}</span>
                </li>
            ))}
        </ul>
    );
};

const marginNumber = (text) => (text === null || text === undefined ? null : Number(text));

const Donations = ({ data }) => {
    const current = data.donations;
    const previous = data.previous_donations;
    return (
        <section aria-labelledby="donations-title" className={CARD}>
            <h2 id="donations-title" className={H2}>Donativos</h2>
            <p className="mt-1 text-sm text-muted">Aparte de las ventas: no tienen costo ni margen.</p>
            <p className="mt-3 text-3xl font-semibold">{formatPrice(current.received)}</p>
            <p className="text-sm">
                <Delta current={Number(current.received)} previous={Number(previous.received)} />
            </p>
            <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
                <dt className="text-muted">Donativos</dt>
                <dd className="text-right tabular-nums">{current.count}</dd>
                <dt className="text-muted">Comisión</dt>
                <dd className="text-right tabular-nums">{formatPrice(current.fee)}</dd>
                <dt className="font-semibold">Les llega</dt>
                <dd className="text-right font-semibold tabular-nums">{formatPrice(current.net)}</dd>
            </dl>
            {current.missing_fee > 0 && (
                <p className="mt-2 text-xs text-muted">
                    {plural(current.missing_fee, "donativo", "donativos")} sin la comisión registrada: lo que les llega puede ser un poco menos.
                </p>
            )}
            <Link to="/admin/donativos?estado=pagados" className={`mt-3 inline-block text-sm ${LINK}`}>
                Ver los donativos
            </Link>
        </section>
    );
};

// ---------------------------------------------------------------------------
// Pantalla
// ---------------------------------------------------------------------------

// Botón "Descargar Excel" (tarea 6.4, decisiones de Enrique, 10 dic). Descarga el
// informe del periodo que se está viendo: Resumen, Pedidos (solo folio),
// Productos y Donativos, con costo y margen. Cada descarga queda en el
// Historial. El archivo se arma en el servidor; aquí solo se guarda.
const saveFile = (blob, name) => {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    // Se suelta un momento después: algunos navegadores todavía lo están leyendo.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
};

const DownloadReport = ({ period, onUnauthorized }) => {
    const [status, setStatus] = useState({ busy: false, message: "", error: false });

    const download = async () => {
        setStatus({ busy: true, message: "Preparando el archivo…", error: false });
        try {
            const { blob, filename } = await downloadSalesReport({ from: period.from, to: period.to });
            saveFile(blob, filename ?? `informe-ventas-${period.from}-al-${period.to}.xlsx`);
            setStatus({ busy: false, message: "Listo: revisa tus descargas.", error: false });
        } catch (error) {
            if (error.status === 401) {
                onUnauthorized();
                return;
            }
            setStatus({ busy: false, message: apiErrorText(error), error: true });
        }
    };

    return (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
            <button
                type="button"
                onClick={download}
                disabled={status.busy}
                className="inline-flex items-center gap-2 whitespace-nowrap rounded-full border-2 border-primary bg-surface px-4 py-2 text-sm font-semibold text-primary hover:bg-surface-alt focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-wait disabled:opacity-60"
            >
                <svg aria-hidden="true" viewBox="0 0 20 20" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M10 3v9m0 0-3.5-3.5M10 12l3.5-3.5M4 15v2h12v-2" />
                </svg>
                {status.busy ? "Preparando…" : "Descargar Excel"}
            </button>
            <p className="text-sm text-muted">Archivo interno con costos y ganancias: compártelo solo con quienes llevan el panel.</p>
            {/* Siempre existe (role="status"), así el lector de pantalla anuncia cada cambio. */}
            <p
                role="status"
                className={
                    !status.message
                        ? "sr-only"
                        : status.error
                          ? "w-full rounded-lg border border-alert bg-alert-soft px-3.5 py-2.5 text-sm font-semibold"
                          : "w-full text-sm text-muted"
                }
            >
                {status.message}
            </p>
        </div>
    );
};

export const Dashboard = () => {
    const navigate = useNavigate();
    const [searchParams, setSearchParams] = useSearchParams();
    const period = readPeriod(searchParams);
    const [state, setState] = useState({ status: "loading", data: null });
    const [showCustom, setShowCustom] = useState(period.custom);
    const [draft, setDraft] = useState({ from: period.from, to: period.to });

    useEffect(() => {
        const controller = new AbortController();
        setState((previous) => (previous.data ? { ...previous, refreshing: true } : { status: "loading", data: null }));
        getAdminDashboard({ from: period.from, to: period.to }, controller.signal)
            .then((data) => setState({ status: "ready", data }))
            .catch((error) => {
                if (controller.signal.aborted) return;
                if (error.status === 401) {
                    navigate("/admin/entrar", { replace: true });
                    return;
                }
                setState({ status: "error", data: null, error });
            });
        return () => controller.abort();
    }, [period.from, period.to, navigate]);

    const choosePreset = (value) => {
        setShowCustom(false);
        setSearchParams(value ? { periodo: value } : {});
    };

    const applyCustom = (event) => {
        event.preventDefault();
        if (!DATE_RE.test(draft.from) || !DATE_RE.test(draft.to) || draft.from > draft.to) return;
        setSearchParams({ desde: draft.from, hasta: draft.to });
    };

    const data = state.data;
    const summary = data?.summary;
    const previous = data?.previous;
    const settings = data?.settings;
    const hasSales = summary && summary.orders > 0;

    return (
        <div>
            <h1 className="text-3xl font-semibold uppercase lg:text-4xl">Resumen</h1>
            <p className="mt-1 text-muted">Ventas, costo y margen de la tienda. Solo lo ve el panel.</p>

            {data && <ToAttend data={data.to_attend} />}

            {/* Periodo: atajos o rango libre, en la dirección. */}
            <section aria-labelledby="period-title" className="mt-8">
                <h2 id="period-title" className={H2}>Ventas del periodo</h2>
                <div className="-mx-4 mt-3 overflow-x-auto px-4 sm:mx-0 sm:px-0">
                    <div role="group" aria-label="Elegir el periodo" className="flex w-max gap-2 sm:w-auto sm:flex-wrap">
                        {PRESETS.map((preset) => {
                            const active = !period.custom && !showCustom && period.preset === preset.value;
                            return (
                                <button
                                    key={preset.label}
                                    type="button"
                                    aria-pressed={active}
                                    onClick={() => choosePreset(preset.value)}
                                    className={`whitespace-nowrap rounded-full border-2 px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
                                        active ? "border-primary bg-primary text-surface" : "border-line bg-surface hover:border-primary"
                                    }`}
                                >
                                    {preset.label}
                                </button>
                            );
                        })}
                        <button
                            type="button"
                            aria-pressed={period.custom || showCustom}
                            aria-expanded={period.custom || showCustom}
                            onClick={() => {
                                setDraft({ from: period.from, to: period.to });
                                setShowCustom(true);
                            }}
                            className={`whitespace-nowrap rounded-full border-2 px-4 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
                                period.custom || showCustom ? "border-primary bg-primary text-surface" : "border-line bg-surface hover:border-primary"
                            }`}
                        >
                            Personalizado
                        </button>
                    </div>
                </div>

                {(period.custom || showCustom) && (
                    <form onSubmit={applyCustom} className="mt-3 flex flex-wrap items-end gap-3 rounded-xl border border-line p-4">
                        <div>
                            <label htmlFor="dashboard-from" className="mb-1.5 block text-sm font-semibold">Desde</label>
                            <input
                                id="dashboard-from"
                                type="date"
                                value={draft.from}
                                max={draft.to || undefined}
                                onChange={(event) => setDraft((d) => ({ ...d, from: event.target.value }))}
                                className={FIELD}
                            />
                        </div>
                        <div>
                            <label htmlFor="dashboard-to" className="mb-1.5 block text-sm font-semibold">Hasta</label>
                            <input
                                id="dashboard-to"
                                type="date"
                                value={draft.to}
                                min={draft.from || undefined}
                                onChange={(event) => setDraft((d) => ({ ...d, to: event.target.value }))}
                                className={FIELD}
                            />
                        </div>
                        <button
                            type="submit"
                            className="rounded-full bg-primary px-5 py-2.5 text-sm font-semibold text-surface hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
                        >
                            Ver periodo
                        </button>
                    </form>
                )}

                <p className="mt-3 text-sm text-muted" aria-live="polite">
                    {periodText(period.from, period.to)}
                    {previous && <> · comparado con el {periodText(previous.from, previous.to)}</>}
                    {state.refreshing && " · Actualizando…"}
                </p>
                <DownloadReport period={period} onUnauthorized={() => navigate("/admin/entrar", { replace: true })} />
            </section>

            {state.status === "loading" && <p className="mt-6 text-muted">Cargando el resumen…</p>}
            {state.status === "error" && (
                <LoadError what={state.error?.status === 400 ? "este periodo (revisa las fechas)" : "el resumen"} />
            )}

            {data && (
                <div className={state.refreshing ? "opacity-60 transition-opacity" : ""}>
                    <Notices data={data} />

                    <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                        <Tile
                            label="Ventas de productos"
                            value={formatPrice(summary.sales)}
                            delta={<Delta current={Number(summary.sales)} previous={Number(previous.sales)} />}
                            detail={`Envío cobrado ${formatPrice(summary.shipping)} · Descuentos ${formatPrice(summary.discounts)}`}
                        />
                        <Tile
                            label="Ganancia"
                            value={formatPrice(summary.profit)}
                            delta={<Delta current={Number(summary.profit)} previous={Number(previous.profit)} />}
                            detail="Sin IVA, costo ni comisión"
                        />
                        <Tile
                            label="Margen"
                            value={<MarginValue margin={marginNumber(summary.margin)} settings={settings} missing="Sin datos" />}
                            delta={<Delta current={marginNumber(summary.margin)} previous={marginNumber(previous.margin)} points />}
                            detail={`Mínimo en Ajustes: ${settings.min_margin} %`}
                        />
                        <Tile
                            label="Pedidos"
                            value={summary.orders}
                            delta={<Delta current={summary.orders} previous={previous.orders} />}
                            detail={plural(summary.pieces, "pieza", "piezas")}
                        />
                        <Tile
                            label="Ticket promedio"
                            value={summary.average_ticket ? formatPrice(summary.average_ticket) : "Sin datos"}
                            delta={
                                <Delta
                                    current={summary.average_ticket ? Number(summary.average_ticket) : null}
                                    previous={previous.average_ticket ? Number(previous.average_ticket) : null}
                                />
                            }
                            detail="Lo que paga cada pedido, con envío"
                        />
                    </div>

                    {!hasSales && (
                        <p className="mt-4 rounded-xl border border-line px-4 py-6 text-center text-muted">
                            No hay ventas pagadas en este periodo. Las gráficas aparecen con el primer pedido pagado.
                        </p>
                    )}

                    {!hasSales && (
                        <div className="mt-4 max-w-md">
                            <Donations data={data} />
                        </div>
                    )}

                    {hasSales && (
                        <div className="mt-4 grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                            <section aria-labelledby="columns-title" className={`${CARD} min-w-0 self-start`}>
                                <h2 id="columns-title" className={H2}>
                                    Ventas por {data.granularity === "day" ? "día" : data.granularity === "week" ? "semana" : "mes"}
                                </h2>
                                <p className="mt-1 mb-3 text-sm text-muted">
                                    Cada columna es lo vendido: abajo lo que se queda la congregación y arriba a dónde se va el resto.
                                </p>
                                <SalesColumns buckets={data.buckets} bucketLabel={makeBucketLabel(data.granularity, period)} settings={settings} />
                            </section>
                            <div className="grid content-start gap-4">
                                <section aria-labelledby="share-title" className={CARD}>
                                    <h2 id="share-title" className={H2}>A dónde se va cada peso</h2>
                                    <p className="mt-1 mb-3 text-sm text-muted">De {formatPrice(summary.sales)} vendidos en el periodo.</p>
                                    <ShareBar summary={summary} />
                                </section>
                                <Donations data={data} />
                            </div>
                        </div>
                    )}

                    {hasSales && (
                        <section aria-labelledby="top-title" className={`${CARD} @container mt-4`}>
                            <h2 id="top-title" className={H2}>Productos más vendidos</h2>
                            <p className="mt-1 mb-4 text-sm text-muted">Los {data.top_products.length} primeros por ventas del periodo.</p>
                            <TopProducts products={data.top_products} settings={settings} />
                        </section>
                    )}
                </div>
            )}
        </div>
    );
};
