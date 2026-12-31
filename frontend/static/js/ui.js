/**
 * SIGVER - Piezas de interfaz compartidas: notificaciones, paneles, menú,
 * contadores, botones segmentados y el registro de acciones de los botones.
 */
import { escapeHtml } from './util.js?v=146';

// ==========================================
// Acciones: data-accion="nombre" en el HTML en lugar de onclick="..."
// Cada módulo registra las suyas; un único listener las despacha.
// ==========================================
const acciones = {};

export function registrarAcciones(mapa) {
    for (const [nombre, fn] of Object.entries(mapa)) {
        if (acciones[nombre]) console.warn(`[UI] Acción duplicada: ${nombre}`);
        acciones[nombre] = fn;
    }
}

document.addEventListener('click', (e) => {
    const el = e.target.closest('[data-accion]');
    if (!el) return;
    const fn = acciones[el.dataset.accion];
    if (!fn) {
        console.warn(`[UI] Acción sin registrar: ${el.dataset.accion}`);
        return;
    }
    fn(el, e);
});

// ==========================================
// Notificaciones (toast)
// ==========================================
export function showToast(mensaje, tipo = 'success') {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = `toast ${tipo}`;

    const icono = tipo === 'success' ? 'fa-circle-check' : (tipo === 'error' ? 'fa-circle-exclamation' : 'fa-triangle-exclamation');
    const i = document.createElement('i');
    i.className = `fa-solid ${icono}`;
    i.setAttribute('aria-hidden', 'true');
    const texto = document.createElement('span');
    texto.textContent = String(mensaje).trim();
    toast.append(i, texto);

    const quitar = () => {
        if (!toast.isConnected || toast.dataset.saliendo) return;
        toast.dataset.saliendo = '1';
        toast.style.animation = 'fadeOut 0.3s ease forwards';
        setTimeout(() => toast.remove(), 300);
    };

    if (tipo === 'error') {
        // Los errores no se van solos: con el celular al sol y en la mano, 4 segundos
        // no alcanzan para leerlos. Quedan hasta que se toquen.
        toast.setAttribute('role', 'alert');
        const cerrar = document.createElement('button');
        cerrar.type = 'button';
        cerrar.className = 'toast-cerrar';
        cerrar.setAttribute('aria-label', 'Cerrar aviso');
        cerrar.innerHTML = '<i class="fa-solid fa-xmark" aria-hidden="true"></i>';
        toast.append(cerrar);
        toast.addEventListener('click', quitar);
        // Que no se acumulen: como mucho los 3 últimos errores a la vista
        const errores = container.querySelectorAll('.toast.error:not([data-saliendo])');
        if (errores.length >= 3) errores[0].remove();
    } else {
        setTimeout(quitar, 4000);
    }

    container.appendChild(toast);
}

// ==========================================
// Modo escritorio: pantalla ancha con mouse = solo consulta
// (las verificaciones se cargan desde el celular: GPS y cámara)
// ==========================================
const MQ_ESCRITORIO = window.matchMedia('(min-width: 1024px) and (hover: hover)');
export function esEscritorio() {
    return MQ_ESCRITORIO.matches;
}

export function avisarSoloCelular() {
    showToast('Las verificaciones se cargan desde el celular. En la computadora podés consultar.', 'warning');
}

// ==========================================
// Paneles (bottom sheets en el celular, laterales en escritorio)
// ==========================================
const PANELES = ['sheet-verificacion', 'sheet-regulador', 'search-sheet', 'sheet-reclamos', 'sheet-por-visitar', 'sheet-alta'];

export function cerrarPaneles(excepto = null) {
    PANELES.forEach((id) => {
        if (id !== excepto && document.getElementById(id)?.classList.contains('active')) cerrarPanel(id);
    });
}

// `foco`: elemento que recibe el foco al abrir (por defecto, el título del panel)
export function abrirPanel(id, { foco } = {}) {
    cerrarPaneles(id);
    const el = document.getElementById(id);
    if (protegidos[id]) protegidos[id].guardado = false;   // formulario nuevo
    if (el.classList.contains('active')) return;
    el.classList.add('active');
    registrarDialogo(el, { modal: false, foco, alCerrar: () => pedirCierrePanel(id) });
}

export function cerrarPanel(id) {
    const el = document.getElementById(id);
    el.classList.remove('active');
    olvidarDialogo(el);
}

