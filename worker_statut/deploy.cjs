/**
 * Déploiement sans Wrangler du Worker got-arma3-statut via l'API Cloudflare.
 * Lit les secrets depuis outils/launcher_got/.env.local ou les variables
 * d'environnement (aucun token en dur dans le dépôt).
 */

const fs = require("fs");
const path = require("path");

const DOSSIER_WORKER = __dirname;
const DOSSIER_LAUNCHER = path.dirname(DOSSIER_WORKER);
const CHEMIN_ENV_LOCAL = path.join(DOSSIER_LAUNCHER, ".env.local");
const SCRIPT_NAME = "got-arma3-statut";

function chargerEnvLocal() {
  const vars = {};
  if (!fs.existsSync(CHEMIN_ENV_LOCAL)) {
    return vars;
  }
  const contenu = fs.readFileSync(CHEMIN_ENV_LOCAL, "utf8");
  for (const ligneBrute of contenu.split(/\r?\n/)) {
    const ligne = ligneBrute.trim();
    if (!ligne || ligne.startsWith("#")) continue;
    const idx = ligne.indexOf("=");
    if (idx <= 0) continue;
    const cle = ligne.slice(0, idx).trim();
    const valeur = ligne.slice(idx + 1).trim();
    vars[cle] = valeur;
  }
  return vars;
}

async function deployerWorker(accountId, apiToken, pushToken, sousDomaine) {
  const workerPath = path.join(DOSSIER_WORKER, "worker.js");
  const workerContent = fs.readFileSync(workerPath, "utf8");

  const construireForm = (avecMigration) => {
    const metadata = {
      main_module: "worker.js",
      bindings: [
        {
          type: "durable_object_namespace",
          name: "STATUT_HUB",
          class_name: "StatutHub",
        },
      ],
      compatibility_date: "2024-11-01",
    };
    if (avecMigration) {
      metadata.migrations = {
        new_tag: "v1",
        new_sqlite_classes: ["StatutHub"],
      };
    }
    const f = new FormData();
    f.append(
      "metadata",
      new Blob([JSON.stringify(metadata)], { type: "application/json" })
    );
    f.append(
      "worker.js",
      new Blob([workerContent], { type: "application/javascript+module" }),
      "worker.js"
    );
    return f;
  };

  const urlDeploy = `https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/scripts/${SCRIPT_NAME}`;
  let resDeploy = await fetch(urlDeploy, {
    method: "PUT",
    headers: { Authorization: `Bearer ${apiToken}` },
    body: construireForm(false),
  });
  let jsonDeploy = await resDeploy.json();
  if (!jsonDeploy.success && JSON.stringify(jsonDeploy.errors || []).includes("10064")) {
    // Premier déploiement uniquement : appliquer la migration v1 Durable Object SQLite
    resDeploy = await fetch(urlDeploy, {
      method: "PUT",
      headers: { Authorization: `Bearer ${apiToken}` },
      body: construireForm(true),
    });
    jsonDeploy = await resDeploy.json();
  }
  if (!jsonDeploy.success) {
    throw new Error(`Echec deploiement script: ${JSON.stringify(jsonDeploy.errors)}`);
  }
  console.log("[DEPLOY] Script deploye :", SCRIPT_NAME);

  // Activer la route workers.dev (indispensable sur un nouveau Worker)
  const urlSubdomain = `https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/scripts/${SCRIPT_NAME}/subdomain`;
  const resSub = await fetch(urlSubdomain, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiToken}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ enabled: true }),
  });
  const jsonSub = await resSub.json();
  if (!jsonSub.success) {
    throw new Error(`Echec activation subdomain: ${JSON.stringify(jsonSub.errors)}`);
  }
  console.log("[DEPLOY] Sous-domaine workers.dev active.");

  // Configurer le secret GOT_PUSH_TOKEN si fourni
  if (pushToken) {
    const urlSecret = `https://api.cloudflare.com/client/v4/accounts/${accountId}/workers/scripts/${SCRIPT_NAME}/secrets`;
    const resSecret = await fetch(urlSecret, {
      method: "PUT",
      headers: {
        Authorization: `Bearer ${apiToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        name: "GOT_PUSH_TOKEN",
        text: pushToken,
        type: "secret_text",
      }),
    });
    const jsonSecret = await resSecret.json();
    if (!jsonSecret.success) {
      throw new Error(`Echec secret GOT_PUSH_TOKEN: ${JSON.stringify(jsonSecret.errors)}`);
    }
    console.log("[DEPLOY] Secret GOT_PUSH_TOKEN configure.");
  }

  const domaine = sousDomaine || "groupeoperationterrestre.workers.dev";
  console.log(`[DEPLOY] URL publique : https://${SCRIPT_NAME}.${domaine}/api/statut`);
}

async function main() {
  const envLocal = chargerEnvLocal();
  const accountId = process.env.CLOUDFLARE_ACCOUNT_ID || envLocal.CLOUDFLARE_ACCOUNT_ID || "";
  const apiToken = process.env.CLOUDFLARE_API_TOKEN || envLocal.CLOUDFLARE_API_TOKEN || "";
  const pushToken = process.env.GOT_PUSH_TOKEN || envLocal.GOT_PUSH_TOKEN || "";
  const sousDomaine = process.env.CLOUDFLARE_WORKERS_DOMAIN || envLocal.CLOUDFLARE_WORKERS_DOMAIN || "groupeoperationterrestre.workers.dev";

  if (!accountId || !apiToken) {
    console.error("[DEPLOY] CLOUDFLARE_ACCOUNT_ID ou CLOUDFLARE_API_TOKEN manquant dans .env.local.");
    process.exit(1);
  }

  await deployerWorker(accountId, apiToken, pushToken, sousDomaine);
}

main().catch((err) => {
  console.error("[DEPLOY] Erreur fatale :", err.message || err);
  process.exit(1);
});
