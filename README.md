# Plateforme de gestion des BTS – Intégrale Academy

Flask app prête à déployer sur Render (disk persistant) pour gérer :
- Formulaire public de **pré‑inscription**
- Attribution **numéro de dossier** automatique (`2027BTSDDMM####`)
- **E-mails** automatiques (accusé de réception, validation, confirmation, reconfirmation)
- **Espace admin**: tableau, statuts, recherche, filtres, export CSV/JSON, PDF fiche, logs, étiquettes `APS / AUT OK / Chèque OK`
- **Upload** pièces justificatives

## Lancer en local
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
flask --app app run --debug
```
## Déploiement Render
- Connectez le repo, Render détecte `render.yaml`.
- Sur le service existant `inscriptionsbts`, les commits de `main` déclenchent le déploiement.
- Le service utilise `BREVO_API_KEY`, `SENDER_EMAIL`, `BASE_URL`, `SECRET_KEY`,
  `LOGIN_EMAIL` et `LOGIN_PASSWORD`. Les valeurs se configurent dans Render.
- Les données du service existant sont conservées sur son disque persistant `/data`.

## Campagne septembre 2027

- Ouverture publique : **1er décembre 2026 à 10 h Europe/Paris**, soit
  `2026-12-01T09:00:00Z`. Cette date est centralisée dans `campaign.py`.
- `/` présente uniquement la clôture 2026, un décompte synchronisé sur
  l’heure serveur et un lien calendrier. À l’ouverture, le bouton mène à
  `/candidature` (sept étapes, reprise par e-mail et récapitulatif).
- Les routes de création, de sauvegarde et de reprise sont bloquées côté
  serveur avant l’ouverture. L’aperçu `/candidature?preview=1` exige une
  session administrateur et désactive les envois dans l’interface.
- L’administration permet une suspension manuelle de la campagne 2027.
  L’ancien fichier de réglages 2026 ne modifie pas son calendrier.
- Une migration additive crée `candidats.rentree_annee` (2026 par défaut
  pour l’historique). Les nouveaux dossiers portent explicitement 2027.
  Les dossiers, fichiers, identifiants et liens historiques sont conservés.
- Les filtres, statistiques, exports et opérations groupées de l’administration
  utilisent la rentrée sélectionnée. Les certificats et messages suivent
  l’année du dossier, et les anciennes sessions APS ne sont plus proposées.

### Gestion des candidatures et aperçu

- La plateforme s’appelle « Plateforme de gestion des BTS ».
- Chaque ligne mène à `/admin/candidat/<id>` : informations modifiables,
  projet, documents, communications, historique et suivi. Les actions
  individuelles ne sont plus dispersées dans le tableau.
- Le menu se réduit sur ordinateur et conserve sa position après rechargement.
- Après connexion à `/admin`, « Aperçu du formulaire » ouvre les sept étapes
  sans saisie obligatoire. La case « Tester les contrôles de saisie » permet
  de vérifier les validations. Aucun dossier ne peut être envoyé en aperçu.
- La vérification NIR (clé, année, mois, sexe, Corse) fonctionne en direct et
  côté serveur. Les quatre groupes de profil et les contrôles de pièces du
  formulaire 2026 sont conservés. Les six pièces restent proposées.
- Les suggestions utilisent les communes de l’API Géo, le géocodage IGN et
  Photon pour les villes étrangères. Pays et nationalités sont proposés
  localement. En cas d’indisponibilité, la saisie manuelle reste possible.
- Les boutons et routes de synchronisation YPAREO NEO ont été supprimés.
  Les anciennes colonnes restent en base pour conserver les historiques ;
  aucune configuration de synchronisation n’est requise.

### Vérification

`python -m pytest -q tests test_gestionstagiaires_api.py`

Tests de la frontière horaire, des restrictions avant ouverture, des
brouillons, des justificatifs, des cohortes, des e-mails, des certificats
du NIR, des champs 2026 et des fiches candidat. Les envois externes sont simulés.
Le parcours a également été vérifié dans Chromium à 1440 et 390 px,
avec candidature complète, erreurs de validation, mineur/responsable légal,
reprise, suivi candidat, filtres, actualisation et menus d’administration.

## Catalogue de matières par diplôme

Une matière possède une fiche commune et peut être rattachée à plusieurs diplômes
(par exemple MOS et MCO). La page **Matières** permet de rechercher, filtrer par
diplôme et trier par nom, diplôme ou nombre de diplômes. Les coefficients,
objectifs, contenus, horaires scolaires et sources sont enregistrés séparément
pour chaque BTS dans la même fiche. Les champs **Volumes horaires annuels**
permettent aussi d’enregistrer les heures de 1re et de 2e année pour chaque BTS.
Ces valeurs facultatives préremplissent les nouvelles préparations du planning ;
elles ne sont jamais calculées à partir des horaires hebdomadaires du référentiel.

La fiche affiche les **Volumes des plannings existants**, modifiables par promotion
et par année. Le bouton d’application reporte les valeurs annuelles dans ces
champs, puis **Enregistrer les modifications** valide le tout. Un changement de
valeur par défaut seul conserve les budgets propres aux promotions. Les volumes
inférieurs aux cours déjà planifiés (y compris partagés), les modifications
concurrentes et les promotions archivées sont refusés sans enregistrement partiel.

Les tables `planning_subject_catalog` et `planning_subject_diplomas` portent ce
catalogue. La migration regroupe les anciens libellés identiques, reprend leurs
diplômes et leurs métadonnées, et conserve les données originales. Les anciennes
lignes de `planning_subjects` deviennent les préparations des plannings, liées
au catalogue par `planning_subject_catalog_links` : leurs identifiants,
formateurs, volumes annuels et cours sont inchangés. Une préparation reste propre
à sa promotion, et n’est pas créée automatiquement à l’import d’un référentiel.

Dans un planning, **Préparer une matière du catalogue** propose les matières du
BTS de la promotion. Le volume annuel est repris de la fiche pour l’année choisie ;
il reste adaptable avec le formateur ici, indépendamment
des autres promotions. La suppression d’une matière depuis le catalogue retire
aussi ses préparations sans cours, dans une seule transaction. Les cours (partagés,
passés ou hors période inclus), devoirs et évaluations bloquent la suppression ;
les plannings concernés sont indiqués avec un lien. Une matière préparée dans un
planning ne peut pas être détachée du diplôme concerné.

## Importer les matières depuis un référentiel officiel

Dans **Matières → Importer un référentiel**, choisir le diplôme et la session
d’examen, puis laisser l’assistant rechercher le BTS ou fournir un lien officiel
(Légifrance, ministère, académie, France compétences). L’analyse OpenAI s’effectue
en arrière-plan ; l’aperçu est disponible pendant 24 heures dans la même session
administrateur. Le BTS MOS propose le lien de l’arrêté du 2 mars 2020.

La connexion utilise `OPENAI_API_KEY` si cette variable est définie. Sinon,
l’administrateur peut enregistrer sa clé via **Paramètres → OpenAI**. Cette clé est
chiffrée en base avec une clé dérivée de `SECRET_KEY` (stable, au moins 20
caractères, distincte de la valeur de développement). Une rotation de
`SECRET_KEY` nécessite de saisir à nouveau la clé API. Aucune clé n’est renvoyée
au navigateur. L’API est facturée sur le projet OpenAI configuré, séparément de
ChatGPT. Le modèle par défaut est `gpt-5.5` ; `OPENAI_REFERENCE_MODEL` permet de
choisir un modèle compatible Responses, web_search, Structured Outputs et mode
arrière-plan. Le projet doit autoriser la création et la lecture de réponses.

Seuls l’intitulé/code du diplôme, la session d’examen, la date de consultation et
le lien officiel sont envoyés à OpenAI : aucune donnée d’étudiant, de formateur ou
de candidature. Le mode arrière-plan conserve une réponse chez le fournisseur
(`store=true`). Les résultats doivent référencer une URL officielle effectivement
retournée par la recherche ; les informations proposées restent à vérifier.

L’aperçu permet de cocher/décocher les matières et de modifier leurs noms,
coefficients, unités, objectifs, contenus, modalités d’examen et horaires
hebdomadaires. Les épreuves facultatives et les doublons sont décochés par défaut.
Les volumes annuels se complètent dans la fiche matière après l’import ; les
formateurs se choisissent dans chaque planning.
Les horaires scolaires ne sont jamais convertis en
volumes annuels d’apprentissage. Les données sont ajoutées uniquement lors de la
validation de la sélection, dans une transaction atomique et idempotente ; les
matières existantes ne sont pas écrasées. Une matière déjà présente pour un autre
diplôme est réutilisée et reçoit les informations du BTS analysé. Les métadonnées
et l’extraction originale sont conservées dans `planning_subject_diplomas` ; les
anciennes copies restent dans `planning_subject_details`. Elles restent éditables
par diplôme dans la fiche matière.

Les tests `tests/test_subject_references.py` simulent OpenAI et ne consomment
aucun crédit API. Le parcours navigateur simulé est couvert par
`tests/subject_references_frontend.cjs` (jsdom ; rendu automatique de la vraie page et catalogue de test associé).

Les paramètres OpenAI se trouvent dans **Paramètres → OpenAI** (`/admin/parametres`). La clé existante est conservée. Les résultats asynchrones demandent la liste complète des sources à chaque récupération ; une matière non sourcée reste visible mais ne bloque pas les autres. Les textes générés trop longs sont abrégés dans les champs, avec leur version intégrale consultable avant et après l’import. Les anciennes analyses bloquées par le contrôle des sources ou des textes peuvent être récupérées en rouvrant l’import dans la même session, pendant 24 heures, sans nouvelle génération.


## Carte étudiante depuis une fiche BTS

Dans **Fiche candidat → Documents → Carte étudiante**, prévisualiser ou générer
le PDF avec l’identité, la date de naissance et la photo cadrée de la fiche.
Les dates proposées couvrent l’année scolaire courante dans la promotion de
deux ans de l’étudiant ; elles restent modifiables avant chaque génération.
L’adresse de l’établissement suit le parcours : Puget pour le présentiel,
Paris pour le distanciel, comme les certificats de scolarité.

Le modèle fourni `Carte Etudiante-Bureautique.pdf` est conservé sans modification
dans `assets/student_cards/carte_etudiante_original.pdf`. Les champs proviennent
du modèle de saisie numérique fourni en parallèle. Le PDF est statique et prêt
à imprimer, sans formulaire interactif, et la signature du titulaire est laissée
vierge. Le PDF est prévu pour une imprimante à badges : deux pages au format
original 86 × 54 mm, une face par page, sans feuille A4, marges ajoutées, consignes
ni repères de découpe. Les anciens liens avec `format=a4` génèrent également ce
format badge. Le pilote de l’imprimante conserve la gestion du retournement.
La photo enregistrée est insérée sans recadrage supplémentaire. La génération
est réservée aux administrateurs, sans envoi ni modification de l’étiquette
« Carte étudiante envoyée ». Aucun PDF nominatif n’est stocké dans les fichiers
publics. Les informations ou photos manquantes sont signalées avant impression.

Validation : `python -m pytest -q tests/test_student_cards.py tests/test_candidate_editor.py`.

## Espace entreprise et assiduité

- **Connexion → Espace entreprise** (`/entreprise/connexion`) : compte distinct
  de l’étudiant, du formateur et de l’équipe. Onglets **Mes alternants**,
  **Planning**, **Notes et bulletins**, **Absences et retards**.
- Dans **Entreprises** (`/admin/entreprises`), créer l’entreprise et son contact,
  rattacher les étudiants confirmés, définir la période de rattachement et le
  tuteur, puis cliquer sur **Envoyer l’invitation**. La création et le rattachement
  n’envoient aucun e-mail. Une adresse correspond à un compte entreprise.
- L’activation permet de choisir un mot de passe (12 caractères minimum). Les
  liens sont à usage unique : 72 h pour l’activation, 30 min pour un compte déjà
  activé. Récupération de mot de passe, limitation des tentatives, jetons CSRF,
  sessions de 8 h liées à la version du compte et pages privées sans traceurs.
  Changer l’e-mail exige une nouvelle invitation. Désactiver le compte révoque
  immédiatement ses sessions et invitations. Aucune configuration supplémentaire
  à `SECRET_KEY`, `BASE_URL` et l’envoi de mail existants n’est nécessaire.
- Un étudiant ne peut être rattaché qu’à une entreprise à la fois. Pour le
  transférer, retirer l’ancien rattachement puis créer le nouveau avec sa date
  de début. Le retrait coupe immédiatement la visibilité. La date de fin ferme
  l’accès à l’alternant à son expiration. Les inscriptions annulées sont exclues.
- Le planning provient de la promotion actuellement affectée : cours, matières,
  salles, formateurs, jours école/entreprise, vacances et fermetures. Export PDF
  hebdomadaire. Les cours hors période de rattachement sont masqués, y compris
  dans ce PDF. Aucun horaire de travail en entreprise n’est déduit.
- Dès le début du contrat, l’entreprise voit les notes publiées et l’assiduité
  depuis le 1er septembre de l’année scolaire en cours, même avant le contrat.
  Elle conserve l’accès aux périodes antérieures couvertes par ce contrat.
  Le serveur détermine la rentrée à la date de consultation, en heure de Paris.
  Choisir un autre mois ou semestre ne modifie pas cette limite.
  Le cumul de rentrée associe l’historique NetYParéo et les appels enregistrés
  à compter du 1er janvier 2027, sans compter deux fois un événement.
- **Absences et retards** (`/admin/assiduite`) permet à l’équipe de saisir un
  événement constaté, sa date, son créneau et son justificatif (en attente,
  justifié, non justifié), puis de le corriger ou le retirer. Le registre est
  initialement vide ; il ne constitue ni un système d’émargement ni un taux de
  présence. Les créneaux en double, chevauchants, inversés ou futurs sont rejetés.
  Les mises à jour concurrentes sont détectées. L’historique technique conserve
  les corrections ; les justificatifs médicaux et motifs privés ne sont pas
  recueillis dans ce registre ni exposés à l’entreprise.
- Le compte entreprise peut filtrer le relevé mensuel par alternant et l’exporter
  en CSV (UTF-8, point-virgule, cellules protégées contre les formules). Les accès
  sont revérifiés côté serveur pour chaque page et chaque téléchargement.
- Schéma SQLite additif, sans modification des comptes ou dossiers existants :
  `companies`, `company_students`, `company_tokens`, `company_requests`,
  `student_attendance`, `company_audit`. Données conservées sur le disque existant.

Validation : `python -m pytest -q tests/test_company_portal.py`. Les e-mails sont
simulés dans les tests, avec vérifications de cloisonnement entre entreprises,
CSRF, activation/récupération, révocation, limites temporelles, exports,
chevauchements et corrections du registre.

### Recherche et import d’une entreprise par SIRET

Dans **Ajouter une entreprise**, ou dans **Informations et coordonnées de
l’entreprise** sur une fiche existante, saisir les 14 chiffres du SIRET. Après
l’aperçu, **Importer ces informations** remplit les champs ; **Créer l’espace
entreprise** ou **Enregistrer** conserve les données. Aucun envoi d’invitation
n’est déclenché par la recherche ou l’import. Le contact, l’e-mail de connexion
et le téléphone doivent être saisis par l’équipe.

La recherche côté serveur utilise l’[API publique de l’Annuaire des entreprises](https://recherche-entreprises.api.gouv.fr/docs/),
sans clé ni abonnement supplémentaire. Seul le SIRET est envoyé. L’établissement
doit correspondre exactement ; l’adresse du siège ne remplace jamais celle d’un
établissement secondaire. Une fermeture est signalée. Les données non diffusables
ne sont pas importées. Une indisponibilité laisse la saisie manuelle accessible.

L’import comprend les données administratives disponibles : nom, raison sociale,
enseigne, SIREN/SIRET, adresse, forme juridique, activité APE/NAF et libellé,
état administratif, dates de création, effectifs et année de référence, TVA,
conventions collectives, dirigeants (noms et fonctions), siège et informations
d’organisme de formation lorsqu’elles existent. Les champs d’identification et
d’adresse restent modifiables. Un relevé des informations officielles conserve
la source et la date de consultation. Il est supprimé si le SIRET change sans
nouvel import. Les dates de naissance des dirigeants ne sont pas recueillies.

La prévisualisation signée expire après deux heures. Les données ne sont
enregistrées qu’avec le formulaire, soumis aux protections administrateur, CSRF
et version existantes. La migration ajoute des colonnes à `companies` sans
modifier les comptes, mots de passe ou rattachements.

`reference_data/company_nomenclatures.json` contient les libellés publics de
l’[Annuaire des entreprises](https://github.com/annuaire-entreprises-data-gouv-fr/site/tree/main/src/utils/helpers/formatting/metadata)
(catégories juridiques, NAF rév. 2 et NAF 2025 ; consultés le 25 octobre 2026).
Les codes inconnus restent affichés. La NAF 2025 est utilisée pour les libellés
de l’activité principale à partir de 2027.

Tests : `tests/test_company_registry.py` (API simulée, établissement exact,
permissions, erreurs et persistance) et `tests/company_registry_frontend.cjs`
(jsdom, prend le chemin d’une page admin rendue ; recherche différée, réponse
obsolète, import explicite et conservation du contact).

### Présentation de l’accès entreprise

Les pages de connexion, récupération et activation utilisent les composants
et les thèmes quotidiens des accès étudiant/formateur (`daily-login.css`).
Les trois espaces reprennent les illustrations BTS du site officiel Intégrale Academy.
Les étudiants et les formateurs ont chacun sept scènes hebdomadaires. L’espace
entreprise utilise la scène du BTS GPME consacrée au planning avec la tutrice.

### Administration des entreprises

L’annuaire propose une recherche (nom, contact, ville, SIRET), des filtres d’accès,
un tri et une pagination de 20 entreprises. La création dispose de sa propre page.
Les fiches se répartissent en cinq onglets : vue d’ensemble, coordonnées, données
officielles, alternants et accès. Les onglets fonctionnent avec des liens directs
et préservent les champs saisis lors des changements d’onglet en JavaScript.
L’import SIRET reste explicite, signé et limité aux données de l’entreprise.

Tests complémentaires : `tests/test_company_workspace.py` (routes, filtres,
comptages, pagination, autorisations et validation), `tests/company_admin_frontend.cjs`
(jsdom, prend une fiche entreprise rendue ; clavier, historique, conservation
des champs et protection des modifications non enregistrées).


## Espace formateur : appel, cahier de texte, documents et évaluations

**Mes cours** (`/formateur/pedagogie`) et chaque carte du planning ouvrent
la fiche du cours. Les trois onglets conservent leurs saisies au changement
d’onglet ; une sortie avec des modifications non enregistrées est signalée.

- **Appel** : étudiants confirmés de toutes les promotions autorisées du cours,
  présents en vert par défaut à l’écran. L’appel n’est enregistré qu’après
  validation explicite. Le serveur autorise les écritures entre le début inclus
  et la fin exclue du cours, en Europe/Paris. Retard orange avec minutes entières
  obligatoires ; absence rouge. La validation est atomique et versionnée. Les
  absences/retards alimentent le registre `student_attendance` déjà utilisé par
  l’administration et les entreprises. Une correction de l’équipe n’est jamais
  écrasée silencieusement par le formateur.
- **Rappel SMS** : mobile renseigné dans la fiche administrateur (Compte) ou
  dans Mes cours du formateur. Le service contrôle les cours toutes les
  30 secondes et envoie un rappel dès début + 1 h si le cours est toujours en
  cours, l’appel non validé, le compte actif et la liste non vide. Les cours
  terminés, supprimés ou sans mobile ne déclenchent aucun envoi. Les claims
  SQLite survivent aux redémarrages et empêchent deux workers d’envoyer le même
  rappel. Une réponse réseau ambiguë n’est pas réessayée automatiquement ; les
  états `blocked`, `unknown`, `sending`, `sent` sont conservés pour diagnostic.
  Le transport réutilise `BREVO_API_KEY`, via `/v3/transactionalSMS/send`, avec
  délais réseau bornés et sans journaliser le mobile, le message ou la clé.
- **Cahier de texte** : thèmes structurés dans le champ `curriculum_topics` du
  catalogue (un intitulé complet par ligne), pour la matière et le diplôme.
  Les quatre blocs professionnels du BTS MOS disposent des intitulés du tableau
  de synthèse officiel de l’arrêté du 2 mars 2020. Le descriptif n’est jamais
  découpé automatiquement en thèmes. Aucun thème officiel
  n’est inventé si le référentiel manque. Le texte est partagé avec les étudiants
  après enregistrement. L’assistant propose un brouillon à relire, applicable
  explicitement puis enregistrable.
  Il utilise la clé OpenAI des Paramètres, `OPENAI_PEDAGOGY_MODEL` (par défaut
  `gpt-4.1-mini`), Responses avec `store=false`, sans envoi de liste d’élèves,
  notes ou présences. Les indications saisies restent à la charge du formateur.
  Limite persistante de 10 demandes par formateur en 10 minutes.
- **Documents** : PDF, DOCX, PPTX, XLSX, TXT, PNG, JPEG et WebP ; contenu contrôlé,
  20 Mo par fichier et 100 Mo par cours. Stockage privé sur le disque existant
  dans `uploads/teaching`, identifiants aléatoires et téléchargement en pièce
  jointe après revalidation de la session et de l’accès au cours.
- **Devoirs et notes** (`/formateur/devoirs-notes`) est le seul espace de saisie
  des notes. Le formateur choisit une promotion et une matière qui lui est
  affectée à la date du devoir, même sans cours programmé ce jour-là.
  Les devoirs existants conservent leurs identifiants et notes. Leurs liens à
  la promotion et à la matière sont copiés une seule fois dans
  `teaching_homework_groups`, indépendamment des suppressions de cours.
  Seul le créateur peut modifier ses évaluations dans ses promotions actives.
  Il fixe les consignes, l’échéance, le barème et le coefficient du devoir.
  Il peut noter un zéro, indiquer une absence, une dispense ou une note en
  attente, et ajouter un commentaire facultatif sur le devoir. Un brouillon
  reste privé jusqu’à sa publication. Les étudiants consultent uniquement
  leurs propres notes publiées dans **Mes résultats** (`/espace/resultats`),
  par semestre et par matière. Les consignes et les échéances restent dans
  **Mes devoirs** (`/espace/devoirs-notes`). Le relevé PDF suit les notes
  publiées sur la même période que celle affichée à l’écran.
  Seuls le bulletin et les appréciations du semestre attendent la publication
  par la direction. Le retrait du bulletin laisse le relevé accessible.
- **Historique NetYParéo** — les notes de rentrée 2026–2027 sont lues pour
  l'inscription active de l'étudiant dans sa promotion. Elles complètent
  sa moyenne d'accueil, ses résultats et son relevé PDF. Une fois le contrat commencé,
  l’entreprise peut consulter les notes et le relevé depuis la rentrée. Un bulletin
  doit être publié par la direction pour cette entreprise et toutes les notes
  du document doivent être comprises dans la période du contrat.
  Les dossiers annulés restent consultables uniquement dans l'administration.
- **Appréciations** (`/formateur/appreciations`) permet de rédiger le texte du
  bulletin par étudiant, matière et semestre, même avant la première note.
  Les notes publiées et les moyennes sont visibles en lecture seule. La saisie
  peut se faire en plusieurs fois. Une modification concurrente du même texte
  est signalée avant enregistrement.
- **Navigation** regroupe Accueil, Planning, Indisponibilités, Cours, Devoirs
  et notes et Appréciations. Les mois du calendrier d’indisponibilités et du
  sélecteur portent aussi leur année.
- **Connexion étudiant** : nom de famille ou e-mail et mot de passe personnel.
  Les connexions réussies ne consomment pas le quota de tentatives échouées.
  Les mots de passe existants sont conservés ; homonymie et limitation ont des
  messages distincts. Les journaux de connexion contiennent uniquement le résultat
  (`success`, `invalid`, `ambiguous`, `limited`), sans identifiant ni mot de passe.

Schéma additif `teaching_*` ; aucun compte, cours ni fichier existant supprimé.
Le worker démarre dans le processus servant `python app.py` sur Render et dispose
également d’un démarrage sur première requête pour WSGI. En test, aucun thread ni
SMS réel ; `TEACHING_REMINDER_WORKER_DISABLED=1` désactive explicitement le worker.
Les tests simulent les fournisseurs OpenAI et Brevo :
`python -m pytest -q tests/test_teaching.py`.

## Pense-bêtes personnels

Sur l’accueil des espaces étudiant, formateur et entreprise, le bloc déplaçable
**Mes pense-bêtes** regroupe les notes de couleur, les tâches à cocher et les
rappels. Chaque compte retrouve ses éléments sur ses appareils. Les aperçus
administratifs ne donnent aucun accès à ces éléments. Les profils fictifs
utilisent leur propre base de test.

Les rappels suivent l’heure réelle de Paris, y compris dans les profils fictifs.
Une alerte s’affiche dans l’espace à l’échéance ou à son ouverture suivante.
L’utilisateur peut la reporter de dix minutes ou cocher la tâche terminée.
Aucun e-mail ou SMS n’est envoyé.

## Espace étudiant : absences, justificatifs et entreprise

Un seul menu commun aux pages connectées : Accueil, Mon planning, Mes cours,
Mes résultats, Mes devoirs, Mes absences, Mon entreprise, Mon compte et déconnexion.
L’accueil présente les cours et les demandes à compléter ou en traitement.

- `/espace/absences` présente toutes les absences et tous les retards enregistrés,
  sur toutes les périodes et tous les dossiers associés au compte connecté.
  L'historique NetYParéo de l'inscription en cours apparaît dans une section
  en lecture seule. Pendant le contrat, l’entreprise peut consulter les événements
  de ses alternants depuis la rentrée de l’année en cours. Les compteurs
  distinguent les absences justifiées, injustifiées et en attente, en nombre
  et en durée. Les retards et départs anticipés sont comptés séparément.
  Les appels et demandes de justificatifs commencent le 1er janvier 2027.
  Les événements issus des nouveaux appels peuvent être filtrés par mois et
  statut. Chacun permet un dépôt de pièces et
  un message : « En cours de traitement », puis « Justifiée », « Refusée »
  ou « À compléter ». Un complément relance le traitement, avec historique.
- `/espace/absences/justifier` permet de cocher une période (bornes incluses,
  même entre deux mois/années), puis d’ajuster jusqu’à 200 événements.
  Un motif et un dépôt de pièces couvrent toute la sélection ; une seule demande
  apparaît dans la file administrative. Un complément ou une décision s’applique
  à tous les événements liés. Les événements ayant déjà une demande sont suivis
  dans celle-ci et ne peuvent pas être envoyés une deuxième fois.
- `/admin/assiduite/justificatifs` est la file de traitement de l’équipe,
  accessible depuis le registre d’assiduité avec le nombre de demandes en
  attente. Le refus et la demande de complément exigent une réponse écrite.
  La qualification est synchronisée avec le registre et la projection entreprise ;
  les motifs, échanges et pièces ne sont jamais ajoutés au portail employeur.
- Les catégories et pièces attendues sont regroupées dans `absence_reasons.py`,
  à partir du guide Occitanie fourni par le client (lien dans l’interface).
  Aucune qualification automatique : les anciennes durées de congés et règles
  ICF du guide ne sont pas reproduites. L’équipe vérifie le droit applicable.
  Le motif fréquent « Présence en entreprise pendant les cours » est proposé
  en premier : le planning de l’entreprise avec nom, dates et horaires est requis.
  Passer d’un autre motif à celui-ci exige une nouvelle pièce, même si un autre
  document est déjà joint. Le dépôt reste soumis au traitement de l’équipe.
- `/espace/entreprise` affiche le rattachement actuel du dossier : entreprise,
  dates, tuteur, établissement et contact. L’absence de rattachement est explicite.
- Les documents PDF, JPEG, PNG et WebP sont contrôlés côté serveur : 10 Mo par
  fichier, 5 pièces et 20 Mo par demande. Stockage privé persistant dans
  `DATA_DIR/absence-justifications`, hors nettoyage des dossiers `uploads`.
  Téléchargement après contrôle de session, de version et d’appartenance.
  Les liens historiques de dossier seuls n’ouvrent pas ces nouvelles données.
- Schéma additif `absence_requests`, `absence_request_events`, `absence_files`, `absence_history` ;
  les anciennes demandes unitaires sont rattachées automatiquement, sans modifier
  leurs identifiants ni dupliquer leurs documents. Les pièces sont stockées une
  seule fois par demande, indépendamment du nombre d’événements. La suppression
  d’un événement ne retire pas les pièces des autres événements de la demande ;
  transactions et versions protègent les envois et décisions concurrents.
  Une correction de la période d’un événement rouvre l’examen ; un événement
  accompagné d’un justificatif ne peut pas être réattribué à un autre étudiant.

Validation : `python -m pytest -q tests/test_student_workspace.py`.

Le calendrier d’indisponibilités ouvre les mois restants de l’année en cours.
Les mois antérieurs restent consultables avec « Toute l’année » ; les dates
passées sont grisées et leur restriction est explicitement expliquée.

## Inscriptions, suivi étudiant et messagerie

- **Candidatures** (`/admin`) contient les dossiers hors `confirmee` et
  `reconfirmee`. **Inscriptions** (`/admin/inscriptions`) réunit ces deux statuts,
  toutes rentrées par défaut, avec recherche, filtres BTS/modalité/promotion/
  contrat/rentrée et affectation individuelle ou groupée. Une affectation est
  atomique et vérifie le BTS et la rentrée d’origine pour chaque étudiant.
  L’indicateur de contrat reflète les contrats OPCO rattachés, sans déduire
  l’existence d’un contrat de la seule présence d’une entreprise.
- La recherche en haut de chaque page d’administration retrouve les étudiants
  de toutes les rentrées et les fonctions de l’application (`Ctrl/⌘ K`). Elle
  exige une session administrateur. Les listes affichent la modalité de suivi,
  y compris l’appel, les notes, les entreprises et les destinataires des messages.
- Les fiches proposent **Assiduité** (événements, justificatifs et accès à leur
  traitement), **Pédagogie** (évaluations, notes, appréciations et moyenne
  pondérée sur 20) et **Londres** pour le présentiel. Le suivi Londres utilise
  les mêmes inscriptions que la page voyage ; aucun dossier parallèle.
- **Messagerie** (`/admin/messagerie`) prépare un e-mail ou un SMS pour les
  inscrits, une sélection de promotions, les formateurs actifs, les entreprises
  ou tous ces groupes. Les coordonnées invalides sont signalées et les doublons
  retirés par canal. L’aperçu fige le contenu et les destinataires pendant
  15 minutes avant le premier envoi. Chaque destinataire reçoit un message
  individuel, sans copie collective. Le modèle e-mail inclut le logo et un
  bouton facultatif. L’envoi réutilise Brevo et le crédit SMS du compte.
- Les tables additives `school_messages` et `school_message_recipients`
  conservent l’aperçu, les destinataires et les résultats. Chaque livraison est
  réclamée en transaction avant l’appel au fournisseur. Un destinataire déjà
  traité n’est jamais renvoyé automatiquement, même en cas de double clic ou
  de réponse réseau incertaine. La page reste ouverte pendant les envois ;
  l’historique permet de reprendre les destinataires restants dans la même
  session. « Envoyé » signifie accepté par le fournisseur, pas nécessairement lu.
- La messagerie et le compositeur de la fiche étudiante proposent les mêmes
  **Signature CRM** (bandeau bleu) et **Courrier personnel**,
  avec les expéditeurs Clément VAILLANT et Aurélie BAYARD-CHAUSSEZ. Leur nom, adresse
  d’envoi, adresse de réponse, fonction et memoji rond sont liés au choix effectué.
  L’identité et le HTML sont figés ensemble dans l’aperçu (`sender_json`, migration
  additive) ; les aperçus historiques conservent leur identité d’origine.
  Les memojis proviennent des visuels existants de l’école :
  `static/admissions/aurelie.webp` et le visuel public de Clément sur
  `https://www.integraleconnect.com/static/images/connect-home/clement-memoji.png`.
  Les copies PNG sont servies localement pour les clients de messagerie.
  Le logo, les titres et le bouton sont centrés. Le texte et la signature sont
  alignés à gauche, avec le memoji à côté des coordonnées. Une phrase en
  italique à empattements, inspirée de la brochure BTS, peut être personnalisée
  ou retirée. Le pied de page reprend intégralement les mentions du modèle CRM.
