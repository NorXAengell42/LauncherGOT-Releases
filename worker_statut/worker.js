/**
 * Worker Cloudflare dédié G.O.T — Statut temps réel Arma 3 & Activation Appareils
 * Routes publiques :
 *   - GET  /api/sante                : vérification rapide de disponibilité
 *   - GET  /api/statut               : lecture publique SANS secret (ni IP, ni port, ni mot de passe)
 *   - GET  /api/ws                   : flux WebSocket temps réel (Durable Object Hibernation)
 *   - POST /api/activation/demander  : demande d'activation d'un appareil (empreinte SHA-256)
 *   - GET  /api/activation/statut    : suivi de la demande (X-Request-Id + X-Request-Secret)
 * Routes appareil activé (Authorization: Bearer <jeton_appareil> + X-Empreinte-Hash) :
 *   - GET  /api/connexion            : retourne hote_public, port, mot_de_passe pour un serveur visible
 * Routes admin (Authorization: Bearer <GOT_PUSH_TOKEN>) :
 *   - POST /api/statut               : mise à jour statut serveur + bloc privé + visibilité launcher
 *   - GET  /api/admin/activations    : liste des demandes et appareils activés/révoqués
 *   - POST /api/admin/activations/decider : valider / refuser / révoquer / supprimer un appareil
 *   - POST /api/admin/notifier_maj   : push instantané maj_launcher via WebSocket (0 polling)
 *   - POST /api/mission_milsim       : dépôt .pbo (<= 25 Mo)
 *   - GET  /api/mission_milsim       : métadonnées de la mission milsim
 *   - GET  /api/mission_milsim/pbo   : téléchargement du .pbo réassemblé
 */

const ENTETES_CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers":
    "Content-Type, Authorization, X-Mission-Filename, X-Mission-Title, X-Mission-Author, X-Briefing-Id, X-Mission-Sha256, X-Mission-Addons, X-Request-Id, X-Request-Secret, X-Empreinte-Hash",
  "Access-Control-Expose-Headers": "X-Mission-Filename, X-Mission-Sha256, X-Mission-Addons",
};

const TAILLE_MAX_PBO = 25 * 1024 * 1024;
const TAILLE_CHUNK_PBO = 1024 * 1024;
const CLE_MISSION_META = "mission_milsim_meta";
const PREFIXE_MISSION_CHUNK = "mission_milsim_chunk_";
const CLE_SERVEURS_PRIVES = "serveurs_prives";
const CLE_ACTIVATIONS = "activations";
const CLE_ANTISPAM_IP = "antispam_activation_ip";
const COOLDOWN_DEMANDE_MS = 60 * 1000;
const FENETRE_ANTISPAM_MS = 60 * 60 * 1000;
const MAX_DEMANDES_PAR_HEURE_EMPREINTE = 5;
const MAX_DEMANDES_PAR_HEURE_IP = 15;

const STATUT_INITIAL = {
  version_api: 3,
  serveur_id: "",
  origine: "",
  etat: "hors_ligne",
  en_ligne: false,
  visible_launcher: true,
  profil_id: "",
  profil_nom: "",
  file_patching: false,
  mods_workshop: [],
  mods_locaux: [],
  joueurs_tfar: [],
  joueurs_arma: [],
  tfrs_actif: false,
  message_info: "",
  version_launcher: "",
  mis_a_jour_le: "",
};

function assainirServeurId(brut) {
  if (typeof brut !== "string") return "";
  return brut
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 32);
}

function rangEtatServeur(etat) {
  if (etat === "en_ligne") return 0;
  if (etat === "demarrage") return 1;
  return 2;
}

function epurerServeurPublic(s) {
  if (!s || typeof s !== "object") return { ...STATUT_INITIAL };
  return {
    version_api: 3,
    serveur_id: typeof s.serveur_id === "string" ? s.serveur_id : "",
    origine: typeof s.origine === "string" ? s.origine : "",
    etat: typeof s.etat === "string" ? s.etat : "hors_ligne",
    en_ligne: Boolean(s.en_ligne),
    visible_launcher: s.visible_launcher !== false,
    profil_id: typeof s.profil_id === "string" ? s.profil_id : "",
    profil_nom: typeof s.profil_nom === "string" ? s.profil_nom : "",
    file_patching: Boolean(s.file_patching),
    mods_workshop: Array.isArray(s.mods_workshop) ? s.mods_workshop : [],
    mods_locaux: Array.isArray(s.mods_locaux) ? s.mods_locaux : [],
    joueurs_tfar: Array.isArray(s.joueurs_tfar) ? s.joueurs_tfar : [],
    joueurs_arma: Array.isArray(s.joueurs_arma) ? s.joueurs_arma : [],
    tfrs_actif: Boolean(s.tfrs_actif),
    message_info: typeof s.message_info === "string" ? s.message_info : "",
    version_launcher: typeof s.version_launcher === "string" ? s.version_launcher : "",
    mis_a_jour_le: typeof s.mis_a_jour_le === "string" ? s.mis_a_jour_le : "",
  };
}

