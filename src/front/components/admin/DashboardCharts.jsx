import { useEffect, useRef, useState } from "react";
import { formatPrice } from "../../utils/formatPrice";
import { MarginValue } from "./Margin";

// Gráficas del Resumen del panel (tarea 6.3), dibujadas aquí mismo con SVG y
// HTML: sin librerías ni servicios de terceros (nadie de fuera recibe la IP de
// quien abre el panel). Colores solo con los tokens de la marca (index.css).
//
// Las tres leen lo que manda GET /api/admin/dashboard (importes como texto) y
// no hacen cuentas de dinero: solo convierten a número para medir el dibujo.
// Cada una tiene su tabla ("Ver como tabla"), para quien no ve bien los
// colores o prefiere los números.

// Tramos de lo vendido, de abajo arriba. La ganancia va abajo, pegada a la
// base, para que su altura se lea directo. El IVA y "Sin costo" van en gris:
// no son de la congregación (el IVA) o no se sabe cuánto dejan (sin costo).
export const SEGMENTS = [
    { key: "profit", label: "Ganancia", fill: "fill-accent", bg: "bg-accent", text: "text-surface" },
    { key: "cost", label: "Costo", fill: "fill-primary", bg: "bg-primary", text: "text-surface" },
    { key: "fee_costed", label: "Comisión", fill: "fill-highlight", bg: "bg-highlight", text: "text-primary" },
    { key: "vat", label: "IVA", fill: "fill-field", bg: "bg-field", text: "text-primary" },
    { key: "uncosted_sales", label: "Sin costo", fill: "fill-line", bg: "bg-line", text: "text-primary" },
];

const num = (text) => Number(text ?? 0);

// Una pérdida no se apila (no hay ganancia que dibujar): sale en el aviso y la tabla.
const segmentValue = (row, key) => Math.max(0, num(row[key]));

const PESOS_SHORT = new Intl.NumberFormat("es-MX", { style: "currency", currency: "MXN", maximumFractionDigits: 0 });
const PESOS_COMPACT = new Intl.NumberFormat("es-MX", {
    style: "currency",
    currency: "MXN",
    notation: "compact",
    maximumFractionDigits: 1,
});

// Eje en pesos: completos bajo 10,000 ("$2,000") y compactos arriba ("$10 mil").
const axisMoney = (value, max) => (max >= 10000 ? PESOS_COMPACT.format(value) : PESOS_SHORT.format(value));

const percentText = (part, whole) => (whole > 0 ? `${((part / whole) * 100).toFixed(1)} %` : "");

// Marcas del eje: de 0 al primer número "redondo" que pasa el máximo, en 4 o 5 pasos.
const niceTicks = (max) => {
    if (max <= 0) return [0, 100];
    const rough = max / 4;
    const power = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= rough);
    const ticks = [];
    for (let value = 0; value < max + step * 0.999; value += step) ticks.push(value);
    return ticks;
};

// Ancho disponible del contenedor (las gráficas se adaptan a su caja, no a la pantalla).
const useWidth = () => {
    const ref = useRef(null);
    const [width, setWidth] = useState(0);
    useEffect(() => {
        const node = ref.current;
        if (!node) return undefined;
        const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
        observer.observe(node);
        return () => observer.disconnect();
    }, []);
    return [ref, width];
};

export const Legend = ({ segments = SEGMENTS }) => (
    <ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-sm">
        {segments.map((segment) => (
            <li key={segment.key} className="inline-flex items-center gap-1.5">
                <span className={`size-3 shrink-0 rounded-sm ${segment.bg}`} aria-hidden="true" />
                {segment.label}
            </li>
        ))}
    </ul>
);

const TableToggle = ({ children }) => (
    <details className="mt-4 text-sm">
        <summary className="w-fit cursor-pointer rounded-sm font-semibold text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">
            Ver como tabla
        </summary>
        <div className="mt-3 overflow-x-auto">{children}</div>
    </details>
);

