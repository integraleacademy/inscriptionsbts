# Intégrale Academy sur iPhone et iPad

Le projet partagé se trouve dans `ios/IntegraleAcademy.xcodeproj`. Le schéma est `IntegraleAcademy`, l’identifiant est `com.integraleacademy.campus` et la version minimale est iOS ou iPadOS 16.

## Envoyer une version à TestFlight

1. Dans Xcode 26 ou ultérieur, ouvrir le projet et sélectionner l’équipe Apple Developer d’Intégrale Academy dans **Signing & Capabilities**.
2. Choisir le schéma **IntegraleAcademy** et la destination **Any iOS Device**. Pour un nouvel envoi d’une même version, augmenter le numéro **Build**.
3. Choisir **Product → Archive**. Dans **Organizer → Archives**, sélectionner l’archive, **Distribute App → App Store Connect → Upload**.
4. Dans **App Store Connect → Intégrale Academy → TestFlight**, attribuer la version traitée au groupe de test. Un groupe externe peut partager un lien après validation de la bêta par Apple.

L’automatisation du dépôt compile aussi le simulateur et une archive destinée aux appareils. L’archive téléchargeable dans GitHub Actions doit être signée par l’équipe Apple lors de la distribution. Les certificats et clés de signature restent en dehors du dépôt.

Quand le lien externe TestFlight fonctionne, renseigner son code dans la variable Render `CAMPUS_TESTFLIGHT_CODE`. Une fois l’app effectivement publiée, renseigner son identifiant numérique dans `CAMPUS_APP_STORE_ID`. Le portail donne alors priorité au lien de l’App Store sur les trois pages de connexion, via `/application`.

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