function composerStatutGlobal(serveurs, inclureMasques = false) {
  const brut = serveurs && typeof serveurs === "object" ? serveurs : {};
  const mapServeurs = {};
  for (const [sid, srv] of Object.entries(brut)) {
    if (!srv || typeof srv !== "object") continue;
    const epure = epurerServeurPublic(srv);
    if (!inclureMasques && !epure.visible_launcher) continue;
    mapServeurs[sid] = epure;
  }

  const liste = Object.values(mapServeurs).sort((a, b) => {
    const diffEtat = rangEtatServeur(a.etat) - rangEtatServeur(b.etat);
    if (diffEtat !== 0) return diffEtat;
    const aVps = a.serveur_id === "vps_liberation" ? 0 : 1;
    const bVps = b.serveur_id === "vps_liberation" ? 0 : 1;
    if (aVps !== bVps) return aVps - bVps;
    return String(b.mis_a_jour_le || "").localeCompare(String(a.mis_a_jour_le || ""));
  });

  const principal = liste.length > 0 ? { ...liste[0] } : { ...STATUT_INITIAL };
  return {
    ...principal,
    serveurs: mapServeurs,
    liste_serveurs: liste,
  };
}

function reponseJson(donnees, status = 200) {
  return new Response(JSON.stringify(donnees), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...ENTETES_CORS,
    },
  });
}

function egaliteTempsConstant(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function extraireBearer(request) {
  const enteteAuth = request.headers.get("Authorization") || "";
  return enteteAuth.startsWith("Bearer ") ? enteteAuth.slice(7).trim() : "";
}

function verifierAuthBearer(request, env) {
  const tokenAttendu = (env && env.GOT_PUSH_TOKEN) || "";
  const tokenRecu = extraireBearer(request);
  return Boolean(tokenAttendu) && egaliteTempsConstant(tokenRecu, tokenAttendu);
}

function assainirNomMissionPbo(nomBrut) {
  if (typeof nomBrut !== "string") return "";
  const brut = nomBrut.trim();
  if (!brut || brut.includes("/") || brut.includes("\\") || brut.includes("..") || brut.includes("\0")) {
    return "";
  }
  if (!brut.toLowerCase().endsWith(".pbo")) {
    return "";
  }
  const stem = brut.slice(0, -4);
  const stemPropre = stem
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9._-]/g, "_")
    .replace(/_+/g, "_")
    .replace(/^[._]+|[._]+$/g, "");
  if (!stemPropre || stemPropre.includes("..") || stemPropre.length > 176) {
    return "";
  }
  if (!/^[a-zA-Z0-9._-]+$/.test(stemPropre)) {
    return "";
  }
  return `${stemPropre}.pbo`;
}

function decoderEnteteTexte(valeur, maxLen = 200) {
  if (typeof valeur !== "string") return "";
  let texte = valeur.trim();
  if (texte.includes("%")) {
    try {
      texte = decodeURIComponent(texte);
    } catch (_err) {
      // Conserver la valeur brute si percent-encoding invalide
    }
  }
  return texte.slice(0, maxLen);
}

async function calculerSha256Hex(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  const octets = new Uint8Array(digest);
  let hex = "";
  for (let i = 0; i < octets.length; i += 1) {
    hex += octets[i].toString(16).padStart(2, "0");
  }
  return hex;
}

async function sha256Texte(texte) {
  const enc = new TextEncoder();
  return calculerSha256Hex(enc.encode(String(texte || "")));
}

function genererHexAleatoire(nbOctets = 32) {
  const octets = new Uint8Array(nbOctets);
  crypto.getRandomValues(octets);
  let hex = "";
  for (let i = 0; i < octets.length; i += 1) {
    hex += octets[i].toString(16).padStart(2, "0");
  }
  return hex;
}

function empreinteCourteDepuisHash(hashHex) {
  const h = String(hashHex || "").toUpperCase();
  if (h.length < 8) return h;
  return `${h.slice(0, 4)}-${h.slice(4, 8)}`;
}

function vueAdminActivation(item) {
  return {
    request_id: item.request_id,
    profil_arma: item.profil_arma,
    empreinte_courte: item.empreinte_courte,
    version_launcher: item.version_launcher,
    ip_indicative: item.ip_indicative,
    statut: item.statut,
    demande_le: item.demande_le,
    decide_le: item.decide_le || "",
    dernier_vu_le: item.dernier_vu_le || "",
  };
}

export class StatutHub {
  constructor(state, env) {
    this.state = state;
    this.env = env;
    this.cachePublic = null;
    this.serveurs = null;
    this.serveursPrives = null;
    this.activations = null;
  }

  async _lireServeurs() {
    if (this.serveurs) return this.serveurs;
    const stockes = await this.state.storage.get("serveurs");
    if (stockes && typeof stockes === "object" && !Array.isArray(stockes)) {
      this.serveurs = stockes;
      return this.serveurs;
    }
    const ancien = await this.state.storage.get("statut");
    const init = {};
    if (ancien && typeof ancien === "object" && (ancien.en_ligne || ancien.profil_id)) {
      const sid = assainirServeurId(ancien.serveur_id || ancien.profil_id || "principal") || "principal";
      init[sid] = epurerServeurPublic({ ...ancien, serveur_id: sid });
    }
    this.serveurs = init;
    return this.serveurs;
  }

