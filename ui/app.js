/* Launcher G.O.T — Frontend WebView2 */

const state = {
  config: {},
  themes: [],
  profilsArma: [],
  mallocs: [],
  mods: [],
  modsById: {},
  selectedModId: null,
  modDetailsCache: {},
  modDiagById: {},
  modDiagLoading: {},
  modRepairLoading: {},
  checkedIds: new Set(),
  presetsPerso: {},
  presetsMissions: [],
  typePreset: "perso",
  statutServeur: null,
  serveursDistants: [],
  serveurSelectionneId: "",
  modsServeur: [],
  nbManquants: 0,
  nbEnCours: 0,
  nbMajServeur: 0,
  joueursServeur: [],
  pingMs: null,
  serveurPret: false,
  wsEtat: "deconnecte",
  busyLaunch: false,
  modeExe: false,
  majDispo: null,
  activation: { statut: "en_verification", empreinte_courte: "", a_jeton: false },
  guideMods: { items: [], index: 0, ouvert: false },
};

let toastTimer = null;

function esc(txt) {
  return String(txt ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(msg, kind = "") {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.className = "toast show" + (kind ? " " + kind : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 4200);
}

function setStatus(msg, level = "ok") {
  const el = document.getElementById("status-text");
  if (!el) return;
  const cls = level === "err" ? "dot-err" : level === "warn" ? "dot-warn" : "";
  el.innerHTML = `<strong class="${cls}">●</strong> ${esc(msg)}`;
}

function api() {
  return window.pywebview && window.pywebview.api ? window.pywebview.api : null;
}

function appliquerThemeLive(cle) {
  const propre = String(cle || "acier").toLowerCase();
  document.body.className = propre === "acier" ? "" : `theme-${propre}`;
}

function switchTab(id, el) {
  document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach((n) => n.classList.remove("active"));
  const pane = document.getElementById("tab-" + id);
  if (pane) pane.classList.add("active");
  if (el) el.classList.add("active");
}

function formaterTaille(octets) {
  const v = Number(octets || 0);
  if (!v || v <= 0) return "—";
  if (v >= 1024 ** 3) return (v / 1024 ** 3).toFixed(2) + " Go";
  if (v >= 1024 ** 2) return (v / 1024 ** 2).toFixed(1) + " Mo";
  if (v >= 1024) return Math.round(v / 1024) + " Ko";
  return v + " o";
}

function badgeMaj(etat) {
  if (etat === "a_jour") return `<span class="badge badge-ok">À jour</span>`;
  if (etat === "maj_dispo") return `<span class="badge badge-maj">MàJ dispo</span>`;
  return `<span class="badge badge-dim">Non vérifié</span>`;
}

/* ==================== CONTRÔLES FENÊTRE SANS BORDURE ==================== */

async function winMinimiser() {
  const bridge = api();
  if (bridge && bridge.fenetre_minimiser) await bridge.fenetre_minimiser();
}

async function winAgrandir() {
  const bridge = api();
  if (bridge && bridge.fenetre_agrandir_ou_restaurer) {
    const estMax = await bridge.fenetre_agrandir_ou_restaurer();
    const btn = document.getElementById("win-btn-max");
    if (btn) btn.title = estMax ? "Restaurer" : "Agrandir";
  }
}

async function winFermer() {
  const bridge = api();
  if (bridge && bridge.fenetre_fermer) await bridge.fenetre_fermer();
}

/* ==================== INITIALISATION ==================== */

async function initApp() {
  const bridge = api();
  if (!bridge) {
    setStatus("Pont Python non disponible.", "err");
    return;
  }
  try {
    const data = await bridge.initialiser();
    document.getElementById("app-version").textContent = data.version || "v3.1.0-web";
    state.config = data.config || {};
    state.themes = data.themes || [];
    state.profilsArma = data.profils_arma || [];
    state.mallocs = data.mallocs || [];
    state.presetsPerso = data.presets_perso || {};
    state.presetsMissions = data.presets_missions || [];
    state.mods = data.mods || [];
    state.modsById = {};
    state.mods.forEach((m) => (state.modsById[m.id] = m));
    state.modeExe = Boolean(data.mode_exe);

    appliquerThemeLive(state.config.theme || "acier");
    remplirFormulaireParams();
    remplirSelectPresets();
    rendreListeMods();
    majBadgeSteam(data.steam_etat || data.steam_ok);
    majResumeMods();
    if (bridge.obtenir_etat_activation) {
      try {
        const act = await bridge.obtenir_etat_activation();
        if (act) state.activation = act;
      } catch (_) {}
    }
    rendreBanniereActivation();
    majBoutonRejoindre();

    if (data.dernier_preset_solo && state.presetsPerso[data.dernier_preset_solo]) {
      const sel = document.getElementById("preset-select");
      if (sel) sel.value = data.dernier_preset_solo;
      chargerPresetSelectionne(true);
    }

    setStatus(`Prêt — ${state.mods.length} mod(s) Workshop détecté(s).`);
  } catch (e) {
    setStatus("Erreur d'initialisation : " + e, "err");
  }
}

function majBadgeSteam(val) {
  const el = document.getElementById("steam-badge");
  if (!el) return;
  const etat = typeof val === "string" ? val : (val ? "actif" : "ferme");
  if (etat === "actif") {
    el.textContent = "Steam : actif";
    el.style.color = "var(--green)";
  } else if (etat === "connexion") {
    el.textContent = "Steam : connexion…";
    el.style.color = "var(--yellow)";
  } else {
    el.textContent = "Steam : fermé";
    el.style.color = "var(--yellow)";
  }
}

/* ==================== ÉVÉNEMENTS PUSH PYTHON -> JS ==================== */

window.__got_on_steam_state = function (etat) {
  majBadgeSteam(etat);
};

window.__got_on_ws_state = function (etat) {
  state.wsEtat = etat;
};

window.__got_on_activation = function (res) {
  if (!res) return;
  state.activation = res;
  rendreBanniereActivation();
  majBoutonRejoindre();
};

let _activationCooldownFin = 0;
let _activationCooldownTimer = null;

function secondesCooldownActivation() {
  const restant = Math.ceil((_activationCooldownFin - Date.now()) / 1000);
  return restant > 0 ? restant : 0;
}

function demarrerCooldownActivation(secondes) {
  const s = Math.max(0, Number(secondes) || 0);
  if (s <= 0) return;
  _activationCooldownFin = Math.max(_activationCooldownFin, Date.now() + s * 1000);
  if (_activationCooldownTimer) {
    clearInterval(_activationCooldownTimer);
  }
  _activationCooldownTimer = setInterval(() => {
    rendreBanniereActivation();
    if (secondesCooldownActivation() <= 0) {
      clearInterval(_activationCooldownTimer);
      _activationCooldownTimer = null;
    }
  }, 1000);
  rendreBanniereActivation();
}

function remplirSelectProfilActivation(sel) {
  if (!sel) return;
  const profils = Array.isArray(state.profilsArma) ? state.profilsArma.filter(Boolean) : [];
  const actif = String((state.config && state.config.nom_profil_arma) || "").trim();
  const precedent = String(sel.value || "").trim();
  const options = profils.length ? [...profils] : [];
  if (actif && !options.includes(actif)) options.unshift(actif);
  if (!options.length) options.push("Joueur");
  sel.innerHTML = options
    .map((p) => `<option value="${esc(p)}">${esc(p)}</option>`)
    .join("");
  if (precedent && options.includes(precedent)) {
    sel.value = precedent;
  } else {
    sel.value = actif && options.includes(actif) ? actif : options[0];
  }
}

function rendreEcranVerrouillageActivation() {
  const overlay = document.getElementById("activation-lock-overlay");
  const card = document.getElementById("activation-lock-card");
  const title = document.getElementById("activation-lock-title");
  const desc = document.getElementById("activation-lock-desc");
  const code = document.getElementById("activation-lock-code");
  const sel = document.getElementById("activation-lock-profil-select");
  const profileRow = document.getElementById("activation-lock-profile-row");
  const btn = document.getElementById("btn-lock-demander-activation");
  if (!overlay || !card || !title || !desc || !code || !btn) return;

  const act = state.activation || {};
  const st = act.statut || "en_verification";
  code.textContent = act.empreinte_courte ? `#${act.empreinte_courte}` : "#----";

  if (st === "approuve" && act.a_jeton) {
    overlay.style.display = "none";
    return;
  }

  overlay.style.display = "flex";
  remplirSelectProfilActivation(sel);

  const cd = secondesCooldownActivation();
  if (st === "en_verification") {
    card.className = "activation-lock-card pending";
    title.textContent = "Vérification de l’accès…";
    desc.textContent = "Connexion au serveur d’activation en cours. Patiente un instant.";
    if (profileRow) profileRow.style.display = "none";
    btn.textContent = "Vérification…";
    btn.disabled = true;
  } else if (st === "banni") {
    card.className = "activation-lock-card banned";
    title.textContent = "Appareil banni";
    desc.textContent = "Cet appareil a été bloqué par un administrateur. Contacte le staff G.O.T si nécessaire.";
    if (profileRow) profileRow.style.display = "none";
    btn.textContent = "Accès bloqué";
    btn.disabled = true;
  } else if (st === "en_attente") {
    card.className = "activation-lock-card pending";
    title.textContent = "Activation en attente";
    desc.textContent = "Ta demande a bien été envoyée. Le launcher se déverrouillera automatiquement dès validation par le staff.";
    if (profileRow) profileRow.style.display = "";
    btn.textContent = cd > 0 ? `Patienter (${cd} s)` : "Renvoyer la demande";
    btn.disabled = cd > 0;
  } else if (st === "revoque" || st === "refuse") {
    card.className = "activation-lock-card denied";
    title.textContent = st === "revoque" ? "Accès révoqué" : "Demande refusée";
    desc.textContent = "Cet appareil n’est plus autorisé à utiliser le launcher. Sélectionne ton profil Arma 3 puis envoie une nouvelle demande.";
    if (profileRow) profileRow.style.display = "";
    btn.textContent = cd > 0 ? `Patienter (${cd} s)` : "Redemander l’activation";
    btn.disabled = cd > 0;
  } else {
    card.className = "activation-lock-card";
    title.textContent = "Activation requise";
    desc.textContent = "Cet appareil doit être validé par un administrateur avant de pouvoir utiliser le launcher. Sélectionne ton profil Arma 3 ci-dessous puis envoie ta demande.";
    if (profileRow) profileRow.style.display = "";
    btn.textContent = cd > 0 ? `Patienter (${cd} s)` : "Demander l’activation";
    btn.disabled = cd > 0;
  }
}

function rendreBanniereActivation() {
  const banner = document.getElementById("activation-banner");
  const title = document.getElementById("activation-title");
  const desc = document.getElementById("activation-desc");
  const code = document.getElementById("activation-code");
  const btn = document.getElementById("btn-demander-activation");
  rendreEcranVerrouillageActivation();
  if (!banner || !title || !desc || !code || !btn) return;

  const act = state.activation || {};
  const st = act.statut || "en_verification";
  code.textContent = act.empreinte_courte ? `#${act.empreinte_courte}` : "#----";

  if (st === "approuve" && act.a_jeton) {
    banner.style.display = "none";
    return;
  }
  banner.style.display = "none";
}

async function validerActivationDepuisLock() {
  const sel = document.getElementById("activation-lock-profil-select");
  const profil = sel ? String(sel.value || "").trim() : "";
  await envoyerDemandeActivation(profil);
}

async function demanderActivation() {
  const a = api();
  if (!a || !a.demander_activation_appareil) return;
  if (state.activation && state.activation.statut === "banni") return;
  if (secondesCooldownActivation() > 0) return;
  ouvrirModalActivationProfil();
}

function ouvrirModalActivationProfil() {
  const modal = document.getElementById("modal-activation-profil");
  const sel = document.getElementById("modal-activation-profil-select");
  if (!modal || !sel) return;
  remplirSelectProfilActivation(sel);
  modal.classList.add("show");
}

function fermerModalActivationProfil() {
  const modal = document.getElementById("modal-activation-profil");
  if (modal) modal.classList.remove("show");
}

async function validerActivationAvecProfil() {
  const sel = document.getElementById("modal-activation-profil-select");
  const profil = sel ? String(sel.value || "").trim() : "";
  fermerModalActivationProfil();
  await envoyerDemandeActivation(profil);
}

async function envoyerDemandeActivation(profil) {
  const a = api();
  if (!a || !a.demander_activation_appareil) return;
  if (state.activation && state.activation.statut === "banni") return;
  if (secondesCooldownActivation() > 0) return;
  const btn = document.getElementById("btn-lock-demander-activation");
  if (btn) btn.disabled = true;
  try {
    const res = await a.demander_activation_appareil(profil);
    if (res) {
      if (profil) {
        if (!state.config) state.config = {};
        state.config.nom_profil_arma = profil;
        const cfgSel = document.getElementById("cfg-profil");
        if (cfgSel) cfgSel.value = profil;
      }
      state.activation = res;
      if (res.retry_after && res.retry_after > 0) {
        demarrerCooldownActivation(res.retry_after);
      } else if (res.ok && res.statut === "en_attente") {
        demarrerCooldownActivation(60);
      }
      rendreBanniereActivation();
      majBoutonRejoindre();
      showToast(res.message || "Demande d’activation envoyée.", res.ok ? "ok" : "err");
    }
  } catch (e) {
    showToast("Erreur lors de la demande d’activation.", "err");
    rendreBanniereActivation();
  }
}

window.__got_on_update_available = function (info) {
  if (!info || !info.version) return;
  state.majDispo = info;
  const banner = document.getElementById("update-banner");
  const txt = document.getElementById("update-banner-text");
  const cta = document.getElementById("update-banner-cta");
  if (!banner || !txt || !cta) return;
  txt.textContent = info.mode_exe
    ? `MISE À JOUR DISPONIBLE (${info.version}) — Cliquer ici pour télécharger, installer et redémarrer automatiquement.`
    : `MISE À JOUR DISPONIBLE (${info.version}) — Auto-installation active dans la version compilée (.exe).`;
  cta.textContent = info.mode_exe ? "Mettre à jour maintenant" : "Mode script";
  banner.style.display = "flex";
};

window.__got_on_update_status = function (info) {
  if (!info) return;
  const txt = document.getElementById("update-banner-text");
  const cta = document.getElementById("update-banner-cta");
  const banner = document.getElementById("update-banner");
  if (banner && info.message) {
    banner.style.display = "flex";
    if (txt) txt.textContent = info.message;
    if (cta) {
      cta.textContent = info.etape === "telechargement" ? `${info.pct || 0} %` : (info.ok ? "Redémarrage…" : "Réessayer");
    }
  }
  setStatus(info.message || "Mise à jour…", info.ok ? "ok" : "err");
  if (!info.ok && info.message) showToast(info.message, "err");
};

window.__got_on_serveur = function (payload) {
  if (!payload) return;
  state.statutServeur = payload.statut || null;
  state.serveursDistants = Array.isArray(payload.serveurs) ? payload.serveurs : [];
  state.serveurSelectionneId = payload.serveur_selectionne_id || "";
  state.modsServeur = payload.mods || [];
  state.nbManquants = Number(payload.nb_manquants || 0);
  state.nbEnCours = Number(payload.nb_en_cours || 0);
  state.nbMajServeur = Number(payload.nb_maj || 0);
  state.joueursServeur = payload.joueurs || [];
  state.pingMs = typeof payload.ping_ms === "number" ? payload.ping_ms : null;
  state.serveurPret = Boolean(payload.pret);
  synchroniserGuideModsManquants();

  rendreSelecteurServeurs();

  const st = state.statutServeur || {};
  const enLigne = Boolean(st.en_ligne);
  const nom = enLigne
    ? (st.profil_nom || st.nom_serveur || (st.serveur_id === "local" ? "Serveur local" : (st.serveur_id || "Serveur")))
    : "Aucun serveur en ligne";
  const mission = st.mission || "Mission en attente";
  const maxP = st.max_joueurs || 40;
  const nbJ = state.joueursServeur.length;
  const pingTxt = state.pingMs ? `${state.pingMs} ms` : "— ms";
  const nbEnLigne = state.serveursDistants.filter((s) => s && s.en_ligne).length;

  document.getElementById("play-srv-name").textContent = enLigne ? nom : "Serveur G.O.T";
  document.getElementById("srv-nom").textContent = nom;
  document.getElementById("srv-meta").textContent =
    enLigne
      ? `${mission} · ${nbJ}/${maxP} joueurs · ${pingTxt}`
      : (payload.erreur || "Aucun serveur G.O.T n’est actuellement en ligne.");

  const hero = document.getElementById("hero-server");
  const badge = document.getElementById("srv-badge");
  const navTag = document.getElementById("nav-srv-tag");
  const diam = document.getElementById("ws-diamond");
  hero.className = "hero-server " + (enLigne ? "online" : "offline");
  badge.className = "badge " + (enLigne ? "badge-ok" : (st.etat === "demarrage" ? "badge-maj" : "badge-err"));
  badge.textContent = enLigne ? "EN LIGNE" : (st.etat === "demarrage" ? "DÉMARRAGE" : "HORS LIGNE");
  navTag.textContent = nbEnLigne > 1 ? `${nbEnLigne} EN LIGNE` : (nbEnLigne === 1 ? "EN LIGNE" : "HORS LIGNE");
  navTag.className = "nav-tag " + (nbEnLigne > 0 ? "online" : "offline");
  if (diam) diam.className = "titlebar-diamond " + (nbEnLigne > 0 ? "online" : "offline");

  const milsimEnLigne = state.serveursDistants.some((s) => s && s.en_ligne && s.serveur_id === "vps_milsim");
  rendreModsServeur();
  rendreJoueursServeur(st);
  rendreBanniereMission(milsimEnLigne ? null : (payload.prochaine_mission || null));
  majBoutonRejoindre();
  if (typeof payload.steam_etat === "string") majBadgeSteam(payload.steam_etat);
  else if (typeof payload.steam_ok === "boolean") majBadgeSteam(payload.steam_ok);
};

let _modsManquantsMission = [];

function rendreBanniereMission(mission) {
  const box = document.getElementById("mission-banner");
  if (!box) return;
  if (!mission || !mission.nom_fichier) {
    box.style.display = "none";
    _modsManquantsMission = [];
    return;
  }
  const titre = document.getElementById("mission-banner-title");
  const desc = document.getElementById("mission-banner-desc");
  const badge = document.getElementById("mission-banner-badge");
  const btn = document.getElementById("btn-installer-mission-mods");
  const manquants = Array.isArray(mission.mods_manquants) ? mission.mods_manquants : [];
  _modsManquantsMission = manquants;

  titre.textContent = `Prochaine mission : ${mission.titre || mission.template || mission.nom_fichier}`;
  const nbReq = Array.isArray(mission.mods_requis) ? mission.mods_requis.length : 0;
  if (manquants.length > 0) {
    desc.textContent = `${manquants.length} mod(s) manquant(s) sur votre PC pour cette mission.`;
    badge.className = "badge badge-maj";
    badge.textContent = `${manquants.length} manquant(s)`;
    btn.style.display = "inline-flex";
  } else if (nbReq > 0) {
    desc.textContent = `Tous les mods requis (${nbReq}) sont installés sur votre PC.`;
    badge.className = "badge badge-ok";
    badge.textContent = "PRÊT";
    btn.style.display = "none";
  } else {
    desc.textContent = `${mission.nb_addons || 0} addon(s) déclarés dans la mission.`;
    badge.className = "badge badge-dim";
    badge.textContent = "ANNONCÉE";
    btn.style.display = "none";
  }
  box.style.display = "flex";
}

async function installerModsMission() {
  const bridge = api();
  if (!bridge || !_modsManquantsMission.length) return;
  if (!bridge.installer_mods_manquants_mission) return;
  setStatus("Vérification des mods requis pour la prochaine mission…", "warn");
  const res = await bridge.installer_mods_manquants_mission(_modsManquantsMission);
  if (res && res.deja_prets) {
    fermerModalModsManquants();
    showToast(res.message || "Tous les mods requis sont prêts.", "ok");
    setStatus(res.message || "Tous les mods requis sont prêts.");
  } else if (res && Array.isArray(res.items) && res.items.length > 0) {
    ouvrirModalModsManquants(res.items);
    setStatus(res.message || `${res.items.length} mod(s) à récupérer.`, "warn");
  } else if (res === true) {
    showToast(`Ouverture de ${_modsManquantsMission.length} fiche(s) Workshop…`, "ok");
  } else if (res && res.message) {
    showToast(res.message, "ok");
    setStatus(res.message, "warn");
  }
}

function rendreSelecteurServeurs() {
  const barre = document.getElementById("srv-selector-bar");
  if (!barre) return;
  const liste = (state.serveursDistants || []).filter((s) => s && s.en_ligne);
  if (liste.length <= 1) {
    barre.style.display = "none";
    barre.innerHTML = "";
    return;
  }
  barre.style.display = "flex";
  barre.innerHTML = liste
    .map((s) => {
      const sid = s.serveur_id || "";
      const actif = sid === state.serveurSelectionneId;
      const nom = s.profil_nom || sid;
      const detail = `${s.nb_mods} mods`;
      return `<button type="button" class="srv-pill ${actif ? "active" : ""} online" onclick="selectionnerServeur('${esc(sid)}')">
        <span class="srv-dot"></span>
        <span class="srv-pill-name">${esc(nom)}</span>
        <span class="srv-pill-meta">${esc(detail)}</span>
      </button>`;
    })
    .join("");
}

function selectionnerServeur(serveurId) {
  const bridge = api();
  if (!bridge || !bridge.selectionner_serveur) return;
  state.serveurSelectionneId = String(serveurId || "");
  rendreSelecteurServeurs();
  bridge.selectionner_serveur(state.serveurSelectionneId);
}

window.__got_on_jonctions = function () {
  // Synchronisation silencieuse côté joueur (pas d'affichage technique inutile)
};

window.__got_on_mods_local_updated = function (mods, nouveauxNoms) {
  if (Array.isArray(mods)) {
    state.mods = mods;
    state.modsById = {};
    for (const m of mods) {
      if (m && m.id) state.modsById[m.id] = m;
    }
    rendreListeMods();
    majResumeMods();
  }
  if (Array.isArray(nouveauxNoms) && nouveauxNoms.length > 0) {
    const resume = nouveauxNoms.slice(0, 3).join(", ") + (nouveauxNoms.length > 3 ? ` (+${nouveauxNoms.length - 3})` : "");
    showToast(`Mod(s) prêt(s) et ajouté(s) : ${resume}`, "ok");
    setStatus(`Mod(s) téléchargé(s) détecté(s) : ${resume}`);
  }
  synchroniserGuideModsManquants();
};

window.__got_on_maj_batch = function (resultats) {
  if (!resultats) return;
  let nbMaj = 0;
  for (const [id, info] of Object.entries(resultats)) {
    if (state.modsById[id]) {
      state.modsById[id].etat_maj = info.statut || "inconnu";
      if (info.statut === "maj_dispo") nbMaj++;
    }
  }
  rendreListeMods();
  const btn = document.getElementById("btn-verif-maj");
  if (btn) btn.disabled = false;
  if (nbMaj > 0) {
    showToast(`${nbMaj} mise(s) à jour Workshop disponible(s).`, "ok");
    setStatus(`Vérification MàJ terminée : ${nbMaj} mise(s) à jour disponible(s).`, "warn");
  } else {
    setStatus("Vérification MàJ terminée : aucun mod public obsolète.");
  }
};

window.__got_on_mimalloc = function (res) {
  const btn = document.getElementById("btn-mimalloc");
  if (btn) btn.disabled = false;
  if (!res) return;
  if (res.mallocs) {
    state.mallocs = res.mallocs;
    remplirSelectMalloc();
  }
  if (res.ok) {
    showToast(res.message || "mimalloc prêt.", "ok");
    setStatus(res.message || "mimalloc installé.");
  } else if (res.message) {
    showToast(res.message, "err");
  }
};

window.__got_on_launch_status = function (msg, level) {
  setStatus(msg, level || "ok");
};

window.__got_on_launch_done = function (res) {
  state.busyLaunch = false;
  majBoutonRejoindre();
  document.getElementById("btn-solo").disabled = false;
  if (!res) return;
  if (res.ok) {
    showToast(res.message || "Arma 3 lancé.", "ok");
    setStatus(res.message || "Arma 3 lancé.");
    if (res.presets_missions) {
      state.presetsMissions = res.presets_missions;
      if (state.typePreset === "missions") remplirSelectPresets();
    }
  } else {
    showToast(res.message || "Échec du lancement.", "err");
    setStatus(res.message || "Échec du lancement.", "err");
  }
};

/* ==================== ONGLET SERVEURS ==================== */

window.__got_on_workshop_infos = function (infos) {
  if (!infos || typeof infos !== "object") return;
  let majSrv = false;
  for (const m of state.modsServeur || []) {
    const info = infos[String(m.id || "")];
    if (!info) continue;
    const nomActuel = String(m.nom || "").trim();
    if ((!nomActuel || nomActuel === `Mod ${m.id}`) && info.nom) {
      m.nom = info.nom;
      majSrv = true;
    }
    if (info.taille_texte) { m.taille_texte = info.taille_texte; majSrv = true; }
    if (info.image_url) { m.image_url = info.image_url; majSrv = true; }
    if (info.description_courte) { m.description_courte = info.description_courte; majSrv = true; }
  }
  if (majSrv) rendreModsServeur();
  if (state.guideMods && state.guideMods.ouvert && state.guideMods.items.length) {
    let majGuide = false;
    for (const it of state.guideMods.items) {
      const info = infos[String(it.id || "")];
      if (!info) continue;
      if ((!it.nom || it.nom === `Mod ${it.id}`) && info.nom) { it.nom = info.nom; majGuide = true; }
      if (info.taille_texte) { it.taille_texte = info.taille_texte; majGuide = true; }
      if (info.image_url) { it.image_url = info.image_url; majGuide = true; }
      if (info.description_courte) { it.description_courte = info.description_courte; majGuide = true; }
    }
    if (majGuide) rendreModalModsManquants();
  }
};

function libelleStatutMod(statut) {
  switch (statut) {
    case "EN_TELECHARGEMENT":
      return { texte: "Téléchargement…", cls: "badge-info" };
    case "ABONNE_EN_ATTENTE":
      return { texte: "Abonné · en attente", cls: "badge-info" };
    case "MAJ_ATTENTE":
      return { texte: "MàJ attente", cls: "badge-maj" };
    case "MANQUANT":
      return { texte: "Non abonné", cls: "badge-err" };
    case "INFO_LOCAL":
      return { texte: "Local DEV", cls: "badge-dim" };
    default:
      return { texte: "OK", cls: "badge-ok" };
  }
}

function rendreModsServeur() {
  const cont = document.getElementById("srv-mods-list");
  const sum = document.getElementById("srv-mods-summary");
  if (!cont) return;
  const priorite = (st) => {
    if (st === "MANQUANT") return 0;
    if (st === "MAJ_ATTENTE") return 1;
    if (st === "ABONNE_EN_ATTENTE") return 2;
    if (st === "EN_TELECHARGEMENT") return 3;
    if (st === "OK") return 4;
    return 5;
  };
  const mods = [...(state.modsServeur || [])].sort((a, b) => {
    const diff = priorite(a.statut) - priorite(b.statut);
    if (diff !== 0) return diff;
    return String(a.nom || a.id || "").localeCompare(String(b.nom || b.id || ""), "fr", { sensitivity: "base" });
  });
  if (!mods.length) {
    sum.textContent = "—";
    cont.innerHTML = `<div class="empty-msg">Aucun mod requis annoncé par le serveur.</div>`;
    return;
  }
  const ok = mods.filter((m) => m.statut === "OK").length;
  const manquants = mods.filter((m) => m.statut === "MANQUANT").length;
  const enCours = mods.filter((m) => m.statut === "EN_TELECHARGEMENT" || m.statut === "ABONNE_EN_ATTENTE").length;
  const maj = mods.filter((m) => m.statut === "MAJ_ATTENTE").length;
  sum.textContent =
    `${ok}/${mods.length} OK` +
    (manquants ? ` · ${manquants} non abonné(s)` : "") +
    (enCours ? ` · ${enCours} en cours` : "") +
    (maj ? ` · ${maj} MàJ` : "");

  cont.innerHTML = mods
    .map((m) => {
      const info = libelleStatutMod(m.statut);
      const badge = `<span class="badge ${info.cls}">${info.texte}</span>`;
      const estBloquant =
        m.statut === "MANQUANT" ||
        m.statut === "MAJ_ATTENTE" ||
        m.statut === "ABONNE_EN_ATTENTE" ||
        m.statut === "EN_TELECHARGEMENT";
      const actionBtn =
        estBloquant && /^\d+$/.test(String(m.id))
          ? `<button class="btn-flat" onclick="ouvrirModSteam('${esc(m.id)}')">Steam</button>`
          : "";
      const meta = [m.id !== "LOCAL" ? m.id : "", m.taille_texte || ""].filter(Boolean).join(" · ");
      return `
        <div class="stat-row">
          <div style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">
            <strong>${esc(m.nom)}</strong>
            <span style="margin-left:6px;font-size:10.5px;">${esc(meta)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
            ${badge}
            ${actionBtn}
          </div>
        </div>
      `;
    })
    .join("");
}

function rendreJoueursServeur(st) {
  const cont = document.getElementById("srv-players-list");
  const cnt = document.getElementById("srv-players-count");
  const joueurs = state.joueursServeur || [];
  const maxP = st && st.max_joueurs ? st.max_joueurs : (st && st.en_ligne ? 40 : 0);
  cnt.textContent = `${joueurs.length} / ${maxP}`;
  if (!joueurs.length) {
    cont.innerHTML = `<div class="empty-msg">Aucun joueur connecté actuellement.</div>`;
    return;
  }
  cont.innerHTML = joueurs
    .map((j) => {
      const nom = typeof j === "string" ? j : j.nom || j.name || "Joueur";
      const duree = typeof j === "object" && j.duree_texte ? j.duree_texte : "";
      return `<div class="stat-row"><strong>${esc(nom)}</strong><span>${esc(duree)}</span></div>`;
    })
    .join("");
}

function majBoutonRejoindre() {
  const btn = document.getElementById("btn-rejoindre");
  if (!btn) return;
  const st = state.statutServeur || {};
  const enLigne = Boolean(st.en_ligne);

  if (state.busyLaunch) {
    btn.disabled = true;
    btn.className = "btn-play";
    btn.textContent = "LANCEMENT…";
    return;
  }
  const actStatut = (state.activation && state.activation.statut) || "en_verification";
  const estActive = actStatut === "approuve" && Boolean(state.activation && state.activation.a_jeton);
  if (!estActive && actStatut !== "en_verification") {
    btn.disabled = true;
    btn.className = "btn-play";
    btn.textContent = actStatut === "en_attente" ? "EN ATTENTE…" : "NON ACTIVÉ";
    return;
  }
  if (!enLigne) {
    btn.disabled = true;
    btn.className = "btn-play";
    btn.textContent = st.etat === "demarrage" ? "DÉMARRAGE…" : "HORS LIGNE";
    return;
  }
  if (state.nbManquants > 0) {
    const total = state.nbManquants + state.nbEnCours;
    btn.disabled = false;
    btn.className = "btn-play warn";
    btn.textContent = `MODS MANQUANTS (${total})`;
    return;
  }
  if (state.nbEnCours > 0) {
    btn.disabled = false;
    btn.className = "btn-play warn";
    btn.textContent = `TÉLÉCHARGEMENT (${state.nbEnCours})`;
    return;
  }
  if (state.nbMajServeur > 0) {
    btn.disabled = false;
    btn.className = "btn-play warn";
    btn.textContent = `MÀJ REQUISE (${state.nbMajServeur})`;
    return;
  }
  btn.disabled = !state.serveurPret;
  btn.className = "btn-play" + (state.serveurPret ? " ready" : "");
  btn.textContent = "REJOINDRE";
}

async function rafraichirServeur() {
  const bridge = api();
  if (!bridge) return;
  setStatus("Actualisation du statut serveur…");
  await bridge.rafraichir_serveur();
}

async function actionPrincipale() {
  const bridge = api();
  if (!bridge || state.busyLaunch) return;
  if (state.nbManquants > 0 || state.nbEnCours > 0 || state.nbMajServeur > 0) {
    setStatus("Vérification des mods locaux…", "warn");
    const res = await bridge.forcer_maj_mods_manquants();
    if (res && res.deja_prets) {
      fermerModalModsManquants();
      showToast(res.message || "Tous les mods sont prêts.", "ok");
      setStatus(res.message || "Tous les mods sont prêts.");
    } else if (res && Array.isArray(res.items) && res.items.length > 0) {
      ouvrirModalModsManquants(res.items);
      setStatus(res.message || `${res.items.length} mod(s) à récupérer.`, "warn");
    } else if (res && res.message) {
      showToast(res.message, "ok");
      setStatus(res.message, "warn");
    }
    return;
  }
  state.busyLaunch = true;
  majBoutonRejoindre();
  document.getElementById("btn-solo").disabled = true;
  await bridge.rejoindre_serveur("");
}

function ouvrirModalModsManquants(items) {
  state.guideMods = {
    items: items.map((it) => ({
      id: String(it.id || ""),
      nom: String(it.nom || `Mod ${it.id || ""}`),
      statut: String(it.statut || "MANQUANT"),
      detail: String(it.detail || ""),
      taille_texte: String(it.taille_texte || ""),
      image_url: String(it.image_url || ""),
      description_courte: String(it.description_courte || ""),
      pret: false,
    })),
    ouvert: true,
  };
  rendreModalModsManquants();
  const modal = document.getElementById("modal-mods-manquants");
  if (modal) modal.classList.add("show");
}

function fermerModalModsManquants() {
  state.guideMods.ouvert = false;
  const modal = document.getElementById("modal-mods-manquants");
  if (modal) modal.classList.remove("show");
}

function synchroniserGuideModsManquants() {
  if (!state.guideMods || !state.guideMods.ouvert || !state.guideMods.items.length) return;
  let nbPrets = 0;
  for (const it of state.guideMods.items) {
    const modSrv = (state.modsServeur || []).find((m) => String(m.id || "") === it.id);
    if (modSrv) {
      it.pret = modSrv.statut === "OK";
      if (!it.pret) it.statut = modSrv.statut;
      if (modSrv.nom && (!it.nom || it.nom === `Mod ${it.id}`)) it.nom = modSrv.nom;
      if (modSrv.taille_texte) it.taille_texte = modSrv.taille_texte;
      if (modSrv.image_url) it.image_url = modSrv.image_url;
      if (modSrv.description_courte) it.description_courte = modSrv.description_courte;
    } else if (state.modsById[it.id]) {
      it.pret = true;
    }
    if (it.pret) nbPrets++;
  }
  if (nbPrets >= state.guideMods.items.length) {
    fermerModalModsManquants();
    showToast("Tous les mods requis sont maintenant téléchargés et prêts.", "ok");
    return;
  }
  rendreModalModsManquants();
}

function rendreModalModsManquants() {
  const { items } = state.guideMods;
  if (!items.length) return;
  const restants = items.filter((it) => !it.pret);
  const nbPrets = items.length - restants.length;

  if (!restants.length) {
    fermerModalModsManquants();
    return;
  }

  const title = document.getElementById("guide-mods-title");
  if (title) {
    title.textContent =
      restants.length === 1
        ? "Mod à récupérer (1 restant)"
        : `Mods à récupérer (${restants.length} restants)`;
  }
  const counter = document.getElementById("guide-mods-counter");
  if (counter) counter.textContent = `${nbPrets} prêt(s) / ${items.length}`;
  const prog = document.getElementById("guide-mods-progress");
  if (prog) prog.style.width = `${Math.round((nbPrets / items.length) * 100)}%`;

  const list = document.getElementById("guide-mods-list");
  if (list) {
    list.innerHTML = restants
      .map((it) => {
        const info = libelleStatutMod(it.statut);
        const thumb = it.image_url
          ? `<img class="guide-row-thumb" src="${esc(it.image_url)}" alt="" loading="lazy" onerror="this.style.display='none'">`
          : `<div class="guide-row-thumb placeholder">WS</div>`;
        const meta = [`ID ${it.id}`, it.taille_texte || ""].filter(Boolean).join(" · ");
        const desc = it.description_courte
          ? `<div class="guide-row-desc">${esc(it.description_courte)}</div>`
          : "";
        const btnTxt =
          it.statut === "EN_TELECHARGEMENT" || it.statut === "ABONNE_EN_ATTENTE"
            ? "Voir sur Steam"
            : it.statut === "MAJ_ATTENTE"
              ? "Mettre à jour"
              : "S’abonner";
        return `<div class="guide-row ${esc(it.statut.toLowerCase())}" onclick="guideOuvrirMod('${esc(it.id)}')">
          ${thumb}
          <div class="guide-row-body">
            <div class="guide-row-top">
              <strong class="guide-row-name">${esc(it.nom)}</strong>
              <span class="badge ${info.cls}">${info.texte}</span>
            </div>
            <div class="guide-row-meta">${esc(meta)}</div>
            ${desc}
          </div>
          <div class="guide-row-action">
            <span class="btn-flat primary">${btnTxt}</span>
          </div>
        </div>`;
      })
      .join("");
  }
}

async function guideOuvrirMod(id) {
  const propre = String(id || "").trim();
  if (!propre) return;
  const it = (state.guideMods.items || []).find((x) => x.id === propre);
  await ouvrirModSteam(propre);
  setStatus(`Fiche Steam ouverte : ${it ? it.nom : propre}`, "warn");
}

/* ==================== ONGLET MODS & PRESETS ==================== */

function majResumeMods() {
  const navTag = document.getElementById("nav-mods-tag");
  if (navTag) navTag.textContent = String(state.mods.length);
  const sum = document.getElementById("mods-summary");
  if (sum) {
    sum.textContent = `${state.checkedIds.size} activé(s) sur ${state.mods.length}`;
  }
}

function changerTypePreset(type) {
  state.typePreset = type;
  document.getElementById("seg-perso").className = "seg-btn" + (type === "perso" ? " active" : "");
  document.getElementById("seg-missions").className = "seg-btn" + (type === "missions" ? " active" : "");
  document.getElementById("btn-preset-save").style.display = type === "perso" ? "" : "none";
  remplirSelectPresets();
}

function remplirSelectPresets() {
  const sel = document.getElementById("preset-select");
  if (!sel) return;
  const opts = [];
  if (state.typePreset === "perso") {
    Object.keys(state.presetsPerso || {})
      .sort((a, b) => a.localeCompare(b, "fr"))
      .forEach((nom) => {
        const nb = (state.presetsPerso[nom] || []).length;
        opts.push(`<option value="${esc(nom)}">${esc(nom)} (${nb})</option>`);
      });
  } else {
    (state.presetsMissions || []).forEach((p) => {
      const nb = (p.mods || []).length;
      opts.push(`<option value="${esc(p.nom)}">${esc(p.nom)} (${nb})</option>`);
    });
  }
  sel.innerHTML = opts.join("");
}

function chargerPresetSelectionne(silencieux = false) {
  const sel = document.getElementById("preset-select");
  if (!sel || !sel.value) return;
  let ids = [];
  if (state.typePreset === "perso") {
    ids = state.presetsPerso[sel.value] || [];
  } else {
    const trouve = (state.presetsMissions || []).find((p) => p.nom === sel.value);
    ids = trouve ? trouve.mods || [] : [];
  }
  state.checkedIds = new Set(ids.filter((id) => state.modsById[id]));
  rendreListeMods();
  majResumeMods();
  if (!silencieux) {
    showToast(`Preset « ${sel.value} » chargé (${state.checkedIds.size} mods).`, "ok");
  }
}

function ajouterPresetSelectionne() {
  const sel = document.getElementById("preset-select");
  if (!sel || !sel.value) {
    showToast("Choisis d’abord un preset à ajouter.", "");
    return;
  }
  let ids = [];
  if (state.typePreset === "perso") {
    ids = state.presetsPerso[sel.value] || [];
  } else {
    const trouve = (state.presetsMissions || []).find((p) => p.nom === sel.value);
    ids = trouve ? trouve.mods || [] : [];
  }
  let ajoutes = 0;
  ids.forEach((id) => {
    if (state.modsById[id] && !state.checkedIds.has(id)) {
      state.checkedIds.add(id);
      ajoutes += 1;
    }
  });
  rendreListeMods();
  majResumeMods();
  showToast(`« ${sel.value} » fusionné (+${ajoutes} mod(s)).`, "ok");
}

function ouvrirModalPreset() {
  const sel = document.getElementById("preset-select");
  const input = document.getElementById("modal-preset-nom");
  input.value = state.typePreset === "perso" && sel.value ? sel.value : "";
  document.getElementById("modal-preset-info").textContent =
    `${state.checkedIds.size} mod(s) sélectionné(s) seront enregistrés.`;
  document.getElementById("modal-preset").classList.add("show");
  setTimeout(() => input.focus(), 40);
}

function fermerModalPreset() {
  document.getElementById("modal-preset").classList.remove("show");
}

async function validerModalPreset() {
  const nom = (document.getElementById("modal-preset-nom").value || "").trim();
  if (!nom) return;
  const bridge = api();
  if (!bridge) return;
  const res = await bridge.sauvegarder_preset_perso(nom, Array.from(state.checkedIds));
  if (res && res.ok) {
    state.presetsPerso = res.presets_perso || {};
    fermerModalPreset();
    remplirSelectPresets();
    document.getElementById("preset-select").value = nom;
    showToast(`Preset « ${nom} » enregistré.`, "ok");
  } else {
    showToast("Impossible d'enregistrer le preset.", "err");
  }
}

async function supprimerPresetSelectionne() {
  const sel = document.getElementById("preset-select");
  if (!sel || !sel.value) return;
  const bridge = api();
  if (!bridge) return;
  const res = await bridge.supprimer_preset(state.typePreset, sel.value);
  if (res && res.ok) {
    if (state.typePreset === "perso") state.presetsPerso = res.presets_perso || {};
    else state.presetsMissions = res.presets_missions || [];
    remplirSelectPresets();
    showToast(`Preset supprimé.`, "ok");
  }
}

function filtrerMods() {
  rendreListeMods();
}

function modsVisibles() {
  const q = (document.getElementById("mod-search").value || "").trim().toLowerCase();
  if (!q) return state.mods;
  return state.mods.filter(
    (m) => m.nom.toLowerCase().includes(q) || m.id.toLowerCase().includes(q)
  );
}

function cocherTousVisibles(etat) {
  modsVisibles().forEach((m) => {
    if (etat) state.checkedIds.add(m.id);
    else state.checkedIds.delete(m.id);
  });
  rendreListeMods();
  majResumeMods();
}

function toggleCheckMod(id, ev) {
  if (ev) ev.stopPropagation();
  if (state.checkedIds.has(id)) state.checkedIds.delete(id);
  else state.checkedIds.add(id);
  rendreListeMods();
  majResumeMods();
}

async function selectionnerMod(id) {
  if (state.selectedModId === id) {
    state.selectedModId = null;
    rendreListeMods();
    return;
  }
  state.selectedModId = id;
  rendreListeMods();

  const bridge = api();
  if (!bridge) return;

  // Phase 1 : affichage immédiat depuis le disque / cache local (zéro latence réseau)
  if (!state.modDetailsCache[id] && bridge.obtenir_details_local_mod) {
    const detLoc = await bridge.obtenir_details_local_mod(id);
    if (detLoc) {
      state.modDetailsCache[id] = detLoc;
      if (state.selectedModId === id) rendreListeMods();
    }
  }

  // Phase 2 : enrichissement Workshop asynchrone si image/infos manquantes
  const cacheActuel = state.modDetailsCache[id];
  if (!cacheActuel || !cacheActuel.cache_complet) {
    const fnWs = bridge.obtenir_details_workshop_mod || bridge.obtenir_details_mod;
    const detWs = await fnWs(id);
    if (detWs) {
      state.modDetailsCache[id] = detWs;
      if (detWs.etat_maj && state.modsById[id]) {
        state.modsById[id].etat_maj = detWs.etat_maj;
      }
      if (state.selectedModId === id) rendreListeMods();
    }
  }
}

function rendreAccordéon(m) {
  const det = state.modDetailsCache[m.id] || {};
  const estCoche = state.checkedIds.has(m.id);
  const thumbHtml = det.image_data
    ? `<img src="${det.image_data}" alt="${esc(m.nom)}"><div class="thumb-label">Aperçu Workshop</div>`
    : `<span>Aperçu Workshop</span><div class="thumb-label">${esc(m.id)}</div>`;

  const deps = det.dependances || [];
  const depsHtml = deps.length
    ? deps
        .map((d) => {
          const installe = Boolean(state.modsById[d.id]);
          const cls = installe ? "badge-ok" : "badge-err";
          const txt = `${installe ? "✓" : "!"} ${d.nom || "Mod " + d.id} (${d.id})`;
          return `<span class="badge ${cls}">${esc(txt)}</span>`;
        })
        .join("")
    : `<span class="badge badge-dim">Aucune dépendance connue</span>`;

  const meta =
    `ID : ${m.id} · Auteur : ${det.auteur || "…"} · ${det.nb_pbo ?? "?"} PBO` +
    (det.maj_le ? ` · MàJ locale : ${det.maj_le}` : "");

  const diagEnCours = Boolean(state.modDiagLoading[m.id]);
  const diag = state.modDiagById[m.id] || null;
  let diagHtml = "";
  if (diagEnCours) {
    diagHtml = `<div class="mod-diag diag-loading">Vérification de l’intégrité et de Steam Workshop en cours…</div>`;
  } else if (diag && diag.ok) {
    const clsGlobal =
      diag.statut_global === "erreur"
        ? "diag-err"
        : diag.statut_global === "avertissement"
          ? "diag-warn"
          : "diag-ok";
    const lignes = (diag.controles || [])
      .map((c) => {
        const icone = c.etat === "err" ? "✕" : c.etat === "warn" ? "!" : "✓";
        const cls = c.etat === "err" ? "diag-err" : c.etat === "warn" ? "diag-warn" : "diag-ok";
        return `<div class="mod-diag-item"><span class="diag-mark ${cls}">${icone}</span><strong>${esc(c.label)}</strong><span>${esc(c.detail)}</span></div>`;
      })
      .join("");
    diagHtml = `
      <div class="mod-diag ${clsGlobal}">
        <div class="mod-diag-head">${esc(diag.resume || "Diagnostic terminé")}</div>
        <div class="mod-diag-list">${lignes}</div>
      </div>
    `;
  }
  const repairEnCours = Boolean(state.modRepairLoading[m.id]);
  const btnRepCls = diag && diag.reparation_recommandee ? "btn-flat btn-accent" : "btn-flat";

  return `
    <div class="accordion">
      <div class="mod-thumb">${thumbHtml}</div>
      <div style="min-width:0;">
        <div class="acc-title">${esc(det.nom || m.nom)}</div>
        <div class="acc-meta">${esc(meta)}</div>
        <div class="acc-desc">${esc(det.description || "Chargement des métadonnées…")}</div>
        <div class="acc-deps">${depsHtml}</div>
        <div class="acc-actions">
          <button class="btn-flat primary" onclick="toggleCheckMod('${esc(m.id)}', event)">${estCoche ? "Décocher" : "Cocher"}</button>
          <button class="btn-flat" onclick="verifierMod('${esc(m.id)}')" ${diagEnCours ? "disabled" : ""} title="Vérifier les PBO, signatures, taille disque, manifeste ACF et l’API Steam Workshop">Vérifier</button>
          <button class="${btnRepCls}" onclick="reparerMod('${esc(m.id)}')" ${repairEnCours ? "disabled" : ""} title="Retélécharger / réparer ce mod directement via Steamworks (sans ouvrir la page du mod)">${repairEnCours ? "Réparation…" : "Réparer"}</button>
          <button class="btn-flat" onclick="ouvrirModSteam('${esc(m.id)}')">Ouvrir dans Steam</button>
          <button class="btn-flat" onclick="copierLienMod('${esc(m.id)}')">Copier le lien</button>
          <button class="btn-flat" onclick="ouvrirDossierMod('${esc(m.id)}')">Ouvrir dossier</button>
        </div>
        ${diagHtml}
      </div>
    </div>
  `;
}

function rendreListeMods() {
  const cont = document.getElementById("mod-list");
  if (!cont) return;
  const visibles = modsVisibles();
  if (!visibles.length) {
    cont.innerHTML = `<div class="empty-msg">Aucun mod ne correspond au filtre.</div>`;
    return;
  }
  const html = [];
  for (const m of visibles) {
    const estCoche = state.checkedIds.has(m.id);
    const estSel = state.selectedModId === m.id;
    const cls = [
      "mod-row",
      estCoche ? "on" : "",
      m.etat_maj === "maj_dispo" ? "maj" : "",
      estSel ? "selected" : "",
    ]
      .filter(Boolean)
      .join(" ");
    html.push(`
      <div class="${cls}" onclick="selectionnerMod('${esc(m.id)}')">
        <div onclick="toggleCheckMod('${esc(m.id)}', event)">
          <span class="chk ${estCoche ? "on" : ""}">${estCoche ? "✓" : ""}</span>
        </div>
        <div class="mod-name"><strong>${esc(m.nom)}</strong></div>
        <div class="mod-id">${esc(m.id)}</div>
        <div class="mod-size">${esc(formaterTaille(m.taille))}</div>
        <div>${badgeMaj(m.etat_maj)}</div>
      </div>
    `);
    if (estSel) html.push(rendreAccordéon(m));
  }
  cont.innerHTML = html.join("");
}

async function verifierMajTous() {
  const bridge = api();
  if (!bridge) return;
  const btn = document.getElementById("btn-verif-maj");
  if (btn) btn.disabled = true;
  setStatus("Vérification batch des mises à jour Workshop…");
  await bridge.verifier_maj_tous(true);
}

async function lancerSolo() {
  const bridge = api();
  if (!bridge || state.busyLaunch) return;
  state.busyLaunch = true;
  majBoutonRejoindre();
  document.getElementById("btn-solo").disabled = true;
  await bridge.lancer_solo(Array.from(state.checkedIds));
}

async function ouvrirModSteam(id) {
  const bridge = api();
  if (bridge) await bridge.ouvrir_mod_steam(id);
}

async function copierLienMod(id) {
  const url = `https://steamcommunity.com/sharedfiles/filedetails/?id=${id}`;
  try {
    await navigator.clipboard.writeText(url);
    showToast("Lien Workshop copié.", "ok");
  } catch {
    showToast(url);
  }
}

async function ouvrirDossierMod(id) {
  const bridge = api();
  if (bridge) await bridge.ouvrir_dossier_mod(id);
}

async function verifierMod(id) {
  const bridge = api();
  if (!bridge || !bridge.verifier_mod) return;
  state.modDiagLoading[id] = true;
  state.selectedModId = id;
  setStatus(`Vérification du mod ${id}…`);
  rendreListeMods();
  const res = await bridge.verifier_mod(id);
  if (res && res.ok === false) {
    state.modDiagLoading[id] = false;
    showToast(res.message || "Impossible de vérifier ce mod.", "err");
    rendreListeMods();
  }
}

window.__got_on_mod_diag = function (diag) {
  if (!diag || !diag.id) return;
  const id = String(diag.id);
  state.modDiagLoading[id] = false;
  state.modDiagById[id] = diag;
  if (diag.etat_maj && diag.etat_maj !== "inconnu" && state.modsById[id]) {
    state.modsById[id].etat_maj = diag.etat_maj;
  }
  const typeToast =
    diag.statut_global === "erreur"
      ? "err"
      : diag.statut_global === "avertissement"
        ? "warn"
        : "ok";
  showToast(diag.resume || "Vérification terminée.", typeToast);
  setStatus(diag.resume || "Vérification terminée.", typeToast);
  rendreListeMods();
};

async function reparerMod(id) {
  const bridge = api();
  if (!bridge || !bridge.reparer_mod) return;
  state.modRepairLoading[id] = true;
  state.selectedModId = id;
  setStatus(`Retéléchargement Steamworks demandé pour le mod ${id}…`);
  rendreListeMods();
  const res = await bridge.reparer_mod(id);
  if (res && res.ok === false) {
    state.modRepairLoading[id] = false;
    showToast(res.message || "Impossible de lancer la réparation Steamworks.", "err");
    setStatus(res.message || "Échec du lancement de la réparation Steamworks.", "err");
    rendreListeMods();
  }
}

window.__got_on_mod_reparation = function (res) {
  if (!res || !res.id) return;
  const id = String(res.id);
  if (res.statut === "en_cours" && res.octets_total > 0) {
    const pct = Math.min(100, Math.round((res.octets_recus / res.octets_total) * 100));
    setStatus(`Téléchargement Steam du mod ${id} : ${pct} %…`);
    return;
  }
  state.modRepairLoading[id] = false;
  if (res.ok) {
    const typeToast = res.statut === "termine" ? "ok" : "warn";
    showToast(res.message || "Mod mis en file Steam.", typeToast);
    setStatus(res.message || "Mod mis en file Steam.", typeToast);
    if (res.statut === "termine") {
      verifierMod(id);
      return;
    }
  } else {
    showToast(res.message || "Échec de la réparation Steamworks.", "err");
    setStatus(res.message || "Échec de la réparation Steamworks.", "err");
  }
  rendreListeMods();
};

window.__got_on_mods_locaux_maj = function (mods) {
  if (!Array.isArray(mods)) return;
  state.mods = mods;
  state.modsById = {};
  for (const m of mods) state.modsById[m.id] = m;
  const tag = document.getElementById("nav-mods-tag");
  if (tag) tag.textContent = String(mods.length);
  rendreListeMods();
};

/* ==================== ONGLET PARAMÈTRES ==================== */

function remplirSelectMalloc() {
  const sel = document.getElementById("cfg-malloc");
  if (!sel) return;
  const valActuelle = state.config.malloc || "";
  const opts = [`<option value="">(Défaut Arma 3)</option>`];
  (state.mallocs || []).forEach((name) => {
    opts.push(`<option value="${esc(name)}">${esc(name)}</option>`);
  });
  sel.innerHTML = opts.join("");
  if (valActuelle) {
    if (!Array.from(sel.options).some((o) => o.value === valActuelle)) {
      sel.innerHTML += `<option value="${esc(valActuelle)}">${esc(valActuelle)}</option>`;
    }
    sel.value = valActuelle;
  }
}

function remplirFormulaireParams() {
  const c = state.config || {};

  const selProf = document.getElementById("cfg-profil");
  selProf.innerHTML = [`<option value="">(Défaut Arma 3)</option>`]
    .concat((state.profilsArma || []).map((p) => `<option value="${esc(p)}">${esc(p)}</option>`))
    .join("");
  selProf.value = c.nom_profil_arma || "";

  remplirSelectMalloc();

  const selTheme = document.getElementById("cfg-theme");
  selTheme.innerHTML = (state.themes || [])
    .map((t) => `<option value="${esc(t.cle)}">${esc(t.libelle)}</option>`)
    .join("");
  selTheme.value = c.theme || "acier";

  document.getElementById("cfg-cpu").value = Number(c.cpu_count || 0);
  document.getElementById("cfg-args-perso").value = c.args_perso || "";
  document.getElementById("cfg-no-pause").checked = Boolean(c.no_pause);
  document.getElementById("cfg-window").checked = Boolean(c.window);
  document.getElementById("cfg-huge-pages").checked = Boolean(c.huge_pages);
  document.getElementById("cfg-enable-ht").checked = c.enable_ht !== false;
  document.getElementById("cfg-apres").value = c.apres_lancement || "garder";
  document.getElementById("cfg-notif").checked = c.notif_serveur_pret !== false;
  document.getElementById("cfg-exe").value = c.chemin_arma3_exe || "";
  document.getElementById("cfg-hote").value = c.hote_serveur || "127.0.0.1";
  document.getElementById("cfg-url-statut").value = c.url_statut_distant || "";
  document.getElementById("cfg-srv-def").value = c.serveur_par_defaut || "";
}

async function sauvegarderParams() {
  const bridge = api();
  if (!bridge) return;
  const payload = {
    nom_profil_arma: document.getElementById("cfg-profil").value,
    malloc: document.getElementById("cfg-malloc").value,
    cpu_count: Number(document.getElementById("cfg-cpu").value || 0),
    args_perso: document.getElementById("cfg-args-perso").value.trim(),
    no_pause: document.getElementById("cfg-no-pause").checked,
    window: document.getElementById("cfg-window").checked,
    huge_pages: document.getElementById("cfg-huge-pages").checked,
    enable_ht: document.getElementById("cfg-enable-ht").checked,
    theme: document.getElementById("cfg-theme").value,
    apres_lancement: document.getElementById("cfg-apres").value,
    notif_serveur_pret: document.getElementById("cfg-notif").checked,
    chemin_arma3_exe: document.getElementById("cfg-exe").value.trim(),
    hote_serveur: document.getElementById("cfg-hote").value.trim(),
    url_statut_distant: document.getElementById("cfg-url-statut").value.trim(),
    serveur_par_defaut: document.getElementById("cfg-srv-def").value,
  };
  const res = await bridge.sauvegarder_parametres(payload);
  if (res && res.ok) {
    state.config = res.config || payload;
    appliquerThemeLive(state.config.theme);
    showToast("Paramètres enregistrés.", "ok");
    setStatus("Paramètres sauvegardés.");
  } else {
    showToast("Échec de la sauvegarde des paramètres.", "err");
  }
}

async function installerMimalloc() {
  const bridge = api();
  if (!bridge) return;
  const btn = document.getElementById("btn-mimalloc");
  if (btn) btn.disabled = true;
  setStatus("Téléchargement / vérification de mimalloc…");
  await bridge.installer_mimalloc();
}

async function parcourirExe() {
  const bridge = api();
  if (!bridge) return;
  const chemin = await bridge.parcourir_arma3_exe();
  if (chemin) document.getElementById("cfg-exe").value = chemin;
}

async function ouvrirRptClient() {
  const bridge = api();
  if (bridge) await bridge.ouvrir_rpt_client();
}

async function ouvrirGithub() {
  const bridge = api();
  if (bridge && bridge.ouvrir_github) {
    await bridge.ouvrir_github();
  }
}

async function ouvrirChangelog() {
  const modal = document.getElementById("modal-changelog");
  const cont = document.getElementById("changelog-content");
  if (!modal || !cont) return;
  cont.textContent = "Chargement…";
  modal.classList.add("show");
  const bridge = api();
  if (bridge && bridge.obtenir_changelog) {
    cont.textContent = await bridge.obtenir_changelog();
  } else {
    cont.textContent = "Journal des modifications indisponible.";
  }
}

function fermerChangelog() {
  const modal = document.getElementById("modal-changelog");
  if (modal) modal.classList.remove("show");
}

async function installerMajLauncher() {
  const bridge = api();
  if (!bridge || !bridge.appliquer_maj_launcher) return;
  if (!state.modeExe) {
    showToast("Auto-installation active uniquement dans la version compilée (.exe).", "ok");
    return;
  }
  await bridge.appliquer_maj_launcher();
}

async function verifierMajLauncher() {
  const bridge = api();
  if (!bridge) return;
  const res = await bridge.verifier_maj_launcher();
  if (!res) return;
  showToast(res.message || "Vérification terminée.", res.ok ? "ok" : "");
}

function initDragEtResize() {
  document.querySelectorAll(".resize-handle").forEach((el) => {
    el.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      const bord = el.getAttribute("data-edge");
      const bridge = api();
      if (bord && bridge && bridge.fenetre_redimensionner) {
        e.preventDefault();
        e.stopPropagation();
        bridge.fenetre_redimensionner(bord);
      }
    });
  });

  const selecteurInteractif = [
    "button",
    "input",
    "select",
    "textarea",
    "label",
    "a",
    ".nav-item",
    ".mod-row",
    ".guide-row",
    ".seg-btn",
    ".win-btn",
    ".srv-pill",
    ".update-banner",
    ".status-link",
    ".resize-handle",
    ".modal-box",
    ".changelog-content",
  ].join(",");

  document.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    const t = e.target;
    if (!t || !t.closest) return;
    if (t.closest(selecteurInteractif)) return;
    // Ignorer la zone barre de défilement si le clic est sur une scrollbar
    if (t.scrollHeight > t.clientHeight && e.offsetX >= t.clientWidth) return;
    if (t.scrollWidth > t.clientWidth && e.offsetY >= t.clientHeight) return;
    const bridge = api();
    if (bridge && bridge.fenetre_deplacer) {
      e.preventDefault();
      bridge.fenetre_deplacer();
    }
  });
}

window.addEventListener("DOMContentLoaded", initDragEtResize);
window.addEventListener("pywebviewready", initApp);
