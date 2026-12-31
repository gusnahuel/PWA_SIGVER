/**
 * SIGVER - Verificación de ETC (equipo telecomandado): formulario simple con
 * foto, fallas y reclamo opcional. Si no hay señal se guarda en la cola offline.
 */
import { guardarVerificacionOffline } from './db.js?v=148';
import { datosGps, seguirUbicacion, sugerirCoincidencia } from './gps.js?v=148';
import { estado } from './estado.js?v=148';
import { fetchConToken, fetchConTimeout, esErrorDeRed, describirErrorServidor } from './api.js?v=148';
import { comprimirImagen, generarIdLocal, generarUUID, nivelTermografico } from './util.js?v=148';
import {
    abrirPanel, avisarSoloCelular, cerrarPanel, cerrarPopupsMapa, esEscritorio, leerNumero, limpiarErrores,
    marcarError, marcarPanelGuardado, protegerPanel, repintarSegmentados, showToast,
} from './ui.js?v=148';
import { actualizarContadorPendientes } from './sync.js?v=148';
import { crearInspeccion } from './inspeccion.js?v=148';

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
    FOTOS_EXTRA.forEach(([, preview]) => { document.getElementById(preview).style.display = 'none'; });
    form.querySelectorAll('details').forEach((d) => { d.open = false; });
    inspeccion.reiniciar();
    actualizarAvisos();
    const equipo = estado.equipos.find((e) => String(e.properties.id ?? e.id) === String(equipoId));
    // Con GPS se sugiere la respuesta (el servidor recalcula y decide); sin GPS vale lo que elija el técnico
    mostrarAnteriores(equipo?.properties);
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
// [input, vista previa, campo del servidor]
const FOTOS_EXTRA = [
    ['verif-foto-control', 'preview-foto-control', 'foto_control'],
    ['verif-foto-placa', 'preview-foto-placa', 'foto_placa'],
    ['verif-foto-gabinete', 'preview-foto-gabinete', 'foto_gabinete'],
];
vistaPrevia('verif-foto', 'preview-foto');
FOTOS_EXTRA.forEach(([input, preview]) => vistaPrevia(input, preview));

// ==========================================
// Visita anterior (la trae el mapa): el técnico compara con lo que mide hoy
// ==========================================
const coma = (n) => String(n).replace('.', ',');
function mostrarAnteriores(props = {}) {
    const pistas = [
        ['verif-bateria-anterior', props.anterior_bateria_v, (v) => `Visita anterior: ${coma(v)} V`],
        ['verif-senal-anterior', props.anterior_senal_dbm, (v) => `Visita anterior: ${v} dBm`],
        ['verif-contador-anterior', props.anterior_contador, (v) => `Visita anterior: ${Number(v).toLocaleString('es-PY')}`],
    ];
    pistas.forEach(([id, valor, texto]) => {
        const nodo = document.getElementById(id);
        nodo.hidden = valor === null || valor === undefined;
        if (!nodo.hidden) nodo.textContent = texto(valor);
    });
}

// ==========================================
// Fallas que se deducen de lo medido (el servidor también las agrega)
// ==========================================
const FALLA_DISCORDANCIA = 18, FALLA_TELEMANDO = 19, FALLA_BATERIA = 22;

function marcarFalla(numero) {
    const inconveniente = document.getElementById('verif-tiene-inconveniente');
    if (inconveniente.value !== 'si') {
        inconveniente.value = 'si';
        inconveniente.dispatchEvent(new Event('change'));
        // Solo ese grupo: repintar el formulario entero olvidaría lo que el técnico ya eligió a mano
        repintarSegmentados(inconveniente.closest('.form-group'));
    }
    const falla = JSON.parse(localStorage.getItem('sigver_fallas') || '[]').find((f) => f.numero === numero);
    const casilla = falla && document.querySelector(`.checkbox-falla[value="${falla.id}"]`);
    if (casilla) casilla.checked = true;
}

function actualizarAvisos() {
    const campo = document.getElementById('verif-pos-campo').value;
    const scada = document.getElementById('verif-pos-scada').value;
    const discordancia = Boolean(campo && scada && campo !== scada);
    document.getElementById('verif-discordancia').hidden = !discordancia;
    mostrarEdadBateria();
    mostrarNivelTermografico();
    return discordancia;
}

['verif-pos-campo', 'verif-pos-scada'].forEach((id) => document.getElementById(id).addEventListener('change', () => {
    if (actualizarAvisos()) marcarFalla(FALLA_DISCORDANCIA);
}));
document.getElementById('verif-test-bateria').addEventListener('change', (e) => {
    if (e.target.value === 'FALLA') marcarFalla(FALLA_BATERIA);
});

