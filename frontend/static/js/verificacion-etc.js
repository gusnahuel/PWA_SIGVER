/**
 * SIGVER - Verificación de ETC (equipo telecomandado): formulario simple con
 * foto, fallas y reclamo opcional. Si no hay señal se guarda en la cola offline.
 */
import { guardarVerificacionOffline } from './db.js?v=144';
import { datosGps, seguirUbicacion, sugerirCoincidencia } from './gps.js?v=144';
import { estado } from './estado.js?v=144';
import { fetchConToken, fetchConTimeout, esErrorDeRed, describirErrorServidor } from './api.js?v=144';
import { comprimirImagen, generarIdLocal, generarUUID } from './util.js?v=144';
import {
    abrirPanel, avisarSoloCelular, cerrarPanel, cerrarPopupsMapa, esEscritorio, leerNumero, limpiarErrores,
    marcarError, marcarPanelGuardado, protegerPanel, repintarSegmentados, showToast,
} from './ui.js?v=144';
import { actualizarContadorPendientes } from './sync.js?v=144';
import { crearInspeccion } from './inspeccion.js?v=144';

const inspeccion = crearInspeccion({ contenedorId: 'etc-inspeccion', cuentaId: 'etc-insp-cuenta', tipo: 'ETC' });

let equipoSeleccionadoId = null;
let posicionActual = () => null;   // GPS del formulario abierto (ver gps.js)

export function abrirFormularioVerificacion(equipoId, nroEquipo) {
    if (esEscritorio()) { avisarSoloCelular(); return; }
    equipoSeleccionadoId = equipoId;
    const form = document.getElementById('form-verificacion');
    document.getElementById('verif-nro-equipo').textContent = nroEquipo;
    form.reset();
    limpiarErrores(form);
    mostrarTelemando();
    repintarSegmentados(form);
    document.getElementById('grupo-prioridad-etc').style.display = 'none';
    document.getElementById('grupo-falla').style.display = 'none';
    document.getElementById('verif-status').textContent = '';
    abrirPanel('sheet-verificacion');
    cerrarPopupsMapa();
    document.querySelectorAll('.checkbox-falla').forEach((cb) => { cb.checked = false; });
    document.getElementById('preview-foto').style.display = 'none';
    document.getElementById('preview-foto-control').style.display = 'none';
    document.getElementById('verif-mas-control').open = false;
    inspeccion.reiniciar();
    const equipo = estado.equipos.find((e) => String(e.properties.id ?? e.id) === String(equipoId));
    // Con GPS se sugiere la respuesta (el servidor recalcula y decide); sin GPS vale lo que elija el técnico
    posicionActual = seguirUbicacion('verif', equipo, (posicion, metros) => {
        const select = document.getElementById('verif-ubicacion-coincide');
        if (metros === null || select.dataset.tocado) return;
        select.value = sugerirCoincidencia(metros);
        select.dispatchEvent(new Event('change'));
        delete select.dataset.tocado;
    });
}

// ==========================================
// Catálogo de fallas (se guarda para usarlo sin señal)
// ==========================================
function llenarListaFallas(fallas) {
    const contenedor = document.getElementById('lista-fallas');
    if (contenedor.children.length > 0) return; // ya está cargada

    fallas.forEach((falla) => {
        const label = document.createElement('label');
        label.className = 'falla-item';

        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.value = falla.id;
        checkbox.className = 'checkbox-falla';

        const texto = document.createElement('span');
        texto.textContent = `F${falla.numero} - ${falla.descripcion}`;

        label.append(checkbox, texto);
        contenedor.appendChild(label);
    });
}

export async function cargarFallas() {
    // 1. Lo guardado en el celular (sirve sin señal)
    const fallasLocales = localStorage.getItem('sigver_fallas');
    if (fallasLocales && fallasLocales !== 'undefined') {
        try {
            llenarListaFallas(JSON.parse(fallasLocales));
        } catch {
            console.warn('Error leyendo fallas locales');
        }
    }

    // 2. Con internet, actualizar
    if (!navigator.onLine) return;
    try {
        const res = await fetchConToken('/api/operaciones/fallas-etc/');
        if (res.ok) {
            const data = await res.json();
            if (data.results) {
                localStorage.setItem('sigver_fallas', JSON.stringify(data.results));
                llenarListaFallas(data.results);
            }
        }
    } catch (err) {
        console.error('Error cargando fallas:', err);
    }
}