- **Rédiger avec l’IA**, disponible dans les deux compositeurs e-mail, prépare
  un objet et un texte à partir d’une consigne ou du brouillon existant.
  « Utiliser cette proposition » remplit les champs modifiables et invalide
  l’ancien aperçu. La génération ne crée aucun envoi : la prévisualisation puis
  la confirmation d’envoi restent nécessaires. Les expéditeurs, présentations,
  pièces jointes et boutons restent sous le contrôle de l’administrateur.
  La connexion réutilise `OPENAI_API_KEY` ou la clé chiffrée des Paramètres.
  `OPENAI_MAIL_MODEL` permet de remplacer le modèle par défaut `gpt-4.1-mini`.
  L’API reçoit la consigne et le brouillon, le prénom/BTS/modalité sur une fiche,
  ou les types et le nombre de destinataires pour un groupe ; ni l’annuaire,
  ni les pièces jointes, ni l’historique du dossier ne sont transmis.
  Les appels utilisent `store=false` et la table additive `message_ai_usage`
  limite une session à 10 demandes en 10 minutes, pour les deux écrans réunis.
- Les identités structurées s’affichent au format **Prénom NOM**, accents et
  prénoms composés conservés. Python, Jinja et JavaScript suivent la même règle,
  également appliquée aux initiales, listes, recherches et documents générés.
