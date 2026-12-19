"use strict";

// The owner enters only browser configuration. No ADC session or refresh token is used.
(() => {
  const element = (id) => document.getElementById(id);
  const form = element("account");
  const start = element("start");
  const say = (message) => {
    element("status").textContent = message;
  };
  const scope = "https://www.googleapis.com/auth/drive.file";
  const value = (id) => element(id).value.trim();
  let generation = 0;

  function load(source) {
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = source;
      script.onload = resolve;
      script.onerror = reject;
      document.head.append(script);
    });
  }

  Promise.all([
    load("https://accounts.google.com/gsi/client"),
    load("https://apis.google.com/js/api.js"),
  ])
    .then(() => {
      gapi.load("picker", {
        callback: () => {
          start.disabled = false;
          say("Ready to verify the work account.");
        },
        onerror: () => say("Picker is unavailable. Reload to try again."),
        timeout: 15000,
        ontimeout: () =>
          say("Picker timed out. Check connectivity and reload."),
      });
    })
    .catch(() =>
      say("Google libraries could not load. Check connectivity and reload."),
    );

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (start.disabled) return;
    const project = value("project");
    const client = value("client");
    const key = value("key");
    const email = value("email").toLowerCase();
    const domain = value("domain").toLowerCase();
    const match = /^(\d+)-[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com$/.exec(
      client,
    );
    if (
      !match ||
      match[1] !== project ||
      !/^AIza[\w-]{30,60}$/.test(key) ||
      !/^[a-z0-9.-]+\.[a-z]{2,}$/.test(domain)
    ) {
      say(
        "Check the web client ID, project number, restricted browser key and domain.",
      );
      return;
    }
    start.disabled = true;
    const attempt = ++generation;
    let picker;
    const reset = (message, id) => {
      if (attempt !== generation) return;
      generation++;
      if (picker) {
        picker.setVisible(false);
        picker.dispose?.();
        picker = undefined;
      }
      start.disabled = false;
      if (id) {
        form.reset();
        form.hidden = true;
        element("file").value = id;
        element("result").hidden = false;
      }
      say(message);
    };
    const fail = () =>
      reset(
        "Google did not complete selection. Check the account, project settings and Picker API.",
      );
    const respond = (data) => {
      if (data.action === google.picker.Action.CANCEL) {
        reset("Selection canceled.");
      } else if (data.action === google.picker.Action.PICKED) {
        const id = data.docs?.length === 1 && data.docs[0]?.id;
        if (typeof id !== "string" || !/^[A-Za-z0-9_-]{1,512}$/.test(id))
          return fail();
        reset("Selected one file. Confirm access in ADC.", id);
      }
    };
    const verify = async (token) => {
      try {
        if (attempt !== generation) return;
        const grants = new Set((token.scope || "").split(" "));
        if (
          token.error ||
          !token.access_token ||
          !grants.has(scope) ||
          [...grants].some(
            (name) =>
              ![
                scope,
                "openid",
                "email",
                "https://www.googleapis.com/auth/userinfo.email",
              ].includes(name),
          )
        ) {
          return fail();
        }
        const response = await fetch(
          "https://openidconnect.googleapis.com/v1/userinfo",
          {
            headers: { Authorization: "Bearer " + token.access_token },
            credentials: "omit",
            cache: "no-store",
            redirect: "error",
            signal: AbortSignal.timeout(15000),
          },
        );
        if (!response.ok) return fail();
        const user = await response.json();
        if (
          user.email_verified !== true ||
          user.email?.toLowerCase() !== email ||
          user.hd?.toLowerCase() !== domain
        ) {
          return reset(
            "This account does not match the work email and domain. Nothing was selected.",
          );
        }
        if (attempt !== generation) return;
        const view = new google.picker.DocsView(google.picker.ViewId.DOCS)
          .setIncludeFolders(true)
          .setSelectFolderEnabled(false);
        picker = new google.picker.PickerBuilder()
          .setAppId(project)
          .setDeveloperKey(key)
          .setOAuthToken(token.access_token)
          .setOrigin(location.origin)
          .addView(view)
          .setMaxItems(1)
          .setCallback(respond)
          .build();
        picker.setVisible(true);
      } catch {
        fail();
      }
    };
    try {
      say("Complete sign-in and select one file in Google.");
      google.accounts.oauth2
        .initTokenClient({
          client_id: client,
          scope: "openid email " + scope,
          include_granted_scopes: false,
          login_hint: email,
          hd: domain,
          callback: verify,
          error_callback: fail,
        })
        .requestAccessToken({ prompt: "select_account" });
    } catch {
      fail();
    }
  });
  element("clear").addEventListener("click", () => location.reload());
  window.addEventListener("pagehide", () => {
    generation++;
    form.reset();
    element("file").value = "";
  });
})();
