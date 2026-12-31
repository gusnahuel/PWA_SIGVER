/**
 * SIGVER - «Por visitar»: adónde le conviene ir hoy al técnico.
 *
 *   - Reguladores de sus agencias con la inspección vencida o por vencer.
 *   - ETC cercanos (los ETC no tienen agencia: se toman los que están a menos
 *     de RADIO_ETC_KM de donde está parado).
 *   - Sus reclamos sin terminar.
 *
 * Ordenado por distancia con el GPS; sin GPS, por urgencia. Todo sale de lo que
 * el celular ya tiene guardado (mapa y reclamos): funciona sin señal.
 */
import { estado } from './estado.js?v=148';
import { abrirPanel, cerrarMenu, esEscritorio, marcarNav, menuAbierto, registrarAcciones } from './ui.js?v=148';
import {
    calcularDistanciaMetros, diasParaInspeccion, escapeHtml, nombreSubestacion, textoDistancia,
} from './util.js?v=148';
import { cerrarTarjetaEquipo, pedirPosicion } from './mapa.js?v=148';
import { abrirFormularioVerificacion } from './verificacion-etc.js?v=148';
import { abrirFormularioRegulador } from './verificacion-regulador.js?v=148';
import { abrirReclamos } from './reclamos.js?v=148';

const DIAS_AVISO = 15;        // también los que vencen en las próximas dos semanas
const RADIO_ETC_KM = 30;      // ETC cercanos (y reguladores, si el usuario opera todo el departamento)
const ESTADOS_ACTIVOS = ['ABIERTO', 'ASIGNADO', 'EN_PROCESO'];
const ORDEN_PRIORIDAD = { CRITICA: 0, ALTA: 1, MEDIA: 2, BAJA: 3 };
const CLASE_PRIORIDAD = { CRITICA: 'chip-peligro', ALTA: 'chip-aviso', MEDIA: 'chip-info', BAJA: 'chip-neutro' };
const TEXTO_PRIORIDAD = { CRITICA: 'Crítica', ALTA: 'Alta', MEDIA: 'Media', BAJA: 'Baja' };

function reclamosActivos() {
    let reclamos = [];
    try {
        reclamos = JSON.parse(localStorage.getItem('sigver_reclamos_cache') || '[]');
    } catch { /* caché dañada: sin reclamos */ }
    return reclamos.filter((r) => ESTADOS_ACTIVOS.includes(r.estado));
}

function distanciaA(f, yo) {
    if (!yo || !f?.geometry) return null;
    const [lng, lat] = f.geometry.coordinates;
    return calcularDistanciaMetros(yo.lat, yo.lng, Number(lat), Number(lng));
}

// Una fila por equipo: si tiene reclamo e inspección pendiente, las dos cosas juntas
export function armarLista(yo) {
    const agencias = estado.usuario?.agencias ?? null;   // null: todo el departamento
    const cerca = (metros) => metros !== null && metros <= RADIO_ETC_KM * 1000;
    const filas = new Map();
    const fila = (f, tipo) => {
        const clave = `${tipo}:${f.id}`;
        if (!filas.has(clave)) filas.set(clave, { f, tipo, distancia: distanciaA(f, yo), dias: null, reclamos: [] });
        return filas.get(clave);
    };

    for (const f of estado.sitios || []) {
        const dias = diasParaInspeccion(f.properties);
        if (dias === null || dias > DIAS_AVISO) continue;
        const mio = agencias ? agencias.includes(f.properties.agencia_id) : cerca(distanciaA(f, yo));
        if (mio) fila(f, 'REGULADOR').dias = dias;
    }
    for (const f of estado.equipos || []) {
        const dias = diasParaInspeccion(f.properties);
        if (dias === null || dias > DIAS_AVISO || !cerca(distanciaA(f, yo))) continue;
        fila(f, 'ETC').dias = dias;
    }

    const sueltos = [];   // reclamos de un equipo que no está en el mapa del celular
    for (const r of reclamosActivos()) {
        const etc = r.equipo_etc && (estado.equipos || []).find((f) => String(f.id) === String(r.equipo_etc));
        const sitio = !etc && r.componente
            && (estado.sitios || []).find((f) => String(f.properties.componente_id) === String(r.componente));
        if (etc || sitio) fila(etc || sitio, etc ? 'ETC' : 'REGULADOR').reclamos.push(r);
        else sueltos.push(r);
    }

    const lista = [...filas.values()];
    lista.sort(yo ? porDistancia : porUrgencia);
    return { lista, sueltos };
}

function porDistancia(a, b) {
    return (a.distancia ?? Infinity) - (b.distancia ?? Infinity);
}

// Sin GPS: primero los reclamos (por prioridad), después las inspecciones más vencidas
function porUrgencia(a, b) {
    const prioridad = (fila) => Math.min(4, ...fila.reclamos.map((r) => ORDEN_PRIORIDAD[r.prioridad] ?? 2));
    return prioridad(a) - prioridad(b) || (a.dias ?? Infinity) - (b.dias ?? Infinity);
}

function chipInspeccion(dias) {
    if (dias === null) return '';
    if (dias === -Infinity) return '<span class="chip chip-peligro">Nunca verificado</span>';
    const n = Math.abs(Math.round(dias));
    if (dias < 0) return `<span class="chip chip-peligro">Inspección vencida hace ${n === 1 ? '1 día' : `${n} días`}</span>`;
    if (n === 0) return '<span class="chip chip-aviso">La inspección vence hoy</span>';
    return `<span class="chip chip-aviso">La inspección vence en ${n === 1 ? '1 día' : `${n} días`}</span>`;
}

