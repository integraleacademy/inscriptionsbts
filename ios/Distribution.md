# Intégrale Academy sur iPhone et iPad

Le projet partagé se trouve dans `ios/IntegraleAcademy.xcodeproj`. Le schéma est `IntegraleAcademy`, l’identifiant est `com.integraleacademy.campus` et la version minimale est iOS ou iPadOS 16.

## Envoyer la version à Apple

Sur un Mac équipé de Xcode 26 ou ultérieur, utiliser le compte de l’école dans **Xcode → Settings → Accounts**. Le paquet `envoi-app-store-mac` contient le projet Xcode, la commande d’envoi et les captures des deux simulateurs.

Ouvrir `Envoyer-App-Store.command` dans le dossier décompressé et confirmer l’envoi. La commande compile pour appareils, signe avec l’équipe du projet et demande à Xcode de transmettre l’archive à App Store Connect. Elle ne contient aucune clé et ne lance pas l’examen par Apple.

## Soumettre sur l’App Store

1. Une fois la version traitée, ouvrir **App Store Connect → Apps → Intégrale Academy → Distribution**, puis choisir le build reçu.
2. Vérifier les captures de l’accueil, du planning et du choix des espaces pour iPhone et iPad. Vérifier la fiche française, le classement d’âge, la confidentialité et les coordonnées de l’école. Renseigner les accès de test uniquement dans le formulaire privé prévu pour Apple.
3. Vérifier la disponibilité en France et les paramètres de sortie. Ajouter la version à l’examen et envoyer la soumission à Apple.
4. Avec `CAMPUS_STORE_LOOKUP_FR=1` sur Render, le portail vérifie la disponibilité dans le catalogue français d’Apple lors des visites, au maximum une fois par heure par processus en fonctionnement normal. Il ne transmet aucune donnée des visiteurs. Seule la fiche 6843347477 correspondant à `com.integraleacademy.campus` active les liens. Vérifier ensuite le bouton du portail étudiant depuis un navigateur extérieur à l’application. La variable historique `CAMPUS_APP_STORE_ID` est une dérogation manuelle et doit rester absente pour utiliser la détection.

## Accès de démonstration

Le lien « Compte de démonstration » se trouve sous chaque formulaire de connexion dans l’app. Le mot de passe aléatoire du profil de démonstration se saisit uniquement dans les champs privés d’App Review. Seule son empreinte SHA-256 est configurée dans `CAMPUS_VISIT_HASH` sur le serveur. Changer cette empreinte révoque les sessions de démonstration. La supprimer désactive la visite. Dans la visite simple, la carte « Spécimen » ne produit aucun pass et le scan reste sur l’appareil.

Depuis le 20 décembre 2026, « Activer les essais » dans l’onglet Espace permet d’exercer les fonctions du build 3 avec des données fictives. Chaque choix se limite à la session de démonstration. La visite simple reste disponible. La session expire après huit heures.

- Étudiant. Actualiser Accueil pour afficher le lien de test de Zoom. Dans Documents, « Tester Cartes Apple » propose un spécimen distinct, filigrané et signé par le service de l’école. La carte habituelle de démonstration garde sa mention dans l’onglet Ma carte.
- Justificatif. Utiliser uniquement une feuille blanche. Un envoi volontaire après confirmation appelle le validateur de la plateforme. Aucun enregistrement de pièce, demande réelle ou notification.
- Formateur et entreprise. La validation d’une note fictive et la simulation de l’appel restent dans la session formateur. L’entreprise consulte un autre exemple en lecture seule.
- Pour une soumission, décrire les limites de l’accès initial et les essais disponibles. Ne pas promettre l’accès aux dossiers réels, aux réunions privées, aux envois réels ou aux appels IA externes.

## Chiffrement

La version 1.0 utilise les services système Apple pour HTTPS, la protection des fichiers et l’empreinte locale du planning (CryptoKit). Elle n’embarque aucune autre bibliothèque de chiffrement. Réexaminer la valeur de `ITSAppUsesNonExemptEncryption` en cas de changement des dépendances ou des usages.

## Envoi manuel avec Xcode et test facultatif

1. Dans Xcode 26 ou ultérieur, ouvrir le projet et sélectionner l’équipe Apple Developer d’Intégrale Academy dans **Signing & Capabilities**.
2. Choisir le schéma **IntegraleAcademy** et la destination **Any iOS Device**. Pour un nouvel envoi d’une même version, augmenter le numéro **Build**.
3. Choisir **Product → Archive**. Dans **Organizer → Archives**, sélectionner l’archive, **Distribute App → App Store Connect → Upload**.
4. Dans **App Store Connect → Intégrale Academy → TestFlight**, attribuer la version traitée au groupe de test. Un groupe externe peut partager un lien après validation de la bêta par Apple.

L’automatisation du dépôt compile aussi le simulateur et une archive destinée aux appareils. L’archive téléchargeable dans GitHub Actions doit être signée par l’équipe Apple lors de la distribution. Les certificats et clés de signature restent en dehors du dépôt.

Un groupe interne TestFlight peut tester le build avant envoi en examen. La distribution aux étudiants se fait via l’App Store.

## Fiche française

**Nom**
Intégrale Academy

**Sous-titre**
Votre espace de formation

**Description**
Retrouvez votre espace Intégrale Academy sur iPhone et iPad avec votre compte de l’école.

L’accueil étudiant affiche le prochain cours, la salle et le nom du formateur. Pour les cours à distance, rejoignez la réunion Zoom dès que son lien est disponible. Consultez les devoirs à rendre, vos notes, les absences à justifier et vos documents avec vos identifiants habituels.

La carte d’étudiant des métiers s’affiche en plein écran. Passez du recto au verso, zoomez sur les informations ou ajoutez les deux faces à Cartes Apple sur un iPhone compatible. Pour justifier une absence, scannez les pages de votre document puis vérifiez le formulaire avant de l’envoyer.

Les formateurs retrouvent leurs cours et leur planning. Les étudiants et les formateurs peuvent activer une alerte lorsque l’app détecte qu’un cours a changé pendant les actualisations autorisées par iOS.

Les entreprises suivent les apprentis rattachés à leur compte depuis leur espace habituel.

**Catégorie**
Éducation

**Assistance et contact**
https://inscriptionsbts.onrender.com/application
ecole@integraleacademy.com

**Confidentialité**
https://inscriptionsbts.onrender.com/application/confidentialite

**Note pour la validation**
Les comptes sont attribués par l’école. Fournir à l’équipe de validation des accès de démonstration associés uniquement à des dossiers fictifs, par la rubrique privée App Review d’App Store Connect. Les notifications de planning sont locales et dépendent de l’actualisation en arrière-plan.