- La barre d’administration reste visible au défilement. Le menu réduit affiche
  le nom de chaque rubrique au survol et au focus clavier. Le menu mobile se
  positionne sous la hauteur réelle de la barre et se ferme avec Échap.
- **Communication → Envoyer l’accès à l’espace étudiant** ouvre un e-mail
  prérempli avec aperçu, bouton de connexion et explications de première
  connexion/récupération. L’envoi ne modifie aucun mot de passe.
- Le champ **Lien Zoom de ce cours** appartient à `planning_courses.zoom_url`.
  Seuls les liens HTTPS Zoom sont admis. Les duplications de cours et de semaines, ainsi que les répétitions,
  conservent le lien. Il reste modifiable indépendamment sur chaque cours. Les étudiants en
  distanciel le retrouvent dans leur planning et leur cours ; les réponses
  destinées au présentiel et aux entreprises ne contiennent pas le lien.
- Planning et Mes cours affichent Présent, Absent ou En retard selon l’appel
  enregistré et les corrections du registre. Sans appel, la présence n’est pas
  présumée. Le guide des motifs est intégré à `/espace/absences/guide`, protégé
  par la connexion et organisé par situation/document attendu.

Vérifications : `tests/test_campus_workspace.py`, ajout de couverture Zoom dans
`tests/test_planning.py`, tests de régression des espaces existants. Le parcours
Chromium à 1440 et 390 px couvre recherche, affectation, fiches, suivi Londres,
aperçus et envois simulés, présence, confidentialité Zoom et guide des absences.
Aucun e-mail ou SMS réel n’est envoyé par les tests.


