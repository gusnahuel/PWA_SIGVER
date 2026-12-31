// Capturas del manual de usuario: un recorrido del técnico (celular) y del
// supervisor (celular y admin), con una captura por pantalla en docs/manual/img/.
// Se corre aparte de las pruebas: ./correr.sh --config manual/playwright.config.js
const path = require('path');
const { execFileSync } = require('child_process');
const { test, expect, devices } = require('@playwright/test');
const {
    CLAVE, FOTO, vigilarErrores, ingresar, abrirVerificacion, segmento, esperarAviso,
} = require('../pruebas/ayuda');

test.describe.configure({ mode: 'serial' });

const IMG = path.join(__dirname, '..', '..', 'docs', 'manual', 'img');
const BACKEND = path.join(__dirname, '..', '..', 'backend');
const JUNTO_AL_REGULADOR = { latitude: -25.302, longitude: -57.603 };

// Sin internet en las pruebas: el fondo del mapa es una imagen neutra
async function preparar(contexto) {
    await contexto.route(/^https?:\/\/(?!127\.0\.0\.1[:/])/, (ruta) => {
        const url = ruta.request().url();
        if (/World_Imagery|tile\.openstreetmap/.test(url)) {
            return ruta.fulfill({ path: path.join(__dirname, 'fondo-mapa.png'), contentType: 'image/png' });
        }
        if (/World_Boundaries/.test(url)) {
            return ruta.fulfill({ path: path.join(__dirname, 'vacio.png'), contentType: 'image/png' });
        }
        return ruta.abort();
    });
}

// `conAvisos`: deja los mensajes pasajeros de la app (si no, espera a que se vayan)
async function captura(pagina, nombre, { esperar = 450, conAvisos = false, ...opciones } = {}) {
    if (!conAvisos) {
        await expect(pagina.locator('#toast-container .toast')).toHaveCount(0, { timeout: 8_000 }).catch(() => {});
    }
    await pagina.waitForTimeout(esperar);   // que terminen las animaciones de los paneles
    await pagina.screenshot({ path: path.join(IMG, `${nombre}.png`), ...opciones });
}

let contexto, p, errores;

test.beforeAll(async ({ browser }) => {
    execFileSync('sh', ['-c', `python manage.py shell < "${path.join(__dirname, 'datos.py')}"`],
                 { cwd: BACKEND, env: process.env, stdio: 'inherit' });
    contexto = await browser.newContext({
        ...test.info().project.use, geolocation: JUNTO_AL_REGULADOR, permissions: ['geolocation'],
    });
    await preparar(contexto);
    p = await contexto.newPage();
    errores = vigilarErrores(p);
});

test.afterAll(async () => {
    expect(errores).toEqual([]);
    await contexto.close();
});

// ------------------------------------------------------------------ técnico
test('ingreso', async () => {
    await p.goto('/');
    await p.fill('#login-username', 'tec_e2e');
    await captura(p, 't01-ingreso');
    await p.fill('#login-password', CLAVE);
    await p.click('#btn-login');
    await expect(p.locator('#login-screen')).toBeHidden({ timeout: 15_000 });
    await expect.poll(() => p.evaluate(() => localStorage.getItem('sigver_fallas')).catch(() => null)).not.toBeNull();
});

test('mapa, filtros y tarjeta del equipo', async () => {
    await p.click('[data-accion="mi-ubicacion"]');
    await p.waitForTimeout(1500);
    await p.locator('#map').focus();
    for (let i = 0; i < 5; i++) {   // un poco más lejos: que entren los equipos de alrededor
        await p.keyboard.press('Minus');
        await p.waitForTimeout(400);
    }
    await captura(p, 't02-mapa');
    await p.click('[data-filtro="sin_verificar"]');
    await captura(p, 't03-filtro-vencidas');
    await p.click('[data-filtro="todos"]');

    await p.click('[data-accion="abrir-busqueda"]:visible');
    await p.fill('#search-input', '102');
    await captura(p, 't04-busqueda');
    await p.click('.result-item:has-text("1024")');
    await expect(p.locator('#tarjeta-equipo')).toHaveClass(/visible/);
    await captura(p, 't05-tarjeta');
    await p.click('[data-accion="cerrar-tarjeta"]');
});

test('por visitar', async () => {
    await p.click('#nav-inferior [data-accion="abrir-por-visitar"]');
    await expect(p.locator('#lista-por-visitar .visita-card').first()).toBeVisible();
    await captura(p, 't06-por-visitar');
    await p.click('#nav-inferior [data-accion="ir-mapa"]');
});