// ==========================================
// Interacción del formulario
// ==========================================
function vistaPrevia(inputId, previewId) {
    document.getElementById(inputId).addEventListener('change', (e) => {
        const file = e.target.files[0];
        const preview = document.getElementById(previewId);
        if (!file) {
            preview.style.display = 'none';
            return;
        }
        const reader = new FileReader();
        reader.onload = (ev) => {
            preview.src = ev.target.result;
            preview.style.display = 'block';
        };
        reader.readAsDataURL(file);
    });
}
vistaPrevia('verif-foto', 'preview-foto');
vistaPrevia('verif-foto-control', 'preview-foto-control');

// La X (.btn-close) la maneja ui.js: pregunta antes de descartar (también si marcó la inspección)
protegerPanel('sheet-verificacion', { form: document.getElementById('form-verificacion'), extra: () => inspeccion.hayDatos() });

document.getElementById('verif-tiene-inconveniente').addEventListener('change', (e) => {
    const conFalla = e.target.value === 'si';
    document.getElementById('grupo-falla').style.display = conFalla ? 'block' : 'none';
    if (conFalla) cargarFallas();
});

// ==========================================
// Estado operativo y prueba de telemando
// ==========================================
const LIMITES_ETC = {
    'verif-bateria': { etiqueta: 'La tensión de la batería', min: 0, max: 60, unidad: 'V', decimales: 1 },
    'verif-auxiliar': { etiqueta: 'La tensión auxiliar', min: 0, max: 300, unidad: 'V', decimales: 1 },
    'verif-senal': { etiqueta: 'La señal', min: -140, max: 0, unidad: 'dBm', entero: true },
    'verif-contador': { etiqueta: 'El contador', min: 0, max: 99999999, entero: true },
    'verif-desgaste': { etiqueta: 'El desgaste de contactos', min: 0, max: 100, unidad: '%', decimales: 1 },
};

// Con prueba hecha se pregunta el resultado (sin elegir de antemano) y quién confirmó
function mostrarTelemando() {
    const hecha = document.getElementById('verif-prueba').value !== 'NO_REALIZADA';
    const grupo = document.getElementById('grupo-telemando');
    if (hecha && grupo.hidden) document.getElementById('verif-resultado').value = '';
    if (!hecha) document.getElementById('verif-operador').value = '';
    grupo.hidden = !hecha;
    document.getElementById('verif-modo-aviso').hidden = document.getElementById('verif-modo').value !== 'LOCAL';
}

document.getElementById('verif-prueba').addEventListener('change', () => {
    mostrarTelemando();
    repintarSegmentados(document.getElementById('grupo-telemando'));
});
document.getElementById('verif-modo').addEventListener('change', mostrarTelemando);

// Si no respondió al telemando, el equipo tiene un inconveniente (F19 en el catálogo)
document.getElementById('verif-resultado').addEventListener('change', (e) => {
    if (e.target.value !== 'FALLA') return;
    const inconveniente = document.getElementById('verif-tiene-inconveniente');
    if (inconveniente.value !== 'si') {
        inconveniente.value = 'si';
        inconveniente.dispatchEvent(new Event('change'));
        // Solo ese grupo: repintar el formulario entero olvidaría lo que el técnico ya eligió a mano
        repintarSegmentados(inconveniente.closest('.form-group'));
    }
});

// Devuelve los datos del estado operativo, o null si hay un error (ya marcado en el campo)
function leerEstadoOperativo() {
    const form = document.getElementById('form-verificacion');
    limpiarErrores(form);
    const prueba = document.getElementById('verif-prueba').value;
    const resultado = document.getElementById('verif-resultado').value;
    if (prueba !== 'NO_REALIZADA' && !resultado) {
        marcarError(document.getElementById('campo-resultado-telemando'),
            'Indicá si el equipo respondió a la prueba de telemando.');
        return null;
    }
    const numeros = {};
    for (const [id, limites] of Object.entries(LIMITES_ETC)) {
        const campo = document.getElementById(id);
        const valor = leerNumero(campo, limites);
        if (valor === undefined) {
            // Si el error está en la tarjeta plegada, se abre para que se vea
            const plegada = campo.closest('details');
            if (plegada && !plegada.open) { plegada.open = true; campo.focus(); }
            return null;
        }
        numeros[id] = valor === null ? '' : valor;
    }
    const texto = (id) => document.getElementById(id).value.trim();
    return {
        modo_operacion: document.getElementById('verif-modo').value,
        recierre: document.getElementById('verif-recierre').value,
        prueba_telemando: prueba,
        resultado_telemando: prueba === 'NO_REALIZADA' ? '' : resultado,
        operador_cod: document.getElementById('verif-operador').value.trim(),
        tension_bateria_v: numeros['verif-bateria'],
        tension_auxiliar_v: numeros['verif-auxiliar'],
        tecnologia_com: document.getElementById('verif-tecnologia').value,
        operadora: texto('verif-operadora'),
        senal_dbm: numeros['verif-senal'],
        version_firmware: texto('verif-firmware'),
        contador_operaciones: numeros['verif-contador'],
        desgaste_contactos_pct: numeros['verif-desgaste'],
        nro_orden_trabajo: texto('verif-orden-trabajo'),
    };
}