## Reprise d’un planning Yparéo

Dans **Planning**, choisir la promotion et son année, puis **Importer un planning**.
L’assistant accepte les PDF texte « Planning groupe » hebdomadaires Yparéo
(10 Mo, 100 pages et 500 cours au maximum). Il lit les horaires sur la grille et
vérifie chaque total hebdomadaire. Un PDF scanné, ambigu ou différent est refusé
sans écriture. Les matières tronquées et les initiales des formateurs font
l’objet de correspondances à vérifier ; les matières de l’année, le catalogue
du BTS de la promotion et les fiches actives des formateurs sont proposés.

Un planning vide peut être importé directement, sans préparer ses matières au
préalable. Les matières du catalogue sélectionnées sont préparées uniquement
avec les cours retenus à la validation. Le volume annuel est repris du catalogue
pour l’année d’étude concernée et affiché sans ressaisie ; seuls les volumes
manquants sont à compléter dans l’import. Pour une promotion couvrant deux ans,
le numéro de l’année du planning détermine le volume à reprendre, même si son
niveau courant est déjà « 2e année ». Une promotion limitée à la deuxième année
conserve son niveau de deuxième année.
Plusieurs libellés du PDF associés à une même matière partagent une seule
préparation et le même budget. L’aperçu indique les préparations à créer, sans
les enregistrer. Les budgets et formateurs des préparations existantes restent
inchangés, y compris lorsqu’une préparation est créée entre l’aperçu et l’import.
Les petits badges de séance encadrés dans le PDF (C, T, TD) ne font pas partie
du nom de la matière. Ils ne créent pas de correspondance supplémentaire ; les
lettres faisant réellement partie d’un intitulé sont conservées.

