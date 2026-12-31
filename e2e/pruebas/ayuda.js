// Ayudas compartidas por las pruebas en el navegador
const path = require('path');
const { expect } = require('@playwright/test');

const CLAVE = 'Clave-e2e-123';   // la de e2e/sembrar.py
const FOTO = path.join(__dirname, 'foto.jpg');

// Fuera de 127.0.0.1 no se pide nada (los mosaicos del mapa): la prueba no depende de internet
async function soloLocal(contexto) {
    await contexto.route(/^https?:\/\/(?!127\.0\.0\.1[:/])/, (ruta) => ruta.abort());
}

// Errores de JavaScript en la página. No cuentan los de red esperables (lo que se
// bloquea a propósito y lo que falla mientras la prueba deja al celular sin señal)
// ni el aviso de Chrome por el evento «unload» que usa el jQuery del admin (Jazzmin).
const NO_SON_ERRORES = /Failed to load resource|ERR_FAILED|ERR_INTERNET_DISCONNECTED|violation: unload is not allowed/;
function vigilarErrores(pagina) {
    const errores = [];
    pagina.on('pageerror', (e) => errores.push(`pageerror: ${e.message}`));
    pagina.on('console', (m) => {
        if (m.type() === 'error' && !NO_SON_ERRORES.test(m.text())) {
            errores.push(`console: ${m.text()}`);
        }
    });
    return errores;
}

async function ingresar(pagina, usuario) {
    await pagina.goto('/');
    await pagina.fill('#login-username', usuario);
    await pagina.fill('#login-password', CLAVE);
    await pagina.click('#btn-login');
    await expect(pagina.locator('#login-screen')).toBeHidden({ timeout: 15_000 });
    // El mapa y los catálogos se cargan después del ingreso. La app se recarga
    // al ingresar: si la lectura cae justo en la recarga, se vuelve a intentar.
    await expect.poll(() => pagina.evaluate(() => localStorage.getItem('sigver_fallas')).catch(() => null))
        .not.toBeNull();
}

// Como el técnico: buscar el equipo, abrir su tarjeta y tocar «Verificar»
async function abrirVerificacion(pagina, codigo) {
    await pagina.click('[data-accion="abrir-busqueda"]:visible');
    await pagina.fill('#search-input', codigo);
    await pagina.click(`.result-item:has-text("${codigo}")`);
    await pagina.click('#tarjeta-equipo [data-accion^="verificar-"]');
}

// Elige una opción de un control segmentado (el <select> oculto + los botones)
const segmento = (pagina, id, valor) => pagina.click(`.segmented[data-for="${id}"] [data-valor="${valor}"]`);

// Mensajes de error visibles junto a los campos
const erroresVisibles = (pagina) => pagina.locator('.campo-error:visible');

async function esperarAviso(pagina, texto) {
    await expect(pagina.locator('.toast', { hasText: texto }).first()).toBeVisible();
}

// ¿El filtro del mapa deja algún equipo? (el agrupador dibuja solo lo que está en pantalla,
// así que se mira el aviso «Ningún equipo cumple este filtro»)
async function filtroTieneEquipos(pagina, filtro) {
    await pagina.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
    await pagina.click(`.filtro-chip[data-filtro="${filtro}"]`);
    await pagina.waitForTimeout(700);
    const ninguno = await pagina.locator('.toast', { hasText: 'Ningún equipo' }).count();
    await pagina.click('.filtro-chip[data-filtro="todos"]');
    return ninguno === 0;
}

// Verificaciones que esperan en el celular (IndexedDB) para enviarse
function pendientesEnElCelular(pagina) {
    return pagina.evaluate(() => new Promise((listo) => {
        const pedido = indexedDB.open('sigver-db');   // db.js
        pedido.onsuccess = () => {
            const cola = pedido.result.transaction('outbox_verificaciones').objectStore('outbox_verificaciones');
            const cuenta = cola.count();
            cuenta.onsuccess = () => listo(cuenta.result);
        };
    }));
}

module.exports = {
    CLAVE, FOTO, soloLocal, vigilarErrores, ingresar, abrirVerificacion, segmento, erroresVisibles,
    esperarAviso, filtroTieneEquipos, pendientesEnElCelular,
};
