import { Link, NavLink } from "react-router";

// Menú del panel, escrito una sola vez: lo usan el menú lateral de escritorio
// y el desplegable de móvil (los dos en AdminLayout). Va sobre fondo azul
// (bg-primary), por eso el texto es blanco (text-surface).
//
// Cada tarea del panel añade aquí su sección.
const SECTIONS = [
    // Resumen (tarea 6.3): ventas, costo y margen; lo primero al entrar (/admin).
    { to: "/admin", label: "Resumen", end: true, Icon: ChartIcon },
    { to: "/admin/inventario", label: "Inventario", Icon: BoxIcon },
    // Pedidos (tarea 5.5): la lista y el detalle (/admin/pedidos/...).
    { to: "/admin/pedidos", label: "Pedidos", Icon: ReceiptIcon },
    // Donativos (tarea 4.9): la lista (/admin/donativos).
    { to: "/admin/donativos", label: "Donativos", Icon: HeartIcon },
    { to: "/admin/categorias", label: "Categorías", Icon: FolderIcon },
    { to: "/admin/envios", label: "Envíos", Icon: TruckIcon },
    // Campañas (tarea 4.8): la lista y su formulario (/admin/campanas/...).
    { to: "/admin/campanas", label: "Campañas", Icon: TagIcon },
    // Historial (tarea 8.9): qué cuenta hizo cada cambio (/admin/historial).
    { to: "/admin/historial", label: "Historial", Icon: ClockIcon },
    // Ajustes (tarea 6.1): IVA, comisión de Mercado Pago y margen mínimo (/admin/ajustes).
    { to: "/admin/ajustes", label: "Ajustes", Icon: SlidersIcon },
];

const FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-surface";

const ITEM = `flex items-center gap-3 rounded-lg px-3.5 py-2.5 font-medium ${FOCUS}`;

const sectionClass = ({ isActive }) =>
    `${ITEM} ` + (isActive ? "bg-surface/15 font-bold text-surface" : "text-surface hover:bg-surface/10");

export const AdminNav = ({ user, onLogout, loggingOut }) => (
    <div className="flex flex-1 flex-col">
        <nav aria-label="Panel" className="flex flex-col gap-1 p-3">
            {SECTIONS.map(({ to, label, end, Icon }) => (
                <NavLink key={to} to={to} end={end} className={sectionClass}>
                    <Icon />
                    {label}
                </NavLink>
            ))}
        </nav>

        <div className="mt-auto flex flex-col gap-1 border-t border-surface/15 p-3">
            <Link to="/" className={`${ITEM} text-surface hover:bg-surface/10`}>
                <StoreIcon />
                Ver la tienda
            </Link>
            <p className="px-3.5 pt-2 text-sm text-surface/85">Sesión de</p>
            <p className="break-all px-3.5 pb-2 text-sm font-semibold text-surface">{user.email}</p>
            <button
                type="button"
                onClick={onLogout}
                disabled={loggingOut}
                className={`${ITEM} text-left text-surface hover:bg-surface/10 disabled:opacity-60`}
            >
                <LogoutIcon />
                {loggingOut ? "Cerrando sesión…" : "Cerrar sesión"}
            </button>
        </div>
    </div>
);

// Iconos dibujados aquí mismo (SVG), sin librerías ni recursos de terceros.
const iconProps = {
    width: 20,
    height: 20,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
};

function ChartIcon() {
    return (
        <svg {...iconProps}>
            <path d="M4 20h16" />
            <path d="M7 16v-4M12 16V7M17 16v-6" />
        </svg>
    );
}

function BoxIcon() {
    return (
        <svg {...iconProps}>
            <path d="M3 7.5l9-4.5 9 4.5-9 4.5z" />
            <path d="M3 7.5V17l9 4.5 9-4.5V7.5" />
            <path d="M12 12v9.5" />
        </svg>
    );
}

function ReceiptIcon() {
    return (
        <svg {...iconProps}>
            <path d="M6 3h12v18l-3-2-3 2-3-2-3 2z" />
            <path d="M9 8h6M9 12h6M9 16h3" />
        </svg>
    );
}

function HeartIcon() {
    return (
        <svg {...iconProps}>
            <path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z" />
        </svg>
    );
}

function FolderIcon() {
    return (
        <svg {...iconProps}>
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
        </svg>
    );
}

function TruckIcon() {
    return (
        <svg {...iconProps}>
            <path d="M3 6h11v10H3z" />
            <path d="M14 9h4l3 3.5V16h-7" />
            <circle cx="7" cy="17.5" r="1.8" />
            <circle cx="17" cy="17.5" r="1.8" />
        </svg>
    );
}

function ClockIcon() {
    return (
        <svg {...iconProps}>
            <circle cx="12" cy="12" r="9" />
            <path d="M12 7v5l3 2" />
        </svg>
    );
}

function SlidersIcon() {
    return (
        <svg {...iconProps}>
            <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12" />
            <circle cx="16" cy="6" r="2" />
            <circle cx="10" cy="12" r="2" />
            <circle cx="18" cy="18" r="2" />
        </svg>
    );
}

function TagIcon() {
    return (
        <svg {...iconProps}>
            <path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z" />
            <circle cx="8" cy="8" r="1.5" />
        </svg>
    );
}

function StoreIcon() {
    return (
        <svg {...iconProps}>
            <path d="M14 4h6v6" />
            <path d="M20 4l-9 9" />
            <path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5" />
        </svg>
    );
}

function LogoutIcon() {
    return (
        <svg {...iconProps}>
            <path d="M15 4h4a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-4" />
            <path d="M10 17l-5-5 5-5" />
            <path d="M5 12h11" />
        </svg>
    );
}