Chaque matière du PDF dispose de son propre choix de formateur, sur la même
ligne que la matière du planning. Ce choix s’applique à tous les cours importés
de cette matière ; deux matières peuvent donc recevoir des formateurs différents
même si elles partageaient un formateur dans Yparéo. Les noms du PDF restent
visibles pour vérification. Si plusieurs formateurs sont repérés pour une même
matière, aucun n’est présélectionné et l’écran signale leur remplacement par le
formateur choisi. Les fiches matières existantes ne sont pas modifiées.

Le choix propose tous les formateurs actifs, y compris ceux qui ne sont pas
encore rattachés à la promotion. Leur future affectation et l’accès à la promotion
sont signalés sur la ligne puis dans l’aperçu. Seuls les formateurs des cours
effectivement sélectionnés et ajoutés sont affectés lors de la validation, dans
la même transaction que les cours. L’analyse et l’aperçu n’accordent aucun accès.
Une affectation retirée depuis l’aperçu ne peut pas être rétablie sans avoir été
annoncée dans cet aperçu. Les autres promotions du formateur sont conservées.

Les formateurs absents sont proposés à la création avec leur nom et leur prénom
ou initiale du PDF. Les champs restent modifiables et l’e-mail est facultatif.
Une même personne utilisée dans plusieurs matières n’a qu’une fiche à compléter.
Les homonymes ambigus et les comptes désactivés ne déclenchent pas de création
automatique. Les fiches, affectations et cours sélectionnés sont enregistrés dans
la même transaction ; les doublons et créations concurrentes sont revérifiés.
Un aperçu abandonné, un cours décoché ou un import refusé ne crée aucune fiche.
Aucun accès n’est envoyé automatiquement. Sans e-mail, la fiche reste utilisable
dans le planning et affiche « E-mail à renseigner » ; les coordonnées peuvent
être complétées dans la fiche formateur avant l’envoi des accès.

