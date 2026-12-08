# Documentation Technique : Automatisation Certificats HyperMetro (Huawei Dorado V6)

## 1. Contexte et Objectif
Ce projet remplace un script Bash monolithique de 2000 lignes par une application Web moderne et modulaire (Python/Flask + Tailwind CSS). L'objectif est d'automatiser intégralement la sécurisation des liens d'arbitrage (Quorum) pour une architecture Hyper-Metro sur des baies de stockage Huawei OceanStor Dorado V6, en générant et signant les certificats à la volée via un serveur Quorum conteneurisé (Docker `qsadmin`).

## 2. Architecture Globale
*   **Backend / Moteur :** Python 3 avec la librairie `requests` (programmation orientée objet via la classe `DoradoAPI`).
*   **Serveur Web :** Flask (API REST locale sur le port 5000).
*   **Frontend :** HTML/JS natif + Tailwind CSS, calqué sur l'UI officielle Huawei DeviceManager.
*   **PKI Locale :** Conteneur Docker `qsadmin` hébergeant la CA (Certificate Authority) racine.

---

## 3. Détail du Processus Cryptographique (Workflow API)

Le processus exécute une chaîne d'opérations critiques sans aucune intervention manuelle :

1.  **Authentification (POST `/sessions`) :** Récupération du `iBaseToken` et du `device_id`.
2.  **Génération (POST `/certificate/export`) :** Ordre donné à la baie de générer une clé privée et un CSR (Certificate Signing Request) de type 3 (HyperMetro).
3.  **Téléchargement (GET `/file/certificate`) :** Rapatriement du CSR en **binaire pur** pour éviter toute corruption des sauts de ligne par le système d'exploitation.
4.  **Signature (Docker) :** Interfaçage avec le conteneur Quorum pour signer le CSR via la CA racine locale, produisant un certificat signé `.crt`.
5.  **Importation (POST `/file/certificate`) :** Envoi du certificat signé et du certificat public de la CA vers la baie.
6.  **Activation (PUT `/certificate/active`) :** Validation finale par le système d'exploitation de la baie (vérification de la correspondance clé privée / clé publique).

---

## 4. Endpoints REST Huawei (Reverse-Engineering)

La documentation officielle de l'API Huawei étant incomplète, les endpoints exacts ont été isolés par ingénierie inverse (analyse des trames du navigateur).

### A. Export du CSR
*   **URL :** `POST /deviceManager/rest/{device_id}/certificate/export`
*   **Payload (JSON) :** `{"CERTIFICATE_TYPE": 3}`
*   **Comportement :** Ne retourne pas le fichier, mais un identifiant de chemin (`path`) pour le téléchargement.

### B. Téléchargement du fichier CSR
*   **URL :** `GET /deviceManager/rest/{device_id}/file/certificate`
*   **Paramètres :** `?path={ID_GENERE}&certificateType=3`
*   **Particularité :** Doit être impérativement lu et écrit en flux d'octets (`wb`) pour préserver l'intégrité cryptographique.

### C. Importation des Certificats (Le point critique)
*   **URL :** `POST /deviceManager/rest/{device_id}/file/certificate`
*   **Paramètres URL :** `?certificateType=3&fileName={NOM}&fileType=crt`
*   **En-têtes requis :** 
    *   `iBaseToken: {token}`
    *   `Accept: application/json`
    *   **Absence stricte** de l'en-tête `Content-Type: application/json`.
*   **Cookies requis :** `__IBASE_TOKEN__` et `__DEVICE_ID__`
*   **Format de requête :** `multipart/form-data` natif avec nom de champ de formulaire défini sur **`file[]`** (format tableau) et un type MIME spécifique (`application/x-x509-ca-cert`).

### D. Activation Finale
*   **URL :** `PUT /deviceManager/rest/{device_id}/certificate/active`
*   **Payload (JSON) :** `{"CERTIFICATE_TYPE": 3}`

---

## 5. Défis Techniques Rencontrés & Solutions Apportées

Durant le développement, l'API Nginx de la baie Huawei a opposé plusieurs rejets (Erreurs `-1`, `-401`, `50331651` ou échecs silencieux). Voici les contournements implémentés :

*   **Le Piège du JSON persistant (Erreur 50331651) :** La librairie Python `requests` forçait l'en-tête `Content-Type: application/json` enregistré dans la session globale.
    *   *Solution :* Extraction temporaire du `Content-Type` de la session (`headers.pop`) avant l'upload pour forcer Python à générer dynamiquement un en-tête `multipart/form-data` avec sa propre `boundary`.
*   **Le Rejet du "Chunked Encoding" (Échec Silencieux) :** Passer un pointeur de fichier ouvert (`with open(...) as f`) à la requête POST provoquait un envoi par morceaux (Chunked). Le serveur Nginx Huawei refusait le flux sans avertissement.
    *   *Solution :* Lecture préalable des certificats en mémoire vive (`f.read()`) pour que Python calcule et transmette l'en-tête `Content-Length` exact.
*   **La perte d'Autorisation (Erreur -401) :** L'endpoint `/file/` réclame l'authentification dans l'en-tête HTTP **ET** dans les cookies.
    *   *Solution :* Injection forcée des variables `__IBASE_TOKEN__` et `__DEVICE_ID__` dans le `CookieJar` de la session Python.
*   **Le Nom de Champ Caché :** L'API attendait une syntaxe PHP-like pour le binaire.
    *   *Solution :* Utilisation de la clé de dictionnaire `{"file[]": ...}` au lieu du nom standard `"file"`.

---

## 6. Interface Graphique (Frontend)

La surcouche Web a été développée pour offrir une expérience utilisateur (UX) fluide et centralisée :
*   Design System basé sur l'interface **Huawei DeviceManager** (Topologie Quorum Server au-dessus des noeuds Local et Remote).
*   Unification de la procédure : Un seul clic déploie la séquence cryptographique complète sur les deux baies l'une après l'autre.
*   Retours asynchrones (`fetch` JS) affichés dans une console intégrée reprenant le code couleur des terminaux (logs standard, alertes d'erreurs, succès).