/**
 * SIGVER - Alta de equipos (ETC o regulador) desde el celular. Solo los jefes
 * (supervisores) ven la opción; el servidor también lo controla.
 *
 * Lo mínimo para que aparezca en el mapa: tipo, ubicación (GPS), alimentador y
 * el número del ETC. El resto se completa en Administración. Sin señal se
 * guarda en la misma cola que las verificaciones y se envía al volver la red.
 */
import { guardarVerificacionOffline } from './db.js?v=141';
import { seguirUbicacion } from './gps.js?v=141';
import { estado } from './estado.js?v=141';
import { fetchConToken, fetchConTimeout, esErrorDeRed, describirErrorServidor } from './api.js?v=141';
import { calcularDistanciaMetros, generarUUID } from './util.js?v=141';
import {
    abrirPanel, cerrarMenu, cerrarPanel, cerrarPopupsMapa, esEscritorio, marcarPanelGuardado, protegerPanel, registrarAcciones,
    repintarSegmentados, showToast,
} from './ui.js?v=141';
import { esGestor } from './sesion.js?v=141';
import { actualizarContadorPendientes, obtenerPendientesPropios } from './sync.js?v=141';

const PRECISION_MAXIMA_M = 30;   // con más error, el punto en el mapa no sirve para encontrar el equipo

const form = document.getElementById('form-alta');
const selectTipo = document.getElementById('alta-tipo');
const selectAlimentador = document.getElementById('alta-alimentador');
let posicionActual = () => null;

// ==========================================
// Alimentadores (se guardan para usar sin señal)
// ==========================================
function llenarAlimentadores(lista) {
    const porEstacion = new Map();
    lista.forEach((a) => {
        const estacion = a.subestacion_nombre
            ? `${a.subestacion_nombre} (${a.subestacion_codigo})` : a.subestacion_codigo;
        if (!porEstacion.has(estacion)) porEstacion.set(estacion, []);
        porEstacion.get(estacion).push(a.codigo);
    });
    const elegido = selectAlimentador.value;
    selectAlimentador.replaceChildren(new Option('Elegí el alimentador', ''));
    [...porEstacion.keys()].sort((a, b) => a.localeCompare(b, 'es')).forEach((estacion) => {
        const grupo = document.createElement('optgroup');
        grupo.label = estacion;
        porEstacion.get(estacion).forEach((codigo) => grupo.appendChild(new Option(codigo, codigo)));
        selectAlimentador.appendChild(grupo);
    });
    selectAlimentador.value = elegido;
}

export async function cargarAlimentadores() {
    if (!esGestor()) return;
    try {
        const guardados = JSON.parse(localStorage.getItem('sigver_alimentadores') || '[]');
        if (guardados.length) llenarAlimentadores(guardados);
    } catch {
        console.warn('Error leyendo alimentadores locales');
    }
    if (!navigator.onLine) return;
    try {
        const res = await fetchConToken('/api/inventario/alimentadores/');
        if (!res.ok) return;
        const lista = await res.json();
        localStorage.setItem('sigver_alimentadores', JSON.stringify(lista));
        llenarAlimentadores(lista);
    } catch (err) {
        console.error('Error cargando alimentadores:', err);
    }
}

// Sugiere el alimentador del equipo más cercano (el jefe lo puede cambiar)
function sugerirAlimentador(posicion) {
    if (selectAlimentador.dataset.tocado) return;
    let cercano = null;
    let mejor = Infinity;
    [...estado.equipos, ...estado.sitios].forEach((f) => {
        if (!f.geometry || !f.properties.alimentador_codigo) return;
        const [lng, lat] = f.geometry.coordinates;
        const metros = calcularDistanciaMetros(posicion.lat, posicion.lng, lat, lng);
        if (metros < mejor) { mejor = metros; cercano = f.properties.alimentador_codigo; }
    });
    if (cercano && mejor < 5000 && [...selectAlimentador.options].some((o) => o.value === cercano)) {
        selectAlimentador.value = cercano;
    }
}

// ==========================================
// Formulario
// ==========================================
function mostrarCamposDelTipo() {
    const esEtc = selectTipo.value === 'ETC';
    document.getElementById('alta-grupo-etc').style.display = esEtc ? '' : 'none';
    document.getElementById('alta-grupo-reg').style.display = esEtc ? 'none' : '';
}

function tomarUbicacion() {
    posicionActual = seguirUbicacion('alta', null, (posicion) => {
        const card = document.getElementById('alta-gps-card');
        const sub = document.getElementById('alta-gps-sub');
        const precision = Math.round(posicion.precision);
        if (precision > PRECISION_MAXIMA_M) {
            card.classList.replace('ok', 'lejos');
            document.getElementById('alta-gps-titulo').textContent = 'Ubicación poco precisa';
            sub.textContent = `GPS ±${precision} m · esperá unos segundos al aire libre y volvé a tomarla`;
        } else {
            sub.textContent = `GPS ±${precision} m · el equipo queda en este punto del mapa`;
        }
        sugerirAlimentador(posicion);
    });
}

function abrirAlta() {
    cerrarMenu();
    if (esEscritorio()) {
        showToast('Los equipos se agregan desde el celular, parado junto al equipo.', 'warning');
        return;
    }
    form.reset();
    delete selectAlimentador.dataset.tocado;
    repintarSegmentados(form);
    mostrarCamposDelTipo();
    cargarAlimentadores();
    abrirPanel('sheet-alta');
    cerrarPopupsMapa();
    tomarUbicacion();
}