  async _lireServeursPrives() {
    if (this.serveursPrives) return this.serveursPrives;
    const stockes = await this.state.storage.get(CLE_SERVEURS_PRIVES);
    this.serveursPrives = stockes && typeof stockes === "object" && !Array.isArray(stockes) ? stockes : {};
    return this.serveursPrives;
  }

  async _lireActivations() {
    if (this.activations) return this.activations;
    const stockes = await this.state.storage.get(CLE_ACTIVATIONS);
    this.activations = stockes && typeof stockes === "object" && !Array.isArray(stockes) ? stockes : {};
    return this.activations;
  }

  async _lireStatutPublic() {
    if (this.cachePublic) return this.cachePublic;
    const serveurs = await this._lireServeurs();
    this.cachePublic = composerStatutGlobal(serveurs, false);
    return this.cachePublic;
  }

  _diffuserWs(objet) {
    const chargeWs = JSON.stringify(objet);
    for (const ws of this.state.getWebSockets()) {
      try {
        ws.send(chargeWs);
      } catch (_err) {
        try {
          ws.close(1011, "Erreur diffusion");
        } catch (_e) {
          // Ignorer
        }
      }
    }
  }

  async fetch(request) {
    const url = new URL(request.url);

    // -------------------- WEBSOCKET --------------------
    if (request.method === "GET" && url.pathname === "/api/ws") {
      if ((request.headers.get("Upgrade") || "").toLowerCase() !== "websocket") {
        return new Response("Upgrade Required", { status: 426 });
      }
      const statut = await this._lireStatutPublic();
      const pair = new WebSocketPair();
      const [client, server] = Object.values(pair);
      this.state.acceptWebSocket(server);
      try {
        server.send(JSON.stringify({ type: "statut", donnees: statut }));
      } catch (_err) {
        // Ignorer si la socket est déjà fermée
      }
      return new Response(null, { status: 101, webSocket: client });
    }

    // -------------------- STATUT PUBLIC (SANS SECRET) --------------------
    if (request.method === "GET" && url.pathname === "/api/statut") {
      const idDemande = assainirServeurId(url.searchParams.get("serveur") || "");
      const serveurs = await this._lireServeurs();
      const estAdmin = verifierAuthBearer(request, this.env);
      if (idDemande) {
        const cible = serveurs[idDemande] ? epurerServeurPublic(serveurs[idDemande]) : { ...STATUT_INITIAL, serveur_id: idDemande };
        if (!estAdmin && !cible.visible_launcher) {
          return reponseJson({ ...STATUT_INITIAL, serveur_id: idDemande }, 200);
        }
        return reponseJson(cible, 200);
      }
      const statut = estAdmin ? composerStatutGlobal(serveurs, true) : await this._lireStatutPublic();
      return reponseJson(statut, 200);
    }

    // -------------------- PUSH STATUT SERVEUR (ADMIN) --------------------
    if (request.method === "POST" && url.pathname === "/api/statut") {
      let payload;
      try {
        payload = await request.json();
      } catch (_err) {
        return reponseJson({ ok: false, erreur: "JSON invalide" }, 400);
      }

      if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
        return reponseJson({ ok: false, erreur: "Objet JSON attendu" }, 400);
      }

      const serveurId =
        assainirServeurId(payload.serveur_id || payload.profil_id || "principal") || "principal";
      const origine = typeof payload.origine === "string" ? payload.origine.slice(0, 24) : "";
      const visibleLauncher = payload.visible_launcher !== false;

      const statutPublic = epurerServeurPublic({
        version_api: 3,
        serveur_id: serveurId,
        origine,
        etat: typeof payload.etat === "string" ? payload.etat.slice(0, 32) : "hors_ligne",
        en_ligne: Boolean(payload.en_ligne),
        visible_launcher: visibleLauncher,
        profil_id: typeof payload.profil_id === "string" ? payload.profil_id.slice(0, 32) : "",
        profil_nom: typeof payload.profil_nom === "string" ? payload.profil_nom.slice(0, 64) : "",
        file_patching: Boolean(payload.file_patching),
        mods_workshop: Array.isArray(payload.mods_workshop) ? payload.mods_workshop.slice(0, 200) : [],
        mods_locaux: Array.isArray(payload.mods_locaux) ? payload.mods_locaux.slice(0, 32) : [],
        joueurs_tfar: Array.isArray(payload.joueurs_tfar) ? payload.joueurs_tfar.slice(0, 128) : [],
        joueurs_arma: Array.isArray(payload.joueurs_arma) ? payload.joueurs_arma.slice(0, 128) : [],
        tfrs_actif: Boolean(payload.tfrs_actif),
        message_info: typeof payload.message_info === "string" ? payload.message_info.slice(0, 400) : "",
        version_launcher:
          typeof payload.version_launcher === "string"
            ? payload.version_launcher.slice(0, 32)
            : "",
        mis_a_jour_le: new Date().toISOString(),
      });

      const serveurs = { ...(await this._lireServeurs()) };
      serveurs[serveurId] = statutPublic;
      this.serveurs = serveurs;

      const prives = { ...(await this._lireServeursPrives()) };
      const port = Number.isFinite(Number(payload.port)) ? Math.trunc(Number(payload.port)) : 2302;
      const hote = typeof payload.hote_public === "string" ? payload.hote_public.trim().slice(0, 128) : "";
      const mdp = typeof payload.mot_de_passe === "string" ? payload.mot_de_passe.slice(0, 128) : "";
      prives[serveurId] = {
        serveur_id: serveurId,
        hote_public: hote,
        port,
        mot_de_passe: mdp,
        file_patching: Boolean(payload.file_patching),
        visible_launcher: visibleLauncher,
        mis_a_jour_le: statutPublic.mis_a_jour_le,
      };
      this.serveursPrives = prives;

      const globalPublic = composerStatutGlobal(serveurs, false);
      this.cachePublic = globalPublic;

      await this.state.storage.put("serveurs", serveurs);
      await this.state.storage.put(CLE_SERVEURS_PRIVES, prives);
      await this.state.storage.put("statut", globalPublic);

      this._diffuserWs({ type: "statut", donnees: globalPublic });

      return reponseJson(
        { ok: true, serveur_id: serveurId, mis_a_jour_le: statutPublic.mis_a_jour_le },
        200
      );
    }

