// Calculadora de precio y margen del panel (tarea 6.1). La usan la ficha del
// producto, el Inventario y la calculadora rápida de Ajustes, con los ajustes
// de GET /api/admin/settings ({ vat_rate, mp_fee_percent, mp_fee_fixed,
// min_margin }, porcentajes e importes como texto).
//
// Va en el navegador, no en el servidor, porque el margen cambia mientras se
// escribe el precio o el costo. Es solo informativo: no cambia lo que se cobra
// (eso lo calcula siempre el servidor, pricing.py).
//
// Las cuentas, con el precio de la tienda (que ya incluye el IVA):
//   ingreso sin IVA = precio / (1 + IVA)
//   comisión        = (precio × % de Mercado Pago + cuota fija) × 1.16
//   ganancia        = ingreso sin IVA − costo − comisión
//   margen          = ganancia / ingreso sin IVA
// El 1.16 es el IVA que Mercado Pago cobra sobre su comisión, sea cual sea la
// tasa de la congregación. La comisión es la del peor caso: una pieza por
// pedido (con varias piezas, la cuota fija se reparte y el margen real es mayor).
// Con IVA en 0 y sin comisión, precio sugerido = costo / (1 − margen), la
// fórmula del CLAUDE.md.

export const MP_VAT = 1.16;

// Texto de un importe ("120", "120.5", "1,250.00") a número; vacío o mal escrito, null.
export const parseAmount = (text) => {
    const clean = String(text ?? "").trim().replace(/,/g, "");
    if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
    return Number(clean);
};

// Porcentaje escrito ("30", "32.5") a número; vacío o mal escrito, null.
export const parsePercent = (text) => {
    const clean = String(text ?? "").trim();
    if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
    return Number(clean);
};

const rates = (settings) => ({
    vat: Number(settings.vat_rate) / 100,
    fee: Number(settings.mp_fee_percent) / 100,
    fixed: Number(settings.mp_fee_fixed),
});

// Desglose de un precio con su costo: { net, vat, fee, profit, margin } (margin
// de 0 a 1, negativo si hay pérdida), o null si falta el precio o el costo.
export const breakdown = (price, cost, settings) => {
    if (!settings || price === null || cost === null || price <= 0) return null;
    const { vat, fee, fixed } = rates(settings);
    const net = price / (1 + vat);
    const commission = (price * fee + fixed) * MP_VAT;
    const profit = net - cost - commission;
    return { net, vat: price - net, fee: commission, profit, margin: profit / net };
};

export const marginOf = (price, cost, settings) => breakdown(price, cost, settings)?.margin ?? null;

// Precio (con IVA) para ganar `targetPercent` % sobre el ingreso sin IVA,
// redondeado hacia arriba al peso. null si no se puede (margen tan alto que
// la comisión no deja llegar).
export const suggestedPrice = (cost, targetPercent, settings) => {
    if (!settings || cost === null || targetPercent === null) return null;
    const { vat, fee, fixed } = rates(settings);
    const target = targetPercent / 100;
    // ingreso sin IVA × (1 − margen − comisión % × 1.16 × (1 + IVA)) = costo + cuota × 1.16
    const room = 1 - target - fee * MP_VAT * (1 + vat);
    if (room <= 0) return null;
    const net = (cost + fixed * MP_VAT) / room;
    // Sin el 1e-6, un 120.0000001 de la división subiría a 121.
    return Math.max(1, Math.ceil(net * (1 + vat) - 1e-6));
};

// 0.3254 -> "32.5 %"; -0.05 -> "-5.0 %".
export const marginText = (margin) => `${(margin * 100).toFixed(1)} %`;

export const isLow = (margin, settings) => margin !== null && margin * 100 < Number(settings.min_margin);
