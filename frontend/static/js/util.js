/**
 * SIGVER - Utilidades puras (sin DOM de la app ni estado).
 */

// Escapa texto antes de insertarlo con innerHTML (evita XSS con datos del servidor)
// "Encarnación (ENC)"; solo la sigla si la subestación todavía no tiene nombre cargado
export function nombreSubestacion(p) {
    if (!p.subestacion_codigo) return '-';
    return p.subestacion_nombre ? `${p.subestacion_nombre} (${p.subestacion_codigo})` : p.subestacion_codigo;
}

export function escapeHtml(valor) {
    return String(valor ?? '').replace(/[&<>"']/g, (c) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[c]);
}

export function generarUUID() {
    if (window.crypto?.randomUUID) return window.crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
        const r = Math.random() * 16 | 0;
        const v = c === 'x' ? r : (r & 0x3 | 0x8);
        return v.toString(16);
    });
}

// Identificador legible y único entre dispositivos (timestamp + sufijo aleatorio)
export function generarIdLocal(prefijo) {
    return `${prefijo}-${Date.now()}-${generarUUID().slice(0, 8)}`;
}

export function iniciales(nombre) {
    return (nombre || '')
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((p) => p[0].toUpperCase())
        .join('') || '?';
}

// Días que faltan para la próxima inspección según el plan de su tipo de equipo
// (negativo: vencida hace tantos días). -Infinity si nunca se verificó; null si no
// se sabe (mapa guardado por una versión anterior, sin los días ni la fecha de los
// reguladores). `diasPorDefecto`: el plazo fijo que usaban los ETC antes del plan.
export function diasParaInspeccion(props, diasPorDefecto = 30) {
    if (props.tipo === 'REGULADOR' && props.dias_inspeccion === undefined) return null;
    if (!props.fecha_ultima_verificacion) return -Infinity;
    const transcurridos = (Date.now() - new Date(props.fecha_ultima_verificacion)) / 86400000;
    return (props.dias_inspeccion ?? diasPorDefecto) - transcurridos;
}

export function haceCuanto(fechaIso) {
    if (!fechaIso) return 'Nunca';
    const dias = Math.floor((Date.now() - new Date(fechaIso)) / 86400000);
    if (dias <= 0) return 'Hoy';
    if (dias === 1) return 'Ayer';
    if (dias < 60) return `hace ${dias} días`;
    return `hace ${Math.round(dias / 30)} meses`;
}

// Achica las fotos antes de enviarlas o guardarlas offline (señal y espacio limitados).
// - Si el navegador no puede abrir la foto (archivo dañado o formato que no
//   reconoce), rechaza con un error FotoIlegible y un mensaje para mostrar: el
//   servidor también la rechazaría, y en la cola sin señal quedaría trabada.
// - Si la foto se abre pero no se puede achicar (p. ej. falta memoria con una
//   foto enorme), devuelve la original, que es válida.
// Antes, en el primer caso la promesa no terminaba nunca y el formulario
// quedaba colgado sin guardar nada.
export function comprimirImagen(file, maxWidth = 1024, quality = 0.6) {
    return new Promise((resolve, reject) => {
        const url = URL.createObjectURL(file);
        const img = new Image();
        img.onerror = () => {
            URL.revokeObjectURL(url);
            const error = new Error(`No se pudo abrir la foto "${file.name}". Sacala de nuevo o elegí otra.`);
            error.name = 'FotoIlegible';
            reject(error);
        };
        img.onload = () => {
            URL.revokeObjectURL(url);
            try {
                const canvas = document.createElement('canvas');
                let width = img.naturalWidth;
                let height = img.naturalHeight;
                if (width > maxWidth) {
                    height = Math.round((height * maxWidth) / width);
                    width = maxWidth;
                }
                canvas.width = width;
                canvas.height = height;
                canvas.getContext('2d').drawImage(img, 0, 0, width, height);
                canvas.toBlob((blob) => {
                    resolve(blob
                        ? new File([blob], file.name, { type: 'image/jpeg', lastModified: Date.now() })
                        : file);
                }, 'image/jpeg', quality);
            } catch (err) {
                console.warn('No se pudo achicar la foto; se usa la original:', err);
                resolve(file);
            }
        };
        img.src = url;
    });
}

// Distancia entre dos coordenadas en metros (fórmula de Haversine)
export function calcularDistanciaMetros(lat1, lon1, lat2, lon2) {
    const R = 6371e3; // Radio de la Tierra en metros
    const p1 = lat1 * Math.PI / 180;
    const p2 = lat2 * Math.PI / 180;
    const dp = (lat2 - lat1) * Math.PI / 180;
    const dl = (lon2 - lon1) * Math.PI / 180;

    const a = Math.sin(dp / 2) * Math.sin(dp / 2) +
              Math.cos(p1) * Math.cos(p2) *
              Math.sin(dl / 2) * Math.sin(dl / 2);
    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));

    return R * c;
}

// Rumbo de A hacia B en 8 direcciones ("noreste"): para ubicar un equipo respecto de uno
const RUMBOS = ['norte', 'noreste', 'este', 'sureste', 'sur', 'suroeste', 'oeste', 'noroeste'];
export function rumboCardinal(lat1, lon1, lat2, lon2) {
    const p1 = lat1 * Math.PI / 180;
    const p2 = lat2 * Math.PI / 180;
    const dl = (lon2 - lon1) * Math.PI / 180;
    const y = Math.sin(dl) * Math.cos(p2);
    const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
    const grados = (Math.atan2(y, x) * 180 / Math.PI + 360) % 360;
    return RUMBOS[Math.round(grados / 45) % 8];
}

// 350 m · 3,2 km · 128 km
export function textoDistancia(metros) {
    if (metros < 1000) return `${Math.round(metros)} m`;
    const km = metros / 1000;
    return `${km < 100 ? km.toFixed(1).replace('.', ',') : Math.round(km)} km`;
}

// Ensayos PAT: los datos viajan como JSON y la foto de cada ensayo aparte,
// como foto_pat_<id_ensayo> (así lo lee el servidor). Lo usan el envío directo y la cola.
export function agregarEnsayosPat(formData, ensayos) {
    if (!ensayos?.length) return;
    formData.append('ensayos_pat', JSON.stringify(ensayos.map(({ foto, ...datos }) => datos)));
    ensayos.forEach((e) => { if (e.foto) formData.append(`foto_pat_${e.id_ensayo}`, e.foto); });
}

// Nivel termográfico según ΔT (°C). Misma regla que el servidor
// (operaciones/models.py, nivel_termografico), que es el que decide al guardar.
export function nivelTermografico(delta) {
    if (delta === null || delta === undefined || Number.isNaN(delta)) return '';
    if (delta <= 10) return 'Nivel 1';
    if (delta <= 20) return 'Nivel 2';
    return delta <= 40 ? 'Nivel 3' : 'Nivel 4';
}

// Equipos del banco: los datos viajan como JSON y cada foto aparte,
// como foto_elemento_<clave>_<equipo|placa|control>.
export function agregarElementos(formData, elementos) {
    if (!elementos?.length) return;
    formData.append('elementos', JSON.stringify(elementos.map(({ fotos, ...datos }) => datos)));
    elementos.forEach((e) => {
        Object.entries(e.fotos || {}).forEach(([que, foto]) => {
            if (foto) formData.append(`foto_elemento_${e.clave}_${que}`, foto);
        });
    });
}
