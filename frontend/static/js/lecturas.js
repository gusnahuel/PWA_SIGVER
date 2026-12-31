/**
 * SIGVER - Lecturas del control (paso 3 del regulador): lo que marca cada
 * unidad del banco en esta visita (contador de operaciones, posición del tap,
 * arrastradores y modo del control) y los ajustes del control.
 * Los datos de placa están en elementos.js y se cargan una vez; esto se lee en
 * cada visita. La lista de unidades la avisa elementos.js con el evento
 * 'sigver:unidades' (incluye las agregadas en esta misma verificación).
 */
import { escapeHtml } from './util.js?v=149';
import { leerNumero, limpiarErrores, marcarError } from './ui.js?v=149';

const TAP_MAXIMO = 16;
const CONTADOR = { etiqueta: 'El contador', min: 0, max: 99999999, entero: true };
const AJUSTES = {
    'reg-tension-ref': { etiqueta: 'La tensión de referencia', min: 90, max: 140, unidad: 'V', decimales: 1 },
    'reg-ancho-banda': { etiqueta: 'El ancho de banda', min: 0.5, max: 10, unidad: 'V', decimales: 1 },
    'reg-temporizacion': { etiqueta: 'La temporización', min: 1, max: 600, unidad: 's', entero: true },
    'reg-tension-salida': { etiqueta: 'La tensión de salida', min: 90, max: 140, unidad: 'V', decimales: 1 },
    'reg-corriente': { etiqueta: 'La corriente de carga', min: 0, max: 5000, unidad: 'A', decimales: 1 },
    'reg-comp-r': { etiqueta: 'La compensación R', min: -24, max: 24, unidad: 'V', decimales: 1 },
    'reg-comp-x': { etiqueta: 'La compensación X', min: -24, max: 24, unidad: 'V', decimales: 1 },
    'reg-lim-inf': { etiqueta: 'El límite inferior', min: 90, max: 140, unidad: 'V', decimales: 1 },
    'reg-lim-sup': { etiqueta: 'El límite superior', min: 90, max: 140, unidad: 'V', decimales: 1 },
    'reg-fp': { etiqueta: 'El factor de potencia', min: -1, max: 1, decimales: 2 },
    'reg-demanda': { etiqueta: 'La demanda máxima', min: 0, max: 5000, unidad: 'A', decimales: 1 },
};

// Los límites solo se piden con el limitador habilitado
document.getElementById('reg-limitador')?.addEventListener('change', mostrarLimites);
export function mostrarLimites() {
    const habilitado = document.getElementById('reg-limitador').value === 'HABILITADO';
    document.getElementById('reg-limites').hidden = !habilitado;
    if (!habilitado) ['reg-lim-inf', 'reg-lim-sup'].forEach((id) => { document.getElementById(id).value = ''; });
}

let unidades = [];      // [{ id, nombre, ultimo_contador }]
let valores = {};       // por id de unidad: lo que escribió el técnico (sobrevive a repintar la lista)

// 0 → «N», 5 → «5 subir», -3 → «3 bajar» (como el indicador del regulador)
export function textoTap(valor) {
    if (valor === null || valor === undefined || valor === '') return '';
    const n = Number(valor);
    if (n === 0) return 'N';
    return `${Math.abs(n)} ${n > 0 ? 'subir' : 'bajar'}`;
}

const formatoMiles = (n) => Number(n).toLocaleString('es-PY');

// En el selector, forma corta (entran tres por fila en el celular): ↑ 5, N, ↓ 3
const tapCorto = (n) => (n === 0 ? 'N' : `${n > 0 ? '↑' : '↓'} ${Math.abs(n)}`);

function opcionesTap(elegido) {
    const opciones = ['<option value="">—</option>'];
    for (let n = TAP_MAXIMO; n >= -TAP_MAXIMO; n -= 1) {
        opciones.push(`<option value="${n}"${String(n) === String(elegido) ? ' selected' : ''} aria-label="${textoTap(n)}">${tapCorto(n)}</option>`);
    }
    return opciones.join('');
}

export function reiniciarLecturas() {
    valores = {};
    pintar();
}

document.addEventListener('sigver:unidades', (e) => {
    unidades = e.detail;
    pintar();
});