// ==========================================
// Formularios protegidos: cerrar con la X, «Cancelar», Escape o el «atrás» del
// celular pregunta antes de tirar lo cargado (fotos, mediciones, respuestas).
// Guardar cierra con cerrarPanel(), sin preguntar.
// ==========================================
const protegidos = {};   // id del panel -> { form, extra, guardado }

export function protegerPanel(id, { form, extra = () => false }) {
    protegidos[id] = { form, extra, guardado: false };
}

// Después de guardar: lo que queda en el formulario ya no se pierde
export function marcarPanelGuardado(id) {
    if (protegidos[id]) protegidos[id].guardado = true;
}

function valorInicialSelect(select) {
    const opcion = [...select.options].find((o) => o.defaultSelected) || select.options[0];
    return opcion ? opcion.value : '';
}

// Hay algo que el técnico cargó a mano y se perdería al cerrar
export function formularioConDatos(form) {
    return [...form.elements].some((el) => {
        if (el.type === 'file') return el.files.length > 0;
        if (el.type === 'checkbox' || el.type === 'radio') return el.checked !== el.defaultChecked;
        if (el.tagName === 'SELECT') {
            // Solo cuenta lo que eligió la persona (no lo que sugiere el GPS)
            return Boolean(el.dataset.tocado) && el.value !== valorInicialSelect(el);
        }
        if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
            if (['hidden', 'button', 'submit'].includes(el.type)) return false;
            return el.value.trim() !== el.defaultValue.trim();
        }
        return false;
    });
}

// Las elecciones de un <select> común (no segmentado) también cuentan como tocadas
document.addEventListener('change', (e) => {
    if (e.isTrusted && e.target.tagName === 'SELECT') e.target.dataset.tocado = '1';
});

function panelConDatos(id) {
    const p = protegidos[id];
    return Boolean(p && !p.guardado && (formularioConDatos(p.form) || p.extra()));
}

export async function pedirCierrePanel(id) {
    if (panelConDatos(id)) {
        const descartar = await confirmar({
            titulo: '¿Descartar lo cargado?',
            texto: 'Si salís ahora se pierden las fotos y los datos de este formulario.',
            aceptar: 'Descartar',
            cancelar: 'Seguir cargando',
        });
        if (!descartar) return false;
    }
    cerrarPanel(id);
    return true;
}

// Cualquier .btn-close cierra el panel que lo contiene (preguntando si hay datos)
document.addEventListener('click', (e) => {
    const panel = e.target.closest('.btn-close')?.closest('.bottom-sheet');
    if (panel) pedirCierrePanel(panel.id);
});

// ==========================================
// Errores junto al campo (en lugar de alert()): el mensaje queda debajo de
// lo que hay que corregir, el campo se marca en rojo y recibe el foco.
// Se borra solo cuando la persona vuelve a escribir o elegir.
// ==========================================
let contadorErrores = 0;

export function marcarError(ancla, mensaje, campos = []) {
    let p = ancla.nextElementSibling?.classList.contains('campo-error') ? ancla.nextElementSibling : null;
    if (!p) {
        p = document.createElement('p');
        p.className = 'campo-error';
        p.id = `campo-error-${++contadorErrores}`;
        p.setAttribute('role', 'alert');
        ancla.after(p);
    }
    p.innerHTML = '<i class="fa-solid fa-circle-exclamation" aria-hidden="true"></i><span></span>';
    p.querySelector('span').textContent = mensaje;
    const quitar = () => quitarError(p, campos);
    campos.forEach((c) => {
        c.setAttribute('aria-invalid', 'true');
        c.setAttribute('aria-describedby', p.id);
        c.addEventListener('input', quitar, { once: true });
        c.addEventListener('change', quitar, { once: true });
    });
    (campos[0] || ancla).focus?.({ preventScroll: false });
}

