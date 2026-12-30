// SIGVER - Pruebas en el navegador. Se corren con ./correr.sh, que levanta la app.
const { defineConfig, devices } = require('@playwright/test');

module.exports = defineConfig({
    testDir: './pruebas',
    // Una sola base para todo el recorrido: las pruebas van en orden, de a una
    workers: 1,
    fullyParallel: false,
    forbidOnly: Boolean(process.env.CI),
    timeout: 30_000,
    expect: { timeout: 10_000 },
    reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
    use: {
        baseURL: 'http://127.0.0.1:8080',
        ...devices['Pixel 7'],
        locale: 'es-PY',
        timezoneId: 'America/Asuncion',
        trace: 'off',
        screenshot: 'only-on-failure',
    },
});