selectTipo.addEventListener('change', mostrarCamposDelTipo);
protegerPanel('sheet-alta', { form });
selectAlimentador.addEventListener('change', () => { selectAlimentador.dataset.tocado = '1'; });

// Revisa lo que se puede revisar sin señal; el servidor vuelve a controlar todo
async function validar(datos) {
    if (!datos.gps_latitud) return 'Esperá a que el GPS tome tu ubicación.';
    if (datos.gps_precision_m > PRECISION_MAXIMA_M) {
        return `La ubicación tiene ±${datos.gps_precision_m} m de error. Volvé a tomarla (botón ↻).`;
    }
    if (!datos.alimentador) return 'Elegí el alimentador.';
    if (datos.tipo === 'alta_etc') {
        if (!datos.nro_equipo) return 'Indicá el número del equipo.';
        const nro = datos.nro_equipo.toLowerCase();
        if (estado.equipos.some((f) => String(f.properties.nro_equipo).toLowerCase() === nro)) {
            return `El ETC ${datos.nro_equipo} ya está en el mapa.`;
        }
        const enCola = (await obtenerPendientesPropios())
            .some((p) => p.tipo === 'alta_etc' && p.nro_equipo.toLowerCase() === nro);
        if (enCola) return `El ETC ${datos.nro_equipo} ya está guardado para enviar.`;
    }
    return null;
}

function armarDatos() {
    const posicion = posicionActual();
    const esEtc = selectTipo.value === 'ETC';
    const datos = {
        tipo: esEtc ? 'alta_etc' : 'alta_regulador',
        client_uuid: generarUUID(),
        cargado_en: new Date().toISOString(),
        alimentador: selectAlimentador.value,
        gps_latitud: posicion?.lat ?? null,
        gps_longitud: posicion?.lng ?? null,
        gps_precision_m: posicion ? Math.round(posicion.precision) : null,
    };
    if (esEtc) {
        datos.nro_equipo = document.getElementById('alta-nro').value.trim();
        datos.estado_seccionador = document.getElementById('alta-estado').value;
    } else {
        datos.cod_sitio = document.getElementById('alta-cod-sitio').value.trim().toUpperCase();
        datos.configuracion_banco = document.getElementById('alta-banco').value;
    }
    return datos;
}

// Lo usa también la sincronización (sync.js) para enviar las altas guardadas sin señal
export function armarEnvioAlta(datos) {
    const formData = new FormData();
    const campos = ['client_uuid', 'cargado_en', 'alimentador', 'gps_latitud', 'gps_longitud',
        'nro_equipo', 'estado_seccionador', 'cod_sitio', 'configuracion_banco'];
    campos.forEach((c) => {
        if (datos[c] !== undefined && datos[c] !== null) formData.append(c, datos[c]);
    });
    const endpoint = datos.tipo === 'alta_etc' ? '/api/inventario/equipos/' : '/api/inventario/sitios/';
    return { endpoint, formData };
}

// El mapa (mapa.js) escucha este aviso y dibuja el equipo nuevo
export function avisarEquipoAgregado(feature) {
    document.dispatchEvent(new CustomEvent('sigver:equipo-agregado', { detail: feature }));
}

function nombreDelAlta(datos) {
    return datos.tipo === 'alta_etc' ? `ETC ${datos.nro_equipo}` : 'El regulador';
}

form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const datos = armarDatos();
    const error = await validar(datos);
    if (error) {
        showToast(error, 'error');
        return;
    }

    const btn = document.getElementById('btn-guardar-alta');
    let guardado = false;
    try {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner"></span> Guardando...';
        if (!navigator.onLine) throw new TypeError('offline');

        const { endpoint, formData } = armarEnvioAlta(datos);
        const res = await fetchConTimeout(endpoint, { method: 'POST', body: formData });
        if (res.ok) {
            const feature = await res.json();
            avisarEquipoAgregado(feature);
            const codigo = feature.properties?.id_sitio;
            showToast(datos.tipo === 'alta_etc'
                ? `ETC ${datos.nro_equipo} agregado al mapa.`
                : `Regulador ${codigo} agregado al mapa.`, 'success');
            guardado = true;
        } else {
            showToast('No se pudo agregar: ' + await describirErrorServidor(res), 'error');
        }
    } catch (err) {
        if (!esErrorDeRed(err)) {
            console.error('Error inesperado en el alta:', err);
            showToast('Error inesperado: ' + err.message, 'error');
            return;
        }
        try {
            await guardarVerificacionOffline({ ...datos, propietario: estado.usuario?.id });
            showToast(`${nombreDelAlta(datos)} se guardó en el celular. Aparece en el mapa al recuperar señal.`, 'success');
            actualizarContadorPendientes();
            guardado = true;
        } catch (dbErr) {
            console.error('Error DB:', dbErr);
            showToast('Error crítico al guardar localmente.', 'error');
        }
    } finally {
        btn.disabled = false;
        btn.textContent = 'Agregar al mapa';
        if (guardado) {
            marcarPanelGuardado('sheet-alta');
            setTimeout(() => cerrarPanel('sheet-alta'), 1500);
        }
    }
});

registrarAcciones({
    'abrir-alta': abrirAlta,
    'alta-gps': tomarUbicacion,
});
