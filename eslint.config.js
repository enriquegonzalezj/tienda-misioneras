// Configuración de ESLint 10 (npm run lint).
// Revisa el frontend (src/front) y vite.config.js; el backend es Python y no pasa por aquí.
import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import { defineConfig, globalIgnores } from "eslint/config";

export default defineConfig([
	globalIgnores(["dist/", "node_modules/", "Claude outputs/"]),
	{
		linterOptions: {
			// Un "eslint-disable" que ya no hace falta también cuenta como error.
			reportUnusedDisableDirectives: "error",
		},
	},
	{
		files: ["src/front/**/*.{js,jsx}"],
		extends: [js.configs.recommended],
		plugins: { "react-hooks": reactHooks },
		languageOptions: {
			globals: globals.browser,
			parserOptions: { ecmaFeatures: { jsx: true } },
		},
		rules: {
			// Solo las dos reglas clásicas de hooks. Las demás reglas de la versión 7 del
			// plugin (set-state-in-effect, refs, immutability...) son para React Compiler,
			// que no usamos, y obligarían a reescribir pantallas ya probadas.
			"react-hooks/rules-of-hooks": "error",
			"react-hooks/exhaustive-deps": "warn",
			// ({ [id]: _, ...rest }) es la forma de quitar una clave de un objeto.
			"no-unused-vars": ["error", { ignoreRestSiblings: true }],
			// Los espacios que no se parten (antes de "%" y en los nombres de
			// subcategoría del Inventario) están puestos a propósito en las plantillas.
			"no-irregular-whitespace": ["error", { skipTemplates: true }],
		},
	},
	{
		files: ["vite.config.js"],
		extends: [js.configs.recommended],
		languageOptions: { globals: globals.node },
	},
]);