La colonne e-mail accepte désormais NULL, tout en conservant l’unicité des
adresses renseignées. La migration transactionnelle conserve les identités,
hashes de mots de passe, versions, index et déclencheurs de la table existante.

L’analyse et l’aperçu n’ajoutent aucun cours. Le récapitulatif distingue les cours
prêts, les doublons et les conflits. L’administrateur coche les cours à reprendre
et confirme l’import. Les jours fériés, indisponibilités, réservations de salle,
chevauchements et volumes annuels sont contrôlés une nouvelle fois dans une
transaction SQLite. L’import ne remplace pas de cours et ne modifie aucun volume
annuel. La création de journées école est une option explicite ; seules les dates
des cours sélectionnés sont concernées, jamais les semaines vides du PDF.
Les autres années restent indépendantes. Les aperçus signés sont liés à la
session, expirent après 30 minutes et ne conservent pas le PDF sur le serveur.

Validation : `python -m pytest -q tests/test_planning_import.py`.

### Documents dans l’espace étudiant

La rubrique `/espace/documents`, accessible dans le menu et depuis l’accueil,
propose la première page du certificat de scolarité en PDF, ouverte dans un
nouvel onglet sans téléchargement automatique, et
les images PNG recto-verso de la carte étudiante (aperçu, agrandissement et
téléchargement). Les modèles administratifs sont réutilisés avec les données
du dossier, le parcours, la promotion et le cadrage de photo enregistrés.

