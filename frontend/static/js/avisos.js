/**
 * SIGVER - Avisos al supervisor en la app (los arma el servidor:
 * backend/apps/operaciones/avisos.py).
 *
 * Se revisan junto con los reclamos (al abrir la app, al volver a ella y cada
 * 5 minutos) y se muestran arriba de la lista de reclamos. Necesitan señal:
 * sin conexión se deja lo último que se vio.
 */
import { fetchConToken } from './api.js?v=149';
import { escapeHtml } from './util.js?v=149';
import { esGestor } from './sesion.js?v=149';
import { registrarAcciones, showToast } from './ui.js?v=149';

const API = '/api/operaciones/avisos/';
const MOSTRAR = 3;   // el resto, en el admin
let avisos = [];
let total = 0;
let vistos = null;   // ids ya avisados con un toast en esta sesión de la app

function hora(iso) {
    const minutos = Math.round((Date.now() - new Date(iso)) / 60000);
    if (minutos < 1) return 'recién';
    if (minutos < 60) return `hace ${minutos} min`;
    const horas = Math.round(minutos / 60);
    if (horas < 24) return `hace ${horas} h`;
    return new Date(iso).toLocaleDateString('es-PY');
}

function pintar() {
    const caja = document.getElementById('avisos-supervisor');
    if (!caja) return;
    caja.hidden = !avisos.length;
    if (!avisos.length) { caja.innerHTML = ''; return; }
    const resto = total - Math.min(avisos.length, MOSTRAR);
    caja.innerHTML = `
        <div class="avisos-cabecera">
            <span><i class="fa-solid fa-bell" aria-hidden="true"></i> ${total === 1 ? '1 aviso' : `${total} avisos`} sin leer</span>
            <button type="button" class="link-boton" data-accion="leer-todos-los-avisos">Marcar todos como leídos</button>
        </div>
        ${avisos.slice(0, MOSTRAR).map((a) => `
            <div class="aviso-item ${a.urgente ? 'urgente' : ''}">
                <i class="fa-solid ${a.urgente ? 'fa-circle-exclamation' : 'fa-bell'}" aria-hidden="true"></i>
                <div class="aviso-texto">
                    <strong>${escapeHtml(a.titulo)}</strong>
                    <span>${escapeHtml(a.detalle.split('\n')[0])}</span>
                    <small>${hora(a.creado)}</small>
                </div>
                <button type="button" class="icon-action" data-accion="leer-aviso" data-id="${a.id}" aria-label="Marcar como leído">
                    <i class="fa-solid fa-check" aria-hidden="true"></i>
                </button>
            </div>`).join('')}
        ${resto > 0 ? `<a class="avisos-mas" href="/admin/operaciones/aviso/?leido__isempty=1" target="_blank" rel="noopener">
            Ver ${resto === 1 ? 'el otro' : `los otros ${resto}`} en la administración</a>` : ''}`;
}

export async function revisarAvisos() {
    if (!esGestor() || !navigator.onLine) return;
    try {
        const res = await fetchConToken(API);
        if (!res.ok) return;
        const datos = await res.json();
        const primeraVez = vistos === null;
        vistos ??= new Set();
        const nuevos = datos.avisos.filter((a) => !vistos.has(a.id));
        datos.avisos.forEach((a) => vistos.add(a.id));
        avisos = datos.avisos;
        total = datos.no_leidos;
        pintar();
        // Al abrir la app, un resumen; después, solo lo que llegó mientras estaba abierta
        if (primeraVez && total) {
            showToast(total === 1 ? 'Tenés un aviso sin leer en Reclamos.' : `Tenés ${total} avisos sin leer en Reclamos.`, 'warning');
        } else if (nuevos.length === 1) {
            showToast(nuevos[0].titulo, nuevos[0].urgente ? 'error' : 'warning');
        } else if (nuevos.length > 1) {
            showToast(`Llegaron ${nuevos.length} avisos nuevos.`, 'warning');
        }
    } catch (err) {
        console.warn('[Avisos] No se pudieron revisar:', err);
    }
}

async function marcarLeidos(cuerpo) {
    try {
        const res = await fetchConToken(`${API}leer/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(cuerpo),
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        await revisarAvisos();
    } catch {
        showToast('No se pudo marcar el aviso: revisá la señal.', 'error');
    }
}

registrarAcciones({
    'leer-aviso': (el) => marcarLeidos({ ids: [Number(el.dataset.id)] }),
    'leer-todos-los-avisos': () => marcarLeidos({ todos: true }),
});