// Lee un campo numérico y lo valida contra sus límites
// ({ etiqueta, min, max, unidad, entero, decimales = 2 }). Devuelve el número
// (redondeado, o entero), null si está vacío, o undefined si no es válido (en
// ese caso ya marcó el error en el campo). Si un valor no entra, el servidor
// rechazaría la verificación entera, ya guardada en el celular y sin forma de
// corregirla: por eso se avisa acá, antes de guardar.
export function leerNumero(campo, { etiqueta, min, max, unidad, entero, decimales = 2 }, ancla) {
    const texto = campo.value.trim();
    if (texto === '') {
        // type="number" deja el valor vacío si lo escrito no es un número
        if (campo.validity?.badInput) {
            marcarError(ancla || campo, `${etiqueta} no es un número válido.`, [campo]);
            return undefined;
        }
        return null;
    }
    const numero = Number(texto);
    const fuera = !Number.isFinite(numero) || numero < min || numero > max;
    if (fuera || (entero && !Number.isInteger(numero))) {
        const rango = `entre ${min.toLocaleString('es-PY')} y ${max.toLocaleString('es-PY')}${unidad ? ` ${unidad}` : ''}`;
        marcarError(ancla || campo, entero && !fuera
            ? `${etiqueta} va sin decimales.`
            : `${etiqueta} tiene que estar ${rango}.`, [campo]);
        return undefined;
    }
    const factor = 10 ** decimales;
    return entero ? numero : Math.round(numero * factor) / factor;
}

function quitarError(p, campos) {
    p.remove();
    campos.forEach((c) => {
        c.removeAttribute('aria-invalid');
        if (c.getAttribute('aria-describedby') === p.id) c.removeAttribute('aria-describedby');
    });
}

export function limpiarErrores(raiz) {
    raiz.querySelectorAll('.campo-error').forEach((p) => p.remove());
    raiz.querySelectorAll('[aria-invalid="true"]').forEach((c) => {
        c.removeAttribute('aria-invalid');
        if (c.getAttribute('aria-describedby')?.startsWith('campo-error-')) c.removeAttribute('aria-describedby');
    });
}

// ==========================================
// Confirmación propia (en lugar de confirm(), que en la app instalada
// muestra «localhost dice…» y no sigue el estilo de SIGVER)
// ==========================================
let resolverConfirmacion = null;

export function confirmar({ titulo, texto = '', aceptar = 'Aceptar', cancelar = 'Cancelar', peligro = true }) {
    if (resolverConfirmacion) resolverConfirmacion(false);
    document.getElementById('titulo-confirmar').textContent = titulo;
    const p = document.getElementById('texto-confirmar');
    p.textContent = texto;
    p.hidden = !texto;
    const btnSi = document.getElementById('btn-confirmar-si');
    btnSi.textContent = aceptar;
    btnSi.className = `btn ${peligro ? 'btn-danger' : 'btn-primary'}`;
    document.getElementById('btn-confirmar-no').textContent = cancelar;
    return new Promise((resolve) => {
        resolverConfirmacion = resolve;
        // El foco arranca en la opción que no pierde nada
        abrirModal('modal-confirmar', {
            alCerrar: () => responderConfirmacion(false),
            foco: document.getElementById('btn-confirmar-no'),
        });
    });
}

function responderConfirmacion(valor) {
    cerrarModal('modal-confirmar');
    const resolver = resolverConfirmacion;
    resolverConfirmacion = null;
    resolver?.(valor);
}

document.getElementById('btn-confirmar-si').addEventListener('click', () => responderConfirmacion(true));
document.getElementById('btn-confirmar-no').addEventListener('click', () => responderConfirmacion(false));

// ==========================================
// Diálogos accesibles por teclado y lector de pantalla
// Paneles (no modales: el mapa sigue usable) y modales (bloquean lo de atrás).
// Al abrir: el foco va al título, que anuncia el nombre del diálogo.
// Escape cierra el de arriba; en los modales el Tab no se escapa;
// al cerrar, el foco vuelve a donde estaba.
// ==========================================
const ENFOCABLES = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), '
    + 'select:not([disabled]):not([hidden]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const pilaDialogos = [];   // { el, origen, modal, alCerrar }

function registrarDialogo(el, { modal, alCerrar, foco }) {
    olvidarDialogo(el);
    el.setAttribute('aria-modal', String(modal));
    pilaDialogos.push({ el, origen: document.activeElement, modal, alCerrar });
    asegurarGuardia();
    requestAnimationFrame(() => {
        if (foco) {
            foco.focus({ preventScroll: true });
            return;
        }
        const titulo = document.getElementById(el.getAttribute('aria-labelledby'));
        if (titulo) {
            titulo.setAttribute('tabindex', '-1');
            titulo.focus({ preventScroll: true });
        } else {
            el.querySelector(ENFOCABLES)?.focus({ preventScroll: true });
        }
    });
}

