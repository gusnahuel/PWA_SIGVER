/**
 * SIGVER - Verificación de regulador: formulario en 5 pasos (datos y GPS,
 * fotos, equipos del banco, mediciones, reclamo/resumen). Equipos va antes que
 * mediciones: casi siempre es solo revisar lo cargado; las mediciones cambian en
 * cada visita y son las que deciden el reclamo, por eso van justo antes. Sin señal se guarda en la cola offline.
 */
import { guardarVerificacionOffline } from './db.js?v=142';
import { datosGps, seguirUbicacion, sugerirCoincidencia } from './gps.js?v=142';
import { estado } from './estado.js?v=142';
import { fetchConTimeout, esErrorDeRed, describirErrorServidor } from './api.js?v=142';
import {
    agregarElementos, agregarEnsayosPat, comprimirImagen, escapeHtml, generarIdLocal, generarUUID, nivelTermografico,
} from './util.js?v=142';
import {
    abrirPanel, avisarSoloCelular, cerrarPanel, cerrarPopupsMapa, esEscritorio,
    marcarPanelGuardado, pedirCierrePanel, protegerPanel, registrarAcciones, repintarSegmentados, showToast,
} from './ui.js?v=142';
import { actualizarContadorPendientes } from './sync.js?v=142';
import { obtenerEnsayosPat, obtenerTermografias, reiniciarMediciones } from './mediciones.js?v=142';
import { cargarElementos, elementosComoGuardados, estadoElementos, obtenerElementosParaEnviar } from './elementos.js?v=142';

const TOTAL_PASOS = 5;
const FOTOS_REGULADOR = ['reg-foto-frontal', 'reg-foto-entorno', 'reg-foto-control'];

let componenteSeleccionadoId = null;
let pasoActual = 0;

export function abrirFormularioRegulador(componenteId, codSitio) {
    if (esEscritorio()) { avisarSoloCelular(); return; }
    componenteSeleccionadoId = componenteId;

    const sitio = estado.sitios.find((s) => s.properties.componente_id === componenteId);
    document.getElementById('reg-codigo').textContent = [codSitio, sitio?.properties.cod_sitio].filter(Boolean).join(' · ');
    const form = document.getElementById('form-regulador');
    form.reset();
    repintarSegmentados(form);
    limpiarFotosRegulador();
    reiniciarMediciones();
    cargarElementos(sitio);
    document.getElementById('reg-status').textContent = '';
    document.getElementById('reg-req-reclamo').checked = false;
    document.getElementById('grupo-prioridad-reg').style.display = 'none';
    irAPaso(0);
    medirDistanciaAlSitio(sitio);

    abrirPanel('sheet-regulador');
    cerrarPopupsMapa();
}

// Flecha ←, «Cancelar», Escape y «atrás» preguntan antes de descartar lo cargado
const cerrarFormulario = () => pedirCierrePanel('sheet-regulador');
document.getElementById('btn-cerrar-sheet-reg').addEventListener('click', cerrarFormulario);
protegerPanel('sheet-regulador', {
    form: document.getElementById('form-regulador'),
    // Lo que se carga en los modales vive fuera del <form>
    extra: () => obtenerTermografias().length > 0 || obtenerEnsayosPat().length > 0
        || obtenerElementosParaEnviar().length > 0,
});

// ==========================================
// Navegación entre pasos
// ==========================================
function irAPaso(n) {
    pasoActual = Math.max(0, Math.min(TOTAL_PASOS - 1, n));
    document.querySelectorAll('#form-regulador .paso').forEach((el) => {
        el.classList.toggle('activo', Number(el.dataset.paso) === pasoActual);
    });
    document.querySelectorAll('#sheet-regulador .paso-tab').forEach((t) => {
        const i = Number(t.dataset.irPaso);
        t.classList.toggle('actual', i === pasoActual);
        t.classList.toggle('hecho', i < pasoActual);
        t.setAttribute('aria-selected', String(i === pasoActual));
    });
    const ultimo = pasoActual === TOTAL_PASOS - 1;
    document.getElementById('btn-paso-anterior').textContent = pasoActual === 0 ? 'Cancelar' : 'Anterior';
    document.getElementById('btn-paso-siguiente').style.display = ultimo ? 'none' : '';
    document.getElementById('btn-guardar-reg').style.display = ultimo ? '' : 'none';
    if (ultimo) actualizarResumenRegulador();
    document.getElementById('form-regulador').scrollTop = 0;
}

document.querySelectorAll('#sheet-regulador .paso-tab').forEach((t) => {
    t.addEventListener('click', () => irAPaso(Number(t.dataset.irPaso)));
});

// Resumen de equipos: «No, seguir» pasa directo a las mediciones
registrarAcciones({
    'equipos-sin-cambios': () => irAPaso(pasoActual + 1),
});
document.getElementById('btn-paso-siguiente').addEventListener('click', () => irAPaso(pasoActual + 1));
document.getElementById('btn-paso-anterior').addEventListener('click', () => {
    if (pasoActual === 0) cerrarFormulario();
    else irAPaso(pasoActual - 1);
});
// Enter en un campo de texto no debe guardar el formulario antes del último paso
document.getElementById('form-regulador').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.target.tagName === 'INPUT') e.preventDefault();
});

