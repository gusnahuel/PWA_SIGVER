/**
 * SIGVER - Verificación de regulador: formulario en 5 pasos (datos y GPS,
 * fotos, equipos del banco, mediciones, reclamo/resumen). Equipos va antes que
 * mediciones: casi siempre es solo revisar lo cargado; las mediciones cambian en
 * cada visita y son las que deciden el reclamo, por eso van justo antes. Sin señal se guarda en la cola offline.
 */
import { guardarVerificacionOffline } from './db.js?v=149';
import { datosGps, seguirUbicacion, sugerirCoincidencia } from './gps.js?v=149';
import { estado } from './estado.js?v=149';
import { fetchConTimeout, esErrorDeRed, describirErrorServidor } from './api.js?v=149';
import {
    agregarElementos, agregarEnsayosPat, comprimirImagen, escapeHtml, generarIdLocal, generarUUID, nivelTermografico,
} from './util.js?v=149';
import {
    abrirPanel, avisarSoloCelular, cerrarPanel, cerrarPopupsMapa, esEscritorio,
    marcarPanelGuardado, pedirCierrePanel, protegerPanel, registrarAcciones, repintarSegmentados, showToast,
} from './ui.js?v=149';
import { actualizarContadorPendientes } from './sync.js?v=149';
import {
    obtenerCondicionesTermografia, obtenerEnsayosPat, obtenerTermografias, reiniciarMediciones,
} from './mediciones.js?v=149';
import { cargarElementos, elementosComoGuardados, estadoElementos, obtenerElementosParaEnviar } from './elementos.js?v=149';
import {
    estadoLecturas, hayLecturas, mostrarLimites, obtenerAjustesControl, obtenerLecturas, reiniciarLecturas,
} from './lecturas.js?v=149';
import { crearInspeccion } from './inspeccion.js?v=149';

const inspeccion = crearInspeccion({ contenedorId: 'reg-inspeccion', cuentaId: 'reg-insp-cuenta', tipo: 'REGULADOR' });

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
    reiniciarLecturas();
    mostrarLimites();
    inspeccion.reiniciar();
    form.querySelectorAll('details').forEach((d) => { d.open = false; });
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
        || obtenerElementosParaEnviar().length > 0 || hayLecturas() || inspeccion.hayDatos(),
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