function olvidarDialogo(el) {
    const i = pilaDialogos.findIndex((d) => d.el === el);
    if (i === -1) return;
    const [dialogo] = pilaDialogos.splice(i, 1);
    soltarGuardia();
    // Devolver el foco solo si sigue dentro del diálogo que se cerró (o en ninguna parte)
    const foco = document.activeElement;
    if ((foco === document.body || el.contains(foco)) && dialogo.origen?.isConnected) {
        dialogo.origen.focus({ preventScroll: true });
    }
}

export function abrirModal(id, { alCerrar, foco } = {}) {
    const el = document.getElementById(id);
    el.style.display = 'flex';
    // Siempre desde arriba: si no, reabre a la altura en que quedó la vez anterior
    el.querySelectorAll('.modal-card').forEach((card) => { card.scrollTop = 0; });
    registrarDialogo(el, { modal: true, foco, alCerrar: alCerrar || (() => cerrarModal(id)) });
}

export function cerrarModal(id) {
    const el = document.getElementById(id);
    el.style.display = 'none';
    olvidarDialogo(el);
}

// ==========================================
// Botón «atrás» del celular (y del navegador)
// Con la app instalada, «atrás» sin esto sale de SIGVER y se pierde lo cargado.
// Mientras haya un panel, modal o menú abierto se agrega UNA entrada al
// historial (la «guardia»): «atrás» la consume y cierra el diálogo de arriba
// (los formularios con datos preguntan antes). Si queda algo abierto, se repone.
// ==========================================
let saltarPopstate = false;

function asegurarGuardia() {
    if (pilaDialogos.length && !history.state?.sigverGuardia) {
        history.pushState({ sigverGuardia: true }, '');
    }
}

function soltarGuardia() {
    // Se cerró todo desde la pantalla: sacar la guardia para que el próximo
    // «atrás» no quede «muerto». El popstate que genera se ignora.
    if (!pilaDialogos.length && history.state?.sigverGuardia && !saltarPopstate) {
        saltarPopstate = true;
        history.back();
    }
}

// Al recargar la página con la guardia puesta no hay nada abierto: limpiarla
if (history.state?.sigverGuardia) history.replaceState(null, '');

window.addEventListener('popstate', () => {
    if (saltarPopstate) {
        saltarPopstate = false;
        asegurarGuardia();   // si mientras tanto se abrió otro diálogo, protegerlo
        return;
    }
    const arriba = pilaDialogos[pilaDialogos.length - 1];
    if (!arriba) return;
    arriba.alCerrar();
    // Queda algo abierto (otro diálogo debajo, o se eligió «Seguir cargando»)
    asegurarGuardia();
});

document.addEventListener('keydown', (e) => {
    const arriba = pilaDialogos[pilaDialogos.length - 1];
    if (!arriba) return;
    if (e.key === 'Escape') {
        e.preventDefault();
        arriba.alCerrar();
        return;
    }
    if (e.key !== 'Tab' || !arriba.modal) return;
    const enfocables = [...arriba.el.querySelectorAll(ENFOCABLES)].filter((x) => x.offsetParent !== null);
    if (!enfocables.length) return;
    const primero = enfocables[0];
    const ultimo = enfocables[enfocables.length - 1];
    const dentro = arriba.el.contains(document.activeElement);
    if (e.shiftKey && (document.activeElement === primero || !dentro)) {
        e.preventDefault();
        ultimo.focus();
    } else if (!e.shiftKey && (document.activeElement === ultimo || !dentro)) {
        e.preventDefault();
        primero.focus();
    }
});

// ==========================================
// Menú lateral y barra de navegación
// ==========================================
export function abrirMenu() {
    const menu = document.getElementById('sidebar-menu');
    menu.classList.add('active');
    document.getElementById('sidebar-overlay').classList.add('active');
    // En el celular el menú se superpone: Escape lo cierra y el foco vuelve al botón
    registrarDialogo(menu, { modal: false, alCerrar: cerrarMenu });
}

export function cerrarMenu() {
    const menu = document.getElementById('sidebar-menu');
    menu.classList.remove('active');
    document.getElementById('sidebar-overlay').classList.remove('active');
    olvidarDialogo(menu);
}

export function menuAbierto() {
    return document.getElementById('sidebar-menu').classList.contains('active');
}

