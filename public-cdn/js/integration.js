/*!
 * PROXIA — integração de formulários de landing page.
 * Publicado em https://static.proxia.local/js/integration.js
 * (fonte versionada em proxia-plataforma/public-cdn/js/integration.js — ver
 * docs/integrations/landing-page-forms.md).
 *
 * Uso no site do cliente:
 *   <script async src="https://static.proxia.local/js/integration.js"></script>
 *   <form class="proxia" method="POST">   (ou a classe num contêiner do form)
 *     <input type="hidden" name="proxia_token" value="<token da landing page>">
 *     ...
 *   </form>
 *
 * Envia os campos do formulário para o CRM quando ele é submetido, no mesmo
 * formato do script antigo (JSON de [{name, value}], como o
 * jQuery.serializeArray), e NÃO interfere no envio original do formulário.
 * Não depende de jQuery.
 */
(function () {
  "use strict";

  var ENDPOINT = "https://app.proxia.local/api/internal/form_integrations/";
  var FORM_CLASS = "proxia";
  var DEDUPE_MS = 3000;
  var lastSent = { body: null, at: 0 };

  if (window.__proxiaIntegrationLoaded) {
    return; // script incluído mais de uma vez na página
  }
  window.__proxiaIntegrationLoaded = true;

  // Mesmos campos que o jQuery.serializeArray usava: só controles "bem
  // sucedidos" com name (FormData já ignora desabilitados, checkbox/radio
  // desmarcados e botões); arquivos ficam de fora.
  function serialize(form) {
    var fields = [];
    var data = new FormData(form);
    data.forEach(function (value, name) {
      if (typeof value === "string") {
        fields.push({ name: name, value: value.replace(/\r?\n/g, "\r\n") });
      }
    });
    return fields;
  }

  // fetch com keepalive (e, na falta dele, sendBeacon): o navegador conclui o
  // envio mesmo que a página navegue logo em seguida (o script antigo usava
  // $.post e era cancelado pelo submit imediato do formulário, perdendo
  // leads). fetch vem primeiro porque bloqueadores de anúncio/rastreamento
  // costumam barrar requisições do tipo beacon ("ping").
  function sendBeacon(body) {
    try {
      return !!(navigator.sendBeacon && navigator.sendBeacon(ENDPOINT, new Blob([body], { type: "text/plain;charset=UTF-8" })));
    } catch (e) {
      return false;
    }
  }

  function sendXhr(body) {
    try {
      var xhr = new XMLHttpRequest();
      xhr.open("POST", ENDPOINT, true);
      xhr.setRequestHeader("Content-Type", "text/plain;charset=UTF-8");
      xhr.send(body);
    } catch (e) { /* nada a fazer */ }
  }

  function send(body) {
    if (window.fetch) {
      try {
        fetch(ENDPOINT, { method: "POST", body: body, mode: "no-cors", keepalive: true, credentials: "omit", headers: { "Content-Type": "text/plain;charset=UTF-8" } })
          .catch(function () {
            if (!sendBeacon(body)) { sendXhr(body); }
          });
        return;
      } catch (e) { /* cai para o beacon */ }
    }
    if (!sendBeacon(body)) {
      sendXhr(body);
    }
  }

  function hasClass(el, cls) {
    return (" " + (el.getAttribute("class") || "") + " ").replace(/\s+/g, " ").indexOf(" " + cls + " ") !== -1;
  }

  // A classe pode estar no <form> ou num contêiner dele: o Elementor (e
  // outros construtores) aplica as "Classes CSS" do widget na <div> que
  // envolve o formulário, não na <form>.
  function isIntegrated(form) {
    for (var el = form; el && el.nodeType === 1; el = el.parentNode) {
      if (hasClass(el, FORM_CLASS)) {
        return true;
      }
    }
    return false;
  }

  // Captura (não cancela) o submit de qualquer form.proxia, inclusive
  // os adicionados depois do carregamento da página. O formulário segue o
  // fluxo normal do site (envio nativo ou JS do próprio site).
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || form.tagName !== "FORM" || !isIntegrated(form)) {
      return;
    }
    var body = JSON.stringify(serialize(form));
    var now = Date.now();
    if (body === lastSent.body && now - lastSent.at < DEDUPE_MS) {
      return; // duplo clique / submit repetido
    }
    lastSent = { body: body, at: now };
    send(body);
  }, true);
})();