    // -------------------- ACTIVATION : DEMANDE (PUBLIC) --------------------
    if (request.method === "POST" && url.pathname === "/api/activation/demander") {
      let payload;
      try {
        payload = await request.json();
      } catch (_err) {
        return reponseJson({ ok: false, erreur: "JSON invalide" }, 400);
      }

      const empreinteHash = String(payload?.empreinte_hash || "").trim().toLowerCase();
      if (!/^[a-f0-9]{64}$/.test(empreinteHash)) {
        return reponseJson({ ok: false, erreur: "Empreinte matérielle invalide (SHA-256 attendu)" }, 400);
      }
      const profilArma = String(payload?.profil_arma || "").trim().slice(0, 64) || "Inconnu";
      const versionLauncher = String(payload?.version_launcher || "").trim().slice(0, 32);
      const secretDemande = String(payload?.secret_demande || "").trim();
      if (secretDemande.length < 24 || secretDemande.length > 128) {
        return reponseJson({ ok: false, erreur: "Secret de demande invalide" }, 400);
      }
      const secretDemandeHash = await sha256Texte(secretDemande);
      const ipIndicative = String(request.headers.get("CF-Connecting-IP") || "").slice(0, 64);
      const empreinteCourte = empreinteCourteDepuisHash(empreinteHash);
      const maintenant = new Date().toISOString();

      const activations = { ...(await this._lireActivations()) };
      let existant = null;
      for (const item of Object.values(activations)) {
        if (item && item.empreinte_hash === empreinteHash) {
          existant = item;
          break;
        }
      }

      if (existant) {
        if (existant.statut === "banni") {
          return reponseJson({
            ok: false,
            request_id: existant.request_id,
            statut: "banni",
            empreinte_courte: existant.empreinte_courte,
            erreur: "Cet appareil a été banni par un administrateur.",
          }, 403);
        }
        if (existant.statut === "approuve") {
          return reponseJson({
            ok: true,
            request_id: existant.request_id,
            statut: "approuve",
            empreinte_courte: existant.empreinte_courte,
            message: "Cet appareil est déjà activé.",
          }, 200);
        }
      }

      // Anti-spam global par IP (fenêtre glissante d'1 heure)
      const maintenantMs = Date.now();
      const antispamIp = ipIndicative
        ? { ...((await this.state.storage.get(CLE_ANTISPAM_IP)) || {}) }
        : null;
      if (antispamIp && ipIndicative) {
        const historiqueIp = (Array.isArray(antispamIp[ipIndicative]) ? antispamIp[ipIndicative] : [])
          .filter((ts) => Number.isFinite(ts) && maintenantMs - ts < FENETRE_ANTISPAM_MS);
        if (historiqueIp.length >= MAX_DEMANDES_PAR_HEURE_IP) {
          const plusAncien = Math.min(...historiqueIp);
          const retryAfter = Math.max(1, Math.ceil((FENETRE_ANTISPAM_MS - (maintenantMs - plusAncien)) / 1000));
          return reponseJson({
            ok: false,
            statut: existant ? existant.statut : "non_active",
            empreinte_courte: existant ? existant.empreinte_courte : empreinteCourte,
            retry_after: retryAfter,
            erreur: `Trop de demandes depuis cette connexion. Réessaye dans ${retryAfter} s.`,
          }, 429);
        }
        historiqueIp.push(maintenantMs);
        antispamIp[ipIndicative] = historiqueIp;
      }

      if (existant) {
        // Cooldown anti-spam par appareil
        const dernierMs = existant.demande_le ? Date.parse(existant.demande_le) : 0;
        if (Number.isFinite(dernierMs) && dernierMs > 0 && maintenantMs - dernierMs < COOLDOWN_DEMANDE_MS) {
          const retryAfter = Math.max(1, Math.ceil((COOLDOWN_DEMANDE_MS - (maintenantMs - dernierMs)) / 1000));
          return reponseJson({
            ok: false,
            request_id: existant.request_id,
            statut: existant.statut,
            empreinte_courte: existant.empreinte_courte,
            retry_after: retryAfter,
            erreur: `Patiente ${retryAfter} s avant de renvoyer une demande.`,
          }, 429);
        }
        // Quota horaire par appareil
        const fenetreDebutMs = existant.fenetre_debut_le ? Date.parse(existant.fenetre_debut_le) : 0;
        let nbDemandesHeure = Number(existant.nb_demandes_heure || 0);
        if (!Number.isFinite(fenetreDebutMs) || fenetreDebutMs <= 0 || maintenantMs - fenetreDebutMs >= FENETRE_ANTISPAM_MS) {
          existant.fenetre_debut_le = maintenant;
          nbDemandesHeure = 0;
        }
        if (nbDemandesHeure >= MAX_DEMANDES_PAR_HEURE_EMPREINTE) {
          const debutActuel = Date.parse(existant.fenetre_debut_le);
          const retryAfter = Math.max(1, Math.ceil((FENETRE_ANTISPAM_MS - (maintenantMs - debutActuel)) / 1000));
          return reponseJson({
            ok: false,
            request_id: existant.request_id,
            statut: existant.statut,
            empreinte_courte: existant.empreinte_courte,
            retry_after: retryAfter,
            erreur: `Limite horaire atteinte pour cet appareil. Réessaye dans ${retryAfter} s.`,
          }, 429);
        }
        existant.nb_demandes_heure = nbDemandesHeure + 1;

        if (existant.statut === "en_attente") {
          existant.profil_arma = profilArma;
          existant.version_launcher = versionLauncher;
          existant.ip_indicative = ipIndicative;
          existant.demande_le = maintenant;
          // Ne pas remplacer le secret si une demande légitime est déjà en attente
          if (!egaliteTempsConstant(existant.secret_demande_hash || "", secretDemandeHash)) {
            existant.secret_demande_hash = secretDemandeHash;
          }
          this.activations = activations;
          await this.state.storage.put(CLE_ACTIVATIONS, activations);
          if (antispamIp) await this.state.storage.put(CLE_ANTISPAM_IP, antispamIp);
          return reponseJson({
            ok: true,
            request_id: existant.request_id,
            statut: "en_attente",
            empreinte_courte: existant.empreinte_courte,
            retry_after: Math.ceil(COOLDOWN_DEMANDE_MS / 1000),
          }, 200);
        }
        // Si refusé ou révoqué, on réouvre proprement une demande en attente
        existant.statut = "en_attente";
        existant.profil_arma = profilArma;
        existant.version_launcher = versionLauncher;
        existant.ip_indicative = ipIndicative;
        existant.secret_demande_hash = secretDemandeHash;
        existant.jeton_hash = "";
        existant.jeton_a_livrer = "";
        existant.demande_le = maintenant;
        existant.decide_le = "";
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
        if (antispamIp) await this.state.storage.put(CLE_ANTISPAM_IP, antispamIp);
        return reponseJson({
          ok: true,
          request_id: existant.request_id,
          statut: "en_attente",
          empreinte_courte: existant.empreinte_courte,
          retry_after: Math.ceil(COOLDOWN_DEMANDE_MS / 1000),
        }, 200);
      }

      const requestId = genererHexAleatoire(12);
      activations[requestId] = {
        request_id: requestId,
        profil_arma: profilArma,
        empreinte_hash: empreinteHash,
        empreinte_courte: empreinteCourte,
        version_launcher: versionLauncher,
        ip_indicative: ipIndicative,
        secret_demande_hash: secretDemandeHash,
        jeton_hash: "",
        jeton_a_livrer: "",
        statut: "en_attente",
        demande_le: maintenant,
        decide_le: "",
        dernier_vu_le: "",
        fenetre_debut_le: maintenant,
        nb_demandes_heure: 1,
      };
      this.activations = activations;
      await this.state.storage.put(CLE_ACTIVATIONS, activations);
      if (antispamIp) await this.state.storage.put(CLE_ANTISPAM_IP, antispamIp);

      return reponseJson({
        ok: true,
        request_id: requestId,
        statut: "en_attente",
        empreinte_courte: empreinteCourte,
        retry_after: Math.ceil(COOLDOWN_DEMANDE_MS / 1000),
      }, 201);
    }

