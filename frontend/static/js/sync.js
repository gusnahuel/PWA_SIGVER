/**
 * SIGVER - Trabajo sin conexión: cola de verificaciones, altas de equipos y evidencias de reclamos (IndexedDB), contadores
 * de pendientes, estado de la conexión y sincronización automática.
 */
import { guardarVerificacionOffline, obtenerPendientes, eliminarDeOutbox } from './db.js?v=149';
import { fetchConTimeout, describirErrorServidor } from './api.js?v=149';
import { ponerBadge, registrarAcciones, showToast } from './ui.js?v=149';
import { estado } from './estado.js?v=149';
import { agregarElementos, agregarEnsayosPat } from './util.js?v=149';
import { armarEnvioAlta, avisarEquipoAgregado } from './alta-equipo.js?v=149';   // import circular: solo al enviar
import { armarEnvioEvidencia, evidenciaYaAplicada } from './reclamos.js?v=149';   // import circular: solo al enviar
import { haySesion } from './sesion.js?v=149';   // import circular: solo se usa al sincronizar

let isSyncing = false;
let cantidadPendientes = 0;

// Cola de reclamos resueltos offline de versiones viejas: [{id, fecha}] (acepta el formato [id])
function leerReclamosResueltosOffline() {
    try {
        const lista = JSON.parse(localStorage.getItem('sigver_reclamos_resueltos') || '[]');
        return lista.map((x) => (typeof x === 'string' ? { id: x, fecha: new Date().toISOString() } : x));
    } catch {
        return [];
    }
}

// ==========================================
// Cada verificación guardada sin señal lleva el id de quien la cargó
// ('propietario'). Si en el mismo celular entra otro usuario, las del primero
// quedan esperando y NO se envían con el token del segundo: el servidor asigna
// el responsable según quién está autenticado y quedarían a nombre de otro.
// ==========================================
function esPendientePropio(p) {
    const usuario = estado.usuario?.id;
    if (!usuario) return false;   // sin sesión no hay pendientes «propios»
    // Las guardadas por versiones anteriores no tienen dueño: se envían como antes
    return !p.propietario || p.propietario === usuario;
}

export async function obtenerPendientesPropios() {
    return (await obtenerPendientes()).filter(esPendientePropio);
}

// ==========================================
// Contadores y cartel de conexión
// ==========================================
function actualizarPillConexion() {
    const pill = document.getElementById('pill-conexion');
    if (!pill) return;
    const partes = [];
    if (!navigator.onLine) partes.push('Sin conexión');
    if (cantidadPendientes > 0) partes.push(`${cantidadPendientes} pendiente${cantidadPendientes === 1 ? '' : 's'} de envío`);
    if (partes.length === 0) {
        pill.style.display = 'none';
        return;
    }
    pill.innerHTML = `<i class="fa-solid ${navigator.onLine ? 'fa-clock' : 'fa-wifi'}" aria-hidden="true"></i> ${partes.join(' · ')}`;
    pill.style.display = '';
}

export async function actualizarContadorPendientes() {
    try {
        const pendientes = await obtenerPendientesPropios();
        cantidadPendientes = pendientes.length;
        ponerBadge('badge-pendientes', cantidadPendientes);
        ponerBadge('nav-badge-pendientes', cantidadPendientes);
        actualizarPillConexion();
    } catch (err) {
        console.error('Error contando pendientes:', err);
    }
}

// ==========================================
// Envío de la cola al servidor
// ==========================================
const esAlta = (p) => p.tipo === 'alta_etc' || p.tipo === 'alta_regulador';
const esEvidencia = (p) => p.tipo === 'evidencia_reclamo';