function pintar() {
    const lista = document.getElementById('lista-lecturas');
    if (!lista) return;
    const cargadas = unidades.filter((u) => tieneDatos(valores[u.id])).length;
    document.getElementById('reg-lect-cuenta').textContent = unidades.length
        ? `${cargadas} de ${unidades.length}` : 'Sin unidades';
    if (!unidades.length) {
        lista.innerHTML = '<p class="ayuda" style="margin: 0 0 12px;">Agregá las unidades del banco (arriba) para registrar sus lecturas.</p>';
        return;
    }
    lista.innerHTML = unidades.map((u) => {
        const v = valores[u.id] || {};
        const anterior = u.ultimo_contador !== null && u.ultimo_contador !== undefined
            ? `Visita anterior: ${formatoMiles(u.ultimo_contador)}` : 'Sin lectura anterior';
        const pre = `lect-${u.id}`;
        return `
        <div class="lectura-unidad" data-unidad="${escapeHtml(u.id)}">
            <div class="med-titulo">${escapeHtml(u.nombre)}</div>
            <div class="campo">
                <label class="field-label" for="${pre}-contador">Contador de operaciones</label>
                <input type="number" id="${pre}-contador" data-campo="contador_operaciones" class="form-control"
                       inputmode="numeric" min="0" step="1" value="${escapeHtml(v.contador_operaciones ?? '')}">
                <div class="ayuda" data-aviso-contador>${escapeHtml(anterior)}</div>
            </div>
            <div class="form-row form-row-3">
                <div class="campo">
                    <label class="field-label" for="${pre}-tap">Tap actual</label>
                    <select id="${pre}-tap" data-campo="posicion_tap" class="form-control">${opcionesTap(v.posicion_tap)}</select>
                </div>
                <div class="campo">
                    <label class="field-label" for="${pre}-min">Arrastr. mín.</label>
                    <select id="${pre}-min" data-campo="tap_minimo" class="form-control">${opcionesTap(v.tap_minimo)}</select>
                </div>
                <div class="campo">
                    <label class="field-label" for="${pre}-max">Arrastr. máx.</label>
                    <select id="${pre}-max" data-campo="tap_maximo" class="form-control">${opcionesTap(v.tap_maximo)}</select>
                </div>
            </div>
            <div class="form-row">
                <div class="campo">
                    <label class="field-label" for="${pre}-modo">Modo del control</label>
                    <select id="${pre}-modo" data-campo="modo_control" class="form-control">
                        <option value="">—</option>
                        <option value="AUTOMATICO"${v.modo_control === 'AUTOMATICO' ? ' selected' : ''}>Automático</option>
                        <option value="MANUAL"${v.modo_control === 'MANUAL' ? ' selected' : ''}>Manual</option>
                    </select>
                </div>
                <label class="check-clave" style="align-self: end;">
                    <input type="checkbox" data-campo="arrastradores_repuestos"${v.arrastradores_repuestos ? ' checked' : ''}>
                    Repuse los arrastradores
                </label>
            </div>
        </div>`;
    }).join('');
    unidades.forEach((u) => avisarContador(u.id));
}

function tieneDatos(v) {
    return Boolean(v) && Object.values(v).some((x) => x !== '' && x !== false && x !== null && x !== undefined);
}

// Un contador menor que el de la visita anterior no se rechaza (puede haberse
// cambiado el control), pero se avisa: suele ser un número mal tipeado
function avisarContador(id) {
    const fila = document.querySelector(`.lectura-unidad[data-unidad="${CSS.escape(id)}"]`);
    const unidad = unidades.find((u) => u.id === id);
    if (!fila || !unidad) return;
    const aviso = fila.querySelector('[data-aviso-contador]');
    const hoy = valores[id]?.contador_operaciones;
    const antes = unidad.ultimo_contador;
    const hayAnterior = antes !== null && antes !== undefined;
    let texto = hayAnterior ? `Visita anterior: ${formatoMiles(antes)}` : 'Sin lectura anterior';
    let alerta = false;
    if (hayAnterior && hoy !== '' && hoy !== undefined && Number.isInteger(Number(hoy))) {
        const diferencia = Number(hoy) - antes;
        if (diferencia < 0) {
            texto = `Es menor que en la visita anterior (${formatoMiles(antes)}): revisá el número o anotá si se cambió el control.`;
            alerta = true;
        } else {
            texto += ` · +${formatoMiles(diferencia)} operaciones`;
        }
    }
    aviso.textContent = texto;
    aviso.style.color = alerta ? 'var(--warning, #b45309)' : '';
}

document.addEventListener('input', guardarCambio);
document.addEventListener('change', guardarCambio);
function guardarCambio(e) {
    const campo = e.target.closest('.lectura-unidad [data-campo]');
    if (!campo) return;
    const id = campo.closest('.lectura-unidad').dataset.unidad;
    valores[id] = valores[id] || {};
    valores[id][campo.dataset.campo] = campo.type === 'checkbox' ? campo.checked : campo.value;
    if (campo.dataset.campo === 'contador_operaciones') avisarContador(id);
    const cargadas = unidades.filter((u) => tieneDatos(valores[u.id])).length;
    document.getElementById('reg-lect-cuenta').textContent = `${cargadas} de ${unidades.length}`;
}