    // -------------------- ACTIVATION : STATUT CLIENT --------------------
    if (request.method === "GET" && url.pathname === "/api/activation/statut") {
      const requestId = String(request.headers.get("X-Request-Id") || "").trim();
      const secretDemande = String(request.headers.get("X-Request-Secret") || "").trim();
      if (!requestId || !secretDemande) {
        return reponseJson({ ok: false, erreur: "Identifiants de demande manquants" }, 401);
      }
      const activations = await this._lireActivations();
      const item = activations[requestId];
      if (!item) {
        return reponseJson({ ok: false, statut: "inconnu", erreur: "Demande introuvable" }, 404);
      }
      const hashRecu = await sha256Texte(secretDemande);
      if (!egaliteTempsConstant(item.secret_demande_hash || "", hashRecu)) {
        return reponseJson({ ok: false, erreur: "Secret de demande invalide" }, 403);
      }

      const reponse = {
        ok: true,
        request_id: item.request_id,
        statut: item.statut,
        empreinte_courte: item.empreinte_courte,
      };
      if (item.statut === "approuve" && item.jeton_a_livrer) {
        reponse.jeton_appareil = item.jeton_a_livrer;
        item.jeton_a_livrer = "";
        item.dernier_vu_le = new Date().toISOString();
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
      }
      return reponseJson(reponse, 200);
    }