const TH = "border-b border-line px-2 py-1.5 text-left font-semibold whitespace-nowrap";
const TD = "border-b border-line px-2 py-1.5 whitespace-nowrap tabular-nums";

// Rectángulo con las esquinas de arriba redondeadas (el extremo de los datos);
// la base queda recta.
const topRounded = (x, y, w, h, r) => {
    const radius = Math.min(r, w / 2, h);
    return `M${x},${y + h}V${y + radius}Q${x},${y} ${x + radius},${y}H${x + w - radius}Q${x + w},${y} ${x + w},${y + radius}V${y + h}Z`;
};

// ---------------------------------------------------------------------------
// Columnas apiladas: ventas por día, semana o mes
// ---------------------------------------------------------------------------

const HEIGHT = 240;
const PAD = { top: 12, right: 8, bottom: 28, left: 64 };
const GAP = 2;

export const SalesColumns = ({ buckets, bucketLabel, settings }) => {
    const [ref, width] = useWidth();
    const [active, setActive] = useState(null);

    const totals = buckets.map((row) => SEGMENTS.reduce((sum, s) => sum + segmentValue(row, s.key), 0));
    const ticks = niceTicks(Math.max(...totals, 0));
    const top = ticks[ticks.length - 1];
    const plotW = Math.max(0, width - PAD.left - PAD.right);
    const plotH = HEIGHT - PAD.top - PAD.bottom;
    const band = buckets.length ? plotW / buckets.length : 0;
    const barW = Math.max(2, Math.min(24, band * 0.62));
    const y = (value) => PAD.top + plotH - (value / top) * plotH;
    // Etiquetas del eje de abajo: una de cada `every`, para que no se encimen.
    const every = Math.max(1, Math.ceil(64 / Math.max(band, 1)));

    const activeRow = active !== null ? buckets[active] : null;
    const tooltipLeft = active !== null ? Math.min(Math.max(PAD.left + band * active + band / 2, 110), width - 110) : 0;

    return (
        <div>
            <Legend />
            <div ref={ref} className="relative mt-3" onPointerLeave={() => setActive(null)}>
                {width > 0 && (
                    <svg width={width} height={HEIGHT} role="img" aria-label="Ventas del periodo por tramo: ganancia, costo, comisión, IVA y sin costo. Los números están en la tabla.">
                        {ticks.map((tick) => (
                            <g key={tick}>
                                <line x1={PAD.left} x2={width - PAD.right} y1={y(tick)} y2={y(tick)} className="stroke-line" strokeWidth="1" />
                                <text x={PAD.left - 8} y={y(tick)} dy="0.32em" textAnchor="end" className="fill-muted text-xs tabular-nums">
                                    {axisMoney(tick, top)}
                                </text>
                            </g>
                        ))}
                        {buckets.map((row, index) => {
                            const x = PAD.left + band * index + (band - barW) / 2;
                            const visible = SEGMENTS.filter((s) => segmentValue(row, s.key) > 0);
                            let base = 0;
                            return (
                                <g key={row.start}>
                                    {visible.map((segment, i) => {
                                        const value = segmentValue(row, segment.key);
                                        const y0 = y(base);
                                        const y1 = y(base + value);
                                        base += value;
                                        // 2 px de fondo entre tramos (sin bordes dibujados).
                                        const h = Math.max(0, y0 - y1 - (i > 0 ? GAP : 0));
                                        if (h <= 0) return null;
                                        const isTop = i === visible.length - 1;
                                        return isTop ? (
                                            <path key={segment.key} d={topRounded(x, y1, barW, h, 4)} className={segment.fill} />
                                        ) : (
                                            <rect key={segment.key} x={x} y={y1} width={barW} height={h} className={segment.fill} />
                                        );
                                    })}
                                    {index % every === 0 && (
                                        <text x={PAD.left + band * index + band / 2} y={HEIGHT - 8} textAnchor="middle" className="fill-muted text-xs">
                                            {bucketLabel(row, true)}
                                        </text>
                                    )}
                                    {/* Zona para pasar el ratón, tocar o llegar con Tab: más grande que la columna. */}
                                    <rect
                                        x={PAD.left + band * index}
                                        y={PAD.top}
                                        width={band}
                                        height={plotH}
                                        fill="transparent"
                                        tabIndex={0}
                                        aria-label={`${bucketLabel(row)}: ventas ${formatPrice(row.sales)}, ganancia ${formatPrice(row.profit)}`}
                                        onPointerEnter={() => setActive(index)}
                                        onPointerDown={() => setActive(index)}
                                        onFocus={() => setActive(index)}
                                        onBlur={() => setActive(null)}
                                        className={`cursor-default outline-none ${active === index ? "fill-primary/5" : ""}`}
                                    />
                                </g>
                            );
                        })}
                        <line x1={PAD.left} x2={width - PAD.right} y1={y(0)} y2={y(0)} className="stroke-field" strokeWidth="1" />
                    </svg>
                )}
                {activeRow && (
                    <div
                        role="status"
                        className="pointer-events-none absolute top-0 z-10 w-52 -translate-x-1/2 rounded-lg border border-line bg-surface p-3 text-sm shadow-lg"
                        style={{ left: tooltipLeft }}
                    >
                        <p className="font-semibold">{bucketLabel(activeRow)}</p>
                        <p className="mt-1 flex justify-between gap-2">
                            <span>Ventas</span>
                            <span className="font-semibold tabular-nums">{formatPrice(activeRow.sales)}</span>
                        </p>
                        <ul className="mt-1 space-y-0.5">
                            {[...SEGMENTS].reverse().map((segment) => (
                                <li key={segment.key} className="flex items-center justify-between gap-2">
                                    <span className="inline-flex items-center gap-1.5">
                                        <span className={`size-2.5 rounded-sm ${segment.bg}`} aria-hidden="true" />
                                        {segment.key === "profit" && num(activeRow.profit) < 0 ? "Pérdida" : segment.label}
                                    </span>
                                    <span className="tabular-nums">{formatPrice(activeRow[segment.key])}</span>
                                </li>
                            ))}
                        </ul>
                        <p className="mt-1 flex justify-between gap-2 border-t border-line pt-1">
                            <span>Margen</span>
                            <MarginValue margin={activeRow.margin === null ? null : Number(activeRow.margin)} settings={settings} missing="Sin datos" />
                        </p>
                    </div>
                )}
            </div>
            <TableToggle>
                <table className="w-full border-collapse">
                    <thead>
                        <tr>
                            <th className={TH}>Periodo</th>
                            <th className={TH}>Pedidos</th>
                            <th className={TH}>Ventas</th>
                            {SEGMENTS.map((segment) => (
                                <th key={segment.key} className={TH}>{segment.label}</th>
                            ))}
                            <th className={TH}>Margen</th>
                        </tr>
                    </thead>
                    <tbody>
                        {buckets.map((row) => (
                            <tr key={row.start}>
                                <td className={TD}>{bucketLabel(row)}</td>
                                <td className={TD}>{row.orders}</td>
                                <td className={TD}>{formatPrice(row.sales)}</td>
                                {SEGMENTS.map((segment) => (
                                    <td key={segment.key} className={TD}>{formatPrice(row[segment.key])}</td>
                                ))}
                                <td className={TD}>{row.margin === null ? "Sin datos" : `${(Number(row.margin) * 100).toFixed(1)} %`}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </TableToggle>
        </div>
    );
};

// ---------------------------------------------------------------------------
// Barra al 100 %: a dónde se va cada peso del periodo
// ---------------------------------------------------------------------------

const LABEL_MIN_PX = 56; // un bloque más angosto no lleva su porcentaje dentro

export const ShareBar = ({ summary }) => {
    const [ref, width] = useWidth();
    const parts = SEGMENTS.map((segment) => ({ ...segment, value: segmentValue(summary, segment.key) })).filter(
        (part) => part.value > 0
    );
    const whole = parts.reduce((sum, part) => sum + part.value, 0);
    const loss = num(summary.profit) < 0;
    const gaps = Math.max(0, parts.length - 1) * GAP;

    return (
        <div>
            <div
                ref={ref}
                role="img"
                aria-label={parts.map((p) => `${p.label} ${percentText(p.value, whole)}`).join(", ")}
                className="flex h-7 gap-0.5"
            >
                {width > 0 &&
                    parts.map((part) => {
                        const px = ((width - gaps) * part.value) / whole;
                        return (
                            <div
                                key={part.key}
                                title={`${part.label}: ${formatPrice(part.value)} (${percentText(part.value, whole)})`}
                                className={`flex items-center rounded px-2 text-xs font-semibold tabular-nums ${part.bg} ${part.text}`}
                                style={{ width: px }}
                            >
                                {px >= LABEL_MIN_PX && percentText(part.value, whole).replace(".0 ", " ")}
                            </div>
                        );
                    })}
            </div>
            <ul className="mt-3 grid gap-y-1.5 text-sm">
                {parts.map((part) => (
                    <li key={part.key} className="flex items-center justify-between gap-3">
                        <span className="inline-flex items-center gap-1.5">
                            <span className={`size-3 shrink-0 rounded-sm ${part.bg}`} aria-hidden="true" />
                            {part.label}
                        </span>
                        <span className="tabular-nums">
                            {formatPrice(part.value)} <span className="text-muted">· {percentText(part.value, whole)}</span>
                        </span>
                    </li>
                ))}
            </ul>
            {loss && (
                <p className="mt-3 rounded-lg bg-highlight-soft px-3 py-2 text-sm">
                    En este periodo los costos superan lo vendido: pérdida de {formatPrice(Math.abs(num(summary.profit)))}.
                </p>
            )}
        </div>
    );
};

// ---------------------------------------------------------------------------
// Productos más vendidos (barras horizontales por ventas)
// ---------------------------------------------------------------------------

export const TopProducts = ({ products, settings }) => {
    const max = Math.max(...products.map((p) => num(p.sales)), 0);
    return (
        <div>
            <ol className="space-y-3">
                {products.map((product) => {
                    const share = max > 0 ? (num(product.sales) / max) * 100 : 0;
                    return (
                        <li key={product.id} className="grid gap-x-4 gap-y-1 text-sm @xl:grid-cols-[minmax(0,14rem)_minmax(0,1fr)] @xl:items-center">
                            <div className="min-w-0">
                                <p className="font-semibold wrap-break-word">{product.name}</p>
                                <p className="flex flex-wrap items-center gap-x-1.5 text-muted">
                                    {product.pieces} {product.pieces === 1 ? "pieza" : "piezas"} · Margen{" "}
                                    <MarginValue margin={product.margin === null ? null : Number(product.margin)} settings={settings} />
                                </p>
                            </div>
                            <div className="flex items-center gap-2">
                                <div className="h-3.5 min-w-0 flex-1">
                                    <div className="h-full rounded-r bg-primary" style={{ width: `${Math.max(share, 1)}%` }} />
                                </div>
                                <span className="w-24 shrink-0 text-right font-semibold tabular-nums">{formatPrice(product.sales)}</span>
                            </div>
                        </li>
                    );
                })}
            </ol>
            <TableToggle>
                <table className="w-full border-collapse">
                    <thead>
                        <tr>
                            <th className={TH}>Producto</th>
                            <th className={TH}>Piezas</th>
                            <th className={TH}>Ventas</th>
                            <th className={TH}>Margen</th>
                            <th className={TH}>Piezas sin costo</th>
                        </tr>
                    </thead>
                    <tbody>
                        {products.map((product) => (
                            <tr key={product.id}>
                                <td className={`${TD} whitespace-normal`}>{product.name}</td>
                                <td className={TD}>{product.pieces}</td>
                                <td className={TD}>{formatPrice(product.sales)}</td>
                                <td className={TD}>{product.margin === null ? "Sin datos" : `${(Number(product.margin) * 100).toFixed(1)} %`}</td>
                                <td className={TD}>{product.uncosted_pieces}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </TableToggle>
        </div>
    );
};
