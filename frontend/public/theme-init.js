// Runs synchronously before the app bundle to avoid a flash of the wrong theme or direction.
(function () {
  var root = document.documentElement;
  var locale = 'ar';
  var theme = 'system';
  try {
    locale = localStorage.getItem('mizan.locale') === 'en' ? 'en' : 'ar';
    var saved = localStorage.getItem('mizan.theme');
    if (saved === 'light' || saved === 'dark') theme = saved;
  } catch (e) {
    /* storage unavailable: keep defaults */
  }
  root.lang = locale;
  root.dir = locale === 'ar' ? 'rtl' : 'ltr';
  var dark = theme === 'dark' || (theme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  root.classList.toggle('dark', dark);
  root.style.colorScheme = dark ? 'dark' : 'light';
})();