    // -------------------- CONNEXION PRIVÉE (APPAREIL ACTIVÉ) --------------------
    if (request.method === "GET" && url.pathname === "/api/connexion") {
      const jeton = extraireBearer(request);
      const empreinteHash = String(request.headers.get("X-Empreinte-Hash") || "").trim().toLowerCase();
      if (!jeton || !/^[a-f0-9]{64}$/.test(empreinteHash)) {
        return reponseJson({ ok: false, erreur: "Appareil non authentifié" }, 401);
      }
      const jetonHash = await sha256Texte(jeton);
      const activations = await this._lireActivations();
      let appareil = null;
      for (const item of Object.values(activations)) {
        if (
          item &&
          item.statut === "approuve" &&
          item.jeton_hash &&
          egaliteTempsConstant(item.jeton_hash, jetonHash) &&
          egaliteTempsConstant(item.empreinte_hash || "", empreinteHash)
        ) {
          appareil = item;
          break;
        }
      }
      if (!appareil) {
        return reponseJson({ ok: false, erreur: "Activation refusée ou révoquée" }, 403);
      }

      const serveurId = assainirServeurId(url.searchParams.get("serveur") || "");
      const prives = await this._lireServeursPrives();
      const prive = serveurId ? prives[serveurId] : Object.values(prives)[0];
      if (!prive || prive.visible_launcher === false) {
        return reponseJson({ ok: false, erreur: "Serveur indisponible" }, 404);
      }

      // Mise à jour discrète de dernier_vu_le (max 1 écriture / 5 min)
      const msDernier = appareil.dernier_vu_le ? Date.parse(appareil.dernier_vu_le) : 0;
      if (!msDernier || Date.now() - msDernier > 5 * 60 * 1000) {
        appareil.dernier_vu_le = new Date().toISOString();
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
      }

      return reponseJson({
        ok: true,
        serveur_id: prive.serveur_id,
        hote_public: prive.hote_public || "",
        port: Number(prive.port || 2302),
        mot_de_passe: prive.mot_de_passe || "",
        file_patching: Boolean(prive.file_patching),
      }, 200);
    }