Chaque accès exige une session étudiante valide, un mot de passe personnalisé
et l’appartenance au dossier courant. Les identifiants et dates ne sont pas
modifiables par l’URL. Les réponses, y compris les erreurs, sont privées et
non mises en cache. Une inscription non confirmée ou annulée n’autorise pas
l’émission de ces documents. Une photo ou des informations manquantes affichent
un message pour contacter l’école, sans empêcher l’accès à l’autre document.
Consulter les documents n’envoie aucune notification et ne modifie pas les
indicateurs d’envoi ou d’impression administratifs.

Validation : `python -m pytest -q tests/test_student_documents.py tests/test_student_cards.py tests/test_candidate_access.py tests/test_student_home_planning.py`.

L’administration peut ajouter ou remplacer une photo JPG/PNG de 10 Mo maximum
depuis le bouton sous le portrait de la fiche étudiant. Le fichier est validé et
réencodé sans métadonnées, son orientation est conservée et les anciennes photos
restent stockées. Le précédent cadrage est réinitialisé ; le nouveau portrait est
immédiatement disponible pour la fiche et la carte étudiante. L’accès exige la
session administrateur et le jeton CSRF, sans envoi de message à l’étudiant.

Validation complémentaire : `python -m pytest -q tests/test_candidate_photo_upload.py tests/test_candidate_editor.py`.