document.getElementById('verif-req-reclamo').addEventListener('change', (e) => {
    document.getElementById('grupo-prioridad-etc').style.display = e.target.checked ? 'block' : 'none';
});

// ==========================================
// Guardar: en línea al servidor, sin señal a la cola offline
// ==========================================
document.getElementById('form-verificacion').addEventListener('submit', async (e) => {
    e.preventDefault();

    const btnGuardar = document.getElementById('btn-guardar-verif');
    const estadoOperativo = leerEstadoOperativo();
    if (!estadoOperativo) return;
    const respuestas = inspeccion.obtener();
    if (!respuestas) return;
    const tieneInconveniente = document.getElementById('verif-tiene-inconveniente').value === 'si';
    const observaciones = document.getElementById('verif-observaciones').value;
    const requiereReclamo = document.getElementById('verif-req-reclamo').checked;
    const prioridad = document.getElementById('verif-prioridad').value;

    let fotoArchivo = document.getElementById('verif-foto').files[0];
    let fotoControl = document.getElementById('verif-foto-control').files[0];
    try {
        if (fotoArchivo) fotoArchivo = await comprimirImagen(fotoArchivo);
        if (fotoControl) fotoControl = await comprimirImagen(fotoControl);
    } catch (err) {
        showToast(err.message, 'error');   // foto que no se puede abrir: hay que cambiarla
        return;
    }

    const fallasSeleccionadas = Array.from(document.querySelectorAll('.checkbox-falla:checked'))
        .map((cb) => parseInt(cb.value, 10));
    // El servidor asigna el responsable según el usuario autenticado
    const datos = {
        id_verificacion: generarIdLocal('VERIF'),
        client_uuid: generarUUID(),
        equipo_etc: equipoSeleccionadoId,
        fecha_verificacion: new Date().toISOString(),
        tiene_inconveniente: tieneInconveniente,
        observaciones,
        requiere_reclamo: requiereReclamo,
        prioridad: requiereReclamo ? prioridad : '',
        ubicacion_coincide: document.getElementById('verif-ubicacion-coincide').value,
        ...estadoOperativo,
        ...datosGps(posicionActual()),
    };

    const formData = new FormData();
    Object.entries(datos).forEach(([k, v]) => formData.append(k, v));
    fallasSeleccionadas.forEach((idFalla) => formData.append('fallas', idFalla));
    if (respuestas.length) formData.append('inspeccion', JSON.stringify(respuestas));
    if (fotoArchivo) formData.append('foto', fotoArchivo);
    if (fotoControl) formData.append('foto_control', fotoControl);

    let guardadoExitoso = false;
    try {
        btnGuardar.disabled = true;
        btnGuardar.innerHTML = '<span class="spinner"></span> Guardando...';

        if (!navigator.onLine) throw new TypeError('offline');

        const res = await fetchConTimeout('/api/operaciones/verificaciones-etc/', {
            method: 'POST',
            body: formData,
        });

        if (res.ok) {
            showToast('Verificación ETC guardada.', 'success');
            guardadoExitoso = true;
        } else {
            // Error de datos/permisos: guardarlo offline solo haría que se pierda al sincronizar
            showToast('No se pudo guardar: ' + await describirErrorServidor(res), 'error');
        }
    } catch (err) {
        if (!esErrorDeRed(err)) {
            console.error('Error inesperado al guardar ETC:', err);
            showToast('Error inesperado: ' + err.message, 'error');
            return;
        }
        console.warn('Fallo de red o timeout, guardando offline:', err);
        try {
            await guardarVerificacionOffline({
                ...datos, fallas: fallasSeleccionadas, inspeccion: respuestas, foto: fotoArchivo, foto_control: fotoControl,
                propietario: estado.usuario?.id,
            });
            // Sin señal, guardar en el celular ES el resultado esperado: se avisa como éxito
            showToast('Guardada en el celular. Se envía sola al recuperar señal.', 'success');
            actualizarContadorPendientes();
            guardadoExitoso = true;
        } catch (dbErr) {
            console.error('Error DB:', dbErr);
            showToast('Error crítico al guardar localmente.', 'error');
        }
    } finally {
        btnGuardar.disabled = false;
        btnGuardar.textContent = 'Guardar verificación';
        if (guardadoExitoso) {
            marcarPanelGuardado('sheet-verificacion');
            setTimeout(() => cerrarPanel('sheet-verificacion'), 2000);
        }
    }
});
