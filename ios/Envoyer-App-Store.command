#!/bin/bash
# Utilise le compte déjà connecté dans Xcode. Aucun identifiant ne transite par le dépôt.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
if [[ $(uname -s) != Darwin ]]; then
  echo "Cet envoi nécessite un Mac équipé de Xcode." >&2
  exit 1
fi
if [[ -z "${DEVELOPER_DIR:-}" && -d /Applications/Xcode.app/Contents/Developer ]]; then
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
xcodebuild -version
test -d IntegraleAcademy.xcodeproj
plutil -lint Export-App-Store.plist
if [[ "${1:-}" == "--check" ]]; then
  xcodebuild -list -project IntegraleAcademy.xcodeproj
  exit 0
fi
echo "Intégrale Academy • iPhone et iPad"
echo "Ce programme va signer la version avec l’équipe Intégrale Academy dans Xcode et la transmettre à App Store Connect."
echo "La soumission à Apple pour examen se fait séparément."
read -r -p "Saisissez ENVOYER pour continuer ou Entrée pour annuler. " decision
[[ "$decision" == ENVOYER ]] || exit 0
work=$(mktemp -d "${TMPDIR:-/tmp}/IntegraleAcademy.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
archive="$work/IntegraleAcademy.xcarchive"
xcodebuild -project IntegraleAcademy.xcodeproj -scheme IntegraleAcademy \
  -configuration Release -destination 'generic/platform=iOS' \
  -archivePath "$archive" -derivedDataPath "$work/Build" \
  -allowProvisioningUpdates archive
info="$archive/Products/Applications/IntegraleAcademy.app/Info.plist"
test "$(plutil -extract CFBundleIdentifier raw "$info")" = com.integraleacademy.campus
xcodebuild -exportArchive -archivePath "$archive" -exportPath "$work/Export" \
  -exportOptionsPlist Export-App-Store.plist -allowProvisioningUpdates
echo "Envoi terminé. Retrouvez la version dans App Store Connect après son traitement."
open 'https://appstoreconnect.apple.com/apps'