test('verificar un ETC', async () => {
    await abrirVerificacion(p, 'ETC-E2E');
    await expect(p.locator('#sheet-verificacion')).toHaveClass(/active/);
    await expect(p.locator('#verif-gps-titulo')).not.toHaveText('Buscando tu ubicación...');
    await captura(p, 't07-etc-inicio');

    await segmento(p, 'verif-pos-campo', 'ABIERTO');
    await segmento(p, 'verif-pos-scada', 'CERRADO');
    await segmento(p, 'verif-test-bateria', 'FALLA');
    await p.fill('#verif-bateria', '23.4');
    await p.setInputFiles('#verif-foto', FOTO);
    await p.locator('#verif-discordancia').scrollIntoViewIfNeeded();
    await captura(p, 't08-etc-estado');
    await p.locator('.checkbox-falla:checked').first().scrollIntoViewIfNeeded();
    await captura(p, 't09-etc-fallas');

    await p.click('#btn-guardar-verif');
    await esperarAviso(p, 'Verificación ETC guardada.');
});

test('verificar un regulador', async () => {
    await abrirVerificacion(p, 'SIT-E2E');
    await expect(p.locator('#sheet-regulador')).toBeVisible();
    await captura(p, 't10-regulador-paso1');

    await p.click('#sheet-regulador [data-ir-paso="1"]');
    const tanque = '#reg-inspeccion .insp-grupo:nth-of-type(1)';
    await p.click(`${tanque} .insp-item:nth-of-type(3) .insp-opcion[data-valor="NO_CONFORME"]`);
    await p.click(`${tanque} .insp-todo`);
    await p.fill(`${tanque} .insp-item:nth-of-type(3) .insp-obs input`, 'Mancha de aceite en la junta inferior');
    await captura(p, 't11-regulador-inspeccion');

    await p.click('#sheet-regulador [data-ir-paso="2"]');
    await p.click('[data-accion="equipos-sin-cambios"]');
    const unidad = p.locator('.lectura-unidad').first();
    await unidad.locator('[data-campo="contador_operaciones"]').fill('15230');
    await unidad.locator('[data-campo="posicion_tap"]').selectOption('3');
    await p.fill('#reg-tension-ref', '122.5');
    await p.fill('#reg-ancho-banda', '2');
    await p.locator('.lectura-unidad').first().scrollIntoViewIfNeeded();
    await captura(p, 't12-regulador-lecturas');

    // Un error a propósito: la app lo marca y no deja guardar
    await p.click('#reg-mas-ajustes summary');
    await segmento(p, 'reg-limitador', 'HABILITADO');
    await p.fill('#reg-lim-inf', '126');
    await p.fill('#reg-lim-sup', '114');
    await p.click('#sheet-regulador [data-ir-paso="4"]');
    await p.click('#btn-guardar-reg');
    await expect(p.locator('#form-regulador .paso.activo')).toHaveAttribute('data-paso', '2');
    await p.locator('#reg-lim-inf').scrollIntoViewIfNeeded();
    await captura(p, 't13-error');
    await p.fill('#reg-lim-inf', '114');
    await p.fill('#reg-lim-sup', '126');

    await p.click('#sheet-regulador [data-ir-paso="4"]');
    await captura(p, 't14-regulador-resumen');
    await p.click('#btn-guardar-reg');
    await esperarAviso(p, 'Verificación del regulador guardada.');
});

test('sin señal', async () => {
    await contexto.setOffline(true);
    await abrirVerificacion(p, '1021');
    await segmento(p, 'verif-pos-campo', 'CERRADO');
    await segmento(p, 'verif-pos-scada', 'CERRADO');
    await p.setInputFiles('#verif-foto', FOTO);
    await p.click('#btn-guardar-verif');
    await esperarAviso(p, 'Guardada en el celular.');
    await captura(p, 't15-sin-senal', { esperar: 200, conAvisos: true });
    await contexto.setOffline(false);
    await p.evaluate(() => window.dispatchEvent(new Event('online')));
    await p.waitForTimeout(4000);
});

test('reclamos', async () => {
    await p.click('#nav-inferior [data-accion="abrir-reclamos"]');
    await expect(p.locator('#lista-reclamos .reclamo-card').first()).toBeVisible();
    await captura(p, 't16-reclamos');
    await p.click('.tabs-reclamos [data-tab="proceso"]');
    await captura(p, 't17-reclamo-en-proceso');
    await p.click('[data-accion="finalizar-reclamo"]');
    await p.setInputFiles('#reclamo-foto-cierre', FOTO);
    await p.fill('#reclamo-obs-cierre', 'Se reemplazó la batería del gabinete.');
    await captura(p, 't18-finalizar-reclamo');
    await p.click('#btn-enviar-validacion');
    await p.waitForTimeout(1500);
    await p.click('#nav-inferior [data-accion="ir-mapa"]');
});