function armarFormData(payload) {
    if (esAlta(payload)) return armarEnvioAlta(payload);
    if (esEvidencia(payload)) return armarEnvioEvidencia(payload);
    const formData = new FormData();
    if (payload.tipo === 'regulador') {
        const excluidos = ['tipo', 'foto_frontal', 'foto_entorno', 'foto_control_unico',
            'mediciones_termografia', 'ensayos_pat', 'elementos', 'lecturas_unidades', 'inspeccion', 'estado_sync',
            'timestamp_local',
            'ultimo_error', 'intentos_fallidos', 'responsable', 'propietario'];
        for (const key in payload) {
            if (!excluidos.includes(key) && payload[key] !== null && payload[key] !== undefined) {
                formData.append(key, payload[key]);
            }
        }
        if (payload.foto_frontal) formData.append('foto_frontal', payload.foto_frontal);
        if (payload.foto_entorno) formData.append('foto_entorno', payload.foto_entorno);
        if (payload.foto_control_unico) formData.append('foto_control_unico', payload.foto_control_unico);
        if (payload.mediciones_termografia) formData.append('mediciones_termografia', JSON.stringify(payload.mediciones_termografia));
        agregarEnsayosPat(formData, payload.ensayos_pat);
        agregarElementos(formData, payload.elementos);
        if (payload.lecturas_unidades?.length) formData.append('lecturas_unidades', JSON.stringify(payload.lecturas_unidades));
        if (payload.inspeccion?.length) formData.append('inspeccion', JSON.stringify(payload.inspeccion));
        return { endpoint: '/api/operaciones/verificaciones/', formData };
    }

    formData.append('id_verificacion', payload.id_verificacion);
    formData.append('client_uuid', payload.client_uuid);
    formData.append('equipo_etc', payload.equipo_etc);
    formData.append('fecha_verificacion', payload.fecha_verificacion);
    formData.append('tiene_inconveniente', payload.tiene_inconveniente);
    formData.append('observaciones', payload.observaciones || '');
    formData.append('requiere_reclamo', payload.requiere_reclamo || false);
    formData.append('prioridad', payload.prioridad || '');
    if (payload.ubicacion_coincide) formData.append('ubicacion_coincide', payload.ubicacion_coincide);
    // Estado operativo (las verificaciones guardadas con versiones anteriores no lo traen)
    ['modo_operacion', 'recierre', 'prueba_telemando', 'resultado_telemando', 'operador_cod',
        'tension_bateria_v', 'tension_auxiliar_v', 'tecnologia_com', 'operadora', 'senal_dbm', 'version_firmware',
        'contador_operaciones', 'desgaste_contactos_pct', 'nro_orden_trabajo', 'nro_consignacion',
        'autorizado_por_cod', 'analisis_seguridad', 'posicion_campo', 'posicion_scada', 'proteccion', 'falla_tierra',
        'ajustes_proteccion', 'bateria_fecha_instalacion', 'test_bateria', 'registro_eventos_descargado',
        'ultimo_evento', 'termografia_punto', 'termografia_delta_c'].forEach((campo) => {
        if (payload[campo] !== undefined && payload[campo] !== null) formData.append(campo, payload[campo]);
    });
    if (payload.inspeccion?.length) formData.append('inspeccion', JSON.stringify(payload.inspeccion));
    if (payload.fallas) payload.fallas.forEach((id) => formData.append('fallas', id));
    if (payload.foto) formData.append('foto', payload.foto);
    ['foto_control', 'foto_placa', 'foto_gabinete'].forEach((campo) => {
        if (payload[campo]) formData.append(campo, payload[campo]);
    });
    ['gps_latitud', 'gps_longitud', 'gps_precision_m'].forEach((campo) => {
        if (payload[campo] !== undefined && payload[campo] !== null) formData.append(campo, payload[campo]);
    });
    return { endpoint: '/api/operaciones/verificaciones-etc/', formData };
}

// Un 500 suele ser un error del servidor que se repite con los mismos datos:
// después de estos intentos el envío pasa a «rechazado» (se reintenta a mano
// desde Pendientes) en lugar de subir las fotos cada 20 segundos para siempre.
const MAX_INTENTOS_ERROR_SERVIDOR = 3;
// El servidor está caído o reiniciándose (nginx sin Django): es pasajero, como
// estar sin señal, así que se reintenta solo y sin contar intentos.
const ESTADOS_PASAJEROS = [401, 408, 429, 502, 503, 504];

function queEs(payload) {
    if (esAlta(payload)) return 'No se pudo agregar un equipo guardado sin señal';
    if (esEvidencia(payload)) return 'No se pudo enviar la evidencia de un reclamo guardada sin señal';
    return 'Una verificación fue rechazada';
}

/**
 * Qué hacer con la respuesta del servidor a un envío de la cola:
 *   { tipo: 'enviado' }              llegó (o ya había llegado antes): se quita de la cola
 *   { tipo: 'rechazado', detalle }   no se va a aceptar así: queda marcado para revisión
 *   { tipo: 'esperar', intentos? }   problema del servidor: se reintenta solo más tarde
 * (401 llega acá solo si no se pudo renovar la sesión: se reintenta al volver a ingresar.)
 */