    // -------------------- ADMIN : LISTER ACTIVATIONS --------------------
    if (request.method === "GET" && url.pathname === "/api/admin/activations") {
      if (!verifierAuthBearer(request, this.env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }
      const activations = await this._lireActivations();
      const liste = Object.values(activations)
        .filter((x) => x && typeof x === "object")
        .sort((a, b) => {
          const ordre = { en_attente: 0, approuve: 1, revoque: 2, refuse: 3, banni: 4 };
          const d = (ordre[a.statut] ?? 9) - (ordre[b.statut] ?? 9);
          if (d !== 0) return d;
          return String(b.demande_le || "").localeCompare(String(a.demande_le || ""));
        })
        .map(vueAdminActivation);
      return reponseJson({ ok: true, activations: liste }, 200);
    }

    // -------------------- ADMIN : DÉCIDER ACTIVATION --------------------
    if (request.method === "POST" && url.pathname === "/api/admin/activations/decider") {
      if (!verifierAuthBearer(request, this.env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }
      let payload;
      try {
        payload = await request.json();
      } catch (_err) {
        return reponseJson({ ok: false, erreur: "JSON invalide" }, 400);
      }
      const requestId = String(payload?.request_id || "").trim();
      const action = String(payload?.action || "").trim().toLowerCase();
      const activations = { ...(await this._lireActivations()) };
      const item = activations[requestId];
      if (!item) {
        return reponseJson({ ok: false, erreur: "Demande introuvable" }, 404);
      }

      const maintenant = new Date().toISOString();
      if (action === "valider") {
        const nouveauJeton = genererHexAleatoire(32);
        item.statut = "approuve";
        item.jeton_hash = await sha256Texte(nouveauJeton);
        item.jeton_a_livrer = nouveauJeton;
        item.decide_le = maintenant;
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
        this._diffuserWs({ type: "activation_maj", request_id: requestId, statut: "approuve" });
        return reponseJson({ ok: true, activation: vueAdminActivation(item) }, 200);
      }
      if (action === "refuser" || action === "revoquer" || action === "bannir") {
        item.statut = action === "refuser" ? "refuse" : (action === "bannir" ? "banni" : "revoque");
        item.jeton_hash = "";
        item.jeton_a_livrer = "";
        item.decide_le = maintenant;
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
        this._diffuserWs({ type: "activation_maj", request_id: requestId, statut: item.statut });
        return reponseJson({ ok: true, activation: vueAdminActivation(item) }, 200);
      }
      if (action === "debannir") {
        if (item.statut !== "banni") {
          return reponseJson({ ok: false, erreur: "Cet appareil n'est pas banni" }, 400);
        }
        item.statut = "refuse";
        item.decide_le = maintenant;
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
        this._diffuserWs({ type: "activation_maj", request_id: requestId, statut: "refuse" });
        return reponseJson({ ok: true, activation: vueAdminActivation(item) }, 200);
      }
      if (action === "supprimer") {
        delete activations[requestId];
        this.activations = activations;
        await this.state.storage.put(CLE_ACTIVATIONS, activations);
        return reponseJson({ ok: true, supprime: requestId }, 200);
      }
      return reponseJson({ ok: false, erreur: "Action invalide" }, 400);
    }

    // -------------------- ADMIN : PUSH MAJ LAUNCHER --------------------
    if (request.method === "POST" && url.pathname === "/api/admin/notifier_maj") {
      if (!verifierAuthBearer(request, this.env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }
      let payload = {};
      try {
        payload = await request.json();
      } catch (_err) {
        return reponseJson({ ok: false, erreur: "JSON invalide" }, 400);
      }
      const version = String(payload?.version || "").trim().slice(0, 32);
      const notes = String(payload?.notes || "").trim().slice(0, 1000);
      if (!version) {
        return reponseJson({ ok: false, erreur: "Version manquante" }, 400);
      }
      const clients = this.state.getWebSockets().length;
      this._diffuserWs({
        type: "maj_launcher",
        version,
        notes,
        diffuse_le: new Date().toISOString(),
      });
      return reponseJson({ ok: true, version, clients_notifies: clients }, 200);
    }

    // -------------------- MISSION MILSIM : RÉSUMÉ PUBLIC (LAUNCHER) --------------------
    if (request.method === "GET" && url.pathname === "/api/mission_milsim/resume") {
      const meta = (await this.state.storage.get(CLE_MISSION_META)) || null;
      if (!meta || !meta.nom_fichier) {
        return reponseJson({ ok: true, prochaine_mission: null }, 200);
      }
      const addons = Array.isArray(meta.addons) ? meta.addons.slice(0, 200) : [];
      const modsRequis = Array.isArray(meta.mods_requis) ? meta.mods_requis.slice(0, 200) : [];
      return reponseJson({
        ok: true,
        prochaine_mission: {
          titre: String(meta.titre || meta.nom_fichier.replace(/\.pbo$/i, "")),
          nom_fichier: String(meta.nom_fichier),
          template: String(meta.nom_fichier).replace(/\.pbo$/i, ""),
          auteur: String(meta.auteur || ""),
          depose_le: String(meta.depose_le || ""),
          nb_addons: addons.length,
          mods_requis: modsRequis,
        },
      }, 200);
    }

    // -------------------- MISSION MILSIM --------------------
    if (url.pathname === "/api/mission_milsim") {
      if (!verifierAuthBearer(request, this.env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }

      if (request.method === "GET") {
        const meta = (await this.state.storage.get(CLE_MISSION_META)) || null;
        return reponseJson({ ok: true, meta }, 200);
      }

      if (request.method === "POST") {
        const contentLength = Number(request.headers.get("Content-Length") || 0);
        if (Number.isFinite(contentLength) && contentLength > TAILLE_MAX_PBO) {
          return reponseJson({ ok: false, erreur: "Fichier .pbo trop volumineux (max 25 Mo)" }, 413);
        }

        const nomFichier = assainirNomMissionPbo(request.headers.get("X-Mission-Filename") || "");
        if (!nomFichier) {
          return reponseJson({ ok: false, erreur: "En-tête X-Mission-Filename invalide" }, 400);
        }

        let buf;
        try {
          buf = await request.arrayBuffer();
        } catch (_err) {
          return reponseJson({ ok: false, erreur: "Corps binaire illisible" }, 400);
        }

        if (!buf || buf.byteLength === 0) {
          return reponseJson({ ok: false, erreur: "Fichier .pbo vide" }, 400);
        }
        if (buf.byteLength > TAILLE_MAX_PBO) {
          return reponseJson({ ok: false, erreur: "Fichier .pbo trop volumineux (max 25 Mo)" }, 413);
        }

        const shaCalcule = await calculerSha256Hex(buf);
        const shaRecu = (request.headers.get("X-Mission-Sha256") || "").trim().toLowerCase();
        if (shaRecu && (!/^[a-f0-9]{64}$/.test(shaRecu) || !egaliteTempsConstant(shaRecu, shaCalcule))) {
          return reponseJson({ ok: false, erreur: "Empreinte SHA-256 invalide" }, 400);
        }

        const ancienneMeta = await this.state.storage.get(CLE_MISSION_META);
        const nbChunks = Math.ceil(buf.byteLength / TAILLE_CHUNK_PBO);

        for (let i = 0; i < nbChunks; i += 1) {
          const debut = i * TAILLE_CHUNK_PBO;
          const fin = Math.min(debut + TAILLE_CHUNK_PBO, buf.byteLength);
          await this.state.storage.put(
            `${PREFIXE_MISSION_CHUNK}${i}`,
            new Uint8Array(buf, debut, fin - debut)
          );
        }

        const addonsBrut = (request.headers.get("X-Mission-Addons") || "").slice(0, 4000);
        const addonsListe = Array.from(
          new Set(
            addonsBrut
              .split(",")
              .map((a) => a.trim())
              .filter((a) => a && /^[a-zA-Z0-9._-]+$/.test(a))
          )
        ).slice(0, 250);

        const meta = {
          nom_fichier: nomFichier,
          titre: decoderEnteteTexte(request.headers.get("X-Mission-Title") || "", 200),
          auteur: decoderEnteteTexte(request.headers.get("X-Mission-Author") || "", 120),
          briefing_id: decoderEnteteTexte(request.headers.get("X-Briefing-Id") || "", 64),
          addons: addonsListe,
          sha256: shaCalcule,
          taille: buf.byteLength,
          nb_chunks: nbChunks,
          depose_le: new Date().toISOString(),
        };
        await this.state.storage.put(CLE_MISSION_META, meta);

        const ancienNbChunks =
          ancienneMeta && Number.isInteger(ancienneMeta.nb_chunks) ? ancienneMeta.nb_chunks : 0;
        if (ancienNbChunks > nbChunks) {
          const clesASupprimer = [];
          for (let i = nbChunks; i < ancienNbChunks; i += 1) {
            clesASupprimer.push(`${PREFIXE_MISSION_CHUNK}${i}`);
          }
          await this.state.storage.delete(clesASupprimer);
        }

        return reponseJson({ ok: true, meta }, 200);
      }

      return reponseJson({ ok: false, erreur: "Méthode non autorisée" }, 405);
    }

    if (request.method === "GET" && url.pathname === "/api/mission_milsim/pbo") {
      if (!verifierAuthBearer(request, this.env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }

      const meta = await this.state.storage.get(CLE_MISSION_META);
      if (
        !meta ||
        !Number.isInteger(meta.nb_chunks) ||
        meta.nb_chunks <= 0 ||
        !Number.isInteger(meta.taille) ||
        meta.taille <= 0
      ) {
        return reponseJson({ ok: false, erreur: "Aucune mission milsim disponible" }, 404);
      }

      const complet = new Uint8Array(meta.taille);
      let offset = 0;
      for (let i = 0; i < meta.nb_chunks; i += 1) {
        const brutChunk = await this.state.storage.get(`${PREFIXE_MISSION_CHUNK}${i}`);
        if (!brutChunk) {
          return reponseJson({ ok: false, erreur: "Mission corrompue (chunk manquant)" }, 500);
        }
        const chunk =
          brutChunk instanceof Uint8Array
            ? brutChunk
            : new Uint8Array(brutChunk.buffer || brutChunk);
        if (offset + chunk.byteLength > complet.byteLength) {
          return reponseJson({ ok: false, erreur: "Mission corrompue (taille incohérente)" }, 500);
        }
        complet.set(chunk, offset);
        offset += chunk.byteLength;
      }

      if (offset !== complet.byteLength) {
        return reponseJson({ ok: false, erreur: "Mission corrompue (taille incomplète)" }, 500);
      }

      return new Response(complet, {
        status: 200,
        headers: {
          "Content-Type": "application/octet-stream",
          "Content-Length": String(complet.byteLength),
          "Content-Disposition": `attachment; filename="${meta.nom_fichier}"`,
          "X-Mission-Filename": meta.nom_fichier,
          "X-Mission-Sha256": meta.sha256,
          "X-Mission-Addons": Array.isArray(meta.addons) ? meta.addons.join(",").slice(0, 4000) : "",
          "Cache-Control": "no-store",
          ...ENTETES_CORS,
        },
      });
    }

    return reponseJson({ ok: false, erreur: "Route introuvable" }, 404);
  }

  async webSocketMessage(ws, message) {
    if (message === "ping") {
      try {
        ws.send("pong");
      } catch (_err) {
        // Ignorer
      }
    }
  }

  async webSocketClose(ws, code, reason, _wasClean) {
    try {
      ws.close(code, reason);
    } catch (_err) {
      try {
        ws.close();
      } catch (_e) {
        // Ignorer
      }
    }
  }

  async webSocketError(ws, _error) {
    try {
      ws.close(1011, "Erreur WebSocket");
    } catch (_err) {
      // Ignorer
    }
  }
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: ENTETES_CORS });
    }

    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/api/sante") {
      return reponseJson({ ok: true, service: "got-arma3-statut", version_api: 3 }, 200);
    }

    const routesHub = new Set([
      "/api/ws",
      "/api/statut",
      "/api/connexion",
      "/api/activation/demander",
      "/api/activation/statut",
      "/api/admin/activations",
      "/api/admin/activations/decider",
      "/api/admin/notifier_maj",
      "/api/mission_milsim",
      "/api/mission_milsim/pbo",
      "/api/mission_milsim/resume",
    ]);

    if (!routesHub.has(url.pathname)) {
      return reponseJson({ ok: false, erreur: "Route introuvable" }, 404);
    }

    if (
      url.pathname === "/api/admin/activations" ||
      url.pathname === "/api/admin/activations/decider" ||
      url.pathname === "/api/admin/notifier_maj" ||
      url.pathname === "/api/mission_milsim" ||
      url.pathname === "/api/mission_milsim/pbo" ||
      (url.pathname === "/api/statut" && request.method === "POST")
    ) {
      if (!verifierAuthBearer(request, env)) {
        return reponseJson({ ok: false, erreur: "Non autorisé" }, 401);
      }
    }

    const id = env.STATUT_HUB.idFromName("principal");
    const stub = env.STATUT_HUB.get(id);
    return stub.fetch(request);
  },
};