### Convention Londres — parcours automatique

La fiche étudiant présente trois rubriques Londres : Convention, Le séjour et
Documents. « Préparer et envoyer la convention » relit les fiches étudiant,
entreprise rattachée et contrat OPCO correspondant, produit les versions PDF et
Word, puis autorise un envoi Yousign en arrière-plan. Les anciens champs manuels
Londres ne servent pas de source pour l’identité ou l’entreprise. Les informations
manquantes renvoient vers la fiche à compléter. Aucun destinataire n’est déduit
d’une entreprise non rattachée.

Chaque nouveau signataire utilise `otp_sms` et un mobile international ; l’e-mail
sert à transmettre le lien d’invitation. Le représentant légal est inclus pour
les mineurs. Les anciennes demandes ouvertes conservent leur suivi : pour changer
leur authentification, les annuler puis lancer le nouveau parcours. Les documents
archivés conservent leurs fichiers et leurs zones de signature d’origine.

Le worker utilise les points de reprise de `london_mobility_signatures`, un verrou
par candidat et un identifiant externe unique. Le polling reprend les demandes
automatiques autorisées après un redémarrage ; une mutation ambiguë est réconciliée
avant toute reprise. Les sources sont revérifiées avant activation. Le PDF signé
n’est archivé qu’après confirmation de chaque signature. Une notification durable
par version apparaît alors dans le menu Voyage à Londres et peut être marquée lue
sur la page du voyage.

Le modèle du 29 octobre 2026 comporte six pages PDF et conserve le texte des
articles, l’annexe pédagogique et les visuels de signature du modèle original.
Les tests `test_london_automatic.py` utilisent exclusivement des données fictives
et un faux fournisseur. Le workflow London vérifie aussi le clic, la modale,
les trois rubriques et les notifications en Chromium à 1440 et 390 pixels.
