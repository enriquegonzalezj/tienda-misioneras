import { isLow, marginText } from "../../utils/margin";

// Margen escrito una sola vez para todo el panel (tarea 6.1): ficha del
// producto, Inventario y calculadora rápida de Ajustes.
//
//   <MarginValue margin={0.325} settings={settings} />   "32.5 %"
//
// Por debajo del margen mínimo de Ajustes se marca con fondo amarillo suave y
// la palabra "bajo" (o "pérdida" si es negativo): no depende solo del color.
// margin: de 0 a 1 (utils/margin.js), o null si falta el costo.
export const MarginValue = ({ margin, settings, missing = "Sin costo" }) => {
    if (margin === null) return <span className="text-muted">{missing}</span>;
    if (!isLow(margin, settings)) return <span className="tabular-nums">{marginText(margin)}</span>;
    return (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full bg-highlight-soft px-2 py-0.5 font-semibold tabular-nums">
            <span className="size-2 shrink-0 rounded-full bg-highlight ring-1 ring-primary" aria-hidden="true" />
            {marginText(margin)} · {margin < 0 ? "pérdida" : "bajo"}
        </span>
    );
};

// Rango de márgenes de un producto ("12.0 % a 35.1 %"), marcando el peor si
// está bajo. margins: los de sus variantes con costo.
export const MarginRange = ({ margins, settings }) => {
    if (!margins.length) return <span className="text-muted">Sin margen</span>;
    const worst = Math.min(...margins);
    const best = Math.max(...margins);
    if (worst.toFixed(3) === best.toFixed(3)) return <MarginValue margin={worst} settings={settings} />;
    return (
        <span className="inline-flex flex-wrap items-center gap-x-1">
            <MarginValue margin={worst} settings={settings} />
            <span className="whitespace-nowrap tabular-nums">a {marginText(best)}</span>
        </span>
    );
};
