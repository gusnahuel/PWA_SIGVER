// «Por visitar», antes de cualquier verificación: los dos equipos nunca se verificaron
// y el ETC tiene un reclamo asignado al técnico (e2e/sembrar.py).
// Cada prueba con su propio celular y su GPS simulado (la base no cambia).
const { test, expect } = require('@playwright/test');
const { soloLocal, vigilarErrores, ingresar } = require('./ayuda');

// e2e/sembrar.py: el regulador está en (-25.3, -57.6) y el ETC a 1,5 km
const JUNTO_AL_REGULADOR = { latitude: -25.3, longitude: -57.6 };
const A_100_KM = { latitude: -26.2, longitude: -57.6 };

async function abrirPorVisitar(browser, geolocalizacion) {
    const contexto = await browser.newContext({
        ...test.info().project.use,
        ...(geolocalizacion ? { geolocation: geolocalizacion, permissions: ['geolocation'] } : {}),
    });
    await soloLocal(contexto);
    const pagina = await contexto.newPage();
    const errores = vigilarErrores(pagina);
    await ingresar(pagina, 'tec_e2e');
    // Los reclamos se bajan al ingresar y quedan guardados en el celular
    await expect.poll(() => pagina.evaluate(() => localStorage.getItem('sigver_reclamos_cache')).catch(() => null)).not.toBeNull();
    await pagina.click('#nav-inferior [data-accion="abrir-por-visitar"]');
    await expect(pagina.locator('#sheet-por-visitar')).toHaveClass(/active/);
    await expect(pagina.locator('#lista-por-visitar .spinner')).toHaveCount(0);
    return { contexto, pagina, errores };
}

test('con GPS: los equipos pendientes, del más cercano al más lejano', async ({ browser }) => {
    const { contexto, pagina, errores } = await abrirPorVisitar(browser, JUNTO_AL_REGULADOR);
    const tarjetas = pagina.locator('#lista-por-visitar .visita-card');
    await expect(tarjetas).toHaveCount(2);
    await expect(tarjetas.nth(0)).toContainText('SIT-E2E');
    await expect(tarjetas.nth(1)).toContainText('ETC ETC-E2E');
    await expect(tarjetas.nth(1).locator('.visita-distancia')).toContainText('km');
    await expect(tarjetas.nth(0)).toContainText('Nunca verificado');
    await expect(tarjetas.nth(1)).toContainText('Reclamo REC-E2E · Alta');
    await expect(pagina.locator('#por-visitar-sub')).toHaveText('2 equipos · del más cercano al más lejano');
    await expect(tarjetas.nth(1).locator('a', { hasText: 'Ir' })).toHaveAttribute('href', /google\.com\/maps\/dir/);
    await pagina.waitForTimeout(400);   // que termine de abrirse el panel
    await pagina.screenshot({ path: test.info().outputPath('por-visitar.png') });

    // «Verificar» abre el formulario de ese equipo
    await tarjetas.nth(1).getByRole('button', { name: 'Verificar' }).click();
    await expect(pagina.locator('#sheet-verificacion')).toHaveClass(/active/);
    await expect(pagina.locator('#verif-nro-equipo')).toHaveText('ETC-E2E');
    expect(errores).toEqual([]);
    await contexto.close();
});

test('lejos: el regulador de su agencia, y el ETC solo por su reclamo', async ({ browser }) => {
    const { contexto, pagina, errores } = await abrirPorVisitar(browser, A_100_KM);
    const tarjetas = pagina.locator('#lista-por-visitar .visita-card');
    await expect(tarjetas).toHaveCount(2);
    await expect(tarjetas.filter({ hasText: 'SIT-E2E' })).toContainText('Nunca verificado');
    // Un ETC lejano no entra por la inspección, pero un reclamo asignado es trabajo suyo esté donde esté
    const etc = tarjetas.filter({ hasText: 'ETC ETC-E2E' });
    await expect(etc).toContainText('Reclamo REC-E2E');
    await expect(etc).not.toContainText('Nunca verificado');
    expect(errores).toEqual([]);
    await contexto.close();
});

test('sin GPS: avisa y ordena por urgencia (el reclamo primero)', async ({ browser }) => {
    const { contexto, pagina, errores } = await abrirPorVisitar(browser, null);
    await expect(pagina.locator('#lista-por-visitar')).toContainText('activá el GPS');
    const tarjetas = pagina.locator('#lista-por-visitar .visita-card');
    await expect(tarjetas).toHaveCount(2);
    await expect(tarjetas.first()).toContainText('Reclamo REC-E2E');
    await expect(pagina.locator('#por-visitar-sub')).toContainText('sin GPS');
    expect(errores).toEqual([]);
    await contexto.close();
});