test('menú', async () => {
    await p.click('#nav-inferior [data-accion="abrir-menu"]');
    await captura(p, 't19-menu');
    await p.mouse.click(395, 450);   // tocar fuera del menú lo cierra
});

// ------------------------------------------------------------------ supervisor
test('el supervisor en el celular: avisos y alta de equipos', async ({ browser }) => {
    const ctx = await browser.newContext({
        ...test.info().project.use, geolocation: JUNTO_AL_REGULADOR, permissions: ['geolocation'],
    });
    await preparar(ctx);
    const s = await ctx.newPage();
    await ingresar(s, 'sup_e2e');
    await s.click('#nav-inferior [data-accion="abrir-reclamos"]');
    await expect(s.locator('#avisos-supervisor .aviso-item').first()).toBeVisible();
    await captura(s, 's01-app-avisos');

    await s.click('#nav-inferior [data-accion="ir-mapa"]');
    await s.click('#nav-inferior [data-accion="abrir-menu"]');
    await s.click('[data-accion="abrir-alta"]');
    await expect(s.locator('#sheet-alta')).toHaveClass(/active/);
    await captura(s, 's02-agregar-equipo');
    await ctx.close();
});

test('el supervisor en la administración', async ({ browser }) => {
    const ctx = await browser.newContext({
        viewport: { width: 1366, height: 860 }, deviceScaleFactor: 1.25, locale: 'es-PY', timezoneId: 'America/Asuncion',
    });
    await preparar(ctx);
    const a = await ctx.newPage();
    const erroresAdmin = vigilarErrores(a);
    await a.goto('/admin/');
    await a.fill('#id_username', 'sup_e2e');
    await a.fill('#id_password', CLAVE);
    await a.click('[type="submit"]');
    await expect(a).toHaveURL(/\/admin\/$/);
    await captura(a, 's03-admin-inicio', { esperar: 300 });

    // Bandeja «Pendientes de validación» y el reclamo con la evidencia
    await a.locator('.sg-bandeja', { hasText: 'Pendientes de validación' }).click();
    await captura(a, 's04-bandeja-validacion', { esperar: 300 });
    await a.getByRole('link', { name: /REC-2026-0398/ }).first().click();
    await captura(a, 's05-reclamo-validar', { esperar: 300, fullPage: true });

    // Un reclamo sin técnico: se asigna en el mismo formulario
    await a.goto('/admin/operaciones/reclamo/?q=REC-E2E-VENCIDO');
    await a.getByRole('link', { name: /REC-E2E-VENCIDO/ }).first().click();
    await captura(a, 's06-reclamo-asignar', { esperar: 300 });

    // Verificación con su firma electrónica, y la conformidad desde la lista
    await a.goto('/admin/operaciones/verificacionetc/');
    await a.locator('#result_list tbody tr').first().locator('th a').click();
    await captura(a, 's07-verificacion-firma', { esperar: 300 });
    const href = await a.locator('a[href^="/reportes/etc/"]').first().getAttribute('href');
    await a.goBack();
    await a.locator('#result_list tbody tr').first().locator('input.action-select').check();
    await a.selectOption('select[name="action"]', 'dar_conformidad');
    await captura(a, 's08-conformidad', { esperar: 300 });

    // El acta en PDF: se guarda y, si está pdftoppm, se convierte a imagen
    const pdf = test.info().outputPath('acta.pdf');
    require('fs').writeFileSync(pdf, await (await a.request.get(href)).body());
    try {
        execFileSync('pdftoppm', ['-png', '-r', '90', '-f', '1', '-l', '2', pdf, path.join(IMG, 's09-acta')]);
    } catch { console.warn('Sin pdftoppm: no se actualizó la imagen del acta'); }

    await a.goto('/admin/');
    await a.getByRole('link', { name: 'Indicadores de inspección' }).first().click();
    await captura(a, 's10-indicadores-inspeccion', { esperar: 300, fullPage: true });
    await a.getByRole('link', { name: 'Indicadores de reclamos' }).first().click();
    await captura(a, 's11-indicadores-reclamos', { esperar: 300, fullPage: true });

    await a.goto('/admin/inventario/equipoetc/?q=ETC-E2E');
    await a.getByRole('link', { name: 'Ver historial' }).first().click();
    await captura(a, 's12-historial', { esperar: 300, fullPage: true });

    await a.goto('/admin/operaciones/aviso/');
    await captura(a, 's13-avisos', { esperar: 300 });
    expect(erroresAdmin).toEqual([]);
    await ctx.close();
});
