/* healthsync passkeys: sign in with a passkey, or add one. No dependencies and no inline handlers.
 *
 * window.hsPasskeys = { supported(), signIn(opts), register(opts) }
 * opts = { optionsUrl, verifyUrl, headers, extra, body }
 *
 * It POSTs body (or {}) as JSON to optionsUrl, hands the options to navigator.credentials.get or
 * create, then POSTs { ...body, ...extra, ticket, credential } to verifyUrl. The answer is { "redirect": url }, which it follows,
 * or { "error": message }, which it shows in the element with id pk-error. A redirect to an app's
 * scheme also gets a "Return to the app" link, in case the browser does not open the app itself.
 *
 * Buttons with a data-passkey attribute stay hidden unless WebAuthn is available, so the password
 * form is what is left. data-passkey="signin" and data-passkey="register" buttons are wired here,
 * reading data-options-url, data-verify-url, data-csrf (sent as X-CSRF-Token) and data-next. A
 * register button's data-name-input names the id of a text field whose value is sent as name.
 * data-offer (the /mcp-login offer page's token) is sent as offer in both JSON bodies, never in a
 * header or URL, because access logs keep those.
 * The element with id pk-support gets "yes" or "no".
 */
(function () {
  "use strict";

  var SIGNIN_FAILED = "That passkey did not work. Try again, or sign in another way.";
  var ADD_FAILED = "That passkey could not be added. Try again.";
  var CANCELLED = "The passkey request was cancelled or timed out. Try again.";

  function toBuffer(value) {
    var s = String(value).replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    var bin = atob(s);
    var out = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out.buffer;
  }

  function toBase64url(buffer) {
    var bytes = new Uint8Array(buffer);
    var s = "";
    for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function supported() {
    return !!(
      window.PublicKeyCredential &&
      window.isSecureContext !== false &&
      navigator.credentials &&
      typeof navigator.credentials.get === "function" &&
      typeof navigator.credentials.create === "function"
    );
  }

  function withIds(list) {
    return (list || []).map(function (c) {
      var copy = Object.assign({}, c);
      copy.id = toBuffer(c.id);
      return copy;
    });
  }

  function creationOptions(json) {
    var PKC = window.PublicKeyCredential;
    if (typeof PKC.parseCreationOptionsFromJSON === "function") return PKC.parseCreationOptionsFromJSON(json);
    var o = Object.assign({}, json);
    o.challenge = toBuffer(json.challenge);
    o.user = Object.assign({}, json.user, { id: toBuffer(json.user.id) });
    o.excludeCredentials = withIds(json.excludeCredentials);
    return o;
  }

  function requestOptions(json) {
    var PKC = window.PublicKeyCredential;
    if (typeof PKC.parseRequestOptionsFromJSON === "function") return PKC.parseRequestOptionsFromJSON(json);
    var o = Object.assign({}, json);
    o.challenge = toBuffer(json.challenge);
    o.allowCredentials = withIds(json.allowCredentials);
    return o;
  }

  function credentialJSON(cred) {
    if (typeof cred.toJSON === "function") {
      try {
        return cred.toJSON();
      } catch (e) {
        /* some browsers throw for extensions they cannot encode; build it by hand */
      }
    }
    var r = cred.response;
    var out = {
      id: cred.id,
      rawId: toBase64url(cred.rawId),
      type: cred.type,
      authenticatorAttachment: cred.authenticatorAttachment || null,
      clientExtensionResults: typeof cred.getClientExtensionResults === "function" ? cred.getClientExtensionResults() : {},
      response: { clientDataJSON: toBase64url(r.clientDataJSON) },
    };
    if (r.attestationObject) {
      out.response.attestationObject = toBase64url(r.attestationObject);
      if (typeof r.getTransports === "function") out.response.transports = r.getTransports();
    } else {
      out.response.authenticatorData = toBase64url(r.authenticatorData);
      out.response.signature = toBase64url(r.signature);
      out.response.userHandle = r.userHandle ? toBase64url(r.userHandle) : null;
    }
    return out;
  }

  function post(url, body, headers) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: Object.assign({ "Content-Type": "application/json", Accept: "application/json" }, headers || {}),
      body: JSON.stringify(body),
    }).then(function (res) {
      return res
        .json()
        .catch(function () {
          return {};
        })
        .then(function (data) {
          return { ok: res.ok, data: data || {} };
        });
    });
  }

  function serverError(message) {
    var err = new Error(message);
    err.fromServer = true;
    return err;
  }

  function showError(message) {
    var el = document.getElementById("pk-error");
    if (!el) return;
    el.textContent = message || "";
    el.hidden = !message;
  }

  function run(kind, opts) {
    var failed = kind === "register" ? ADD_FAILED : SIGNIN_FAILED;
    showError("");
    return post(opts.optionsUrl, Object.assign({}, opts.body || {}), opts.headers)
      .then(function (res) {
        if (!res.ok || !res.data.challenge) throw serverError(res.data.error || failed);
        var ticket = res.data.ticket;
        var json = Object.assign({}, res.data);
        delete json.ticket;
        var pending =
          kind === "register"
            ? navigator.credentials.create({ publicKey: creationOptions(json) })
            : navigator.credentials.get({ publicKey: requestOptions(json) });
        return pending.then(function (cred) {
          if (!cred) throw serverError(failed);
          var body = Object.assign({}, opts.body || {}, opts.extra || {}, {
            ticket: ticket,
            credential: credentialJSON(cred),
          });
          return post(opts.verifyUrl, body, opts.headers);
        });
      })
      .then(function (res) {
        if (res.ok && res.data.redirect) {
          window.location.assign(res.data.redirect);
          showReturnLink(res.data.redirect);
          return;
        }
        throw serverError(res.data.error || failed);
      })
      .catch(function (err) {
        if (err && err.fromServer) showError(err.message);
        else if (err && (err.name === "NotAllowedError" || err.name === "AbortError")) showError(CANCELLED);
        else showError(failed);
      });
  }

  // Chrome on Android may refuse to open an app's scheme (healthsync://) from a script with no
  // recent tap, which would leave the page stuck. So for a redirect that is not http(s), a link
  // to it is shown as well, for the person to tap. Nothing that runs code gets a link.
  function showReturnLink(target) {
    var protocol;
    try {
      protocol = new URL(target, window.location.href).protocol;
    } catch (e) {
      return;
    }
    if (/^https?:$/.test(protocol) || /^(javascript|data|vbscript):$/.test(protocol)) return;
    var a = document.getElementById("pk-return");
    if (!a) {
      a = document.createElement("a");
      a.id = "pk-return";
      a.textContent = "Return to the app";
      var p = document.createElement("p");
      p.appendChild(a);
      var near = document.getElementById("pk-error");
      if (near && near.parentNode) near.parentNode.insertBefore(p, near);
      else document.body.appendChild(p);
    }
    a.href = target;
  }

  function signIn(opts) {
    return run("signin", opts);
  }

  function register(opts) {
    return run("register", opts);
  }

  function wire() {
    var ok = supported();
    var flag = document.getElementById("pk-support");
    if (flag) flag.textContent = ok ? "yes" : "no";
    if (!ok) return;
    var nodes = document.querySelectorAll("[data-passkey]");
    Array.prototype.forEach.call(nodes, function (el) {
      el.hidden = false;
      var kind = el.getAttribute("data-passkey");
      if (kind !== "signin" && kind !== "register") return;
      el.addEventListener("click", function () {
        if (el.disabled) return;
        el.disabled = true;
        var opts = {
          optionsUrl: el.getAttribute("data-options-url"),
          verifyUrl: el.getAttribute("data-verify-url"),
          headers: { "X-CSRF-Token": el.getAttribute("data-csrf") || "" },
          extra: {},
        };
        var offer = el.getAttribute("data-offer");
        if (offer) opts.body = { offer: offer };
        var next = el.getAttribute("data-next");
        if (next) opts.extra.next = next;
        var nameInput = document.getElementById(el.getAttribute("data-name-input") || "");
        if (nameInput) opts.extra.name = nameInput.value;
        (kind === "register" ? register(opts) : signIn(opts)).then(function () {
          el.disabled = false;
        });
      });
    });
  }

  window.hsPasskeys = { supported: supported, signIn: signIn, register: register };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
