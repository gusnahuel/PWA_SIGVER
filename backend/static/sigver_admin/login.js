// SIGVER - Login del admin: botón para mostrar u ocultar la contraseña
(function () {
    const boton = document.getElementById('sg-ver-clave');
    const campo = document.getElementById('id_password');
    if (!boton || !campo) return;
    boton.addEventListener('click', function () {
        const mostrar = campo.type === 'password';
        campo.type = mostrar ? 'text' : 'password';
        boton.setAttribute('aria-pressed', String(mostrar));
        boton.setAttribute('aria-label', mostrar ? 'Ocultar contraseña' : 'Mostrar contraseña');
        boton.title = boton.getAttribute('aria-label');
        boton.querySelector('i').className = mostrar ? 'fas fa-eye-slash' : 'fas fa-eye';
        campo.focus();
    });
})();