// Edad de la batería: con más de 4 años conviene programar el cambio (a confirmar con el manual)
const ANIOS_BATERIA = 4;
function mostrarEdadBateria() {
    const valor = document.getElementById('verif-bateria-fecha').value;   // «2023-04»
    const nodo = document.getElementById('verif-bateria-edad');
    nodo.hidden = !valor;
    if (!valor) return;
    const [anio, mes] = valor.split('-').map(Number);
    const hoy = new Date();
    const meses = (hoy.getFullYear() - anio) * 12 + (hoy.getMonth() + 1 - mes);
    if (meses < 0) { nodo.textContent = 'La fecha es posterior a hoy.'; return; }
    const anios = Math.floor(meses / 12);
    const texto = anios ? `${anios} ${anios === 1 ? 'año' : 'años'}${meses % 12 ? ` y ${meses % 12} meses` : ''}` : `${meses} meses`;
    nodo.textContent = `Tiene ${texto}.${anios >= ANIOS_BATERIA ? ' Conviene programar el cambio.' : ''}`;
}
document.getElementById('verif-bateria-fecha').addEventListener('change', mostrarEdadBateria);

function mostrarNivelTermografico() {
    const texto = document.getElementById('verif-term-delta').value;
    const nivel = texto === '' ? '' : nivelTermografico(Number(texto));
    document.getElementById('verif-term-nivel').textContent = nivel
        ? `${nivel}${nivel === 'Nivel 3' || nivel === 'Nivel 4' ? ': requiere intervención, considerá generar un reclamo.' : '.'}`
        : 'Diferencia con una conexión igual de otra fase, o con el ambiente.';
}
document.getElementById('verif-term-delta').addEventListener('input', mostrarNivelTermografico);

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
    'verif-term-delta': { etiqueta: 'El ΔT', min: 0, max: 200, unidad: '°C', decimales: 1 },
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
    if (e.target.value === 'FALLA') marcarFalla(FALLA_TELEMANDO);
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
    const instalada = document.getElementById('verif-bateria-fecha').value;   // «2023-04»
    if (instalada && new Date(`${instalada}-01T00:00`) > new Date()) {
        const campo = document.getElementById('verif-bateria-fecha');
        marcarError(campo, 'La fecha de instalación de la batería es posterior a hoy.', [campo]);
        return null;
    }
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
        nro_consignacion: texto('verif-consignacion'),
        autorizado_por_cod: texto('verif-autorizado'),
        analisis_seguridad: document.getElementById('verif-ats').value,
        posicion_campo: document.getElementById('verif-pos-campo').value,
        posicion_scada: document.getElementById('verif-pos-scada').value,
        proteccion: document.getElementById('verif-proteccion').value,
        falla_tierra: document.getElementById('verif-falla-tierra').value,
        ajustes_proteccion: document.getElementById('verif-ajustes-prot').value,
        bateria_fecha_instalacion: instalada ? `${instalada}-01` : '',
        test_bateria: document.getElementById('verif-test-bateria').value,
        registro_eventos_descargado: document.getElementById('verif-eventos').checked ? 'true' : '',
        ultimo_evento: texto('verif-ultimo-evento'),
        termografia_punto: texto('verif-term-punto'),
        termografia_delta_c: numeros['verif-term-delta'],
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
    const fotosExtra = {};   // { foto_control: File, foto_placa: File, ... }
    try {
        if (fotoArchivo) fotoArchivo = await comprimirImagen(fotoArchivo);
        for (const [input, , campo] of FOTOS_EXTRA) {
            const archivo = document.getElementById(input).files[0];
            if (archivo) fotosExtra[campo] = await comprimirImagen(archivo);
        }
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
    Object.entries(fotosExtra).forEach(([campo, archivo]) => formData.append(campo, archivo));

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
                ...datos, fallas: fallasSeleccionadas, inspeccion: respuestas, foto: fotoArchivo, ...fotosExtra,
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
            // Lo de hoy pasa a ser «la visita anterior» de la próxima, y la inspección queda al día en el mapa
            const equipo = estado.equipos.find((e) => String(e.properties.id ?? e.id) === String(equipoSeleccionadoId));
            if (equipo) {
                const p = equipo.properties;
                p.fecha_ultima_verificacion = datos.fecha_verificacion;
                if (datos.tension_bateria_v !== '') p.anterior_bateria_v = datos.tension_bateria_v;
                if (datos.senal_dbm !== '') p.anterior_senal_dbm = datos.senal_dbm;
                if (datos.contador_operaciones !== '') p.anterior_contador = datos.contador_operaciones;
            }
            marcarPanelGuardado('sheet-verificacion');
            setTimeout(() => cerrarPanel('sheet-verificacion'), 2000);
        }
    }
});
