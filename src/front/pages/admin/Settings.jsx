import { useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { getAdminSettings, updateAdminSettings } from "../../api/admin";
import { AlertIcon, FIELD, FormField } from "../../components/FormField";
import { LoadError } from "../../components/LoadError";
import { MarginValue } from "../../components/admin/Margin";
import { FormSection } from "../../components/admin/ProductDetails";
import { SaveBar } from "../../components/admin/SaveBar";
import { Toggle } from "../../components/admin/Toggle";
import { useRequest } from "../../hooks/useRequest";
import { useUnsavedChanges } from "../../hooks/useUnsavedChanges";
import { formatPrice } from "../../utils/formatPrice";
import { breakdown, parseAmount, parsePercent, suggestedPrice } from "../../utils/margin";

// Ajustes de la tienda (/admin/ajustes), tarea 6.1: los datos de la
// calculadora de precio y margen. No cambian lo que se cobra en la tienda.
//   - Tasa de IVA (los precios ya la incluyen) y si la congregación ya la
//     confirmó: arranca en 16 % "por confirmar" (decisión de Enrique, 9 dic).
//   - Comisión de Mercado Pago: porcentaje y cuota fija por cobro.
//   - Margen mínimo: por debajo, el Inventario y la ficha lo marcan como bajo.
// Se guarda todo junto con la SaveBar, como el formulario de producto; cada
// cambio queda en el Historial.
//
// Abajo, la calculadora rápida, para cotizar algo que todavía no está dado de
// alta. Usa lo que hay escrito en los ajustes, aunque no se haya guardado.

const FIELDS = ["vat_rate", "mp_fee_percent", "mp_fee_fixed", "min_margin"];

const formFrom = (settings) => ({
    vat_rate: settings.vat_rate.replace(/\.00$/, ""),
    vat_confirmed: settings.vat_confirmed,
    mp_fee_percent: settings.mp_fee_percent.replace(/\.00$/, ""),
    mp_fee_fixed: settings.mp_fee_fixed,
    min_margin: String(settings.min_margin),
});

const sameForm = (a, b) =>
    a.vat_confirmed === b.vat_confirmed && FIELDS.every((key) => a[key].trim() === b[key].trim());

// Lo escrito, en la forma de la API, para la calculadora rápida. null si algún
// campo no se puede leer (la calculadora espera a que se corrija).
const settingsOf = (form) => {
    const values = {
        vat_rate: parsePercent(form.vat_rate),
        mp_fee_percent: parsePercent(form.mp_fee_percent),
        mp_fee_fixed: parseAmount(form.mp_fee_fixed),
        min_margin: parsePercent(form.min_margin),
    };
    return Object.values(values).some((value) => value === null) ? null : values;
};

export const Settings = () => {
    const navigate = useNavigate();
    const loaded = useRequest(getAdminSettings);
    const [saved, setSaved] = useState(null);
    const [form, setForm] = useState(null);
    const [errors, setErrors] = useState({});
    const [saveError, setSaveError] = useState("");
    const [notice, setNotice] = useState("");
    const [saving, setSaving] = useState(false);
    const formRef = useRef(null);

    useEffect(() => {
        if (loaded.status !== "ready") return;
        setSaved(loaded.data.settings);
        setForm(formFrom(loaded.data.settings));
    }, [loaded]);

    useEffect(() => {
        if (loaded.status === "error" && loaded.error.status === 401) navigate("/admin/entrar", { replace: true });
    }, [loaded, navigate]);

    const isDirty = form !== null && saved !== null && !sameForm(form, formFrom(saved));
    useUnsavedChanges(isDirty);

    const setField = (key) => (value) => {
        setForm((current) => ({ ...current, [key]: value }));
        setErrors((current) => {
            if (!(key in current)) return current;
            const next = { ...current };
            delete next[key];
            return next;
        });
        setNotice("");
    };

    const discard = () => {
        setForm(formFrom(saved));
        setErrors({});
        setSaveError("");
    };

    const save = async () => {
        if (saving) return;
        setSaving(true);
        setSaveError("");
        setNotice("");
        try {
            const data = await updateAdminSettings({
                vat_rate: form.vat_rate.trim(),
                vat_confirmed: form.vat_confirmed,
                mp_fee_percent: form.mp_fee_percent.trim(),
                mp_fee_fixed: form.mp_fee_fixed.trim().replace(/,/g, ""),
                min_margin: form.min_margin.trim(),
            });
            setSaved(data.settings);
            setForm(formFrom(data.settings));
            setErrors({});
            setNotice(data.message);
        } catch (error) {
            if (error.status === 401) {
                navigate("/admin/entrar", { replace: true });
                return;
            }
            setErrors(error.errors ?? {});
            setSaveError(error.message);
            // El foco va al primer campo con error, centrado en pantalla.
            requestAnimationFrame(() => {
                const field = formRef.current?.querySelector('[aria-invalid="true"]');
                field?.focus({ preventScroll: true });
                field?.scrollIntoView({ block: "center" });
            });
        } finally {
            setSaving(false);
        }
    };

    const onSubmit = (event) => {
        event.preventDefault();
        if (isDirty) save();
    };

    return (
        <div className="pb-40 sm:pb-24">
            <h1 className="text-3xl font-semibold uppercase lg:text-4xl">Ajustes</h1>
            <p className="mt-1 max-w-3xl text-muted">
                Datos para calcular el margen en el panel. No cambian lo que se cobra en la tienda.
            </p>

            {loaded.status === "loading" && (
                <p role="status" className="mt-6 text-muted">
                    Cargando los ajustes…
                </p>
            )}
            {loaded.status === "error" && loaded.error.status !== 401 && <LoadError what="los ajustes" />}

            {form && saved && (
                <div className="mt-6 grid max-w-6xl grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                    <form ref={formRef} onSubmit={onSubmit} noValidate className="flex min-w-0 flex-col gap-5">
                        {notice && (
                            <p role="status" className="rounded-lg border border-line bg-surface-alt px-3.5 py-3 text-sm font-semibold">
                                {notice}
                            </p>
                        )}
                        {!saved.vat_confirmed && (
                            <p className="flex items-start gap-2.5 rounded-lg border border-line bg-highlight-soft px-3.5 py-3 text-sm font-semibold">
                                <AlertIcon />
                                <span>
                                    La tasa de IVA está por confirmar. Mientras tanto se usa la que ves abajo; cuando la
                                    congregación la confirme, ajústala si hace falta y marca que ya está confirmada.
                                </span>
                            </p>
                        )}

                        <FormSection title="IVA">
                            <FormField
                                label="Tasa de IVA"
                                error={errors.vat_rate}
                                help="Los precios de la tienda ya incluyen el IVA. La tasa general en México es 16 %. Si la congregación no cobra IVA por estos productos, escribe 0."
                            >
                                {(field) => <PercentInput field={field} value={form.vat_rate} onChange={setField("vat_rate")} />}
                            </FormField>
                            <Toggle
                                label="La congregación ya confirmó esta tasa"
                                error={errors.vat_confirmed}
                                checked={form.vat_confirmed}
                                onChange={setField("vat_confirmed")}
                            />
                        </FormSection>

                        <FormSection
                            title="Comisión de Mercado Pago"
                            description="Lo que Mercado Pago descuenta de cada cobro. Revisa la tarifa vigente en la cuenta de Mercado Pago: cambia según el plazo en que se recibe el dinero."
                        >
                            <div className="grid gap-5 sm:grid-cols-2">
                                <FormField label="Porcentaje por cobro" error={errors.mp_fee_percent}>
                                    {(field) => (
                                        <PercentInput field={field} value={form.mp_fee_percent} onChange={setField("mp_fee_percent")} />
                                    )}
                                </FormField>
                                <FormField label="Cuota fija por cobro" error={errors.mp_fee_fixed}>
                                    {(field) => (
                                        <MoneyInput field={field} value={form.mp_fee_fixed} onChange={setField("mp_fee_fixed")} />
                                    )}
                                </FormField>
                            </div>
                            <p className="text-sm text-muted">
                                Mercado Pago cobra además IVA sobre su comisión: la calculadora ya lo suma. Calcula el peor
                                caso, una pieza por pedido; con varias piezas la cuota fija se reparte y el margen real es mayor.
                            </p>
                        </FormSection>

                        <FormSection title="Margen mínimo">
                            <FormField
                                label="Margen mínimo"
                                error={errors.min_margin}
                                help="Los márgenes por debajo se marcan como bajos en el Inventario y en la ficha de cada producto. Número entero de 0 a 90."
                            >
                                {(field) => (
                                    <PercentInput field={field} value={form.min_margin} onChange={setField("min_margin")} inputMode="numeric" />
                                )}
                            </FormField>
                        </FormSection>
                    </form>

                    <QuickCalculator settings={settingsOf(form)} />
                </div>
            )}

            {isDirty && (
                <SaveBar
                    message="Tienes cambios sin guardar en los ajustes"
                    saveLabel="Guardar ajustes"
                    saving={saving}
                    error={saveError}
                    onDiscard={discard}
                    onSave={save}
                />
            )}
        </div>
    );
};

// Calculadora rápida: costo y margen deseado dan el precio sugerido; con un
// precio (el sugerido o uno escrito) se ve el desglose.
const QuickCalculator = ({ settings }) => {
    const [cost, setCost] = useState("");
    const [target, setTarget] = useState("");
    const [price, setPrice] = useState("");

    const costValue = parseAmount(cost);
    const targetValue = parsePercent(target);
    const suggestion = settings ? suggestedPrice(costValue, targetValue, settings) : null;
    const priceValue = parseAmount(price) ?? suggestion;
    const detail = settings && priceValue !== null && costValue !== null ? breakdown(priceValue, costValue, settings) : null;
    const impossible = settings && costValue !== null && targetValue !== null && suggestion === null;

    return (
        <FormSection
            title="Calculadora rápida"
            description="Para cotizar algo antes de darlo de alta. Usa los ajustes de esta página, aunque no los hayas guardado."
        >
            {!settings && (
                <p className="text-sm font-semibold">Corrige los ajustes marcados para usar la calculadora.</p>
            )}
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-1 2xl:grid-cols-2">
                <FormField label="Costo">
                    {(field) => <MoneyInput field={field} value={cost} onChange={setCost} />}
                </FormField>
                <FormField label="Margen deseado">
                    {(field) => <PercentInput field={field} value={target} onChange={setTarget} placeholder="30" />}
                </FormField>
            </div>

            <div aria-live="polite" className="rounded-lg bg-surface-alt p-4">
                <p className="text-sm font-semibold">Precio sugerido</p>
                <p className="mt-1 font-display text-3xl font-semibold tabular-nums">
                    {suggestion !== null ? formatPrice(suggestion) : "—"}
                </p>
                <p className="mt-1 text-sm text-muted">
                    {impossible
                        ? "Con ese margen no alcanza: la comisión no deja llegar. Prueba un margen menor."
                        : "Con IVA incluido, redondeado hacia arriba al peso."}
                </p>
            </div>

            <FormField label="Probar otro precio" optional help="Si lo dejas vacío, el desglose usa el precio sugerido.">
                {(field) => <MoneyInput field={field} value={price} onChange={setPrice} />}
            </FormField>

            {detail && <Breakdown price={priceValue} cost={costValue} detail={detail} settings={settings} />}
        </FormSection>
    );
};

const Breakdown = ({ price, cost, detail, settings }) => {
    const id = useId();
    const rows = [
        ["Precio en la tienda", formatPrice(price)],
        [`IVA incluido (${settings.vat_rate} %)`, `− ${formatPrice(detail.vat.toFixed(2))}`],
        ["Comisión de Mercado Pago", `− ${formatPrice(detail.fee.toFixed(2))}`],
        ["Costo", `− ${formatPrice(cost)}`],
    ];
    const profit = detail.profit.toFixed(2);
    return (
        <div>
            <p id={id} className="mb-2 text-sm font-semibold">
                Desglose de {formatPrice(price)}
            </p>
            <dl aria-labelledby={id} className="divide-y divide-line rounded-lg border border-line text-sm">
                {rows.map(([label, value]) => (
                    <div key={label} className="flex justify-between gap-3 px-3.5 py-2">
                        <dt>{label}</dt>
                        <dd className="tabular-nums">{value}</dd>
                    </div>
                ))}
                <div className="flex justify-between gap-3 px-3.5 py-2 font-semibold">
                    <dt>Ganancia</dt>
                    <dd className="tabular-nums">
                        {Number(profit) < 0 ? `− ${formatPrice(Math.abs(Number(profit)).toFixed(2))}` : formatPrice(profit)}
                    </dd>
                </div>
                <div className="flex items-center justify-between gap-3 px-3.5 py-2 font-semibold">
                    <dt>Margen</dt>
                    <dd>
                        <MarginValue margin={detail.margin} settings={settings} />
                    </dd>
                </div>
            </dl>
        </div>
    );
};

const PercentInput = ({ field, value, onChange, inputMode = "decimal", placeholder }) => (
    <div className="relative max-w-40">
        <input
            {...field}
            type="text"
            inputMode={inputMode}
            autoComplete="off"
            placeholder={placeholder}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            className={`${FIELD} pr-9 tabular-nums`}
        />
        <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden="true">
            %
        </span>
    </div>
);

const MoneyInput = ({ field, value, onChange }) => (
    <div className="relative max-w-56">
        <span className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted" aria-hidden="true">
            $
        </span>
        <input
            {...field}
            type="text"
            inputMode="decimal"
            autoComplete="off"
            placeholder="0.00"
            value={value}
            onChange={(event) => onChange(event.target.value)}
            className={`${FIELD} pl-7 tabular-nums`}
        />
    </div>
);