function chipReclamo(r) {
    const prioridad = (r.prioridad || 'MEDIA').toUpperCase();
    return `<span class="chip ${CLASE_PRIORIDAD[prioridad] || ''}">Reclamo ${escapeHtml(r.id_reclamo)} · ${TEXTO_PRIORIDAD[prioridad] || ''}</span>`;
}

function htmlFila({ f, tipo, distancia, dias, reclamos }) {
    const p = f.properties;
    const esReg = tipo === 'REGULADOR';
    const [lng, lat] = f.geometry.coordinates;
    const destino = `https://www.google.com/maps/dir/?api=1&destination=${Number(lat)},${Number(lng)}`;
    const verificar = esReg
        ? `data-accion="por-visitar-verificar" data-tipo="REGULADOR" data-id="${escapeHtml(p.componente_id)}" data-codigo="${escapeHtml(p.id_sitio)}"`
        : `data-accion="por-visitar-verificar" data-tipo="ETC" data-id="${escapeHtml(f.id)}" data-codigo="${escapeHtml(p.nro_equipo)}"`;
    const problema = esReg ? ['OBSERVADO', 'CRITICO', 'FUERA_SERVICIO'].includes(p.estado_general) : p.tiene_problema_actual;
    return `
        <article class="reclamo-card visita-card">
            <div class="visita-cabecera">
                <span class="tarjeta-icono ${esReg ? 'reg' : ''}"><i class="fa-solid ${esReg ? 'fa-plug' : 'fa-bolt'}" aria-hidden="true"></i></span>
                <div class="visita-nombre">
                    <div class="reclamo-titulo">${esReg ? escapeHtml(p.id_sitio) : `ETC ${escapeHtml(p.nro_equipo)}`}</div>
                    <div class="visita-sub">${escapeHtml(nombreSubestacion(p))}</div>
                </div>
                ${distancia !== null ? `<span class="visita-distancia">${textoDistancia(distancia)}</span>` : ''}
            </div>
            <div class="reclamo-meta">
                ${reclamos.map(chipReclamo).join('')}
                ${chipInspeccion(dias)}
                ${problema ? '<span class="chip chip-peligro">Con problema en la última visita</span>' : ''}
            </div>
            <div class="tarjeta-acciones">
                <a class="btn btn-outline" href="${destino}" target="_blank" rel="noopener">
                    <i class="fa-solid fa-diamond-turn-right" aria-hidden="true"></i> Ir
                </a>
                ${reclamos.length ? `<button type="button" class="btn btn-outline" data-accion="abrir-reclamos">
                    <i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i> Reclamo</button>` : ''}
                <button type="button" class="btn btn-primary solo-campo" ${verificar}>
                    <i class="fa-solid fa-clipboard-check" aria-hidden="true"></i> Verificar
                </button>
            </div>
        </article>`;
}

function htmlSuelto(r) {
    return `
        <article class="reclamo-card visita-card">
            <div class="reclamo-titulo">${r.equipo_nro ? `ETC ${escapeHtml(r.equipo_nro)}` : 'Reclamo'} <span class="visita-sub">· sin ubicación en el mapa</span></div>
            <div class="reclamo-meta">${chipReclamo(r)}</div>
            <button type="button" class="btn btn-outline btn-block" data-accion="abrir-reclamos">Ver el reclamo</button>
        </article>`;
}

function pintar(yo) {
    const { lista, sueltos } = armarLista(yo);
    const total = lista.length + sueltos.length;
    document.getElementById('por-visitar-sub').textContent = total
        ? `${total === 1 ? '1 equipo' : `${total} equipos`} · ${yo ? 'del más cercano al más lejano' : 'sin GPS: del más urgente al menos urgente'}`
        : '';
    const avisoGps = yo ? '' : `
        <div class="popup-nota aviso"><i class="fa-solid fa-location-crosshairs" aria-hidden="true"></i>
            Sin tu ubicación no se pueden elegir los ETC cercanos: activá el GPS y tocá actualizar.</div>`;
    document.getElementById('lista-por-visitar').innerHTML = avisoGps + (total
        ? lista.map(htmlFila).join('') + sueltos.map(htmlSuelto).join('')
        : `<div class="empty-state ok"><i class="fa-solid fa-circle-check" aria-hidden="true"></i>
            Nada pendiente: ninguna inspección vence en los próximos ${DIAS_AVISO} días y no tenés reclamos abiertos.</div>`);
}

async function cargar() {
    const contenedor = document.getElementById('lista-por-visitar');
    contenedor.innerHTML = '<div class="empty-state"><span class="spinner"></span> Buscando tu ubicación...</div>';
    let yo = null;
    try {
        yo = await pedirPosicion();
    } catch { /* sin permiso o sin GPS: se ordena por urgencia */ }
    pintar(yo);
}

export function abrirPorVisitar() {
    const estabaAbiertoElMenu = menuAbierto();
    cerrarMenu();
    cerrarTarjetaEquipo();
    marcarNav('por-visitar');
    setTimeout(() => {
        abrirPanel('sheet-por-visitar');
        cargar();
    }, estabaAbiertoElMenu && !esEscritorio() ? 300 : 0);
}

registrarAcciones({
    'abrir-por-visitar': abrirPorVisitar,
    'recargar-por-visitar': cargar,
    'por-visitar-verificar': (el) => {
        if (el.dataset.tipo === 'ETC') abrirFormularioVerificacion(el.dataset.id, el.dataset.codigo);
        else abrirFormularioRegulador(el.dataset.id, el.dataset.codigo);
    },
});
