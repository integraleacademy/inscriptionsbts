# Intégrale Academy sur iPhone et iPad

Le projet partagé se trouve dans `ios/IntegraleAcademy.xcodeproj`. Le schéma est `IntegraleAcademy`, l’identifiant est `com.integraleacademy.campus` et la version minimale est iOS ou iPadOS 16.

## Envoyer la version à Apple

Sur un Mac équipé de Xcode 26 ou ultérieur, utiliser le compte de l’école dans **Xcode → Settings → Accounts**. Le paquet `envoi-app-store-mac` contient le projet Xcode, la commande d’envoi et les captures des deux simulateurs.

Ouvrir `Envoyer-App-Store.command` dans le dossier décompressé et confirmer l’envoi. La commande compile pour appareils, signe avec l’équipe du projet et demande à Xcode de transmettre l’archive à App Store Connect. Elle ne contient aucune clé et ne lance pas l’examen par Apple.

## Soumettre sur l’App Store

1. Une fois la version traitée, ouvrir **App Store Connect → Apps → Intégrale Academy → Distribution**, puis choisir le build reçu.
2. Joindre les captures de l’accueil, du planning et de la carte pour iPhone et iPad. Vérifier la fiche française, le classement d’âge, la confidentialité et les coordonnées de l’école. Renseigner les accès de test uniquement dans le formulaire privé prévu pour Apple.
3. Vérifier la disponibilité en France et les paramètres de sortie. Ajouter la version à l’examen et envoyer la soumission à Apple.
4. Une fois la fiche publique et téléchargeable, renseigner l’identifiant numérique dans `CAMPUS_APP_STORE_ID` sur Render. Vérifier le bouton du portail étudiant depuis un navigateur extérieur à l’application.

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