export function marcarNav(nombre) {
    document.querySelectorAll('.nav-item').forEach((n) => n.classList.toggle('activo', n.dataset.nav === nombre));
}

registrarAcciones({
    'abrir-menu': abrirMenu,
    'cerrar-menu': cerrarMenu,
});

// ==========================================
// Contadores e insignia de estado
// ==========================================
export function ponerBadge(id, n) {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = n;
    el.style.display = n > 0 ? '' : 'none';
}

export function setStatus(texto, esError = false) {
    const badge = document.getElementById('status-badge');
    if (!badge) return;
    badge.textContent = texto;
    badge.style.display = 'inline-flex';
    badge.classList.remove('offline');
    badge.classList.toggle('error', esError);
}

// ==========================================
// Botones segmentados
// Cada .segmented[data-for] dibuja un botón por <option> del <select> oculto;
// los formularios siguen leyendo el valor del select.
// ==========================================
// Controles segmentados: un grupo de opciones (radio) que reemplaza a un <select>
// oculto. Accesible como radiogroup: nombre del grupo = la etiqueta visible de
// arriba, flechas para cambiar de opción y un solo punto de Tab por grupo.
function pintarSegmentado(contenedor) {
    const select = document.getElementById(contenedor.dataset.for);
    const botones = [...contenedor.querySelectorAll('[role="radio"]')];
    const hayElegido = botones.some((b) => b.dataset.valor === select.value);
    botones.forEach((b, i) => {
        const elegido = b.dataset.valor === select.value;
        b.setAttribute('aria-checked', String(elegido));
        // Sin opción elegida, el Tab entra por la primera
        b.tabIndex = elegido || (!hayElegido && i === 0) ? 0 : -1;
    });
}

function elegirSegmento(contenedor, boton, { enfocar = false } = {}) {
    const select = document.getElementById(contenedor.dataset.for);
    select.value = boton.dataset.valor;
    select.dataset.tocado = '1';
    select.dispatchEvent(new Event('change', { bubbles: true }));
    if (enfocar) boton.focus();
}

export function iniciarSegmentados() {
    document.querySelectorAll('.segmented[data-for]').forEach((contenedor) => {
        const select = document.getElementById(contenedor.dataset.for);
        contenedor.setAttribute('role', 'radiogroup');
        const etiqueta = contenedor.previousElementSibling;
        if (etiqueta?.classList.contains('field-label')) {
            etiqueta.id ||= `${select.id}-etiqueta`;
            contenedor.setAttribute('aria-labelledby', etiqueta.id);
        }
        contenedor.innerHTML = [...select.options].map((o) => `
            <button type="button" role="radio" aria-checked="false" data-valor="${escapeHtml(o.value)}">
                ${o.dataset.color ? `<span class="punto" style="background: ${o.dataset.color};" aria-hidden="true"></span>` : ''}${escapeHtml(o.textContent)}
            </button>`).join('');
        contenedor.addEventListener('click', (e) => {
            const btn = e.target.closest('[role="radio"]');
            if (btn) elegirSegmento(contenedor, btn);
        });
        contenedor.addEventListener('keydown', (e) => {
            const botones = [...contenedor.querySelectorAll('[role="radio"]')];
            const actual = botones.indexOf(document.activeElement);
            if (actual === -1) return;
            const paso = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
            let destino = null;
            if (paso) destino = botones[(actual + paso + botones.length) % botones.length];
            else if (e.key === 'Home') destino = botones[0];
            else if (e.key === 'End') destino = botones[botones.length - 1];
            if (!destino) return;
            e.preventDefault();
            elegirSegmento(contenedor, destino, { enfocar: true });
        });
        select.addEventListener('change', () => pintarSegmentado(contenedor));
        pintarSegmentado(contenedor);
    });
}

export function repintarSegmentados(form) {
    // form.reset() no dispara 'change': se repinta a mano después del reset
    setTimeout(() => {
        form.querySelectorAll('select').forEach((s) => delete s.dataset.tocado);
        form.querySelectorAll('.segmented[data-for]').forEach(pintarSegmentado);
    }, 0);
}

// Cierra el popup de Leaflet que haya abierto (al abrir un formulario)
export function cerrarPopupsMapa() {
    document.querySelectorAll('.leaflet-popup-close-button').forEach((btn) => btn.click());
}