export function hayLecturas() {
    return unidades.some((u) => tieneDatos(valores[u.id]));
}

// Para el resumen: cuántas unidades se leyeron y cuántas están en manual
export function estadoLecturas() {
    const leidas = unidades.filter((u) => tieneDatos(valores[u.id]));
    return {
        total: unidades.length,
        leidas: leidas.length,
        manuales: leidas.filter((u) => valores[u.id].modo_control === 'MANUAL').length,
    };
}

const aEntero = (texto) => (texto === '' || texto === undefined ? null : Number(texto));

/**
 * Lecturas listas para enviar (solo las unidades con algún dato), o null si
 * hay un error (ya marcado en el campo). La regla de los arrastradores es la
 * del servidor: mínimo ≤ tap actual ≤ máximo.
 */
export function obtenerLecturas() {
    const lista = document.getElementById('lista-lecturas');
    limpiarErrores(lista);
    const resultado = [];
    for (const u of unidades) {
        const v = valores[u.id];
        if (!tieneDatos(v)) continue;
        const fila = lista.querySelector(`.lectura-unidad[data-unidad="${CSS.escape(u.id)}"]`);
        const contador = leerNumero(fila.querySelector('[data-campo="contador_operaciones"]'),
            { ...CONTADOR, etiqueta: `El contador de ${u.nombre}` });
        if (contador === undefined) return null;
        const tap = aEntero(v.posicion_tap);
        const minimo = aEntero(v.tap_minimo);
        const maximo = aEntero(v.tap_maximo);
        const selectMin = fila.querySelector('[data-campo="tap_minimo"]');
        if (minimo !== null && maximo !== null && minimo > maximo) {
            marcarError(selectMin.closest('.form-row'), `En ${u.nombre}, el arrastrador mínimo es mayor que el máximo.`,
                [selectMin, fila.querySelector('[data-campo="tap_maximo"]')]);
            return null;
        }
        if (tap !== null && ((minimo !== null && tap < minimo) || (maximo !== null && tap > maximo))) {
            marcarError(selectMin.closest('.form-row'),
                `En ${u.nombre}, el tap actual queda fuera de los arrastradores: revisá la lectura (se leen antes de reponerlos).`,
                [fila.querySelector('[data-campo="posicion_tap"]')]);
            return null;
        }
        resultado.push({
            elemento: u.id,
            contador_operaciones: contador,
            posicion_tap: tap,
            tap_minimo: minimo,
            tap_maximo: maximo,
            arrastradores_repuestos: v.arrastradores_repuestos === undefined ? null : Boolean(v.arrastradores_repuestos),
            modo_control: v.modo_control || '',
        });
    }
    return resultado;
}

/** Ajustes del control, o null si alguno está fuera de rango (ya marcado). */
// Un error dentro de «Más ajustes» (plegado) no se vería: se abre y se enfoca el campo
function abrirSiPlegado(campo) {
    const plegada = campo.closest('details');
    if (plegada && !plegada.open) { plegada.open = true; campo.focus(); }
    return null;
}

// Ajustes, lo que muestra el control y la prueba funcional (null si un número no entra: ya quedó marcado)
export function obtenerAjustesControl() {
    const datos = {
        ajustes_control: document.getElementById('reg-ajustes').value,
        prueba_funcional: document.getElementById('reg-prueba-funcional').value,
        limitador_tension: document.getElementById('reg-limitador').value,
        flujo_inverso: document.getElementById('reg-flujo-inverso').value,
    };
    const nombres = { 'reg-tension-ref': 'tension_referencia_v', 'reg-ancho-banda': 'ancho_banda_v',
        'reg-temporizacion': 'temporizacion_s', 'reg-tension-salida': 'tension_salida_v',
        'reg-corriente': 'corriente_carga_a', 'reg-comp-r': 'compensacion_r_v', 'reg-comp-x': 'compensacion_x_v',
        'reg-lim-inf': 'limite_inferior_v', 'reg-lim-sup': 'limite_superior_v', 'reg-fp': 'factor_potencia',
        'reg-demanda': 'demanda_maxima_a' };
    for (const [id, limites] of Object.entries(AJUSTES)) {
        const campo = document.getElementById(id);
        limpiarErrores(campo.closest('.campo'));
        const numero = leerNumero(campo, limites);
        if (numero === undefined) return abrirSiPlegado(campo);
        datos[nombres[id]] = numero === null ? '' : numero;
    }
    if (datos.limite_inferior_v !== '' && datos.limite_superior_v !== ''
        && datos.limite_inferior_v >= datos.limite_superior_v) {
        const campo = document.getElementById('reg-lim-inf');
        marcarError(campo.closest('.form-row'), 'El límite inferior tiene que ser menor que el superior.', [campo]);
        return abrirSiPlegado(campo);
    }
    return datos;
}