document.getElementById('reg-req-reclamo').addEventListener('change', (e) => {
    document.getElementById('grupo-prioridad-reg').style.display = e.target.checked ? 'block' : 'none';
});

// ==========================================
// GPS: distancia al sitio y sugerencia de "ubicación coincide"
// (con GPS, el servidor recalcula y decide; ver gps.js)
// ==========================================
let posicionActual = () => null;

function medirDistanciaAlSitio(sitio) {
    posicionActual = seguirUbicacion('reg', sitio, (posicion, metros) => {
        if (metros === null) return;
        const select = document.getElementById('reg-ubicacion-coincide');
        if (!select.dataset.tocado) { // no pisar lo que eligió el técnico
            select.value = sugerirCoincidencia(metros);
            select.dispatchEvent(new Event('change'));
            delete select.dataset.tocado;
        }
    });
}

// ==========================================
// Fotos con vista previa
// ==========================================
function contarFotosRegulador() {
    return FOTOS_REGULADOR.filter((id) => document.getElementById(id).files.length > 0).length;
}

function actualizarCuentaFotos() {
    document.getElementById('reg-fotos-cuenta').textContent = `${contarFotosRegulador()} de 3`;
}

function limpiarFotosRegulador() {
    FOTOS_REGULADOR.forEach((id) => {
        const tile = document.querySelector(`[data-preview-de="${id}"]`);
        tile.classList.remove('con-foto');
        tile.style.backgroundImage = '';
    });
    actualizarCuentaFotos();
    document.getElementById('reg-obs-cuenta').textContent = '0 / 500';
}

FOTOS_REGULADOR.forEach((id) => {
    document.getElementById(id).addEventListener('change', (e) => {
        const tile = document.querySelector(`[data-preview-de="${id}"]`);
        const file = e.target.files[0];
        if (file) {
            tile.style.backgroundImage = `url("${URL.createObjectURL(file)}")`;
            tile.classList.add('con-foto');
        } else {
            tile.style.backgroundImage = '';
            tile.classList.remove('con-foto');
        }
        actualizarCuentaFotos();
    });
});

document.getElementById('reg-observaciones').addEventListener('input', (e) => {
    document.getElementById('reg-obs-cuenta').textContent = `${e.target.value.length} / 500`;
});

// ==========================================
// Resumen del último paso
// ==========================================
const RESULTADO_PAT = { CONFORME: 'Conforme', NO_CONFORME: 'No conforme', PENDIENTE: 'Pendiente de análisis' };

function actualizarResumenRegulador() {
    const textoSelect = (id) => {
        const s = document.getElementById(id);
        return s.options[s.selectedIndex]?.textContent || '-';
    };
    const termografias = obtenerTermografias();
    const ensayos = obtenerEnsayosPat();
    const deltas = termografias.map((t) => t.delta_temperatura_c).filter((d) => d !== null && d !== undefined);
    const maxDelta = deltas.length ? Math.max(...deltas) : null;
    const nivelMax = nivelTermografico(maxDelta);
    const fotos = contarFotosRegulador();
    const filas = [
        ['Estado del sitio', textoSelect('reg-estado-sitio')],
        ['Regulador', textoSelect('reg-estado-componente')],
        ['Control', document.getElementById('reg-estado-control').value.trim() || 'Sin dato'],
        ['Ubicación coincide', textoSelect('reg-ubicacion-coincide')],
        ['Fotos', `${fotos} de 3`],
        ['Equipos', (() => {
            const { total, enviar } = estadoElementos();
            if (enviar) return `${enviar === 1 ? '1 unidad' : `${enviar} unidades`} a enviar`;
            return total ? 'Sin cambios' : 'Sin datos';
        })()],
        ['Termografía', termografias.length
            ? `${termografias.length === 1 ? '1 punto' : `${termografias.length} puntos`}${maxDelta !== null ? ` · máx. Δ ${String(maxDelta).replace('.', ',')}° (${nivelMax})` : ''}`
            : 'Sin mediciones'],
        ['Ensayo PAT', ensayos.length
            ? ensayos.map((e) => RESULTADO_PAT[e.resultado] || e.resultado).join(', ')
            : 'Sin ensayo'],
    ];
    let html = filas.map(([a, b]) => `<div class="resumen-fila"><span>${a}</span><span style="text-transform: none;">${escapeHtml(b)}</span></div>`).join('');
    if (fotos < 3) {
        const faltan = 3 - fotos;
        html += `<div class="resumen-aviso">${faltan === 1 ? 'Falta 1 foto' : `Faltan ${faltan} fotos`}. Podés guardar igual.</div>`;
    }
    document.getElementById('reg-resumen').innerHTML = html;
}