async function clasificarRespuesta(payload, res) {
    if (res.ok) return { tipo: 'enviado' };

    if (esEvidencia(payload) && [400, 403, 404].includes(res.status) && await evidenciaYaAplicada(payload)) {
        return { tipo: 'enviado' };   // se cortó la respuesta la vez anterior: nada que reintentar
    }
    if (res.status === 413) {
        // nginx corta los envíos de más de 20 MB: reintentarlo no cambia nada
        return {
            tipo: 'rechazado',
            detalle: 'el envío pesa demasiado (más de 20 MB). Sacá menos fotos o pedí ayuda al administrador.',
        };
    }
    if (res.status === 400 || res.status === 403 || (esEvidencia(payload) && res.status === 404)) {
        return { tipo: 'rechazado', detalle: await describirErrorServidor(res) };
    }
    if (ESTADOS_PASAJEROS.includes(res.status)) return { tipo: 'esperar' };

    if (res.status >= 500) {
        const intentos = (payload.intentos_fallidos || 0) + 1;
        if (intentos >= MAX_INTENTOS_ERROR_SERVIDOR) {
            return {
                tipo: 'rechazado',
                detalle: `error del servidor (HTTP ${res.status}) en ${intentos} intentos. Avisá al administrador.`,
            };
        }
        return { tipo: 'esperar', intentos };
    }
    // Cualquier otro (404 de una verificación, 405...): no se arregla reintentando
    return { tipo: 'rechazado', detalle: await describirErrorServidor(res) };
}

export async function sincronizarPendientes(esManual = false) {
    if (isSyncing) return;
    // Sin sesión no se envía nada: cada envío respondería 401, eso cierra la
    // sesión y recarga la página, y la recarga volvía a sincronizar (la pantalla
    // de ingreso se recargaba sola cada 2 segundos). Se envía al ingresar.
    if (!haySesion()) return;

    if (!navigator.onLine) {
        if (esManual) showToast('No hay conexión a internet.', 'error');
        return;
    }

    console.log('[Sync] Iniciando sincronización. ¿Es manual?:', esManual);
    isSyncing = true;
    let datosSincronizados = false;

    try {
        // 1. Reclamos marcados como resueltos sin señal en versiones anteriores:
        // ahora finalizar exige foto y validación del supervisor, así que no se envían solos.
        const resueltosViejos = leerReclamosResueltosOffline();
        if (resueltosViejos.length > 0) {
            localStorage.removeItem('sigver_reclamos_resueltos');
            showToast(`${resueltosViejos.length} reclamo(s) marcados sin señal deben finalizarse de nuevo con foto.`, 'warning');
        }

        // 2. Altas, verificaciones y evidencias de reclamos. Las rechazadas por el
        // servidor (estado 'error') solo se reintentan manualmente. Las altas van
        // primero (así el equipo ya existe cuando llegan sus verificaciones); el
        // resto, en el orden en que se cargó: «Iniciar trabajo» antes que «Finalizar».
        const pendientes = (await obtenerPendientesPropios())
            .filter((p) => esManual || p.estado_sync !== 'error')
            .sort((a, b) => (esAlta(b) - esAlta(a)) || ((a.timestamp_local || 0) - (b.timestamp_local || 0)));

        if (pendientes.length > 0) {
            if (esManual) showToast(`Sincronizando ${pendientes.length} pendiente${pendientes.length === 1 ? '' : 's'}...`, 'warning');
            datosSincronizados = true;
        }

        let enviados = 0;
        let rechazados = 0;
        let enEspera = 0;   // el servidor no pudo atenderlos ahora: se reintentan solos

        for (const payload of pendientes) {
            const { endpoint, formData, metodo = 'POST' } = armarFormData(payload);
            const res = await fetchConTimeout(endpoint, { method: metodo, body: formData }, 30000);
            const resultado = await clasificarRespuesta(payload, res);

            if (resultado.tipo === 'enviado') {
                // 201 = creada; 200 = ya existía (reenvío idempotente por client_uuid)
                if (esAlta(payload) && res.ok) avisarEquipoAgregado(await res.json());
                await eliminarDeOutbox(payload.client_uuid);
                enviados++;
            } else if (resultado.tipo === 'rechazado') {
                // Queda guardada y marcada para revisión (antes se perdía sin aviso)
                console.error('[Sync] Rechazada por el servidor:', payload.client_uuid, resultado.detalle);
                await guardarVerificacionOffline({
                    ...payload, estado_sync: 'error', ultimo_error: resultado.detalle, intentos_fallidos: 0,
                });
                showToast(`${queEs(payload)}: ${resultado.detalle}`, 'error');
                rechazados++;
            } else {
                // Un rechazado que se reintentó a mano vuelve a la cola automática
                if (resultado.intentos !== undefined || payload.estado_sync === 'error') {
                    await guardarVerificacionOffline({
                        ...payload, estado_sync: 'pendiente', intentos_fallidos: resultado.intentos ?? 0,
                    });
                }
                enEspera++;
            }
        }

        // El resumen dice lo que pasó de verdad (antes decía «completada» aunque
        // todos los envíos hubieran fallado)
        if (enviados > 0 && rechazados === 0 && enEspera === 0) {
            showToast(esManual ? 'Sincronización completada.' : 'Datos actualizados en el servidor (Automático).', 'success');
        } else if (enviados > 0) {
            showToast(`Se enviaron ${enviados} de ${pendientes.length}. El resto quedó en Pendientes.`, 'warning');
        } else if (enEspera > 0 && esManual) {
            showToast('El servidor no está disponible en este momento. Se reintenta solo.', 'warning');
        } else if (pendientes.length === 0 && esManual) {
            showToast('No hay datos pendientes para enviar.', 'warning');
        }
    } catch (err) {
        console.error('[Sync] Error:', err);
        if (esManual) showToast('Red inestable. Intentá de nuevo.', 'error');
    } finally {
        isSyncing = false;
        actualizarContadorPendientes();
        // Los reclamos muestran lo que quedó en la cola: que se actualicen
        if (datosSincronizados) window.dispatchEvent(new CustomEvent('sigver:cola-enviada'));
    }
}

