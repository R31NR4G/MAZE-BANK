# MAZE BANK — Application de gestion bancaire en micro-services

SAÉ 4.DEVCLOUD.01 — Interface de gestion bancaire (clients + agents) en micro-services,
avec authentification, opérations soumises à validation, et collecte centralisée des logs
via un broker de messages.

Pile technique alignée sur les TD : **FastAPI** (TD FastAPI), **SQLModel** pour la
persistance (`class … (SQLModel, table=True)`, `Session`, `select`, `session.exec`),
et **NATS** pour la messagerie (`nats.connect`, `publish`, `subscribe`, sujets `logs.>`).

Thème graphique : **rouge & blanc**, logo **MAZE** (rouge) **BANK** (noir).

---

## Architecture

Pas de passerelle : chaque micro-service FastAPI est exposé sur son propre port, et le
frontend les appelle directement (le CORS est activé côté services).

```
   Navigateur ──► frontend (SPA React/Vite, nginx)            http://localhost:8080
        │
        ├──► auth-service        :8001 ──► auth-db (PostgreSQL)
        ├──► account-service     :8002 ──► account-db
        ├──► operation-service   :8003 ──► operation-db
        ├──► validation-service  :8004 ──► validation-db
        └──► log-service         :8005 ──► log-db
                                   ▲
        tous les services publient leurs logs sur NATS (sujet logs.<service>)
        et le log-service s'y abonne (logs.>) pour les stocker.        NATS :4222
```

- **auth-service** — inscription, connexion (JWT), `/me`, liste des clients.
- **account-service** — comptes, soldes, date de dernière opération, renommage, suppression,
  mouvements internes (crédit / débit / virement).
- **operation-service** — dépôts (immédiats), retraits et virements (en attente de validation).
- **validation-service** — l'agent approuve / rejette ; applique alors les mouvements d'argent.
- **log-service** — s'abonne à NATS (`logs.>`), stocke les logs, expose filtres + statistiques.

Chaque service est une application **FastAPI** indépendante (doc Swagger sur `/docs`)
avec sa **base PostgreSQL 16** dédiée et ses modèles **SQLModel**.

---

## Lancer le projet

Pré-requis : **Docker** + **Docker Compose**.

```bash
cp .env.example .env          # optionnel (secrets)
docker compose up --build
```

Puis ouvrir **http://localhost:8080**.

Au démarrage, des lignes `[db] Base indisponible (tentative n/30)…` peuvent défiler :
c'est normal, les services attendent que PostgreSQL soit prêt, puis affichent
`Base de données prête.` et continuent.

Arrêt :

```bash
docker compose down           # garde les données
docker compose down -v        # remet les bases à zéro
```

### Ports

| Service             | URL                       | Doc interactive             |
|---------------------|---------------------------|-----------------------------|
| Frontend (l'app)    | http://localhost:8080     | —                           |
| auth-service        | http://localhost:8001     | http://localhost:8001/docs  |
| account-service     | http://localhost:8002     | http://localhost:8002/docs  |
| operation-service   | http://localhost:8003     | http://localhost:8003/docs  |
| validation-service  | http://localhost:8004     | http://localhost:8004/docs  |
| log-service         | http://localhost:8005     | http://localhost:8005/docs  |
| NATS (monitoring)   | http://localhost:8222     | —                           |

---

## Étapes pour créer un compte dans la banque

1. **Inscription** — http://localhost:8080 → onglet « Créer un compte » → nom, e-mail,
   type (Client / Agent), mot de passe. Créez au moins **un client** et **un agent**.
2. **Connexion** — onglet « Se connecter ». Un client arrive sur « Mes comptes »,
   un agent sur l'« Espace agent ».
3. **Ouvrir un compte** (client) — bouton « + Ouvrir un compte » (IBAN généré, solde 0 €).
4. **Renommer / supprimer un compte** — boutons « Renommer » et « Supprimer » sur chaque
   compte (côté client pour ses comptes, côté agent pour n'importe quel compte).
5. **Opérations** (client) — dépôt (crédité immédiatement), retrait / virement (en attente).
6. **Validation** (agent) — « Opérations à valider » → Valider (l'argent bouge) ou Rejeter.
7. **Journaux** (agent) — onglet « Journaux » : filtres par service / niveau / période + stats.

---

## Référence des routes (par service)

| Service     | Méthode | Route                        | Rôle requis |
|-------------|---------|------------------------------|-------------|
| auth        | POST    | `/register`                  | —           |
| auth        | POST    | `/login`                     | —           |
| auth        | GET     | `/me`                        | connecté    |
| auth        | GET     | `/clients`                   | agent       |
| account     | GET     | `/accounts`                  | connecté    |
| account     | POST    | `/accounts`                  | connecté    |
| account     | PATCH   | `/accounts/{id}`             | connecté¹   |
| account     | DELETE  | `/accounts/{id}`             | connecté¹   |
| account     | GET     | `/clients/{id}/accounts`     | agent       |
| operation   | POST    | `/operations`                | connecté    |
| operation   | GET     | `/operations/mine`           | connecté    |
| operation   | GET     | `/operations/pending`        | agent       |
| validation  | GET     | `/pending`                   | agent       |
| validation  | POST    | `/{id}/approve`              | agent       |
| validation  | POST    | `/{id}/reject`               | agent       |
| log         | GET     | `/logs`                      | agent       |
| log         | GET     | `/stats`                     | agent       |

> ¹ Renommer / supprimer : un client n'agit que sur ses propres comptes, un agent sur
> n'importe quel compte. La suppression exige un **solde à zéro** (un compte avec de
> l'argent ne peut pas être supprimé — videz-le d'abord).

---

## Développement du frontend (hot-reload)

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

Le reste de la stack (services + bases + NATS) doit tourner via `docker compose up`.
Le frontend appelle directement les services sur leurs ports (8001..8005).

---

## Pile technique

FastAPI · **SQLModel** · PostgreSQL 16 · NATS (nats-py) · python-jose (JWT) · bcrypt ·
httpx (appels inter-services) · React 18 · React Router · Vite · nginx · Docker Compose.