// Resumen de equipos: «No, seguir» lleva a las lecturas del control, que se toman en cada visita
registrarAcciones({
    'equipos-sin-cambios': () => {
        const lecturas = document.getElementById('lista-lecturas');
        lecturas.closest('.tarjeta').scrollIntoView({ behavior: 'smooth', block: 'start' });
        lecturas.querySelector('input, select')?.focus({ preventScroll: true });
    },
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
        ['Inspección visual', (() => {
            const { total, respondidos, noConformes } = inspeccion.estado();
            if (!total) return 'Sin lista';
            const texto = `${respondidos} de ${total} ítems`;
            return noConformes ? `${texto} · ${noConformes} no ${noConformes === 1 ? 'conforme' : 'conformes'}` : texto;
        })()],
        ['Equipos', (() => {
            const { total, enviar } = estadoElementos();
            if (enviar) return `${enviar === 1 ? '1 unidad' : `${enviar} unidades`} a enviar`;
            return total ? 'Sin cambios' : 'Sin datos';
        })()],
        ['Lecturas del control', (() => {
            const { total, leidas, manuales } = estadoLecturas();
            if (!total) return 'Sin unidades';
            const texto = `${leidas} de ${total} unidades`;
            return manuales ? `${texto} · ${manuales} en manual` : texto;
        })()],
        ['Ajustes del control', textoSelect('reg-ajustes')],
        ['Prueba funcional', textoSelect('reg-prueba-funcional')],
        ['Termografía', termografias.length
            ? `${termografias.length === 1 ? '1 punto' : `${termografias.length} puntos`}${maxDelta !== null ? ` · máx. Δ ${String(maxDelta).replace('.', ',')}° (${nivelMax})` : ''}`
            : 'Sin mediciones'],
        ['Ensayo PAT', ensayos.length
            ? ensayos.map((e) => RESULTADO_PAT[e.resultado] || e.resultado).join(', ')
            : 'Sin ensayo'],
    ];
    let html = filas.map(([a, b]) => `<div class="resumen-fila"><span>${a}</span><span style="text-transform: none;">${escapeHtml(b)}</span></div>`).join('');
    const noConformes = inspeccion.estado().items.filter((i) => i.resultado === 'NO_CONFORME');
    if (noConformes.length) {
        html += `<div class="resumen-aviso">No conforme: ${noConformes.map((i) => escapeHtml(i.descripcion)).join('; ')}.</div>`;
    }
    if (document.getElementById('reg-prueba-funcional').value === 'FALLA') {
        html += '<div class="resumen-aviso">El regulador no respondió a la prueba funcional: considerá generar un reclamo.</div>';
    }
    const { manuales } = estadoLecturas();
    if (manuales) {
        html += `<div class="resumen-aviso">${manuales === 1 ? 'Una unidad quedó' : `${manuales} unidades quedaron`} con el control en manual: el regulador no corrige la tensión solo. Si es a propósito, anotá el motivo.</div>`;
    }
    if (document.getElementById('reg-ajustes').value === 'DISTINTOS') {
        html += '<div class="resumen-aviso">Los ajustes del control son distintos de los aprobados.</div>';
    }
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
    // Lecturas y ajustes: si hay un error se vuelve al paso 3, donde quedó marcado
    // Inspección: un «no conforme» sin observación vuelve al paso 2
    const respuestas = inspeccion.obtener();
    if (!respuestas) {
        irAPaso(1);
        document.querySelector('#form-regulador .paso.activo [aria-invalid="true"]')?.focus();
        return;
    }
    const lecturasUnidades = obtenerLecturas();
    const ajustesControl = lecturasUnidades && obtenerAjustesControl();
    if (!lecturasUnidades || !ajustesControl) {
        irAPaso(2);
        document.querySelector('#form-regulador .paso.activo [aria-invalid="true"]')?.focus();
        return;
    }
    const condicionesTermografia = obtenerCondicionesTermografia();
    if (!condicionesTermografia) {
        irAPaso(3);
        document.getElementById('reg-term-carga').focus();
        return;
    }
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
        nro_orden_trabajo: valor('reg-orden-trabajo').trim(),
        nro_consignacion: valor('reg-consignacion').trim(),
        autorizado_por_cod: valor('reg-autorizado').trim(),
        analisis_seguridad: valor('reg-ats'),
        estado_sitio: valor('reg-estado-sitio'),
        estado_componente: valor('reg-estado-componente'),
        observaciones_componente: valor('reg-obs-componente').trim(),
        estado_control: valor('reg-estado-control').trim(),
        observaciones_control: valor('reg-obs-control').trim(),
        observaciones: valor('reg-observaciones'),
        ubicacion_coincide: valor('reg-ubicacion-coincide'),
        requiere_reclamo: requiereReclamo,
        prioridad: requiereReclamo ? valor('reg-prioridad') : '',
        ...ajustesControl,
        ...condicionesTermografia,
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
    if (lecturasUnidades.length) formData.append('lecturas_unidades', JSON.stringify(lecturasUnidades));
    if (respuestas.length) formData.append('inspeccion', JSON.stringify(respuestas));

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
                if (lecturasUnidades.length > 0) payloadOffline.lecturas_unidades = lecturasUnidades;
                if (respuestas.length > 0) payloadOffline.inspeccion = respuestas;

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
            // El contador de hoy pasa a ser «la visita anterior» de la próxima
            lecturasUnidades.forEach((l) => {
                const unidad = sitio?.properties.elementos?.find((e) => e.id === l.elemento);
                if (unidad && l.contador_operaciones !== null) unidad.ultimo_contador = l.contador_operaciones;
            });
            // Inspección al día en el mapa (se recalcula con los días del plan)
            if (sitio) sitio.properties.fecha_ultima_verificacion = new Date().toISOString();
            marcarPanelGuardado('sheet-regulador');
            reiniciarMediciones();
            setTimeout(() => cerrarPanel('sheet-regulador'), 2000);
        }
    }
});
