/**
 * SIGVER - Punto de entrada de la PWA.
 *
 * Solo arranca la app: cada módulo se encarga de su parte de la pantalla
 * y registra sus propios botones (data-accion="...").
 *
 *   estado.js      datos compartidos (usuario, equipos, sitios, mapa)
 *   util.js        funciones puras (escapar HTML, UUID, fotos, distancias)
 *   api.js         llamadas al servidor con token, timeout y errores
 *   ui.js          toasts, paneles, menú, contadores, segmentados, acciones
 *   sesion.js      login, menú de usuario y cierre de sesión
 *   mapa.js        mapa, marcadores, filtros, tarjeta y popup del equipo
 *   busqueda.js    buscador de equipos
 *   verificacion-etc.js        formulario de ETC
 *   verificacion-regulador.js  formulario de reguladores (4 pasos)
 *   mediciones.js  termografías y ensayos PAT del regulador
 *   elementos.js   equipos del banco (datos de placa) del regulador
 *   lecturas.js    lecturas del control en cada visita (contador, tap, arrastradores, modo)
 *   inspeccion.js  lista de chequeo de la inspección visual (regulador y ETC)
 *   reclamos.js    lista de reclamos y envío de evidencia
 *   alta-equipo.js alta de ETC y reguladores (solo jefes, desde el celular)
 *   sync.js        cola offline y sincronización automática
 *   actualizaciones.js  service worker y aviso de versión nueva
 */
import { cerrarMenu, cerrarPaneles, iniciarSegmentados, marcarNav, registrarAcciones, setStatus } from './ui.js?v=147';
import { haySesion, ocultarLogin, restaurarSesion } from './sesion.js?v=147';
import { iniciarMapa } from './mapa.js?v=147';
import { cargarFallas } from './verificacion-etc.js?v=147';
import { cargarPuntosTermografia } from './mediciones.js?v=147';
import { cargarItemsInspeccion } from './inspeccion.js?v=147';
import { iniciarAvisoReclamos } from './reclamos.js?v=147';
import { cargarAlimentadores } from './alta-equipo.js?v=147';
import { actualizarContadorPendientes, iniciarSincronizacion, obtenerPendientesPropios } from './sync.js?v=147';
import { registrarServiceWorker } from './actualizaciones.js?v=147';
import './busqueda.js?v=147';
import './verificacion-regulador.js?v=147';
import './por-visitar.js?v=147';

registrarAcciones({
    'ir-mapa': () => {
        cerrarPaneles();
        cerrarMenu();
        marcarNav('mapa');
    },
});

// Versión de la PWA = el ?v= con que se cargó este archivo (lo sube scripts/version.sh)
const VERSION_APP = new URL(import.meta.url).searchParams.get('v') || '-';
document.querySelectorAll('.version-app').forEach((el) => { el.textContent = `Versión ${VERSION_APP}`; });

// "2 verificaciones y 1 equipo sin enviar": que nadie se olvide de sincronizar.
// Exportada solo para poder probarla en el navegador.
export async function avisarPendientesEnLaCarga() {
    const aviso = document.getElementById('carga-pendientes');
    let pendientes = [];
    try {
        pendientes = await obtenerPendientesPropios();
    } catch (err) {
        console.warn('No se pudieron leer los pendientes:', err);
    }
    if (pendientes.length === 0) {
        aviso.hidden = true;
        return false;
    }
    const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
    const altas = pendientes.filter((p) => p.tipo === 'alta_etc' || p.tipo === 'alta_regulador').length;
    const evidencias = pendientes.filter((p) => p.tipo === 'evidencia_reclamo').length;
    const verificaciones = pendientes.length - altas - evidencias;
    const partes = [];
    if (verificaciones) partes.push(plural(verificaciones, 'verificación', 'verificaciones'));
    if (altas) partes.push(plural(altas, 'equipo nuevo', 'equipos nuevos'));
    if (evidencias) partes.push(plural(evidencias, 'trabajo de reclamo', 'trabajos de reclamos'));
    const rechazadas = pendientes.filter((p) => p.estado_sync === 'error').length;

    aviso.replaceChildren();
    const titulo = document.createElement('strong');
    const lista = partes.length > 1 ? `${partes.slice(0, -1).join(', ')} y ${partes.at(-1)}` : partes[0];
    titulo.textContent = `Tenés ${lista} sin enviar`;
    const detalle = document.createElement('span');
    detalle.textContent = rechazadas
        ? (rechazadas === 1
            ? '1 envío fue rechazado por el servidor: revisalo en Pendientes.'
            : `${rechazadas} envíos fueron rechazados por el servidor: revisalos en Pendientes.`)
        : navigator.onLine ? 'Se envían en cuanto termine de cargar.' : 'Se enviarán solas al recuperar señal.';
    aviso.append(titulo, detalle);
    aviso.classList.toggle('error', rechazadas > 0);
    aviso.hidden = false;
    return true;
}

async function iniciarApp() {
    const loader = document.getElementById('loading-screen');
    document.getElementById('carga-estado').textContent = navigator.onLine
        ? 'Cargando equipos...'
        : 'Sin conexión: usando los datos guardados en el celular';
    loader.style.display = 'flex';
    const inicio = Date.now();
    const hayPendientes = await avisarPendientesEnLaCarga();
    document.getElementById('map').style.display = 'block';
    try {
        await Promise.all([
            iniciarMapa(),
            cargarFallas(),             // catálogos para usar sin señal
            cargarPuntosTermografia(),
            cargarItemsInspeccion(),
            cargarAlimentadores(),      // solo jefes: formulario de alta de equipos
        ]);
        iniciarAvisoReclamos();   // contador de la navegación y aviso de reclamos nuevos
        actualizarContadorPendientes();

        // Con pendientes, la pantalla queda al menos 2,5 s para que se alcance a leer el aviso
        const espera = hayPendientes ? Math.max(0, 2500 - (Date.now() - inicio)) : 0;
        setTimeout(() => {
            loader.style.opacity = '0';
            setTimeout(() => { loader.style.display = 'none'; }, 500);
        }, espera);
    } catch (err) {
        console.error('Error:', err);
        setStatus('Error de conexión', true);
        loader.style.display = 'none';
    }
}

// ==========================================
// Arranque
// ==========================================
restaurarSesion();
iniciarSegmentados();
iniciarSincronizacion();
registrarServiceWorker();

if (haySesion()) {
    ocultarLogin();
    iniciarApp();
} else {
    document.getElementById('loading-screen').style.display = 'none';
}