// ==========================================
// Guardar: en línea al servidor, sin señal a la cola offline
// ==========================================
document.getElementById('form-regulador').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btnGuardar = document.getElementById('btn-guardar-reg');

    if (!componenteSeleccionadoId) {
        showToast('Este sitio no tiene un componente (regulador) cargado.', 'error');
        return;
    }
    const valor = (id) => document.getElementById(id).value;
    const requiereReclamo = document.getElementById('reg-req-reclamo').checked;

    // Fotos comprimidas
    const comprimir = async (id) => {
        const file = document.getElementById(id).files[0];
        return file ? comprimirImagen(file) : undefined;
    };
    let fotoFrontal, fotoEntorno, fotoControl;
    try {
        fotoFrontal = await comprimir('reg-foto-frontal');
        fotoEntorno = await comprimir('reg-foto-entorno');
        fotoControl = await comprimir('reg-foto-control');
    } catch (err) {
        showToast(err.message, 'error');   // foto que no se puede abrir: hay que cambiarla
        return;
    }

    const payloadBase = {
        id_verificacion: generarIdLocal('VERIF-REG'),
        client_uuid: generarUUID(),
        componente: componenteSeleccionadoId,
        fecha_verificacion: new Date().toISOString(),
        tipo_control_verificado: valor('reg-tipo-control'),
        tipo_banco_verificado: valor('reg-tipo-banco'),
        valla_perimetral: valor('reg-valla') === 'true',
        es_hibrido: valor('reg-hibrido') === 'true',
        configuracion_observada: valor('reg-config-obs'),
        estado_sitio: valor('reg-estado-sitio'),
        estado_componente: valor('reg-estado-componente'),
        observaciones_componente: valor('reg-obs-componente').trim(),
        estado_control: valor('reg-estado-control').trim(),
        observaciones_control: valor('reg-obs-control').trim(),
        observaciones: valor('reg-observaciones'),
        ubicacion_coincide: valor('reg-ubicacion-coincide'),
        requiere_reclamo: requiereReclamo,
        prioridad: requiereReclamo ? valor('reg-prioridad') : '',
        ...datosGps(posicionActual()),
    };
    const termografias = obtenerTermografias();
    const ensayos = obtenerEnsayosPat();
    const elementos = obtenerElementosParaEnviar();

    const formData = new FormData();
    Object.entries(payloadBase).forEach(([k, v]) => formData.append(k, v));
    if (fotoFrontal) formData.append('foto_frontal', fotoFrontal);
    if (fotoEntorno) formData.append('foto_entorno', fotoEntorno);
    if (fotoControl) formData.append('foto_control_unico', fotoControl);
    if (termografias.length > 0) formData.append('mediciones_termografia', JSON.stringify(termografias));
    agregarEnsayosPat(formData, ensayos);
    agregarElementos(formData, elementos);

    let guardadoExitoso = false;
    try {
        btnGuardar.disabled = true;
        btnGuardar.innerHTML = '<span class="spinner"></span> Guardando...';

        if (!navigator.onLine) throw new TypeError('offline');

        const res = await fetchConTimeout('/api/operaciones/verificaciones/', {
            method: 'POST',
            body: formData
        }, 30000);

        if (res.ok) {
            showToast('Verificación del regulador guardada.', 'success');
            guardadoExitoso = true;
        } else {
            showToast('No se pudo guardar: ' + await describirErrorServidor(res), 'error');
        }
    } catch (err) {
        console.warn('Error al guardar regulador:', err);
        if (esErrorDeRed(err)) {
            try {
                const payloadOffline = { ...payloadBase, tipo: 'regulador', propietario: estado.usuario?.id };
                if (fotoFrontal) payloadOffline.foto_frontal = fotoFrontal;
                if (fotoEntorno) payloadOffline.foto_entorno = fotoEntorno;
                if (fotoControl) payloadOffline.foto_control_unico = fotoControl;
                if (termografias.length > 0) payloadOffline.mediciones_termografia = termografias;
                if (ensayos.length > 0) payloadOffline.ensayos_pat = ensayos;
                if (elementos.length > 0) payloadOffline.elementos = elementos;

                await guardarVerificacionOffline(payloadOffline);
                showToast('Guardada en el celular. Se envía sola al recuperar señal.', 'success');
                actualizarContadorPendientes();
                guardadoExitoso = true;
            } catch {
                showToast('Error al guardar localmente.', 'error');
            }
        } else {
            showToast('Error del servidor: ' + err.message, 'error');
        }
    } finally {
        btnGuardar.disabled = false;
        btnGuardar.textContent = 'Guardar verificación';
        if (guardadoExitoso) {
            // El sitio recuerda las unidades enviadas: al volver a abrirlo se ven (y se corrigen) sin duplicarse
            const sitio = estado.sitios.find((s) => s.properties.componente_id === componenteSeleccionadoId);
            if (sitio && elementos.length) sitio.properties.elementos = elementosComoGuardados();
            marcarPanelGuardado('sheet-regulador');
            reiniciarMediciones();
            setTimeout(() => cerrarPanel('sheet-regulador'), 2000);
        }
    }
});
