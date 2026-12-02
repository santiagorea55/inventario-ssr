// Mejoras progresivas: la aplicación funciona sin JavaScript (SSR); esto solo añade comodidad.
(function () {
  // Menú móvil
  var btn = document.querySelector('.menu-btn');
  var menu = document.getElementById('menu');
  if (btn && menu) {
    btn.addEventListener('click', function () {
      var abierto = menu.classList.toggle('abierto');
      btn.setAttribute('aria-expanded', abierto ? 'true' : 'false');
    });
  }

  // Confirmación antes de eliminar
  document.querySelectorAll('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (!window.confirm(f.getAttribute('data-confirm'))) e.preventDefault();
    });
  });

  // Ayuda de existencia en el formulario de movimientos
  var sel = document.getElementById('producto_id');
  var ayuda = document.getElementById('ayuda-stock');
  var cant = document.getElementById('cantidad');
  function actualizar() {
    if (!sel || !ayuda) return;
    var op = sel.options[sel.selectedIndex];
    var ex = op ? op.getAttribute('data-existencia') : null;
    var tipo = document.querySelector('input[name=tipo]:checked');
    if (ex === null) { ayuda.textContent = ''; return; }
    var msg = 'Existencia actual: ' + ex + ' unidades.';
    if (tipo && tipo.value === 'salida' && cant && cant.value && parseInt(cant.value, 10) > parseInt(ex, 10)) {
      msg += ' La salida supera la existencia disponible.';
    }
    ayuda.textContent = msg;
  }
  if (sel) {
    sel.addEventListener('change', actualizar);
    document.querySelectorAll('input[name=tipo]').forEach(function (r) { r.addEventListener('change', actualizar); });
    if (cant) cant.addEventListener('input', actualizar);
    actualizar();
  }
})();