registrarAcciones({
    'sincronizar': () => sincronizarPendientes(true),
});

// ==========================================
// Detección de conexión y sincronización automática
// ==========================================
function actualizarEstadoConexion() {
    const badge = document.getElementById('status-badge');
    if (badge) {
        badge.style.display = 'inline-flex';
        if (navigator.onLine) {
            badge.classList.remove('offline');
            badge.textContent = 'En línea';
        } else {
            badge.classList.add('offline');
            badge.textContent = 'Sin conexión';
        }
    }
    // Si vuelve la red, esperamos 2 segundos para que la antena estabilice
    if (navigator.onLine) setTimeout(() => sincronizarPendientes(false), 2000);
    actualizarPillConexion();
}

// Sin almacenamiento persistente, Android puede vaciar IndexedDB cuando le
// falta espacio y se perderían las verificaciones guardadas sin señal.
// Chrome lo concede solo a la app instalada o muy usada; si lo niega, se vuelve
// a pedir en el próximo inicio.
async function pedirAlmacenamientoPersistente() {
    try {
        if (!navigator.storage?.persist || await navigator.storage.persisted()) return;
        const concedido = await navigator.storage.persist();
        console.info('[Sync] Almacenamiento persistente:', concedido ? 'concedido' : 'no concedido');
    } catch (err) {
        console.warn('[Sync] No se pudo pedir almacenamiento persistente:', err);
    }
}

export function iniciarSincronizacion() {
    pedirAlmacenamientoPersistente();
    window.addEventListener('online', actualizarEstadoConexion);
    window.addEventListener('offline', actualizarEstadoConexion);
    actualizarEstadoConexion();

    // Al iniciar, comprobar si hay datos pendientes
    setTimeout(actualizarContadorPendientes, 3000);

    // Al volver a la app (desbloquear el celular, cambiar de pestaña)
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && navigator.onLine) {
            sincronizarPendientes(false);
        }
    });

    // Vigilante silencioso cada 20 segundos
    setInterval(async () => {
        if (!navigator.onLine || isSyncing) return;
        const reintentables = (await obtenerPendientesPropios()).filter((p) => p.estado_sync !== 'error');
        if (reintentables.length > 0 || leerReclamosResueltosOffline().length > 0) {
            sincronizarPendientes(false);
        }
    }, 20000);
}
