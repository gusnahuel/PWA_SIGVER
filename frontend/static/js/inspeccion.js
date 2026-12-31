/**
 * SIGVER - Inspección visual: lista de chequeo con respuesta cerrada
 * (conforme / no conforme / no aplica), común al regulador y al ETC.
 * Los ítems son un catálogo del servidor (se ajusta desde el admin al manual
 * de la ANDE); se guardan en el celular al abrir la app, para usarlos sin señal.
 * Lo no conforme pide una observación: es lo que lee el supervisor en el acta.
 */
import { fetchConToken } from './api.js?v=149';
import { escapeHtml } from './util.js?v=149';
import { limpiarErrores, marcarError } from './ui.js?v=149';

const CLAVE = 'sigver_items_inspeccion';
// [valor, nombre (lector de pantalla, admin y acta), botón]. Los ítems están
// redactados de forma que «sí» es el estado correcto: «Nivel de aceite correcto».
const OPCIONES = [
    ['CONFORME', 'Conforme', '✓ Sí'],
    ['NO_CONFORME', 'No conforme', '✗ No'],
    ['NO_APLICA', 'No aplica', 'No aplica'],
];

export async function cargarItemsInspeccion() {
    if (!navigator.onLine) return;
    try {
        const res = await fetchConToken('/api/operaciones/items-inspeccion/');
        if (res.ok) {
            const data = await res.json();
            const items = Array.isArray(data) ? data : data.results;
            if (Array.isArray(items)) localStorage.setItem(CLAVE, JSON.stringify(items));
        }
    } catch (err) {
        console.error('Error cargando la lista de inspección:', err);
    }
}

function itemsGuardados(tipo) {
    try {
        return (JSON.parse(localStorage.getItem(CLAVE) || '[]') || []).filter((i) => i.tipo_equipo === tipo);
    } catch {
        return [];
    }
}

/**
 * Lista de chequeo dibujada en `contenedorId` con los ítems del `tipo`
 * ('REGULADOR' o 'ETC'). La cuenta («5 de 19») va en `cuentaId`.
 */
export function crearInspeccion({ contenedorId, cuentaId, tipo }) {
    let items = [];
    let respuestas = {};     // por id de ítem: { resultado, observacion }
    const contenedor = document.getElementById(contenedorId);

    function actualizarCuenta() {
        const cuenta = document.getElementById(cuentaId);
        if (!cuenta) return;
        const { total, respondidos, noConformes } = estado();
        cuenta.textContent = !total ? 'Sin lista'
            : `${respondidos} de ${total}${noConformes ? ` · ${noConformes} ✗` : ''}`;
        cuenta.classList.toggle('chip-peligro', noConformes > 0);
    }

    function pintarItem(fila, item) {
        const r = respuestas[item.id] || {};
        fila.querySelectorAll('.insp-opcion').forEach((b) => {
            b.setAttribute('aria-checked', String(b.dataset.valor === r.resultado));
        });
        const obs = fila.querySelector('.insp-obs');
        obs.hidden = r.resultado !== 'NO_CONFORME';
        fila.classList.toggle('insp-nc', r.resultado === 'NO_CONFORME');
    }

    function elegir(item, valor, fila) {
        const actual = respuestas[item.id] || { observacion: '' };
        // Tocar la opción elegida la quita (por si se tocó sin querer)
        respuestas[item.id] = { ...actual, resultado: actual.resultado === valor ? '' : valor };
        pintarItem(fila, item);
        limpiarErrores(fila);
        actualizarCuenta();
        if (respuestas[item.id].resultado === 'NO_CONFORME') fila.querySelector('.insp-obs input').focus();
    }

    function pintar() {
        items = itemsGuardados(tipo);
        if (!contenedor) return;
        if (!items.length) {
            contenedor.innerHTML = '<p class="ayuda">No se pudo cargar la lista de inspección. Abrí la app con señal una vez y volvé a intentar.</p>';
            actualizarCuenta();
            return;
        }
        const grupos = [];
        items.forEach((i) => {
            let g = grupos.find((x) => x.nombre === i.grupo);
            if (!g) grupos.push(g = { nombre: i.grupo, items: [] });
            g.items.push(i);
        });
        contenedor.innerHTML = grupos.map((g, n) => `
            <div class="insp-grupo" data-grupo="${n}">
                <div class="insp-grupo-cab">
                    <span class="med-titulo">${escapeHtml(g.nombre)}</span>
                    <button type="button" class="insp-todo">Resto conforme</button>
                </div>
                ${g.items.map((i) => `
                <div class="insp-item" data-item="${i.id}">
                    <div class="insp-desc" id="insp-desc-${i.id}">${escapeHtml(i.descripcion)}</div>
                    <div class="insp-opciones" role="radiogroup" aria-labelledby="insp-desc-${i.id}">
                        ${OPCIONES.map(([valor, texto, boton]) => `
                        <button type="button" class="insp-opcion" role="radio" aria-checked="false"
                                data-valor="${valor}" aria-label="${texto}">${boton}</button>`).join('')}
                    </div>
                    <div class="insp-obs" hidden>
                        <input type="text" class="form-control" maxlength="300" placeholder="¿Qué se encontró?" aria-label="Observación: ${escapeHtml(i.descripcion)}">
                    </div>
                </div>`).join('')}
            </div>`).join('');

        contenedor.querySelectorAll('.insp-item').forEach((fila) => {
            const item = items.find((i) => String(i.id) === fila.dataset.item);
            fila.querySelector('.insp-obs input').value = respuestas[item.id]?.observacion || '';
            pintarItem(fila, item);
            fila.querySelectorAll('.insp-opcion').forEach((b) => {
                b.addEventListener('click', () => elegir(item, b.dataset.valor, fila));
            });
            fila.querySelector('.insp-obs input').addEventListener('input', (e) => {
                respuestas[item.id] = { ...(respuestas[item.id] || {}), observacion: e.target.value };
                if (e.target.value.trim()) limpiarErrores(fila);
            });
        });
        contenedor.querySelectorAll('.insp-grupo').forEach((nodo) => {
            const grupo = grupos[Number(nodo.dataset.grupo)];
            nodo.querySelector('.insp-todo').addEventListener('click', () => {
                grupo.items.forEach((i) => {
                    if (respuestas[i.id]?.resultado) return;
                    respuestas[i.id] = { resultado: 'CONFORME', observacion: '' };
                    pintarItem(nodo.querySelector(`[data-item="${i.id}"]`), i);
                });
                actualizarCuenta();
            });
        });
        actualizarCuenta();
    }

    function estado() {
        const conRespuesta = items.filter((i) => respuestas[i.id]?.resultado);
        return {
            total: items.length,
            respondidos: conRespuesta.length,
            noConformes: conRespuesta.filter((i) => respuestas[i.id].resultado === 'NO_CONFORME').length,
            items: conRespuesta.map((i) => ({ ...i, ...respuestas[i.id] })),
        };
    }

    return {
        reiniciar() { respuestas = {}; pintar(); },
        estado,
        hayDatos: () => Object.values(respuestas).some((r) => r.resultado),
        // Lista para enviar, o null si un «no conforme» no tiene observación (marca el error)
        obtener() {
            limpiarErrores(contenedor);
            const lista = [];
            for (const item of items) {
                const r = respuestas[item.id];
                if (!r?.resultado) continue;
                const observacion = (r.observacion || '').trim();
                if (r.resultado === 'NO_CONFORME' && !observacion) {
                    const fila = contenedor.querySelector(`[data-item="${item.id}"]`);
                    const input = fila.querySelector('.insp-obs input');
                    marcarError(fila.querySelector('.insp-obs'), `Contá qué se encontró en «${item.descripcion}».`, [input]);
                    return null;
                }
                lista.push({ item: item.id, resultado: r.resultado, observacion });
            }
            return lista;
        },
    };
}
